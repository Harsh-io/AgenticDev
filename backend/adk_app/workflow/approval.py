# adk_app/workflow/approval.py

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone


logger = logging.getLogger(
    "agenticdev.approval"
)


# ============================================================
# APPROVAL TYPES
# ============================================================


PLAN_APPROVAL = "plan_approval"

BUILD_APPROVAL = "build_approval"


# ============================================================
# APPROVAL STATE
# ============================================================


@dataclass
class ApprovalRequest:

    run_id: str

    approval_type: str

    message: str

    status: str = "pending"

    created_at: str = ""

    resolved_at: str | None = None

    approved_by: str | None = None

    reason: str | None = None

    edited_plan: str | None = None

    rethink: bool = False

    event: asyncio.Event | None = None

    def __post_init__(self):

        if not self.created_at:

            self.created_at = (
                datetime.now(
                    timezone.utc
                ).isoformat()
            )

        if self.event is None:

            self.event = asyncio.Event()


# ============================================================
# IN-MEMORY APPROVAL STORE
# ============================================================

_pending_approvals: dict[
    str,
    ApprovalRequest
] = {}


def _parse_iso_ts(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except (ValueError, TypeError):
        return None


_last_cleanup_ts: float = 0.0
_CLEANUP_MIN_INTERVAL_SECONDS = 60.0


def cleanup_expired_approvals(
    ttl_seconds: int = 900,
    *,
    force: bool = False,
) -> int:
    """
    Remove resolved/timed-out approvals older than `ttl_seconds` (or any
    abandoned pending entry older than 2x `ttl_seconds`).
    Returns the number of evicted entries.
    """
    global _last_cleanup_ts
    if ttl_seconds <= 0:
        return 0

    now_ts = datetime.now(timezone.utc).timestamp()
    if not force and (now_ts - _last_cleanup_ts) < _CLEANUP_MIN_INTERVAL_SECONDS:
        return 0
    _last_cleanup_ts = now_ts

    expired_keys: list[str] = []

    for key, req in list(_pending_approvals.items()):
        if req.status != "pending":
            ref_ts = _parse_iso_ts(req.resolved_at) or _parse_iso_ts(req.created_at)
            if ref_ts is not None and (now_ts - ref_ts) >= ttl_seconds:
                expired_keys.append(key)
        else:
            created_ts = _parse_iso_ts(req.created_at)
            if created_ts is not None and (now_ts - created_ts) >= ttl_seconds * 2:
                expired_keys.append(key)

    for key in expired_keys:
        _pending_approvals.pop(key, None)

    if expired_keys:
        logger.info("APPROVAL CLEANUP | evicted=%d", len(expired_keys))

    return len(expired_keys)


# ============================================================
# CREATE APPROVAL
# ============================================================


def create_approval(
    run_id: str,
    approval_type: str,
    message: str,
) -> ApprovalRequest:

    cleanup_expired_approvals()

    approval = ApprovalRequest(
        run_id=run_id,

        approval_type=approval_type,

        message=message,
    )

    key = make_key(
        run_id,
        approval_type,
    )

    _pending_approvals[key] = approval

    logger.info(
        "APPROVAL CREATED | run_id=%s | type=%s",
        run_id,
        approval_type,
    )

    return approval


# ============================================================
# KEY
# ============================================================


def make_key(
    run_id: str,
    approval_type: str,
) -> str:

    return (
        f"{run_id}:{approval_type}"
    )


# ============================================================
# GET APPROVAL
# ============================================================


def get_approval(
    run_id: str,
    approval_type: str,
) -> ApprovalRequest | None:

    cleanup_expired_approvals()

    return _pending_approvals.get(
        make_key(
            run_id,
            approval_type,
        )
    )


# ============================================================
# RESOLVE APPROVAL
# ============================================================


def resolve_approval(
    run_id: str,
    approval_type: str,
    approved: bool,
    approved_by: str = "user",
    reason: str | None = None,
    edited_plan: str | None = None,
    rethink: bool = False,
) -> ApprovalRequest | None:

    approval = get_approval(
        run_id,
        approval_type,
    )

    if approval is None:

        return None

    if approval.status != "pending":

        return approval

    approval.rethink = bool(rethink)

    if rethink:
        approval.status = "rethink"
    else:
        approval.status = (
            "approved"
            if approved
            else "rejected"
        )

    approval.approved_by = (
        approved_by
    )

    approval.reason = reason

    approval.edited_plan = (
        edited_plan.strip()
        if isinstance(edited_plan, str) and edited_plan.strip()
        else None
    )

    approval.resolved_at = (
        datetime.now(
            timezone.utc
        ).isoformat()
    )

    if approval.event:

        approval.event.set()

    logger.info(
        "APPROVAL RESOLVED | "
        "run_id=%s | type=%s | status=%s",

        run_id,

        approval_type,

        approval.status,
    )

    return approval


# ============================================================
# WAIT FOR APPROVAL
# ============================================================


async def wait_for_approval(
    run_id: str,
    approval_type: str,
    timeout_seconds: int | None = None,
) -> ApprovalRequest:

    approval = get_approval(
        run_id,
        approval_type,
    )

    if approval is None:

        raise RuntimeError(
            "Approval request does not exist."
        )

    if approval.status != "pending":

        return approval

    logger.info(
        "WAITING FOR APPROVAL | "
        "run_id=%s | type=%s",

        run_id,

        approval_type,
    )

    if approval.event is None:

        raise RuntimeError(
            "Approval event is not initialized."
        )

    try:

        if timeout_seconds:

            await asyncio.wait_for(
                approval.event.wait(),
                timeout=timeout_seconds,
            )

        else:

            await approval.event.wait()

    except asyncio.TimeoutError:

        approval.status = "timeout"

        approval.resolved_at = (
            datetime.now(
                timezone.utc
            ).isoformat()
        )

        logger.warning(
            "APPROVAL TIMEOUT | "
            "run_id=%s | type=%s",

            run_id,

            approval_type,
        )

    return approval


# ============================================================
# DELETE APPROVAL
# ============================================================


def delete_approval(
    run_id: str,
    approval_type: str,
) -> None:

    key = make_key(
        run_id,
        approval_type,
    )

    _pending_approvals.pop(
        key,
        None,
    )


# ============================================================
# GET ALL APPROVALS FOR RUN
# ============================================================


def get_run_approvals(
    run_id: str,
) -> list[ApprovalRequest]:

    prefix = f"{run_id}:"

    return [
        approval

        for key, approval
        in _pending_approvals.items()

        if key.startswith(prefix)
    ]


# ============================================================
# SERIALIZE APPROVAL
# ============================================================


def approval_to_dict(
    approval: ApprovalRequest | None,
) -> dict | None:

    if approval is None:

        return None

    return {
        "run_id": approval.run_id,

        "approval_type": (
            approval.approval_type
        ),

        "message": approval.message,

        "status": approval.status,

        "created_at": (
            approval.created_at
        ),

        "resolved_at": (
            approval.resolved_at
        ),

        "approved_by": (
            approval.approved_by
        ),

        "reason": approval.reason,

        "edited_plan": approval.edited_plan,

        "rethink": approval.rethink,
    }