import os
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from adk_app.workflow import approval as approval_mod  # noqa: E402
from auth import security as security_mod  # noqa: E402
from auth.security import AuthenticatedUser, get_current_user  # noqa: E402
import github_oauth  # noqa: E402
from langgraph_app.workflow import runner as runner_mod  # noqa: E402
from main import app  # noqa: E402


def test_events_replay_endpoint_requires_auth_and_owner():
    client = TestClient(app)
    res_unauth = client.get("/api/agent/run_replay_1/events?after=0")
    assert res_unauth.status_code == 401

    runner_mod._session_store.clear()
    approval_mod._pending_approvals.clear()
    security_mod._run_owners.clear()

    security_mod.register_run_owner("run_replay_1", "owner-1")
    s1 = runner_mod._record_session_event(
        "run_replay_1", {"agent": "Planner", "type": "status", "message": "Step 1"}
    )
    s2 = runner_mod._record_session_event(
        "run_replay_1",
        {"agent": "System", "type": "approval_required", "message": "Approve plan"},
    )
    approval_mod.create_approval("run_replay_1", approval_mod.PLAN_APPROVAL, "Please approve")

    # Different user is blocked with 403
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id="other-user", email="other@example.com"
    )
    try:
        assert client.get("/api/agent/run_replay_1/events?after=0").status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    # Owner gets missed events after seq s1 + pending approval
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id="owner-1", email="owner@example.com"
    )
    try:
        res = client.get(f"/api/agent/run_replay_1/events?after={s1}")
        assert res.status_code == 200
        body = res.json()
        assert len(body["events"]) == 1
        assert body["events"][0]["id"] == s2
        assert body["pending_approval"] is not None
        assert body["pending_approval"]["status"] == "pending"
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        runner_mod._session_store.clear()
        approval_mod._pending_approvals.clear()
        security_mod._run_owners.clear()


def test_run_owner_and_github_hydrate_from_db_after_restart():
    security_mod._run_owners.clear()
    github_oauth._github_connections.clear()

    with patch("runtime_state.get_run_owner_db", return_value="db-owner-42"):
        assert security_mod.get_run_owner("run_after_restart") == "db-owner-42"

    with patch(
        "runtime_state.get_github_connection_db",
        return_value={
            "access_token": "gho_test_token",
            "login": "octocat",
            "avatar_url": "https://avatars.githubusercontent.com/u/1",
        },
    ):
        status = github_oauth.get_github_connection_status("user-gh-1")
        assert status["connected"] is True
        assert status["login"] == "octocat"
        assert github_oauth.get_github_token("user-gh-1") == "gho_test_token"

    security_mod._run_owners.clear()
    github_oauth._github_connections.clear()
