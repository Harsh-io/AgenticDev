"""
tests/test_langsmith_observability.py

Unit tests for AgenticDev's LangSmith observability, tracing, feedback,
evaluation helpers, and API endpoints.
"""

from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient
from main import app
from models import ProjectFile, ProjectSnapshot
from observability.evaluation import (
    coder_json_structure_evaluator,
    planner_completeness_evaluator,
    reviewer_approval_evaluator,
    validator_status_evaluator,
)
from observability.langsmith import (
    build_run_config,
    configure_langsmith,
    get_langsmith_status,
    is_langsmith_enabled,
    log_feedback,
    trace_agent,
)


client = TestClient(app)


def test_configure_langsmith_enables_with_key(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key-123")
    monkeypatch.setenv("LANGSMITH_PROJECT", "agenticdev-test")

    status = configure_langsmith(force=True)
    assert status["provider"] == "langsmith"
    assert status["enabled"] is True
    assert status["api_key_configured"] is True
    assert status["project"] == "agenticdev-test"
    assert "api_key" not in status
    assert os.environ["LANGCHAIN_TRACING_V2"] == "true"
    assert os.environ["LANGCHAIN_PROJECT"] == "agenticdev-test"


def test_configure_langsmith_disables_when_flag_false(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.delenv("LANGSMITH_TRACING_V2", raising=False)
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key-123")

    status = configure_langsmith(force=True)
    assert status["enabled"] is False
    assert is_langsmith_enabled() is False
    assert os.environ["LANGSMITH_TRACING"] == "false"


def test_configure_langsmith_disables_when_key_missing(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)

    with patch("observability.langsmith.LANGSMITH_API_KEY", ""):
        status = configure_langsmith(force=True)
        assert status["tracing_requested"] is True
        assert status["api_key_configured"] is False
        assert status["enabled"] is False


def test_build_run_config_contains_metadata_and_tags():
    project = ProjectSnapshot(
        name="demo-app",
        framework="react",
        entrypoint="src/main.jsx",
        files=[ProjectFile(path="src/main.jsx", content="console.log('hi')")],
    )
    cfg = build_run_config(
        "run_abc123",
        prompt="Build a dashboard",
        project=project,
        extra_tags=["custom-tag"],
        extra_metadata={"env": "test"},
    )
    assert cfg["run_name"] == "agenticdev-workflow"
    assert "agenticdev" in cfg["tags"]
    assert "langgraph" in cfg["tags"]
    assert "custom-tag" in cfg["tags"]
    assert cfg["metadata"]["run_id"] == "run_abc123"
    assert cfg["metadata"]["project_name"] == "demo-app"
    assert cfg["metadata"]["project_framework"] == "react"
    assert cfg["metadata"]["project_file_count"] == 1
    assert cfg["metadata"]["prompt_length"] == len("Build a dashboard")
    assert cfg["metadata"]["env"] == "test"
    assert cfg["configurable"]["thread_id"] == "run_abc123"


def test_trace_agent_passthrough_sync_and_async(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.delenv("LANGSMITH_TRACING_V2", raising=False)
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)

    @trace_agent(name="test.sync", run_type="tool", tags=["test"])
    def sync_add(a: int, b: int) -> int:
        return a + b

    @trace_agent(name="test.async", run_type="chain", tags=["test"])
    async def async_mul(a: int, b: int) -> int:
        return a * b

    assert sync_add(2, 3) == 5
    assert asyncio.run(async_mul(4, 5)) == 20


def test_log_feedback_disabled_and_enabled():
    with patch("observability.langsmith.get_langsmith_client", return_value=None):
        result = log_feedback("run_1", key="quality", score=1.0)
        assert result["logged"] is False

    mock_client = MagicMock()
    result = log_feedback(
        "run_1",
        key="plan_approval",
        score=True,
        value="approved",
        comment="Looks good",
        client=mock_client,
    )
    assert result["logged"] is True
    mock_client.create_feedback.assert_called_once_with(
        run_id="run_1",
        key="plan_approval",
        score=1.0,
        value="approved",
        comment="Looks good",
    )


def test_evaluators():
    good_plan = (
        "GOAL:\nBuild app\n\n"
        "ARCHITECTURE:\nSimple\n\n"
        "FILES TO CREATE:\n- index.html\n\n"
        "IMPLEMENTATION STEPS:\n1. Create index.html"
    )
    assert planner_completeness_evaluator(good_plan)["score"] == 1.0
    assert planner_completeness_evaluator("")["score"] == 0.0

    good_code = '{"summary": "ok", "files": [{"path": "index.html", "content": "<html/>"}]}'
    assert coder_json_structure_evaluator(good_code)["score"] == 1.0
    assert coder_json_structure_evaluator("not json")["score"] == 0.0

    assert validator_status_evaluator({"status": "PASSED"})["score"] == 1.0
    assert validator_status_evaluator({"status": "SKIPPED"})["score"] == 0.5
    assert validator_status_evaluator({"status": "FAILED", "errors": ["boom"]})["score"] == 0.0

    assert reviewer_approval_evaluator({"approved": True, "summary": "Great"})["score"] == 1.0
    assert reviewer_approval_evaluator({"approved": False, "summary": "Missing tests"})["score"] == 0.0


def test_observability_endpoints():
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    health_data = health_resp.json()
    assert "observability" in health_data
    assert health_data["observability"]["provider"] == "langsmith"

    status_resp = client.get("/api/observability/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["provider"] == "langsmith"
    assert "enabled" in status_data
    assert "api_key" not in status_data

    from auth.security import AuthenticatedUser, get_current_user

    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id="test-user-1",
        email="tester@example.com",
    )
    try:
        with patch("observability.langsmith.get_langsmith_client", return_value=None):
            fb_resp = client.post(
                "/api/observability/feedback",
                json={"run_id": "run_test", "key": "user_rating", "score": 1.0, "comment": "nice"},
            )
            assert fb_resp.status_code == 200
            assert fb_resp.json()["logged"] is False
    finally:
        app.dependency_overrides.pop(get_current_user, None)
