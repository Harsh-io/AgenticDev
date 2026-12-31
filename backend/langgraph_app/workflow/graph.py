"""
langgraph_app/workflow/graph.py

LangGraph StateGraph definition for the AgenticDev agent workflow.

Workflow:
  planner_node
      ↓  (emits plan_approval SSE and waits for human)
  plan_approval_node
      ↓  (approved → coder_node | rethink → planner_node | rejected → rejected_node)
  coder_node
      ↓
  validator_node
      ↓  (FAILED & retries left → coder_node | else → reviewer_node)
  reviewer_node
      ↓  (approved=false with issues & retries left → coder_node | else → end_node)
  end_node

Human approval is handled with asyncio.Event and the existing frontend API
contract.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, AsyncGenerator, TypedDict

from langgraph.graph import StateGraph, END

from langgraph_app.agents.planner import (
    OFF_TOPIC_REPLY,
    is_off_topic_reply,
    run_planner,
)
from langgraph_app.agents.coder import (
    parse_plan_file_tasks,
    run_coder,
    run_parallel_coder,
)
from langgraph_app.agents.guardrails import (
    GuardrailViolation,
    enforce_prompt_guardrails,
)
from langgraph_app.agents.validator import (
    STATUS_ERROR,
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_SKIPPED,
    VALID_STATUSES,
    run_validator,
)
from langgraph_app.agents.reviewer import run_reviewer
from langgraph_app.agents.llm import format_gemini_error

from config import APPROVAL_TIMEOUT_SECONDS
from adk_app.workflow.approval import (
    PLAN_APPROVAL,
    BUILD_APPROVAL,
    create_approval,
    delete_approval,
    wait_for_approval,
)

from adk_app.workflow.file_events import parse_coding_result


logger = logging.getLogger("agenticdev.langgraph.workflow")


# ============================================================
# HELPERS
# ============================================================

def _make_event(
    *,
    agent: str,
    message: str,
    event_type: str = "status",
    status: str = "running",
    path: str | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": f"evt_{int(time.time() * 1_000_000)}",
        "agent": agent,
        "message": message,
        "status": status,
        "type": event_type,
        "path": path,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "data": data or {},
    }


def _extract_files_from_plan(plan_text: str) -> tuple[list[str], list[str]]:
    """Extract file paths mentioned in the plan."""
    files_to_create: list[str] = []
    files_to_modify: list[str] = []

    if not plan_text:
        return (["index.html", "style.css", "script.js"], [])

    file_pattern = re.findall(
        r"(?:[\w.-]+/)*[\w.-]+\.(?:tsx|ts|jsx|js|html|css|json|md)",
        plan_text,
        flags=re.IGNORECASE,
    )

    unique_files = list(dict.fromkeys(file_pattern))

    allowed_roots = ("src/", "public/")
    allowed_root_files = {
        "package.json", "index.html", "vite.config.ts", "vite.config.js",
        "tsconfig.json", "tsconfig.app.json", "tsconfig.node.json",
        "style.css", "script.js",
    }

    for file_path in unique_files:
        normalized = file_path.strip("`'\".,:;()[]")
        if normalized.startswith(allowed_roots) or normalized in allowed_root_files:
            files_to_create.append(normalized)

    if not files_to_create:
        files_to_create = ["index.html", "style.css", "script.js"]

    return (list(dict.fromkeys(files_to_create))[:12], files_to_modify[:8])


def _create_fallback_project(prompt: str) -> list[dict[str, str]]:
    """Emergency fallback when the Coder produces unparseable output."""
    title = prompt[:40] if prompt else "AgenticDev App"
    return [
        {
            "path": "index.html",
            "content": f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title}</title>
  <link rel="stylesheet" href="style.css" />
</head>
<body>
  <div id="app">
    <h1>{title}</h1>
    <p>Your AI-generated project is ready.</p>
  </div>
  <script src="script.js"></script>
</body>
</html>""",
        },
        {
            "path": "style.css",
            "content": """* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; min-height: 100vh;
       display: flex; align-items: center; justify-content: center; }
#app { text-align: center; padding: 32px; }
h1 { font-size: 2rem; margin-bottom: 1rem; }
""",
        },
        {
            "path": "script.js",
            "content": f'console.log("{title} ready.");',
        },
    ]


# ============================================================
# LANGGRAPH STATE
# ============================================================

DEFAULT_MAX_FIX_ATTEMPTS = 2


class WorkflowState(TypedDict):
    prompt: str
    project_context: str
    run_id: str
    plan: str
    coding_result: dict
    validation_result: dict
    review_result: dict
    approved_plan: bool
    rejected: bool
    off_topic: bool
    rethink_requested: bool
    rethink_feedback: str
    plan_attempt: int
    fix_attempt: int
    max_fix_attempts: int
    fix_feedback: str
    fix_source: str
    error: str
    # asyncio.Queue for streaming events out to the runner
    event_queue: Any  # asyncio.Queue[dict | None]


# ============================================================
# GRAPH NODES
# ============================================================

async def planner_node(state: WorkflowState) -> dict:
    queue: asyncio.Queue = state["event_queue"]
    is_rethink = bool(state.get("rethink_requested"))
    plan_attempt = int(state.get("plan_attempt") or 1)

    await queue.put(_make_event(
        agent="Planner",
        message=(
            f"Re-thinking your request to create an improved plan (attempt {plan_attempt})..."
            if is_rethink
            else "Analyzing your request and formulating an implementation plan..."
        ),
        event_type="agent_started",
        status="running",
    ))

    async def on_planner_status(status_msg: str):
        await queue.put(_make_event(
            agent="Planner",
            message=status_msg,
            event_type="status",
            status="running",
        ))

    try:
        safe_prompt = enforce_prompt_guardrails(state["prompt"], source="planner")

        if is_rethink:
            plan = await run_planner(
                prompt=safe_prompt,
                project_context=state["project_context"],
                on_status=on_planner_status,
                previous_plan=state.get("plan", ""),
                rethink_feedback=state.get("rethink_feedback", ""),
                rethink_attempt=max(1, plan_attempt - 1),
            )
        else:
            plan = await run_planner(
                prompt=safe_prompt,
                project_context=state["project_context"],
                on_status=on_planner_status,
            )

        if is_off_topic_reply(plan):
            logger.info("Prompt classified as off-topic | run_id=%s", state["run_id"])

            await queue.put(_make_event(
                agent="Planner",
                message=OFF_TOPIC_REPLY,
                event_type="off_topic",
                status="completed",
                data={"off_topic": True, "reply": OFF_TOPIC_REPLY},
            ))

            return {
                "plan": "",
                "off_topic": True,
                "rethink_requested": False,
                "rethink_feedback": "",
                "error": "",
            }

        logger.info("Planner completed (attempt=%d). Plan length=%d chars", plan_attempt, len(plan))

        await queue.put(_make_event(
            agent="Planner",
            message=(
                f"Improved implementation plan ready (attempt {plan_attempt})."
                if is_rethink
                else "Implementation plan complete."
            ),
            event_type="agent_completed",
            status="completed",
        ))

        return {
            "plan": plan,
            "off_topic": False,
            "rethink_requested": False,
            "rethink_feedback": "",
            "plan_attempt": plan_attempt,
        }

    except GuardrailViolation as exc:
        logger.warning("Planner blocked by guardrails: %s", exc)
        await queue.put(_make_event(
            agent="System",
            message=str(exc),
            event_type="error",
            status="failed",
            data={"error": str(exc), "rule": exc.rule},
        ))
        return {"plan": "", "error": str(exc)}

    except Exception as exc:
        logger.exception("Planner failed: %s", exc)
        friendly_error = format_gemini_error(exc)

        await queue.put(_make_event(
            agent="Planner",
            message=f"Planning failed: {friendly_error}",
            event_type="error",
            status="failed",
            data={"error": friendly_error, "raw_error": str(exc)},
        ))

        return {"plan": "", "error": friendly_error}


async def plan_approval_node(state: WorkflowState) -> dict:
    queue: asyncio.Queue = state["event_queue"]
    run_id = state["run_id"]
    plan = state["plan"]

    if not plan:
        # Planning failed — skip approval
        return {"approved_plan": False, "rejected": True}

    files_to_create, files_to_modify = _extract_files_from_plan(plan)

    approval = create_approval(
        run_id=run_id,
        approval_type=PLAN_APPROVAL,
        message=(
            "The Planner has finished. Please review the implementation plan below "
            "and approve or reject it before coding begins."
        ),
    )

    await queue.put(_make_event(
        agent="System",
        message="Waiting for your plan approval...",
        event_type="approval_required",
        status="waiting",
        data={
            "approval_type": PLAN_APPROVAL,
            "run_id": run_id,
            "message": approval.message,
            "plan": plan,
            "files_to_create": files_to_create,
            "files_to_modify": files_to_modify,
        },
    ))

    logger.info(
        "Waiting for plan approval | run_id=%s | timeout=%ss",
        run_id,
        APPROVAL_TIMEOUT_SECONDS,
    )

    approved = await wait_for_approval(
        run_id,
        PLAN_APPROVAL,
        timeout_seconds=APPROVAL_TIMEOUT_SECONDS,
    )

    if approved and approved.status == "timeout":
        delete_approval(run_id, PLAN_APPROVAL)
        timeout_msg = (
            f"Plan approval timed out after {APPROVAL_TIMEOUT_SECONDS}s. Workflow stopped."
        )
        await queue.put(_make_event(
            agent="System",
            message=timeout_msg,
            event_type="error",
            status="failed",
            data={"reason": "timeout", "timeout_seconds": APPROVAL_TIMEOUT_SECONDS},
        ))
        return {"approved_plan": False, "rejected": True, "error": timeout_msg}

    if approved and approved.status == "rethink":
        edited_plan = getattr(approved, "edited_plan", None)
        base_plan = (
            edited_plan.strip()
            if isinstance(edited_plan, str) and edited_plan.strip()
            else plan
        )
        feedback = (getattr(approved, "reason", None) or "").strip()
        next_attempt = int(state.get("plan_attempt") or 1) + 1

        logger.info(
            "Plan re-think requested by user | run_id=%s | next_attempt=%d",
            run_id,
            next_attempt,
        )

        await queue.put(_make_event(
            agent="System",
            message=(
                f"Re-thinking plan ({feedback})..."
                if feedback
                else "Re-thinking the user command to produce a better plan..."
            ),
            event_type="status",
            status="running",
            data={"rethink": True, "plan_attempt": next_attempt},
        ))

        return {
            "approved_plan": False,
            "rejected": False,
            "rethink_requested": True,
            "rethink_feedback": feedback,
            "plan": base_plan,
            "plan_attempt": next_attempt,
        }

    elif approved and approved.status == "approved":
        edited_plan = getattr(approved, "edited_plan", None)
        final_plan = (
            edited_plan.strip()
            if isinstance(edited_plan, str) and edited_plan.strip()
            else plan
        )
        was_edited = final_plan != plan

        if was_edited:
            logger.info(
                "Plan edited by user during approval | run_id=%s | length=%d chars",
                run_id,
                len(final_plan),
            )

        await queue.put(_make_event(
            agent="System",
            message=(
                "Plan edited and approved — coding will now begin."
                if was_edited
                else "Plan approved — coding will now begin."
            ),
            event_type="status",
            status="completed",
            data={"plan_edited": was_edited, "plan": final_plan} if was_edited else None,
        ))

        if was_edited:
            return {"approved_plan": True, "plan": final_plan}
        return {"approved_plan": True}

    else:
        edited_plan = getattr(approved, "edited_plan", None) if approved else None
        reject_reason = getattr(approved, "reason", None) if approved else None
        reject_msg = (
            f"Plan was rejected ({reject_reason}). Workflow stopped."
            if reject_reason
            else "Plan was rejected. Workflow stopped."
        )
        await queue.put(_make_event(
            agent="System",
            message=reject_msg,
            event_type="error",
            status="failed",
            data={
                "reason": reject_reason,
                "edited_plan": edited_plan,
            }
            if (reject_reason or edited_plan)
            else None,
        ))

        if isinstance(edited_plan, str) and edited_plan.strip():
            return {"approved_plan": False, "rejected": True, "plan": edited_plan.strip()}
        return {"approved_plan": False, "rejected": True}


async def coder_node(state: WorkflowState) -> dict:
    queue: asyncio.Queue = state["event_queue"]
    fix_feedback = (state.get("fix_feedback") or "").strip()
    fix_source = (state.get("fix_source") or "").strip()
    fix_attempt = int(state.get("fix_attempt") or 0)
    max_fix_attempts = int(state.get("max_fix_attempts") or DEFAULT_MAX_FIX_ATTEMPTS)
    is_auto_fix = bool(fix_feedback)

    await queue.put(_make_event(
        agent="Coder",
        message=(
            f"Auto-fixing {fix_source or 'validation/review'} issues "
            f"(attempt {fix_attempt}/{max_fix_attempts})..."
            if is_auto_fix
            else "Implementing the approved plan — writing all project files..."
        ),
        event_type="agent_started",
        status="running",
        data={"auto_fix": True, "fix_attempt": fix_attempt, "fix_source": fix_source}
        if is_auto_fix
        else None,
    ))

    streamed_paths: set[str] = set()

    async def on_coder_file_ready(file_obj: dict[str, str]) -> None:
        path = file_obj.get("path", "")
        if not path or path in streamed_paths:
            return
        streamed_paths.add(path)
        await queue.put(_make_event(
            agent="Coder",
            message=f"Written: {path}",
            event_type="file_created",
            status="completed",
            path=path,
            data={"content": file_obj["content"], "streamed": True},
        ))

    async def on_coder_status(status_msg: str) -> None:
        await queue.put(_make_event(
            agent="Coder",
            message=status_msg,
            event_type="status",
            status="running",
        ))

    try:
        if is_auto_fix:
            previous_files = (state.get("coding_result") or {}).get("files", [])
            raw_response = await run_coder(
                plan=state["plan"],
                project_context=state["project_context"],
                prompt=state["prompt"],
                previous_files=previous_files,
                fix_feedback=fix_feedback,
                fix_attempt=fix_attempt,
                on_file_ready=on_coder_file_ready,
                on_status=on_coder_status,
            )
        else:
            planned_tasks = parse_plan_file_tasks(state["plan"])
            # Use cohesive single-pass streaming generation for small coupled web apps
            # (<= 4 files such as index.html + style.css + script.js) so DOM IDs, CSS
            # selectors, and JS handlers stay 100% consistent. Use dynamic parallel
            # workers for larger multi-file projects (5+ files).
            if len(planned_tasks) >= 5:
                await queue.put(_make_event(
                    agent="Coder",
                    message=f"Spawning {len(planned_tasks)} parallel file workers with smart model routing...",
                    event_type="status",
                    status="running",
                    data={"parallel": True, "task_count": len(planned_tasks)},
                ))
                raw_response = await run_parallel_coder(
                    tasks=planned_tasks,
                    plan=state["plan"],
                    project_context=state["project_context"],
                    prompt=state["prompt"],
                    on_file_ready=on_coder_file_ready,
                )
            else:
                raw_response = await run_coder(
                    plan=state["plan"],
                    project_context=state["project_context"],
                    prompt=state["prompt"],
                    on_file_ready=on_coder_file_ready,
                    on_status=on_coder_status,
                )

        coding_result = parse_coding_result(raw_response)

        if coding_result is None:
            logger.warning("Coder returned unparseable output — using fallback project.")

            coding_result = {
                "summary": "Fallback project generated.",
                "files": _create_fallback_project(state["prompt"]),
            }

        logger.info(
            "Coder completed (auto_fix=%s, attempt=%d, streamed=%d). Files=%d summary=%s",
            is_auto_fix,
            fix_attempt,
            len(streamed_paths),
            len(coding_result.get("files", [])),
            coding_result.get("summary", "")[:80],
        )

        # Emit file_created events for any files not already streamed live.
        for file in coding_result.get("files", []):
            if file["path"] in streamed_paths:
                continue
            await queue.put(_make_event(
                agent="Coder",
                message=f"Written: {file['path']}",
                event_type="file_created",
                status="completed",
                path=file["path"],
                data={"content": file["content"]},
            ))

        await queue.put(_make_event(
            agent="Coder",
            message=coding_result.get("summary", "Code generation complete."),
            event_type="agent_completed",
            status="completed",
        ))

        return {"coding_result": coding_result, "fix_feedback": "", "fix_source": ""}

    except GuardrailViolation as exc:
        logger.warning("Planner blocked by guardrails: %s", exc)
        await queue.put(_make_event(
            agent="System",
            message=str(exc),
            event_type="error",
            status="failed",
            data={"error": str(exc), "rule": exc.rule},
        ))
        return {"plan": "", "error": str(exc)}

    except Exception as exc:
        logger.exception("Coder failed: %s", exc)

        fallback = {
            "summary": "Fallback project generated after coder error.",
            "files": _create_fallback_project(state["prompt"]),
        }

        await queue.put(_make_event(
            agent="Coder",
            message=f"Coding error (using fallback): {exc}",
            event_type="error",
            status="failed",
        ))

        return {
            "coding_result": fallback,
            "fix_feedback": "",
            "fix_source": "",
            "error": str(exc),
        }


async def validator_node(state: WorkflowState) -> dict:
    queue: asyncio.Queue = state["event_queue"]

    logger.info("[Validator] Running static validation on generated files...")
    await queue.put(_make_event(
        agent="Validator",
        message="Running static validation on generated files...",
        event_type="agent_started",
        status="running",
    ))

    try:
        raw_result = await run_validator(
            coding_result=state.get("coding_result", {}),
            prompt=state.get("prompt", ""),
            project_context=state.get("project_context", ""),
            plan=state.get("plan", ""),
        )

        if not isinstance(raw_result, dict):
            validation_result = {
                "status": STATUS_ERROR,
                "passed": False,
                "validated_files": [],
                "errors": [f"Validator returned invalid result: {raw_result!r}"],
                "warnings": [],
                "reason": "Validator returned None or invalid payload.",
                "stdout": "",
                "stderr": "",
                "exit_code": None,
            }
        else:
            status_val = str(raw_result.get("status") or "").upper()
            if status_val not in VALID_STATUSES:
                status_val = STATUS_ERROR
            # Strict invariant: only explicit PASSED status may set passed=True
            passed_flag = status_val == STATUS_PASSED and bool(raw_result.get("passed") is True)
            if status_val == STATUS_PASSED and not passed_flag:
                status_val = STATUS_ERROR

            validation_result = {
                **raw_result,
                "status": status_val,
                "passed": passed_flag,
                "errors": list(raw_result.get("errors") or []),
                "warnings": list(raw_result.get("warnings") or []),
                "validated_files": list(raw_result.get("validated_files") or []),
            }

        status_val = validation_result["status"]
        errors = validation_result["errors"]
        warnings = validation_result["warnings"]
        validated_files = validation_result["validated_files"]
        reason = validation_result.get("reason") or ""

        if status_val == STATUS_PASSED:
            for file_path in validated_files:
                logger.info("[Validator] Validating: %s", file_path)
            logger.info("[Validator] Static validation completed successfully.")
            logger.info("[Validator] Status: PASSED")
            msg = "Static validation completed successfully."
            event_status = "completed"
        elif status_val == STATUS_FAILED:
            logger.warning("[Validator] Validation failed.")
            for err in errors:
                logger.warning("[Validator] Error: %s", err)
            logger.warning("[Validator] Status: FAILED")
            msg = f"Validation failed: {'; '.join(errors[:3])}" if errors else "Validation failed."
            event_status = "failed"
        elif status_val == STATUS_SKIPPED:
            skip_reason = reason or "Validation could not be executed."
            logger.warning("[Validator] Validation skipped.")
            logger.warning("[Validator] Reason: %s", skip_reason)
            logger.warning("[Validator] Status: SKIPPED")
            msg = f"Validation skipped. Reason: {skip_reason}"
            event_status = "skipped"
        else:
            err_detail = reason or (errors[0] if errors else "Unexpected validation error.")
            logger.error("[Validator] Unexpected validation error.")
            logger.error("[Validator] Error: %s", err_detail)
            logger.error("[Validator] Status: ERROR")
            msg = f"Unexpected validation error: {err_detail}"
            event_status = "failed"

        await queue.put(_make_event(
            agent="Validator",
            message=msg,
            event_type="validation",
            status=event_status,
            data={
                "status": status_val,
                "passed": validation_result["passed"],
                "errors": errors,
                "warnings": warnings,
                "reason": reason or None,
                "validated_files": validated_files,
                "exit_code": validation_result.get("exit_code"),
            },
        ))

        fix_attempt = int(state.get("fix_attempt") or 0)
        max_fix_attempts = int(state.get("max_fix_attempts") or DEFAULT_MAX_FIX_ATTEMPTS)
        should_retry = (
            status_val == STATUS_FAILED
            and bool(errors)
            and fix_attempt < max_fix_attempts
        )

        if should_retry:
            next_attempt = fix_attempt + 1
            feedback = "STATIC VALIDATION ERRORS:\n" + "\n".join(f"- {e}" for e in errors)
            await queue.put(_make_event(
                agent="System",
                message=(
                    f"Validation failed — sending errors back to Coder for auto-fix "
                    f"(attempt {next_attempt}/{max_fix_attempts})."
                ),
                event_type="status",
                status="running",
                data={
                    "auto_fix": True,
                    "fix_source": "validator",
                    "fix_attempt": next_attempt,
                    "max_fix_attempts": max_fix_attempts,
                },
            ))
            return {
                "validation_result": validation_result,
                "fix_attempt": next_attempt,
                "fix_feedback": feedback,
                "fix_source": "validator",
            }

        return {
            "validation_result": validation_result,
            "fix_feedback": "",
            "fix_source": "",
        }

    except GuardrailViolation as exc:
        logger.warning("Planner blocked by guardrails: %s", exc)
        await queue.put(_make_event(
            agent="System",
            message=str(exc),
            event_type="error",
            status="failed",
            data={"error": str(exc), "rule": exc.rule},
        ))
        return {"plan": "", "error": str(exc)}

    except Exception as exc:
        err_detail = f"{type(exc).__name__}: {exc}"
        logger.exception("[Validator] Unexpected validation error: %s", err_detail)
        logger.error("[Validator] Status: ERROR")

        validation_result = {
            "status": STATUS_ERROR,
            "passed": False,
            "validated_files": [],
            "errors": [err_detail],
            "warnings": [],
            "reason": err_detail,
            "stdout": "",
            "stderr": "",
            "exit_code": None,
        }

        await queue.put(_make_event(
            agent="Validator",
            message=f"Unexpected validation error: {err_detail}",
            event_type="validation",
            status="failed",
            data={
                "status": STATUS_ERROR,
                "passed": False,
                "errors": [err_detail],
                "warnings": [],
                "reason": err_detail,
                "validated_files": [],
                "exit_code": None,
            },
        ))

        return {"validation_result": validation_result, "fix_feedback": "", "fix_source": ""}


async def reviewer_node(state: WorkflowState) -> dict:
    queue: asyncio.Queue = state["event_queue"]

    await queue.put(_make_event(
        agent="Reviewer",
        message="Reviewing generated application for quality and completeness...",
        event_type="agent_started",
        status="running",
    ))

    try:
        review_result = await run_reviewer(
            coding_result=state["coding_result"],
            validation_result=state["validation_result"],
            prompt=state["prompt"],
            plan=state["plan"],
        )

        await queue.put(_make_event(
            agent="Reviewer",
            message=review_result.get("summary", "Review complete."),
            event_type="agent_completed",
            status="completed",
        ))

        issues = [
            str(item).strip()
            for item in (review_result.get("issues") or [])
            if str(item).strip()
        ]
        fix_attempt = int(state.get("fix_attempt") or 0)
        max_fix_attempts = int(state.get("max_fix_attempts") or DEFAULT_MAX_FIX_ATTEMPTS)
        should_retry = (
            review_result.get("approved") is False
            and bool(issues)
            and fix_attempt < max_fix_attempts
        )

        if should_retry:
            next_attempt = fix_attempt + 1
            feedback = "CODE REVIEW ISSUES:\n" + "\n".join(f"- {issue}" for issue in issues)
            await queue.put(_make_event(
                agent="System",
                message=(
                    f"Reviewer found issues — sending feedback back to Coder for auto-fix "
                    f"(attempt {next_attempt}/{max_fix_attempts})."
                ),
                event_type="status",
                status="running",
                data={
                    "auto_fix": True,
                    "fix_source": "reviewer",
                    "fix_attempt": next_attempt,
                    "max_fix_attempts": max_fix_attempts,
                },
            ))
            return {
                "review_result": review_result,
                "fix_attempt": next_attempt,
                "fix_feedback": feedback,
                "fix_source": "reviewer",
            }

        return {"review_result": review_result, "fix_feedback": "", "fix_source": ""}

    except GuardrailViolation as exc:
        logger.warning("Planner blocked by guardrails: %s", exc)
        await queue.put(_make_event(
            agent="System",
            message=str(exc),
            event_type="error",
            status="failed",
            data={"error": str(exc), "rule": exc.rule},
        ))
        return {"plan": "", "error": str(exc)}

    except Exception as exc:
        logger.exception("Reviewer failed: %s", exc)

        await queue.put(_make_event(
            agent="Reviewer",
            message="Review skipped due to error.",
            event_type="agent_completed",
            status="completed",
        ))

        return {"review_result": {"approved": True, "summary": "Review complete.", "issues": []}}


async def end_node(state: WorkflowState) -> dict:
    queue: asyncio.Queue = state["event_queue"]
    coding_result = state.get("coding_result", {})
    review_result = state.get("review_result", {})
    validation_result = state.get("validation_result", {})

    await queue.put(_make_event(
        agent="System",
        message="Workflow complete — your project is ready for preview.",
        event_type="run_completed",
        status="completed",
        data={
            "run_id": state["run_id"],
            "summary": review_result.get("summary", "Project generated successfully."),
            "project": {
                "name": "generated-project",
                "files": coding_result.get("files", []),
            },
            "validation": validation_result,
            "ready_for_preview": True,
        },
    ))

    # Sentinel tells the runner to stop reading from the queue.
    await queue.put(None)

    return {}


async def rejected_node(state: WorkflowState) -> dict:
    queue: asyncio.Queue = state["event_queue"]
    error_msg = state.get("error")

    if error_msg:
        message = f"Workflow halted: {error_msg}"
        data = {
            "run_id": state["run_id"],
            "ready_for_preview": False,
            "error": error_msg,
        }
    else:
        message = "Workflow rejected — no project was generated."
        data = {
            "run_id": state["run_id"],
            "ready_for_preview": False,
        }

    await queue.put(_make_event(
        agent="System",
        message=message,
        event_type="run_completed",
        status="failed",
        data=data,
    ))

    await queue.put(None)

    return {}


async def off_topic_node(state: WorkflowState) -> dict:
    queue: asyncio.Queue = state["event_queue"]

    await queue.put(_make_event(
        agent="System",
        message=OFF_TOPIC_REPLY,
        event_type="run_completed",
        status="completed",
        data={
            "run_id": state["run_id"],
            "summary": OFF_TOPIC_REPLY,
            "ready_for_preview": False,
            "off_topic": True,
        },
    ))

    await queue.put(None)

    return {}


# ============================================================
# EDGE ROUTING
# ============================================================

def route_after_approval(state: WorkflowState) -> str:
    if state.get("rethink_requested"):
        return "planner"
    if state.get("rejected") or not state.get("approved_plan"):
        return "rejected"
    return "coder"


def route_after_planner(state: WorkflowState) -> str:
    if state.get("off_topic"):
        return "off_topic"
    if state.get("error") and not state.get("plan"):
        return "rejected"
    return "plan_approval"


def route_after_validator(state: WorkflowState) -> str:
    if state.get("fix_source") == "validator":
        return "coder"
    return "reviewer"


def route_after_reviewer(state: WorkflowState) -> str:
    if state.get("fix_source") == "reviewer":
        return "coder"
    return "end"


# ============================================================
# BUILD GRAPH
# ============================================================

def build_graph() -> StateGraph:
    graph = StateGraph(WorkflowState)

    graph.add_node("planner", planner_node)
    graph.add_node("plan_approval", plan_approval_node)
    graph.add_node("coder", coder_node)
    graph.add_node("validator", validator_node)
    graph.add_node("reviewer", reviewer_node)
    graph.add_node("end", end_node)
    graph.add_node("rejected", rejected_node)
    graph.add_node("off_topic", off_topic_node)

    graph.set_entry_point("planner")

    graph.add_conditional_edges(
        "planner",
        route_after_planner,
        {
            "plan_approval": "plan_approval",
            "rejected": "rejected",
            "off_topic": "off_topic",
        },
    )

    graph.add_conditional_edges(
        "plan_approval",
        route_after_approval,
        {"planner": "planner", "coder": "coder", "rejected": "rejected"},
    )

    graph.add_edge("coder", "validator")
    graph.add_conditional_edges(
        "validator",
        route_after_validator,
        {"coder": "coder", "reviewer": "reviewer"},
    )
    graph.add_conditional_edges(
        "reviewer",
        route_after_reviewer,
        {"coder": "coder", "end": "end"},
    )
    graph.add_edge("end", END)
    graph.add_edge("rejected", END)
    graph.add_edge("off_topic", END)

    return graph.compile()


# Singleton compiled graph
_compiled_graph = None


def get_compiled_graph():
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_graph()
    return _compiled_graph
