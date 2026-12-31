"""
langgraph_app/agents/llm.py

Builds the shared LLM using Gemini as the inference provider with:
- Environment-driven model configuration without silent model overrides.
- Configurable timeout and bounded exponential backoff with jitter for transient errors.
- Status-aware error classification (400, 401, 403, 404, 429, 500, 503, 504, timeout, network).
- Automatic fallback across verified text-generation Gemini models only when appropriate.
- Safe content extraction for text and structured block responses.
- User-friendly error message formatting for the frontend with secret redaction.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
import logging
import random
import re
from typing import Any

from config import (
    GEMINI_ADDITIONAL_FALLBACK_MODELS,
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GEMINI_MAX_RETRIES,
    GEMINI_MODEL,
    GEMINI_TIMEOUT_SECONDS,
)
from langchain_core.messages import BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from observability.langsmith import get_tracing_context, trace_agent


logger = logging.getLogger("agenticdev.llm")

_MAX_BACKOFF_SECONDS = 8.0
_MAX_TRANSIENT_RETRY_AFTER_SECONDS = 15.0
_HARD_QUOTA_RETRY_AFTER_THRESHOLD_SECONDS = 30.0

_NON_TEXT_MODEL_MARKERS = (
    "-image",
    "nano-banana",
    "imagen",
    "embedding",
    "lyria",
    "-tts",
    "tts-",
    "deep-research",
)


def is_supported_text_model(model_name: str) -> bool:
    """
    Returns True if model_name is a non-empty text-generation Gemini model ID,
    excluding image-generation, embedding, audio-generation, and deep-research models.
    """
    cleaned = model_name.strip().lower()
    if not cleaned:
        return False
    return not any(marker in cleaned for marker in _NON_TEXT_MODEL_MARKERS)


def _redact_secrets(text: str) -> str:
    """
    Removes API keys, bearer tokens, and authorization headers from log/error text.
    """
    if not text:
        return text

    redacted = text
    if GEMINI_API_KEY:
        redacted = redacted.replace(GEMINI_API_KEY, "[REDACTED]")

    redacted = re.sub(r"AIza[0-9A-Za-z_-]{16,}", "[REDACTED]", redacted)
    redacted = re.sub(
        r"(?i)(api[_-]?key|x-goog-api-key|authorization)\s*([=:])\s*(['\"]?)[^\s,'\";&}]+(['\"]?)",
        r"\1\2\3[REDACTED]\4",
        redacted,
    )
    redacted = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._-]+", "Bearer [REDACTED]", redacted)
    return redacted


def build_llm(
    model: str | None = None,
    timeout: int | None = None,
    max_retries: int = 1,
) -> ChatGoogleGenerativeAI:
    """
    Returns a Gemini chat model instance for agent inference.
    Preserves exact configured model IDs without silent replacement.
    """
    model_name = (model or GEMINI_MODEL or "gemini-3.8-flash").strip()
    timeout_sec = timeout if timeout is not None else GEMINI_TIMEOUT_SECONDS

    logger.info(
        "LLM configured: provider=gemini, model=%s, timeout=%ds",
        model_name,
        timeout_sec,
    )

    return ChatGoogleGenerativeAI(
        model=model_name,
        api_key=GEMINI_API_KEY,
        timeout=timeout_sec,
        max_retries=max_retries,
    )


def get_model_fallback_chain() -> list[str]:
    """
    Returns the ordered, deduplicated list of configured text-generation Gemini models.
    Excludes non-text models (image, embedding, audio, deep-research) and unverified defaults.
    """
    primary = (GEMINI_MODEL or "gemini-3.8-flash").strip()
    fallback = (GEMINI_FALLBACK_MODEL or "gemini-3.5-flash-lite").strip()

    candidates = [
        primary,
        fallback,
        *(GEMINI_ADDITIONAL_FALLBACK_MODELS or []),
    ]

    chain: list[str] = []
    for candidate in candidates:
        m_clean = candidate.strip()
        if m_clean and is_supported_text_model(m_clean) and m_clean not in chain:
            chain.append(m_clean)

    return chain


def extract_text_from_content(content: Any) -> str:
    """
    Extract plain text string from LangChain message content.
    Handles str, list of strings, or list of dicts/blocks (e.g. [{'type': 'text', 'text': '...'}]).
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for item in content:
            if isinstance(item, str):
                texts.append(item)
            elif isinstance(item, dict) and "text" in item:
                texts.append(str(item["text"]))
            elif hasattr(item, "text"):
                texts.append(str(item.text))
        if texts:
            return "".join(texts)
    return str(content)


def _iter_exception_chain(exc: BaseException) -> list[BaseException]:
    """Collects exc and its causal chain without risking cycles."""
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def _extract_status_code(exc: BaseException) -> int | None:
    """Extracts an HTTP status code from exception attributes or wrapped causes."""
    type_status_map = {
        "GoogleInvalidRequestError": 400,
        "GoogleAuthenticationError": 401,
        "GooglePermissionDeniedError": 403,
        "GoogleModelNotFoundError": 404,
        "GoogleTimeoutError": 408,
        "GoogleRateLimitError": 429,
    }

    for err in _iter_exception_chain(exc):
        cls_name = type(err).__name__
        if cls_name in type_status_map:
            return type_status_map[cls_name]
        for attr in ("code", "status_code"):
            val = getattr(err, attr, None)
            if isinstance(val, int) and 100 <= val <= 599:
                return val

    combined_msg = " ".join(str(e) for e in _iter_exception_chain(exc))
    for code in (401, 403, 404, 400, 408, 429, 500, 503, 504):
        if re.search(rf"\b{code}\b", combined_msg):
            return code
    return None


def _parse_duration_seconds(raw: str) -> float | None:
    """Parses duration strings such as '4s', '1.5s', or '18h33m21.8s' into seconds."""
    if not raw:
        return None
    cleaned = raw.strip().lower()
    try:
        return float(cleaned)
    except ValueError:
        pass

    pattern = re.findall(r"(\d+(?:\.\d+)?)\s*([hms])", cleaned)
    if not pattern:
        return None
    total = 0.0
    multipliers = {"h": 3600.0, "m": 60.0, "s": 1.0}
    for value_str, unit in pattern:
        total += float(value_str) * multipliers[unit]
    return total


def _extract_retry_after_seconds(exc: BaseException) -> float | None:
    """Extracts Retry-After header or Google RPC retryDelay from an exception."""
    for err in _iter_exception_chain(exc):
        response = getattr(err, "response", None)
        headers = getattr(response, "headers", None) if response is not None else None
        if headers:
            retry_header = headers.get("retry-after") or headers.get("Retry-After")
            if retry_header:
                parsed = _parse_duration_seconds(str(retry_header))
                if parsed is not None:
                    return parsed

        msg = str(err)
        delay_match = re.search(r"retryDelay['\"]?\s*:\s*['\"]([^'\"]+)['\"]", msg)
        if delay_match:
            parsed = _parse_duration_seconds(delay_match.group(1))
            if parsed is not None:
                return parsed

        human_match = re.search(
            r"retry in\s+((?:\d+(?:\.\d+)?\s*[hms]\s*)+)",
            msg,
            flags=re.IGNORECASE,
        )
        if human_match:
            parsed = _parse_duration_seconds(human_match.group(1))
            if parsed is not None:
                return parsed

    return None


def _is_hard_quota_exhausted(exc: BaseException, retry_after: float | None) -> bool:
    """
    Distinguishes daily/hard per-model quota exhaustion from transient per-minute rate limits.
    """
    if retry_after is not None and retry_after > _HARD_QUOTA_RETRY_AFTER_THRESHOLD_SECONDS:
        return True

    combined = " ".join(str(e).lower() for e in _iter_exception_chain(exc))
    hard_markers = (
        "per day",
        "requests per day",
        "generaterequestsperday",
        "free_tier_requests",
        "quota exceeded for metric",
        "limit: 0",
        "quotavalue': '0'",
        '"quotavalue": "0"',
    )
    return any(marker in combined for marker in hard_markers)


def _classify_gemini_error(exc: BaseException) -> tuple[str, int | None, bool, bool]:
    """
    Classifies an exception into:
        (category, status_code, is_retryable, allow_fallback)
    """
    chain = _iter_exception_chain(exc)
    status_code = _extract_status_code(exc)
    combined_str = " ".join(str(e).lower() for e in chain)
    combined_types = " ".join(type(e).__name__.lower() for e in chain)

    if any(isinstance(e, (asyncio.TimeoutError, TimeoutError)) for e in chain):
        return ("timeout", status_code or 408, True, True)

    if status_code == 401 or any(
        m in combined_str
        for m in ("unauthenticated", "invalid api key", "api key not valid", "api_key_invalid")
    ):
        return ("auth_error", 401, False, False)

    if status_code == 403 or any(
        m in combined_str
        for m in ("permission_denied", "permission denied", "forbidden", "insufficient permission")
    ):
        return ("permission_error", 403, False, False)

    if status_code == 404 or any(
        m in combined_str
        for m in ("not_found", "no longer available", "model not found")
    ):
        return ("not_found", 404, False, True)

    if status_code == 400 or "invalid_argument" in combined_str or "bad request" in combined_str:
        unsupported_markers = (
            "not supported for generatecontent",
            "unsupported model",
            "model is not supported",
            "does not support",
        )
        if any(m in combined_str for m in unsupported_markers):
            return ("unsupported_model", 400, False, True)
        return ("bad_request", 400, False, False)

    if status_code == 429 or any(
        m in combined_str
        for m in ("resource_exhausted", "resource exhausted", "rate limit", "too many requests", "quota")
    ):
        retry_after = _extract_retry_after_seconds(exc)
        if _is_hard_quota_exhausted(exc, retry_after):
            return ("quota_exhausted", 429, False, True)
        return ("rate_limited", 429, True, True)

    if status_code == 504 or any(
        m in combined_str
        for m in ("deadline exceeded", "deadline_exceeded", "gateway timeout")
    ):
        return ("gateway_timeout", 504, True, True)

    if status_code == 503 or any(
        m in combined_str
        for m in ("service unavailable", "service_unavailable", "overloaded", "high demand", "try again")
    ):
        return ("service_unavailable", 503, True, True)

    if status_code == 500 or any(
        m in combined_str
        for m in ("internal server error", "status': 'internal'", '"status": "internal"')
    ):
        return ("server_error", 500, True, True)

    if status_code == 408 or any(
        m in combined_str or m in combined_types for m in ("timed out", "timeout")
    ):
        return ("timeout", status_code or 408, True, True)

    network_types = (
        ConnectionError,
        OSError,
    )
    network_markers = (
        "connection reset",
        "connection refused",
        "connection aborted",
        "remoteprotocolerror",
        "connecterror",
        "networkerror",
        "network error",
        "name resolution",
        "temporary failure in name resolution",
    )
    if any(isinstance(e, network_types) for e in chain) or any(
        m in combined_str or m in combined_types for m in network_markers
    ):
        return ("network_error", status_code, True, True)

    if isinstance(exc, (ValueError, TypeError)):
        return ("client_error", status_code, False, False)

    return ("unknown_error", status_code, False, False)


def is_retryable_error(exc: Exception) -> bool:
    """
    Determines if an exception is a transient/temporary error eligible
    for exponential backoff and retry (500, 503, 504, transient 429, timeouts, network errors).
    """
    _, _, retryable, _ = _classify_gemini_error(exc)
    return retryable


def format_gemini_error(exc: Exception) -> str:
    """
    Translates raw API errors into clean, human-readable explanations without leaking secrets.
    """
    category, _, _, _ = _classify_gemini_error(exc)

    if category == "auth_error":
        return (
            "Gemini API authentication failed (401 Unauthorized). "
            "Please check your GEMINI_API_KEY configuration."
        )
    if category == "permission_error":
        return (
            "Gemini API permission denied (403 Forbidden). "
            "Please verify API key access, enabled APIs, and project permissions."
        )
    if category == "bad_request":
        return (
            "Gemini API rejected the request (400 Bad Request). "
            "Please verify the prompt and model parameters."
        )
    if category in ("not_found", "unsupported_model"):
        return "Requested Gemini model is no longer available or unsupported (404 Not Found)."
    if category == "quota_exhausted":
        return (
            "Gemini API quota exceeded for the configured model (429 Resource Exhausted). "
            "Please check your plan/billing or try a different model."
        )
    if category == "rate_limited":
        return (
            "Gemini API rate limit reached (429 Resource Exhausted). "
            "Please wait a moment before trying again."
        )
    if category == "service_unavailable":
        return (
            "Gemini service is temporarily experiencing high demand (503 Service Unavailable). "
            "Please retry in a few moments."
        )
    if category in ("gateway_timeout", "timeout"):
        return (
            "Request to Gemini API timed out (504 Deadline Exceeded). "
            "Please retry with a simpler prompt or try again."
        )
    if category == "server_error":
        return (
            "Gemini service encountered an internal server error (500 Internal Server Error). "
            "Please retry in a few moments."
        )
    if category == "network_error":
        return "Network error while contacting Gemini API. Please check connectivity and try again."

    err_str = _redact_secrets(str(exc)).strip()
    if not err_str:
        return f"Gemini invocation failed ({type(exc).__name__})."
    if len(err_str) > 180:
        return f"{err_str[:180]}..."
    return err_str


def _compute_retry_delay(
    attempt: int,
    category: str,
    retry_after: float | None,
) -> float:
    """Computes bounded exponential backoff with jitter, respecting retry-after when transient."""
    jitter = random.uniform(0.1, 0.5)
    exp_backoff = min(1.0 * (2 ** (attempt - 1)) + jitter, _MAX_BACKOFF_SECONDS)
    if category == "rate_limited" and retry_after is not None and retry_after > 0:
        return min(max(retry_after, exp_backoff), _MAX_TRANSIENT_RETRY_AFTER_SECONDS)
    return exp_backoff


@trace_agent(
    name="gemini.invoke_with_retry_and_fallback",
    run_type="chain",
    tags=["llm", "gemini"],
)
async def invoke_with_retry_and_fallback(
    messages: Sequence[BaseMessage],
    *,
    on_status: Callable[[str], Awaitable[None]] | None = None,
    timeout: int | None = None,
    max_retries: int | None = None,
) -> Any:
    """
    Invokes Gemini with bounded exponential backoff + jitter for transient failures
    and controlled fallback across configured text-generation Gemini models.
    """
    models_to_try = get_model_fallback_chain()
    if not models_to_try:
        raise RuntimeError(
            "Gemini invocation failed: no valid text-generation models configured."
        )

    effective_timeout = timeout if timeout is not None else GEMINI_TIMEOUT_SECONDS
    raw_retries = max_retries if max_retries is not None else GEMINI_MAX_RETRIES
    effective_max_retries = max(1, int(raw_retries))

    last_exception: Exception | None = None
    last_category = "unknown_error"
    attempted_models: list[str] = []

    for model_index, model_name in enumerate(models_to_try):
        attempted_models.append(model_name)
        is_fallback_model = model_index > 0

        if is_fallback_model:
            prev_model = models_to_try[model_index - 1]
            reason_summary = (
                format_gemini_error(last_exception)
                if last_exception is not None
                else "Primary model failed"
            )
            logger.warning(
                "GEMINI FALLBACK ACTIVATED | From: %s | To: %s | Reason: %s",
                prev_model,
                model_name,
                reason_summary,
            )
            msg = (
                f"Model '{prev_model}' unavailable ({reason_summary}). "
                f"Switching to fallback model '{model_name}'..."
            )
            if on_status:
                try:
                    await on_status(msg)
                except Exception:
                    pass

        llm = build_llm(model=model_name, timeout=effective_timeout, max_retries=1)

        for attempt in range(1, effective_max_retries + 1):
            try:
                with get_tracing_context(
                    tags=[
                        "gemini",
                        model_name,
                        "fallback" if is_fallback_model else "primary",
                    ],
                    metadata={
                        "model": model_name,
                        "attempt": attempt,
                        "max_retries": effective_max_retries,
                        "is_fallback": is_fallback_model,
                        "timeout_seconds": effective_timeout,
                    },
                ):
                    response = await asyncio.wait_for(
                        llm.ainvoke(messages),
                        timeout=float(effective_timeout + 5),
                    )
                if hasattr(response, "content"):
                    response.content = extract_text_from_content(response.content)
                return response

            except Exception as exc:
                last_exception = exc
                logger.error(
                    "GEMINI ERROR | Model: %s | Type: %s | Details: %s",
                    model_name,
                    type(exc).__name__,
                    _redact_secrets(repr(exc)),
                )

                category, status_code, retryable, allow_fallback = _classify_gemini_error(exc)
                last_category = category
                retry_after = (
                    _extract_retry_after_seconds(exc)
                    if category in ("rate_limited", "quota_exhausted")
                    else None
                )
                has_next_model = model_index < (len(models_to_try) - 1)

                logger.warning(
                    "Gemini attempt %d/%d failed | model=%s | category=%s | status=%s | "
                    "retryable=%s | fallback_eligible=%s",
                    attempt,
                    effective_max_retries,
                    model_name,
                    category,
                    status_code,
                    retryable,
                    allow_fallback and has_next_model,
                )

                # Permanent client/auth/permission errors must NOT retry or switch models
                if not retryable and not allow_fallback:
                    final_reason = format_gemini_error(exc)
                    logger.error(
                        "GEMINI FINAL FAILURE | Models attempted: %s | Category: %s | Reason: %s",
                        attempted_models,
                        category,
                        final_reason,
                    )
                    raise RuntimeError(
                        f"Gemini invocation aborted ({final_reason}) on model '{model_name}': "
                        f"{type(exc).__name__}: {_redact_secrets(str(exc)) or repr(exc)}"
                    ) from exc

                # Immediate model-level fallback (404, unsupported model, or daily/hard quota exhausted)
                if not retryable and allow_fallback:
                    if has_next_model:
                        logger.warning(
                            "Model '%s' cannot fulfill request (%s). Switching to next fallback model.",
                            model_name,
                            category,
                        )
                    break

                # Retryable transient failure (429 RPM, 500, 503, 504, timeout, network error)
                if attempt < effective_max_retries:
                    delay = _compute_retry_delay(attempt, category, retry_after)
                    retry_msg = (
                        f"Gemini {model_name} temporary error ({format_gemini_error(exc)}). "
                        f"Retrying in {delay:.1f}s (attempt {attempt}/{effective_max_retries})..."
                    )
                    logger.info(retry_msg)
                    if on_status:
                        try:
                            await on_status(retry_msg)
                        except Exception:
                            pass
                    await asyncio.sleep(delay)
                else:
                    logger.warning(
                        "Exhausted all %d retries for Gemini model '%s' (%s).",
                        effective_max_retries,
                        model_name,
                        category,
                    )

    if last_exception is not None:
        final_reason = format_gemini_error(last_exception)
        logger.error(
            "GEMINI FINAL FAILURE | Models attempted: %s | Category: %s | Reason: %s",
            attempted_models,
            last_category,
            final_reason,
        )
        raise RuntimeError(
            f"Gemini invocation failed ({final_reason}) after trying models {attempted_models}: "
            f"{type(last_exception).__name__}: "
            f"{_redact_secrets(str(last_exception)) or repr(last_exception)}"
        ) from last_exception

    raise RuntimeError("Gemini invocation failed: no models available.")


async def stream_with_retry_and_fallback(
    messages: Sequence[BaseMessage],
    *,
    on_chunk: Callable[[str], Awaitable[None]] | None = None,
    on_status: Callable[[str], Awaitable[None]] | None = None,
    max_retries: int | None = None,
    timeout: int | None = None,
) -> str:
    """
    Stream Gemini output incrementally via LangChain's `astream()` while
    reusing the exact retry and fallback policy of `invoke_with_retry_and_fallback()`.

    If a failure occurs BEFORE any text chunk is emitted, retries/fallbacks
    proceed transparently. If interrupted mid-stream after text was emitted,
    raises immediately rather than silently mixing outputs from two calls.
    """
    models_to_try = get_model_fallback_chain()
    effective_max_retries = max(1, max_retries if max_retries is not None else GEMINI_MAX_RETRIES)

    last_exception: Exception | None = None
    last_category = "unknown"
    attempted_models: list[str] = []

    for model_index, model_name in enumerate(models_to_try):
        attempted_models.append(model_name)
        llm = build_llm(model=model_name, timeout=timeout, max_retries=1)

        for attempt in range(1, effective_max_retries + 1):
            emitted_any = False
            chunks: list[str] = []

            try:
                async for chunk in llm.astream(messages):
                    piece = extract_text_from_content(getattr(chunk, "content", ""))
                    if not piece:
                        continue
                    emitted_any = True
                    chunks.append(piece)
                    if on_chunk:
                        await on_chunk(piece)

                full_text = "".join(chunks)
                if full_text:
                    return full_text
                raise RuntimeError(f"Gemini model '{model_name}' returned an empty stream.")

            except Exception as exc:
                last_exception = exc
                if emitted_any:
                    final_reason = format_gemini_error(exc)
                    logger.error(
                        "GEMINI STREAM INTERRUPTED | model=%s | reason=%s",
                        model_name,
                        final_reason,
                    )
                    raise RuntimeError(
                        f"Gemini stream interrupted ({final_reason}) on model '{model_name}': "
                        f"{type(exc).__name__}: {_redact_secrets(str(exc)) or repr(exc)}"
                    ) from exc

                category, status_code, retryable, allow_fallback = _classify_gemini_error(exc)
                last_category = category
                retry_after = (
                    _extract_retry_after_seconds(exc)
                    if category in ("rate_limited", "quota_exhausted")
                    else None
                )
                has_next_model = model_index < (len(models_to_try) - 1)

                logger.warning(
                    "Gemini stream attempt %d/%d failed | model=%s | category=%s | status=%s",
                    attempt,
                    effective_max_retries,
                    model_name,
                    category,
                    status_code,
                )

                if not retryable and not allow_fallback:
                    final_reason = format_gemini_error(exc)
                    raise RuntimeError(
                        f"Gemini stream aborted ({final_reason}) on model '{model_name}': "
                        f"{type(exc).__name__}: {_redact_secrets(str(exc)) or repr(exc)}"
                    ) from exc

                if not retryable and allow_fallback:
                    break

                if attempt < effective_max_retries:
                    delay = _compute_retry_delay(attempt, category, retry_after)
                    if on_status:
                        try:
                            await on_status(
                                f"Gemini {model_name} temporary stream error. "
                                f"Retrying in {delay:.1f}s (attempt {attempt}/{effective_max_retries})..."
                            )
                        except Exception:
                            pass
                    await asyncio.sleep(delay)

    if last_exception is not None:
        final_reason = format_gemini_error(last_exception)
        raise RuntimeError(
            f"Gemini streaming failed ({final_reason}) after trying models {attempted_models}: "
            f"{type(last_exception).__name__}: "
            f"{_redact_secrets(str(last_exception)) or repr(last_exception)}"
        ) from last_exception

    raise RuntimeError("Gemini streaming failed: no models available.")
