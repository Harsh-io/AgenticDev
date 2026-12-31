import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient

from adk_app.workflow.approval import (
    PLAN_APPROVAL,
    approval_to_dict,
    create_approval,
    get_approval,
    resolve_approval,
)
from langgraph_app.workflow.graph import plan_approval_node
from main import app


def test_approval_lifecycle():
    run_id = "test-run-lifecycle"
    approval = create_approval(
        run_id=run_id,
        approval_type="plan_approval",
        message="Plan: 1. index.html 2. app.js",
    )
    assert approval.run_id == run_id
    assert approval.status == "pending"

    # Fetch approval
    fetched = get_approval(run_id, "plan_approval")
    assert fetched is not None
    assert fetched.run_id == run_id

    # Resolve approval
    resolved = resolve_approval(run_id, "plan_approval", approved=True, approved_by="tester", reason="Approved")
    assert resolved.status == "approved"
    assert get_approval(run_id, "plan_approval").status == "approved"


def test_approval_endpoint_with_edited_plan():
    from auth.security import AuthenticatedUser, get_current_user

    client = TestClient(app)
    run_id = "test-run-edited-api"
    create_approval(
        run_id=run_id,
        approval_type=PLAN_APPROVAL,
        message="Review plan",
    )

    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id="test-user-1",
        email="tester@example.com",
    )
    try:
        # Empty edited_plan when approving is rejected with 400
        bad_res = client.post(
            f"/api/agent/{run_id}/approval",
            json={
                "run_id": run_id,
                "approval_type": PLAN_APPROVAL,
                "approved": True,
                "edited_plan": "   ",
            },
        )
        assert bad_res.status_code == 400

        # Valid edited_plan succeeds and is persisted
        edited_text = "GOAL: Build dark-mode counter\nFILES TO CREATE:\n- index.html\n- style.css"
        res = client.post(
            f"/api/agent/{run_id}/approval",
            json={
                "run_id": run_id,
                "approval_type": PLAN_APPROVAL,
                "approved": True,
                "approved_by": "user",
                "reason": "Updated plan before build",
                "edited_plan": edited_text,
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["plan_edited"] is True

        stored = approval_to_dict(get_approval(run_id, PLAN_APPROVAL))
        assert stored["edited_plan"] == edited_text
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_plan_approval_node_propagates_edited_plan_on_approve_and_reject():
    async def _run_approve():
        queue = asyncio.Queue()
        run_id = "test-node-edit-approve"
        state = {
            "prompt": "Build counter",
            "project_context": "",
            "run_id": run_id,
            "plan": "Original plan text",
            "event_queue": queue,
        }

        async def _submit_edit():
            await asyncio.sleep(0.02)
            resolve_approval(
                run_id,
                PLAN_APPROVAL,
                approved=True,
                reason="Edited by user",
                edited_plan="Edited plan text",
            )

        task = asyncio.create_task(_submit_edit())
        out = await plan_approval_node(state)
        await task

        assert out["approved_plan"] is True
        assert out["plan"] == "Edited plan text"

        events = []
        while not queue.empty():
            events.append(await queue.get())
        assert any("Plan edited and approved" in e.get("message", "") for e in events)

    async def _run_reject():
        queue = asyncio.Queue()
        run_id = "test-node-edit-reject"
        state = {
            "prompt": "Build counter",
            "project_context": "",
            "run_id": run_id,
            "plan": "Original plan text",
            "event_queue": queue,
        }

        async def _submit_reject():
            await asyncio.sleep(0.02)
            resolve_approval(
                run_id,
                PLAN_APPROVAL,
                approved=False,
                reason="Need React instead",
                edited_plan="Draft edited plan before reject",
            )

        task = asyncio.create_task(_submit_reject())
        out = await plan_approval_node(state)
        await task

        assert out["approved_plan"] is False
        assert out["rejected"] is True
        assert out["plan"] == "Draft edited plan before reject"

        events = []
        while not queue.empty():
            events.append(await queue.get())
        assert any("Need React instead" in e.get("message", "") for e in events)

    asyncio.run(_run_approve())
    asyncio.run(_run_reject())


def test_approval_endpoint_rethink_and_graph_retry_loop():
    from unittest.mock import patch
    from auth.security import AuthenticatedUser, get_current_user
    from langgraph_app.workflow.graph import build_graph

    client = TestClient(app)
    run_id = "test-run-rethink-api"
    create_approval(
        run_id=run_id,
        approval_type=PLAN_APPROVAL,
        message="Review plan",
    )

    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id="test-user-1",
        email="tester@example.com",
    )
    try:
        res = client.post(
            f"/api/agent/{run_id}/approval",
            json={
                "run_id": run_id,
                "approval_type": PLAN_APPROVAL,
                "approved": False,
                "rethink": True,
                "reason": "Add dark mode and responsive layout",
            },
        )
        assert res.status_code == 200
        assert res.json()["rethink"] is True
        assert get_approval(run_id, PLAN_APPROVAL).status == "rethink"
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    async def _run_graph_loop():
        queue: asyncio.Queue = asyncio.Queue()
        planner_calls = []
        coder_plans = []

        async def fake_planner(
            prompt,
            project_context,
            on_status=None,
            *,
            previous_plan="",
            rethink_feedback="",
            rethink_attempt=0,
        ):
            planner_calls.append(
                {
                    "previous_plan": previous_plan,
                    "rethink_feedback": rethink_feedback,
                    "rethink_attempt": rethink_attempt,
                }
            )
            if len(planner_calls) == 1:
                return "Plan v1: basic index.html"
            return "Plan v2: responsive dark mode index.html + style.css"

        async def fake_coder(plan, project_context, prompt, **kwargs):
            coder_plans.append(plan)
            return '{"summary": "Done", "files": [{"path": "index.html", "content": "<html></html>"}]}'

        async def fake_validator(coding_result, prompt="", project_context="", **kwargs):
            return {"status": "PASSED", "passed": True, "errors": [], "warnings": [], "validated_files": ["index.html"]}

        async def fake_reviewer(coding_result, validation_result, prompt, plan):
            return {"approved": True, "summary": "Looks great", "issues": [], "suggestions": []}

        async def _drive_approvals():
            seen_approvals = 0
            while True:
                ev = await queue.get()
                if ev is None:
                    break
                if ev.get("type") == "approval_required":
                    seen_approvals += 1
                    if seen_approvals == 1:
                        assert ev["data"]["plan"] == "Plan v1: basic index.html"
                        resolve_approval(
                            "test-graph-rethink",
                            PLAN_APPROVAL,
                            approved=False,
                            rethink=True,
                            reason="Add dark mode and responsive layout",
                        )
                    else:
                        assert ev["data"]["plan"] == "Plan v2: responsive dark mode index.html + style.css"
                        resolve_approval(
                            "test-graph-rethink",
                            PLAN_APPROVAL,
                            approved=True,
                            reason="Approved v2",
                        )
            return seen_approvals

        compiled = build_graph()
        initial_state = {
            "prompt": "Create a counter app",
            "project_context": "",
            "run_id": "test-graph-rethink",
            "plan": "",
            "coding_result": {},
            "validation_result": {},
            "review_result": {},
            "approved_plan": False,
            "rejected": False,
            "rethink_requested": False,
            "rethink_feedback": "",
            "plan_attempt": 1,
            "error": "",
            "event_queue": queue,
        }

        async def fake_parallel_coder(*, tasks, plan, project_context, prompt, **kwargs):
            return await fake_coder(plan, project_context, prompt, **kwargs)

        with patch("langgraph_app.workflow.graph.run_planner", side_effect=fake_planner), \
             patch("langgraph_app.workflow.graph.run_coder", side_effect=fake_coder), \
             patch("langgraph_app.workflow.graph.run_parallel_coder", side_effect=fake_parallel_coder), \
             patch("langgraph_app.workflow.graph.run_validator", side_effect=fake_validator), \
             patch("langgraph_app.workflow.graph.run_reviewer", side_effect=fake_reviewer):
            approver_task = asyncio.create_task(_drive_approvals())
            await compiled.ainvoke(initial_state)
            seen_approvals = await approver_task

        assert seen_approvals == 2
        assert len(planner_calls) == 2
        assert planner_calls[0]["rethink_attempt"] == 0
        assert planner_calls[1]["previous_plan"] == "Plan v1: basic index.html"
        assert planner_calls[1]["rethink_feedback"] == "Add dark mode and responsive layout"
        assert planner_calls[1]["rethink_attempt"] == 1
        assert coder_plans == ["Plan v2: responsive dark mode index.html + style.css"]

    asyncio.run(_run_graph_loop())
