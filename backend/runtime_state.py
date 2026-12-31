"""
backend/runtime_state.py

Optional durable runtime state backed by Supabase PostgreSQL (via PostgREST
using the backend-only SUPABASE_SERVICE_ROLE_KEY).

Stores:
- workflow_runs       (run ownership & status across restarts/workers)
- workflow_approvals  (pending & resolved human approval gates)
- workflow_events     (sequential SSE events for reconnect/replay on refresh)
- github_connections  (GitHub OAuth tokens per Supabase user_id)

When SUPABASE_SERVICE_ROLE_KEY or SUPABASE_URL is unset, every helper safely
no-ops so local development and unit tests continue working purely in memory.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

import httpx

from config import SUPABASE_SERVICE_ROLE_KEY, SUPABASE_URL


logger = logging.getLogger("agenticdev.runtime_state")


def is_persistent_state_enabled() -> bool:
    return bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY)


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }
    if extra:
        headers.update(extra)
    return headers


def _rest_url(table: str) -> str:
    return f"{SUPABASE_URL.rstrip('/')}/rest/v1/{table}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_sync_request(
    method: str,
    table: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    prefer: str | None = None,
) -> Any | None:
    if not is_persistent_state_enabled():
        return None
    try:
        hdrs = _headers({"Prefer": prefer} if prefer else None)
        with httpx.Client(timeout=5.0) as client:
            resp = client.request(
                method,
                _rest_url(table),
                headers=hdrs,
                params=params,
                json=json_body,
            )
        if resp.status_code >= 400:
            logger.debug(
                "runtime_state %s %s returned %s: %s",
                method,
                table,
                resp.status_code,
                resp.text[:200],
            )
            return None
        if not resp.text:
            return None
        return resp.json()
    except Exception as exc:
        logger.debug("runtime_state %s %s failed: %s", method, table, exc)
        return None


# ============================================================
# WORKFLOW RUNS (ownership & lifecycle)
# ============================================================

def upsert_run(run_id: str, user_id: str, *, prompt: str = "", status: str = "active") -> None:
    _safe_sync_request(
        "POST",
        "workflow_runs",
        params={"on_conflict": "run_id"},
        json_body={
            "run_id": run_id,
            "user_id": user_id,
            "prompt": prompt[:2000],
            "status": status,
            "updated_at": _now_iso(),
        },
        prefer="resolution=merge-duplicates,return=minimal",
    )


def update_run_status(run_id: str, status: str) -> None:
    _safe_sync_request(
        "PATCH",
        "workflow_runs",
        params={"run_id": f"eq.{run_id}"},
        json_body={"status": status, "updated_at": _now_iso()},
        prefer="return=minimal",
    )


def get_run_record(run_id: str) -> dict[str, Any] | None:
    rows = _safe_sync_request(
        "GET",
        "workflow_runs",
        params={"run_id": f"eq.{run_id}", "select": "run_id,user_id,status,updated_at", "limit": "1"},
    )
    if isinstance(rows, list) and rows:
        return rows[0]
    return None


def get_run_owner_db(run_id: str) -> str | None:
    rec = get_run_record(run_id)
    return str(rec["user_id"]) if rec and rec.get("user_id") else None


# ============================================================
# WORKFLOW APPROVALS
# ============================================================

def upsert_approval_db(approval_dict: dict[str, Any], *, user_id: str | None = None) -> None:
    body = {
        "run_id": approval_dict["run_id"],
        "approval_type": approval_dict["approval_type"],
        "user_id": user_id,
        "message": approval_dict.get("message") or "",
        "status": approval_dict.get("status") or "pending",
        "approved_by": approval_dict.get("approved_by"),
        "reason": approval_dict.get("reason"),
        "edited_plan": approval_dict.get("edited_plan"),
        "rethink": bool(approval_dict.get("rethink", False)),
        "created_at": approval_dict.get("created_at") or _now_iso(),
        "resolved_at": approval_dict.get("resolved_at"),
    }
    _safe_sync_request(
        "POST",
        "workflow_approvals",
        params={"on_conflict": "run_id,approval_type"},
        json_body=body,
        prefer="resolution=merge-duplicates,return=minimal",
    )


def get_approval_db(run_id: str, approval_type: str) -> dict[str, Any] | None:
    rows = _safe_sync_request(
        "GET",
        "workflow_approvals",
        params={
            "run_id": f"eq.{run_id}",
            "approval_type": f"eq.{approval_type}",
            "limit": "1",
        },
    )
    if isinstance(rows, list) and rows:
        return rows[0]
    return None


def delete_approval_db(run_id: str, approval_type: str) -> None:
    _safe_sync_request(
        "DELETE",
        "workflow_approvals",
        params={"run_id": f"eq.{run_id}", "approval_type": f"eq.{approval_type}"},
    )


# ============================================================
# WORKFLOW EVENTS (SSE replay / reconnect)
# ============================================================

def append_event_db(
    run_id: str,
    event_type: str,
    payload: dict[str, Any],
    *,
    user_id: str | None = None,
) -> int | None:
    rows = _safe_sync_request(
        "POST",
        "workflow_events",
        json_body={
            "run_id": run_id,
            "user_id": user_id,
            "event_type": event_type,
            "payload": payload,
        },
        prefer="return=representation",
    )
    if isinstance(rows, list) and rows and rows[0].get("id") is not None:
        return int(rows[0]["id"])
    return None


def list_events_after_db(run_id: str, after_id: int = 0, limit: int = 200) -> list[dict[str, Any]]:
    rows = _safe_sync_request(
        "GET",
        "workflow_events",
        params={
            "run_id": f"eq.{run_id}",
            "id": f"gt.{max(0, int(after_id))}",
            "order": "id.asc",
            "limit": str(max(1, min(limit, 500))),
        },
    )
    return rows if isinstance(rows, list) else []


# ============================================================
# GITHUB OAUTH CONNECTIONS
# ============================================================

def upsert_github_connection_db(
    user_id: str,
    *,
    access_token: str,
    login: str,
    avatar_url: str = "",
) -> None:
    _safe_sync_request(
        "POST",
        "github_connections",
        params={"on_conflict": "user_id"},
        json_body={
            "user_id": user_id,
            "access_token": access_token,
            "login": login or "github-user",
            "avatar_url": avatar_url or "",
            "updated_at": _now_iso(),
        },
        prefer="resolution=merge-duplicates,return=minimal",
    )


def get_github_connection_db(user_id: str) -> dict[str, Any] | None:
    rows = _safe_sync_request(
        "GET",
        "github_connections",
        params={"user_id": f"eq.{user_id}", "limit": "1"},
    )
    if isinstance(rows, list) and rows:
        return rows[0]
    return None


def delete_github_connection_db(user_id: str) -> None:
    _safe_sync_request(
        "DELETE",
        "github_connections",
        params={"user_id": f"eq.{user_id}"},
    )
