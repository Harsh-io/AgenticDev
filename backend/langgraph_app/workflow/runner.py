"""
langgraph_app/workflow/runner.py

Async generator that drives the LangGraph workflow and streams
SSE-compatible event dicts to the FastAPI endpoint.

The runner exposes the workflow event stream consumed by the FastAPI endpoint.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, AsyncGenerator

from models import ProjectSnapshot

from config import APPROVAL_TTL_SECONDS, SESSION_TTL_SECONDS
from adk_app.workflow.approval import cleanup_expired_approvals
from langgraph_app.workflow.graph import (
    DEFAULT_MAX_FIX_ATTEMPTS,
    get_compiled_graph,
    WorkflowState,
)
from langgraph_app.agents.llm import format_gemini_error
from observability.langsmith import build_run_config, configure_langsmith


logger = logging.getLogger("agenticdev.langgraph.runner")


# ============================================================
# PROJECT CONTEXT BUILDER
# ============================================================

def _build_project_context(project: ProjectSnapshot | None) -> str:
    if project is None or not project.files:
        return ""

    files = [
        {"path": f.path, "content": f.content}
        for f in project.files
    ]

    return json.dumps(
        {
            "name": project.name,
            "framework": project.framework,
            "entrypoint": project.entrypoint,
            "files": files,
        },
        indent=2,
    )


# ============================================================
# MEMORY STORE
# ============================================================

_session_store: dict[str, dict[str, Any]] = {}


def cleanup_expired_sessions(ttl_seconds: int = SESSION_TTL_SECONDS) -> int:
    """
    Evict completed, failed, or cancelled sessions older than `ttl_seconds`.
    Active sessions are never evicted during normal TTL sweeps (only abandoned
    ones older than 4x `ttl_seconds`).
    Returns the number of evicted sessions.
    """
    if ttl_seconds <= 0:
        return 0

    now = time.time()
    expired_ids: list[str] = []

    for sid, entry in list(_session_store.items()):
        age = now - float(entry.get("updated_at") or now)
        status = entry.get("status", "active")
        if status == "active":
            if age >= ttl_seconds * 4:
                expired_ids.append(sid)
        elif age >= ttl_seconds:
            expired_ids.append(sid)

    for sid in expired_ids:
        _session_store.pop(sid, None)

    if expired_ids:
        logger.info("SESSION CLEANUP | evicted=%d", len(expired_ids))

    return len(expired_ids)


def _record_session_event(session_id: str, event: dict) -> int:
    cleanup_expired_sessions()

    if session_id not in _session_store:
        _session_store[session_id] = {
            "events": [],
            "raw_events": [],
            "next_seq": 1,
            "status": "active",
            "updated_at": time.time(),
        }

    store = _session_store[session_id]
    store["updated_at"] = time.time()
    seq_id = int(store.get("next_seq", 1))
    store["next_seq"] = seq_id + 1

    store["events"].append(
        {
            "author": event.get("agent", "System"),
            "summary": event.get("message", "")[:150],
            "timestamp": event.get("timestamp", time.strftime("%H:%M:%S")),
        }
    )

    db_id: int | None = None
    try:
        from runtime_state import append_event_db

        db_id = append_event_db(
            session_id,
            str(event.get("type") or "agent_update"),
            event,
        )
    except Exception:
        pass

    final_seq = db_id if db_id is not None else seq_id
    event["seq"] = final_seq
    store.setdefault("raw_events", []).append(
        {
            "id": final_seq,
            "event_type": str(event.get("type") or "agent_update"),
            "payload": dict(event),
        }
    )
    return final_seq


def get_run_events_after(run_id: str, after_id: int = 0) -> list[dict[str, Any]]:
    """
    Return persisted or in-memory SSE events for `run_id` with id > `after_id`.
    Checks Supabase first (for multi-worker/restart recovery), then local memory.
    """
    try:
        from runtime_state import is_persistent_state_enabled, list_events_after_db

        if is_persistent_state_enabled():
            rows = list_events_after_db(run_id, after_id=after_id)
            if rows:
                return [
                    {
                        "id": int(r["id"]),
                        "event_type": r.get("event_type") or "agent_update",
                        "payload": r.get("payload") or {},
                    }
                    for r in rows
                ]
    except Exception:
        pass

    store = _session_store.get(run_id)
    if not store:
        return []
    return [
        item
        for item in store.get("raw_events", [])
        if int(item.get("id") or 0) > after_id
    ]


async def get_session_memory(session_id: str) -> dict[str, Any]:
    """
    Returns lightweight session memory compatible with the frontend's
    Session memory panel.
    """
    cleanup_expired_sessions()
    store = _session_store.get(session_id)

    if store is None:
        return {
            "session_id": session_id,
            "status": "initialized",
            "events": [],
            "events_count": 0,
            "state": {},
        }

    events = store.get("events", [])

    return {
        "session_id": session_id,
        "status": store.get("status", "active"),
        "events": events[-15:],
        "events_count": len(events),
        "state": {},
    }


# ============================================================
# MAIN WORKFLOW RUNNER
# ============================================================

async def run_langgraph_workflow(
    prompt: str,
    session_id: str,
    project: ProjectSnapshot | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """
    Drive the LangGraph workflow and yield SSE event dicts.

    This generator is consumed by the FastAPI streaming endpoint
    in main.py (same interface as the former run_adk_workflow).
    """

    tracing_status = configure_langsmith()

    logger.info(
        "LANGGRAPH RUN START | run_id=%s | tracing=%s | project=%s | prompt=%s",
        session_id,
        tracing_status.get("enabled"),
        tracing_status.get("project"),
        prompt[:80],
    )

    project_context = _build_project_context(project)

    # asyncio.Queue bridges the graph (runs in a task) to this generator.
    event_queue: asyncio.Queue[dict | None] = asyncio.Queue()

    initial_state: WorkflowState = {
        "prompt": prompt,
        "project_context": project_context,
        "run_id": session_id,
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
        "max_fix_attempts": DEFAULT_MAX_FIX_ATTEMPTS,
        "fix_feedback": "",
        "fix_source": "",
        "error": "",
        "event_queue": event_queue,
    }

    graph = get_compiled_graph()
    run_config = build_run_config(
        session_id,
        prompt=prompt,
        project=project,
    )

    # Run the graph in a background task so we can concurrently
    # read from the queue and yield SSE events.
    async def _run_graph():
        try:
            await graph.ainvoke(initial_state, config=run_config)
        except Exception as exc:
            logger.exception(
                "Graph raised an unhandled exception | run_id=%s",
                session_id,
            )
            friendly_err = format_gemini_error(exc)
            await event_queue.put(
                {
                    "id": f"evt_err_{int(time.time()*1_000_000)}",
                    "agent": "System",
                    "message": f"Workflow failed: {friendly_err}",
                    "status": "failed",
                    "type": "error",
                    "path": None,
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "data": {"error": friendly_err, "raw_error": str(exc)},
                }
            )
            await event_queue.put(
                {
                    "id": f"evt_end_{int(time.time()*1_000_000)}",
                    "agent": "System",
                    "message": f"Workflow stopped: {friendly_err}",
                    "status": "failed",
                    "type": "run_completed",
                    "path": None,
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "data": {
                        "run_id": session_id,
                        "ready_for_preview": False,
                        "error": friendly_err,
                    },
                }
            )
            await event_queue.put(None)  # sentinel

    graph_task = asyncio.create_task(_run_graph())
    final_status = "completed"

    try:
        # Read from queue and yield until we receive the sentinel (None).
        while True:
            event = await event_queue.get()

            if event is None:
                # Workflow complete.
                break

            if event.get("type") == "run_completed" and event.get("status") == "failed":
                final_status = "failed"

            _record_session_event(session_id, event)

            yield event
    except asyncio.CancelledError:
        final_status = "cancelled"
        graph_task.cancel()
        raise
    except Exception:
        final_status = "failed"
        raise
    finally:
        # Ensure graph task is fully done.
        if not graph_task.done():
            try:
                await asyncio.wait_for(graph_task, timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                graph_task.cancel()

        if session_id in _session_store:
            _session_store[session_id]["status"] = final_status
            _session_store[session_id]["updated_at"] = time.time()

        try:
            from runtime_state import update_run_status

            update_run_status(session_id, final_status)
        except Exception:
            pass

        cleanup_expired_sessions()
        cleanup_expired_approvals(ttl_seconds=APPROVAL_TTL_SECONDS)

        logger.info("LANGGRAPH RUN COMPLETE | run_id=%s | status=%s", session_id, final_status)


# Primary runner interface
run_workflow = run_langgraph_workflow

# Legacy alias kept for backwards compatibility
run_adk_workflow = run_workflow
