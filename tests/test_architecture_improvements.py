import asyncio
import importlib
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from adk_app.workflow import approval as approval_mod  # noqa: E402
from adk_app.workflow.file_events import IncrementalFileExtractor  # noqa: E402
from auth import security as security_mod  # noqa: E402
from langgraph_app.workflow import runner as runner_mod  # noqa: E402
import models  # noqa: E402


def test_legacy_models_removed():
    for name in ("SupervisorDecision", "AnalystResult", "PlanStep", "ProjectPlan"):
        assert not hasattr(models, name), f"Legacy model {name} should have been removed"


def test_config_yaml_defaults_and_env_override(monkeypatch):
    import config

    # Env var overrides config.yaml
    monkeypatch.setenv("APPROVAL_TIMEOUT_SECONDS", "123")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    importlib.reload(config)
    assert config.APPROVAL_TIMEOUT_SECONDS == 123
    assert config.LOG_LEVEL == "DEBUG"

    # Removing env var falls back to config.yaml default (300, INFO)
    monkeypatch.delenv("APPROVAL_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    importlib.reload(config)
    assert config.APPROVAL_TIMEOUT_SECONDS == 300
    assert config.LOG_LEVEL == "INFO"


def test_session_cleanup_protects_active_and_evicts_finished():
    runner_mod._session_store.clear()
    now = time.time()
    runner_mod._session_store["active_sess"] = {
        "events": [],
        "status": "active",
        "updated_at": now - 1000,
    }
    runner_mod._session_store["done_old"] = {
        "events": [],
        "status": "completed",
        "updated_at": now - 1000,
    }
    runner_mod._session_store["failed_old"] = {
        "events": [],
        "status": "failed",
        "updated_at": now - 1000,
    }
    runner_mod._session_store["cancelled_old"] = {
        "events": [],
        "status": "cancelled",
        "updated_at": now - 1000,
    }
    runner_mod._session_store["done_fresh"] = {
        "events": [],
        "status": "completed",
        "updated_at": now,
    }

    evicted = runner_mod.cleanup_expired_sessions(ttl_seconds=600)
    assert evicted == 3
    assert "active_sess" in runner_mod._session_store
    assert "done_fresh" in runner_mod._session_store
    for k in ("done_old", "failed_old", "cancelled_old"):
        assert k not in runner_mod._session_store
    runner_mod._session_store.clear()


def test_approval_cleanup_protects_pending_and_evicts_resolved():
    from datetime import datetime, timedelta, timezone

    approval_mod._pending_approvals.clear()
    pending = approval_mod.create_approval("run_p", approval_mod.PLAN_APPROVAL, "Wait")
    pending.created_at = (datetime.now(timezone.utc) - timedelta(seconds=650)).isoformat()

    resolved = approval_mod.create_approval("run_r", approval_mod.PLAN_APPROVAL, "Done")
    approval_mod.resolve_approval("run_r", approval_mod.PLAN_APPROVAL, True)
    resolved.resolved_at = (datetime.now(timezone.utc) - timedelta(seconds=650)).isoformat()

    evicted = approval_mod.cleanup_expired_approvals(ttl_seconds=600, force=True)
    assert evicted == 1
    assert approval_mod.get_approval("run_p", approval_mod.PLAN_APPROVAL) is not None
    assert approval_mod.get_approval("run_r", approval_mod.PLAN_APPROVAL) is None
    approval_mod._pending_approvals.clear()


def test_run_owner_cleanup_evicts_expired():
    security_mod._run_owners.clear()
    security_mod.register_run_owner("old_run", "user-1")
    security_mod._run_owners["old_run"] = ("user-1", time.time() - 5000)
    security_mod.register_run_owner("new_run", "user-2")

    evicted = security_mod.cleanup_expired_run_owners(ttl_seconds=1800)
    assert evicted == 1
    assert security_mod.get_run_owner("old_run") is None
    assert security_mod.get_run_owner("new_run") == "user-2"
    security_mod._run_owners.clear()


def test_incremental_file_extractor_handles_partial_chunks_and_escapes():
    extractor = IncrementalFileExtractor()

    raw = (
        '```json\n'
        '{"summary": "Demo app", "files": ['
        '{"path": "index.html", "content": "<h1>Hi \\"World\\"</h1><script>{}</script>"},'
        '{"path": "index.html", "content": "duplicate should be skipped"},'
        '{"path": "style.css", "content": "body { color: #fff; }"}'
        ']}'
        '\n```'
    )

    emitted = []
    # Feed tiny 7-character chunks to simulate arbitrary token boundaries.
    for i in range(0, len(raw), 7):
        emitted.extend(extractor.feed(raw[i : i + 7]))

    assert [f["path"] for f in emitted] == ["index.html", "style.css"]
    assert emitted[0]["content"] == '<h1>Hi "World"</h1><script>{}</script>'
    assert emitted[1]["content"] == "body { color: #fff; }"


def test_incremental_file_extractor_ignores_truncated_final_file():
    extractor = IncrementalFileExtractor()
    partial = (
        '{"summary": "Partial", "files": ['
        '{"path": "a.js", "content": "console.log(1);"},'
        '{"path": "b.js", "content": "function cutOff() {'
    )
    emitted = extractor.feed(partial)
    assert len(emitted) == 1
    assert emitted[0]["path"] == "a.js"
