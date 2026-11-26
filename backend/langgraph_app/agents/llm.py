"""
langgraph_app/agents/llm.py

Builds the shared LLM using Gemini as the inference provider with:
- Configurable timeout and exponential backoff for transient errors (503, 504, 429).
- Automatic fallback to secondary Gemini model when primary fails.
- User-friendly error message formatting for the frontend.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any, Awaitable, Callable, Sequence

from langchain_core.messages import BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GEMINI_FALLBACK_MODEL,
    GEMINI_TIMEOUT_SECONDS,
    GEMINI_MAX_RETRIES,
)


logger = logging.getLogger("agenticdev.llm")


def build_llm(
    model: str | None = None,
    timeout: int | None = None,
    max_retries: int = 1,
) -> ChatGoogleGenerativeAI:
    """
    Returns a Gemini chat model instance for agent inference.
    """
    model_name = (model or GEMINI_MODEL).strip()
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
    Returns the ordered list of Gemini models to attempt.
    """
    primary = GEMINI_MODEL.strip()
    fallback = GEMINI_FALLBACK_MODEL.strip()
    chain = [primary]
    if fallback and fallback != primary:
        chain.append(fallback)
    return chain


def is_retryable_error(exc: Exception) -> bool:
    """
    Determines if an exception is a transient/temporary error eligible
    for exponential backoff and retry (503, 504, 429, timeouts).
    """
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True

    err_str = str(exc).lower()
    err_type = type(exc).__name__.lower()

    retryable_markers = [
        "503",
        "service unavailable",
        "service_unavailable",
        "overloaded",
        "model is overloaded",
        "504",
        "deadline exceeded",
        "deadline_exceeded",
        "gateway timeout",
        "timed out",
        "timeout",
        "429",
        "resource exhausted",
        "resource_exhausted",
        "rate limit",
        "rate_limit",
        "quota",
        "connection reset",
        "connection refused",
        "remoteprotocolerror",
        "internal server error",
        "500",
        "try again",
    ]

    return any(marker in err_str or marker in err_type for marker in retryable_markers)


def format_gemini_error(exc: Exception) -> str:
    """
    Translates raw API errors into clean, human-readable explanations.
    """
    err_str = str(exc)
    err_lower = err_str.lower()

    if "503" in err_lower or "overloaded" in err_lower or "service unavailable" in err_lower:
        return "Gemini service is temporarily overloaded (503 Service Unavailable). Please retry in a few moments."
    if "504" in err_lower or "deadline exceeded" in err_lower or "timeout" in err_lower:
        return "Request to Gemini API timed out (504 Deadline Exceeded). Please retry with a simpler prompt or try again."
    if "429" in err_lower or "resource exhausted" in err_lower or "quota" in err_lower:
        return "Gemini API rate limit reached (429 Resource Exhausted). Please wait a moment before trying again."

    if len(err_str) > 180:
        return f"{err_str[:180]}..."
    return err_str


async def invoke_with_retry_and_fallback(
    messages: Sequence[BaseMessage],
    *,
    on_status: Callable[[str], Awaitable[None]] | None = None,
    timeout: int | None = None,
    max_retries: int | None = None,
) -> Any:
    """
    Invokes Gemini with exponential backoff for transient failures (503, 504, 429)
    and automatic fallback to secondary Gemini model if the primary model fails.
    """
    models_to_try = get_model_fallback_chain()
    effective_timeout = timeout if timeout is not None else GEMINI_TIMEOUT_SECONDS
    effective_max_retries = max_retries if max_retries is not None else GEMINI_MAX_RETRIES

    last_exception: Exception | None = None

    for model_index, model_name in enumerate(models_to_try):
        is_fallback_model = (model_index > 0)
        if is_fallback_model:
            msg = f"Primary model unavailable. Switching to fallback model '{model_name}'..."
            logger.warning(msg)
            if on_status:
                try:
                    await on_status(msg)
                except Exception:
                    pass

        llm = build_llm(model=model_name, timeout=effective_timeout, max_retries=1)

        for attempt in range(1, effective_max_retries + 1):
            try:
                response = await asyncio.wait_for(
                    llm.ainvoke(messages),
                    timeout=float(effective_timeout + 5),
                )
                return response

            except Exception as exc:
                last_exception = exc
                retryable = is_retryable_error(exc)

                logger.warning(
                    "Gemini API invocation attempt %d/%d on model '%s' failed (retryable=%s): %s",
                    attempt,
                    effective_max_retries,
                    model_name,
                    retryable,
                    exc,
                )

                if not retryable:
                    break

                if attempt < effective_max_retries:
                    delay = min(1.0 * (2 ** (attempt - 1)) + random.uniform(0.1, 0.5), 8.0)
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
                        "Exhausted all %d retries for Gemini model '%s'.",
                        effective_max_retries,
                        model_name,
                    )

    if last_exception:
        raise last_exception
    raise RuntimeError("Gemini invocation failed: no models available.")
