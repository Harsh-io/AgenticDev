import asyncio
import json
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from langgraph_app.agents.reviewer import run_reviewer  # noqa: E402
from langgraph_app.agents.validator import (  # noqa: E402
    STATUS_FAILED,
    STATUS_PASSED,
    validate_generated_files,
)
from langgraph_app.workflow.graph import build_graph  # noqa: E402


def test_reviewer_receives_full_file_content():
    long_content = "const header = 'hello';\n" + ("// line of code\n" * 40) + "export const SENTINEL_END = true;"
    assert len(long_content) > 500
    captured_messages = []

    class FakeResponse:
        content = json.dumps({"approved": True, "summary": "Looks good.", "issues": [], "suggestions": []})

    async def fake_invoke(messages):
        captured_messages.extend(messages)
        return FakeResponse()

    async def _run():
        with patch("langgraph_app.agents.reviewer.invoke_with_retry_and_fallback", side_effect=fake_invoke):
            result = await run_reviewer(
                coding_result={"files": [{"path": "src/App.jsx", "content": long_content}]},
                validation_result={"status": "PASSED", "passed": True, "errors": [], "warnings": []},
                prompt="Build an app",
                plan="Create App.jsx",
            )
            assert result["approved"] is True

    asyncio.run(_run())
    human_text = captured_messages[1].content
    assert "SENTINEL_END" in human_text
    assert "GENERATED FILES (FULL CONTENT):" in human_text


def test_validator_checks_tsx_jsx_and_ts_syntax():
    bad_tsx = validate_generated_files(
        {
            "files": [
                {
                    "path": "src/App.tsx",
                    "content": "export function App() { return (<div>Hello</div>; }",
                }
            ]
        }
    )
    assert bad_tsx["status"] == STATUS_FAILED
    assert any("unclosed" in e.lower() or "unmatched" in e.lower() for e in bad_tsx["errors"])

    empty_jsx = validate_generated_files(
        {"files": [{"path": "src/main.jsx", "content": "   "}]}
    )
    assert empty_jsx["status"] == STATUS_FAILED

    good_ts = validate_generated_files(
        {
            "files": [
                {
                    "path": "src/utils.ts",
                    "content": "export function add(a: number, b: number): number { return a + b; }\n",
                }
            ]
        }
    )
    assert good_ts["status"] == STATUS_PASSED
    assert "src/utils.ts" in good_ts["validated_files"]


def test_graph_autofix_loop_from_validator_to_coder():
    coder_calls = []

    async def fake_planner(prompt, project_context, on_status=None, **kwargs):
        return "Create src/App.jsx"

    async def fake_coder(plan, project_context, prompt, *, previous_files=None, fix_feedback="", fix_attempt=0, **kwargs):
        coder_calls.append({"fix_feedback": fix_feedback, "fix_attempt": fix_attempt})
        if len(coder_calls) == 1:
            return json.dumps({
                "summary": "Initial broken code",
                "files": [{"path": "src/App.jsx", "content": "export function App() { return (<div>broken; }"}],
            })
        return json.dumps({
            "summary": "Fixed code",
            "files": [{"path": "src/App.jsx", "content": "export function App() { return (<div>ok</div>); }"}],
        })

    async def fake_reviewer(coding_result, validation_result, prompt, plan):
        return {"approved": True, "summary": "Fixed and clean.", "issues": [], "suggestions": []}

    async def fake_wait(run_id, approval_type, **kwargs):
        class Approved:
            status = "approved"
            edited_plan = None
            reason = None
        return Approved()

    async def _run():
        queue: asyncio.Queue = asyncio.Queue()
        with (
            patch("langgraph_app.workflow.graph.run_planner", side_effect=fake_planner),
            patch("langgraph_app.workflow.graph.run_coder", side_effect=fake_coder),
            patch("langgraph_app.workflow.graph.run_reviewer", side_effect=fake_reviewer),
            patch("langgraph_app.workflow.graph.wait_for_approval", side_effect=fake_wait),
        ):
            graph = build_graph()
            final_state = await graph.ainvoke(
                {
                    "prompt": "Build App",
                    "project_context": "",
                    "run_id": "run_fix_val",
                    "plan": "",
                    "coding_result": {},
                    "validation_result": {},
                    "review_result": {},
                    "approved_plan": False,
                    "rejected": False,
                    "off_topic": False,
                    "rethink_requested": False,
                    "rethink_feedback": "",
                    "plan_attempt": 1,
                    "fix_attempt": 0,
                    "max_fix_attempts": 2,
                    "fix_feedback": "",
                    "fix_source": "",
                    "error": "",
                    "event_queue": queue,
                }
            )
        return final_state

    state = asyncio.run(_run())
    assert len(coder_calls) == 2
    assert "STATIC VALIDATION ERRORS" in coder_calls[1]["fix_feedback"]
    assert state["validation_result"]["status"] == STATUS_PASSED
    assert state["review_result"]["approved"] is True


def test_validator_catches_broken_dom_id_references():
    broken = validate_generated_files(
        {
            "files": [
                {"path": "index.html", "content": '<html><body><button id="startBtn">Go</button></body></html>'},
                {"path": "script.js", "content": 'document.getElementById("missingBtn").addEventListener("click", () => {});'},
            ]
        }
    )
    assert broken["status"] == STATUS_FAILED
    assert any("missingBtn" in e for e in broken["errors"])

    valid = validate_generated_files(
        {
            "files": [
                {"path": "index.html", "content": '<html><body><button id="startBtn">Go</button></body></html>'},
                {"path": "script.js", "content": 'document.getElementById("startBtn").addEventListener("click", () => {});'},
            ]
        }
    )
    assert valid["status"] == STATUS_PASSED


def test_graph_autofix_loop_from_reviewer_is_bounded():
    coder_calls = []
    reviewer_calls = 0

    async def fake_planner(prompt, project_context, on_status=None, **kwargs):
        return "Create index.html"

    async def fake_coder(plan, project_context, prompt, *, previous_files=None, fix_feedback="", fix_attempt=0, **kwargs):
        coder_calls.append({"fix_feedback": fix_feedback, "fix_attempt": fix_attempt})
        return json.dumps({
            "summary": "Generated html",
            "files": [{"path": "index.html", "content": "<html><body>Hi</body></html>"}],
        })

    async def fake_reviewer(coding_result, validation_result, prompt, plan):
        nonlocal reviewer_calls
        reviewer_calls += 1
        return {
            "approved": False,
            "summary": "Missing button handler.",
            "issues": ["Add click handler for main button"],
            "suggestions": [],
        }

    async def fake_wait(run_id, approval_type, **kwargs):
        class Approved:
            status = "approved"
            edited_plan = None
            reason = None
        return Approved()

    async def _run():
        queue: asyncio.Queue = asyncio.Queue()
        with (
            patch("langgraph_app.workflow.graph.run_planner", side_effect=fake_planner),
            patch("langgraph_app.workflow.graph.run_coder", side_effect=fake_coder),
            patch("langgraph_app.workflow.graph.run_reviewer", side_effect=fake_reviewer),
            patch("langgraph_app.workflow.graph.wait_for_approval", side_effect=fake_wait),
        ):
            graph = build_graph()
            await graph.ainvoke(
                {
                    "prompt": "Build App",
                    "project_context": "",
                    "run_id": "run_fix_rev",
                    "plan": "",
                    "coding_result": {},
                    "validation_result": {},
                    "review_result": {},
                    "approved_plan": False,
                    "rejected": False,
                    "off_topic": False,
                    "rethink_requested": False,
                    "rethink_feedback": "",
                    "plan_attempt": 1,
                    "fix_attempt": 0,
                    "max_fix_attempts": 2,
                    "fix_feedback": "",
                    "fix_source": "",
                    "error": "",
                    "event_queue": queue,
                }
            )

    asyncio.run(_run())
    # 1 initial coder call + 2 bounded auto-fix retries = 3 total
    assert len(coder_calls) == 3
    assert reviewer_calls == 3
    assert "CODE REVIEW ISSUES" in coder_calls[1]["fix_feedback"]
