"""
observability/langsmith.py

Centralized LangSmith observability, tracing, debugging, monitoring, and
feedback integration for AgenticDev and all of its agents.

Features:
- Unified environment setup supporting both LANGSMITH_* and legacy LANGCHAIN_* vars.
- Safe, opt-in tracing: automatically disabled when tracing flag is off or API key is missing.
- Secret-redacted status reporting for health/monitoring endpoints.
- LangGraph / LangChain RunnableConfig builder with run IDs, tags, and project metadata.
- Safe @trace_agent decorator wrapping langsmith.traceable (graceful no-op when disabled).
- Feedback logging helper for human approvals, validation outcomes, and debug annotations.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
import inspect
import logging
import os
from typing import Any, ParamSpec, TypeVar

from config import (
    GEMINI_FALLBACK_MODEL,
    GEMINI_MODEL,
    LANGSMITH_API_KEY,
    LANGSMITH_ENDPOINT,
    LANGSMITH_PROJECT,
    LANGSMITH_TRACING,
)


logger = logging.getLogger("agenticdev.observability.langsmith")

P = ParamSpec("P")
R = TypeVar("R")

try:
    import langsmith
    from langsmith import Client as LangSmithClient
    from langsmith import traceable as _langsmith_traceable
    from langsmith import tracing_context as _langsmith_tracing_context

    _LANGSMITH_SDK_AVAILABLE = True
    _LANGSMITH_SDK_VERSION = getattr(langsmith, "__version__", "unknown")
except ImportError:  # pragma: no cover - defensive fallback
    langsmith = None  # type: ignore[assignment]
    LangSmithClient = None  # type: ignore[assignment,misc]
    _langsmith_traceable = None
    _langsmith_tracing_context = None
    _LANGSMITH_SDK_AVAILABLE = False
    _LANGSMITH_SDK_VERSION = None


_TRUTHY_VALUES = {"1", "true", "yes", "on"}
_configured = False
_last_active_state: bool | None = None


def _env_truthy(name: str) -> bool | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    return raw.strip().lower() in _TRUTHY_VALUES


def _resolve_runtime_settings() -> tuple[bool, str, str, str]:
    """
    Resolves (tracing_requested, api_key, project, endpoint) from live env vars
    with fallback to config module defaults.
    """
    tracing_flag = _env_truthy("LANGSMITH_TRACING")
    if tracing_flag is None:
        tracing_flag = _env_truthy("LANGSMITH_TRACING_V2")
    if tracing_flag is None:
        tracing_flag = _env_truthy("LANGCHAIN_TRACING_V2")
    if tracing_flag is None:
        tracing_flag = bool(LANGSMITH_TRACING)

    api_key = (
        os.getenv("LANGSMITH_API_KEY")
        or os.getenv("LANGCHAIN_API_KEY")
        or LANGSMITH_API_KEY
        or ""
    ).strip()

    project = (
        os.getenv("LANGSMITH_PROJECT")
        or os.getenv("LANGCHAIN_PROJECT")
        or LANGSMITH_PROJECT
        or "agenticdev"
    ).strip()

    endpoint = (
        os.getenv("LANGSMITH_ENDPOINT")
        or os.getenv("LANGCHAIN_ENDPOINT")
        or LANGSMITH_ENDPOINT
        or "https://api.smith.langchain.com"
    ).strip()

    return (tracing_flag, api_key, project, endpoint)


def is_langsmith_enabled() -> bool:
    """
    Returns True only when the LangSmith SDK is installed, tracing is requested,
    and an API key is configured.
    """
    tracing_requested, api_key, _, _ = _resolve_runtime_settings()
    return bool(_LANGSMITH_SDK_AVAILABLE and tracing_requested and api_key)


def configure_langsmith(*, force: bool = False) -> dict[str, Any]:
    """
    Synchronizes LANGSMITH_* and legacy LANGCHAIN_* environment variables so
    LangChain, LangGraph, and @trace_agent all report into the same LangSmith
    project with consistent settings.

    Safe to call multiple times. Never raises on missing API keys.
    """
    global _configured, _last_active_state

    tracing_requested, api_key, project, endpoint = _resolve_runtime_settings()
    active = bool(_LANGSMITH_SDK_AVAILABLE and tracing_requested and api_key)

    if active:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_API_KEY"] = api_key
        os.environ["LANGCHAIN_API_KEY"] = api_key
        os.environ["LANGSMITH_PROJECT"] = project
        os.environ["LANGCHAIN_PROJECT"] = project
        os.environ["LANGSMITH_ENDPOINT"] = endpoint
        os.environ["LANGCHAIN_ENDPOINT"] = endpoint
    else:
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGSMITH_TRACING_V2"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"

    if force or not _configured or _last_active_state != active:
        if active:
            logger.info(
                "LangSmith tracing enabled | project=%s | endpoint=%s | sdk=%s",
                project,
                endpoint,
                _LANGSMITH_SDK_VERSION,
            )
        elif tracing_requested and not api_key:
            logger.warning(
                "LangSmith tracing requested, but LANGSMITH_API_KEY / LANGCHAIN_API_KEY "
                "is not set. Tracing disabled."
            )
        elif tracing_requested and not _LANGSMITH_SDK_AVAILABLE:
            logger.warning(
                "LangSmith tracing requested, but 'langsmith' package is not installed. "
                "Tracing disabled."
            )
        else:
            logger.info("LangSmith tracing disabled (project=%s).", project)

    _configured = True
    _last_active_state = active
    status = get_langsmith_status()
    status["tracing_requested"] = tracing_requested
    return status


def get_langsmith_status() -> dict[str, Any]:
    """
    Returns safe, secret-redacted observability status for monitoring endpoints
    and startup diagnostics.
    """
    tracing_requested, api_key, project, endpoint = _resolve_runtime_settings()
    enabled = bool(_LANGSMITH_SDK_AVAILABLE and tracing_requested and api_key)

    return {
        "provider": "langsmith",
        "enabled": enabled,
        "tracing_requested": tracing_requested,
        "api_key_configured": bool(api_key),
        "project": project,
        "endpoint": endpoint,
        "sdk_available": _LANGSMITH_SDK_AVAILABLE,
        "sdk_version": _LANGSMITH_SDK_VERSION,
    }


def build_run_config(
    run_id: str,
    *,
    prompt: str | None = None,
    project: Any | None = None,
    extra_tags: list[str] | None = None,
    extra_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Builds a LangGraph/LangChain RunnableConfig carrying rich tags and metadata
    so every workflow run and agent step can be filtered and debugged in LangSmith.
    """
    tags = ["agenticdev", "langgraph", "gemini"]
    if extra_tags:
        for tag in extra_tags:
            cleaned = str(tag).strip()
            if cleaned and cleaned not in tags:
                tags.append(cleaned)

    metadata: dict[str, Any] = {
        "run_id": run_id,
        "session_id": run_id,
        "agent_framework": "langgraph",
        "model_provider": "gemini",
        "primary_model": GEMINI_MODEL,
        "fallback_model": GEMINI_FALLBACK_MODEL,
    }

    if prompt is not None:
        metadata["prompt_length"] = len(prompt)

    if project is not None:
        metadata["project_name"] = getattr(project, "name", None)
        metadata["project_framework"] = getattr(project, "framework", None)
        files = getattr(project, "files", None)
        metadata["project_file_count"] = len(files) if files is not None else 0

    if extra_metadata:
        metadata.update(extra_metadata)

    return {
        "run_name": "agenticdev-workflow",
        "tags": tags,
        "metadata": metadata,
        "configurable": {
            "thread_id": run_id,
        },
    }


def trace_agent(
    name: str,
    *,
    run_type: str = "chain",
    tags: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """
    Decorator that wraps an agent or helper function with LangSmith tracing.

    - Preserves sync/async function behavior transparently.
    - Becomes a zero-overhead pass-through when LangSmith is disabled or unavailable.
    """
    resolved_tags = list(dict.fromkeys(["agenticdev", *(tags or [])]))

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        if not _LANGSMITH_SDK_AVAILABLE or _langsmith_traceable is None:
            return func

        traced_fn = _langsmith_traceable(
            name=name,
            run_type=run_type,  # type: ignore[arg-type]
            tags=resolved_tags,
            metadata=metadata or {},
        )(func)

        if inspect.iscoroutinefunction(func):
            @wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                if not is_langsmith_enabled():
                    return await func(*args, **kwargs)  # type: ignore[misc]
                return await traced_fn(*args, **kwargs)  # type: ignore[misc]

            return async_wrapper  # type: ignore[return-value]

        @wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            if not is_langsmith_enabled():
                return func(*args, **kwargs)
            return traced_fn(*args, **kwargs)

        return sync_wrapper  # type: ignore[return-value]

    return decorator


def get_tracing_context(
    *,
    tags: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
    enabled: bool | None = None,
):
    """
    Returns a LangSmith tracing context manager when available, or a nullcontext.
    """
    from contextlib import nullcontext

    if not _LANGSMITH_SDK_AVAILABLE or _langsmith_tracing_context is None:
        return nullcontext()

    should_enable = is_langsmith_enabled() if enabled is None else enabled
    if not should_enable:
        return nullcontext()

    return _langsmith_tracing_context(
        enabled=True,
        tags=tags,
        metadata=metadata,
    )


def get_langsmith_client() -> Any | None:
    """
    Returns a configured LangSmith Client when tracing is enabled, or None.
    """
    if not is_langsmith_enabled() or LangSmithClient is None:
        return None

    _, api_key, _, endpoint = _resolve_runtime_settings()
    try:
        return LangSmithClient(api_key=api_key, api_url=endpoint)
    except Exception as exc:
        logger.warning("Failed to initialize LangSmith client: %s", exc)
        return None


def log_feedback(
    run_id: str,
    *,
    key: str,
    score: float | int | bool | None = None,
    value: Any | None = None,
    comment: str | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """
    Logs evaluation or debugging feedback to LangSmith without ever breaking
    the main AgenticDev workflow.
    """
    active_client = client if client is not None else get_langsmith_client()
    if active_client is None:
        logger.debug(
            "LangSmith feedback skipped (disabled) | run_id=%s | key=%s",
            run_id,
            key,
        )
        return {
            "logged": False,
            "reason": "LangSmith tracing is disabled or unavailable.",
            "run_id": run_id,
            "key": key,
        }

    try:
        kwargs: dict[str, Any] = {
            "run_id": run_id,
            "key": key,
        }
        if score is not None:
            kwargs["score"] = float(score) if isinstance(score, bool) else score
        if value is not None:
            kwargs["value"] = value
        if comment is not None:
            kwargs["comment"] = comment

        active_client.create_feedback(**kwargs)
        logger.info(
            "LangSmith feedback logged | run_id=%s | key=%s | score=%s",
            run_id,
            key,
            kwargs.get("score"),
        )
        return {
            "logged": True,
            "run_id": run_id,
            "key": key,
            "score": kwargs.get("score"),
        }
    except Exception as exc:
        logger.warning(
            "Could not log LangSmith feedback | run_id=%s | key=%s | error=%s",
            run_id,
            key,
            exc,
        )
        return {
            "logged": False,
            "reason": str(exc),
            "run_id": run_id,
            "key": key,
        }
