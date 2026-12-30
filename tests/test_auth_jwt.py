import os
import sys
import time

import jwt
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from auth import security as auth_security  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)


def _make_hs256_token(sub="user-123", email="dev@example.com", exp_offset=300, secret="test-secret"):
    return jwt.encode(
        {
            "sub": sub,
            "email": email,
            "role": "authenticated",
            "aud": auth_security.SUPABASE_JWT_AUDIENCE,
            "iss": auth_security.SUPABASE_JWT_ISSUER,
            "exp": int(time.time()) + exp_offset,
        },
        secret,
        algorithm="HS256",
    )


def test_public_health_remains_accessible():
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_protected_endpoints_reject_missing_token():
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/agent/run/stream", json={"prompt": "hi"}).status_code == 401
    assert client.post("/api/agent/run", json={"prompt": "hi"}).status_code == 401
    assert client.get("/api/agent/run_abc/approval?approval_type=plan_approval").status_code == 401
    assert client.get("/api/agent/session/run_abc/memory").status_code == 401


def test_protected_endpoint_rejects_malformed_token():
    res = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert res.status_code == 401


def test_protected_endpoint_accepts_valid_hs256_when_configured(monkeypatch):
    monkeypatch.setattr(auth_security, "SUPABASE_JWT_SECRET", "test-secret")
    token = _make_hs256_token()
    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.json()["id"] == "user-123"
    assert res.json()["email"] == "dev@example.com"


def test_protected_endpoint_rejects_expired_token(monkeypatch):
    monkeypatch.setattr(auth_security, "SUPABASE_JWT_SECRET", "test-secret")
    token = _make_hs256_token(exp_offset=-60)
    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401
    assert "expired" in res.json()["error"].lower()


def test_run_ownership_blocks_other_users(monkeypatch):
    monkeypatch.setattr(auth_security, "SUPABASE_JWT_SECRET", "test-secret")
    auth_security.register_run_owner("run_owner_test", "user-owner")
    other_token = _make_hs256_token(sub="user-other", email="other@example.com")
    res = client.get(
        "/api/agent/session/run_owner_test/memory",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert res.status_code == 403
