import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from auth.security import AuthenticatedUser, get_current_user  # noqa: E402
from main import app  # noqa: E402
from rate_limit import SlidingWindowRateLimiter, agent_rate_limiter  # noqa: E402


def test_sliding_window_rate_limiter_blocks_over_limit():
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
    assert limiter.check("u1") == (True, 0)
    assert limiter.check("u1") == (True, 0)
    allowed, retry_after = limiter.check("u1")
    assert allowed is False
    assert retry_after >= 1
    # Separate user is unaffected
    assert limiter.check("u2") == (True, 0)


def test_rate_limit_dependency_returns_429_with_retry_after(monkeypatch):
    client = TestClient(app)
    agent_rate_limiter.clear()
    monkeypatch.setattr(agent_rate_limiter, "max_requests", 1)
    monkeypatch.setattr(agent_rate_limiter, "window_seconds", 60)

    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id="rate-limit-user",
        email="rl@example.com",
    )
    try:
        # First call passes rate limit (fails on invalid GitHub URL with 400)
        res1 = client.post(
            "/api/projects/import/github",
            json={"url": "https://example.com/a/b"},
        )
        assert res1.status_code == 400

        # Second call hits per-user rate limit (429 + Retry-After)
        res2 = client.post(
            "/api/projects/import/github",
            json={"url": "https://example.com/a/b"},
        )
        assert res2.status_code == 429
        assert "Retry-After" in res2.headers
    finally:
        agent_rate_limiter.clear()
        app.dependency_overrides.pop(get_current_user, None)
