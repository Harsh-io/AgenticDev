"""
langgraph_app/agents/gateway.py

Unified LLM Gateway for AgenticDev:
- Guardrails: blocks prompt injection before every LLM call.
- Smart Routing: routes simple/boilerplate files to the lite model and complex
  logic files to the primary model.
- Least-Busy Load Balancing: tracks active in-flight calls per model and routes
  to the least-busy eligible deployment (using LiteLLM unified API when available).
- In-Memory TTL Cache: caches deterministic non-streaming responses with LRU + TTL.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Sequence
import hashlib
import json
import logging
from pathlib import PurePosixPath
from threading import Lock
import time
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from config import (
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GEMINI_MAX_RETRIES,
    GEMINI_MODEL,
    GEMINI_TIMEOUT_SECONDS,
    SUPPORTED_FALLBACK_MODELS,
)
from langgraph_app.agents.guardrails import (
    GuardrailViolation,
    enforce_prompt_guardrails,
    redact_output_secrets,
)
from langgraph_app.agents.llm import (
    _redact_secrets,
    extract_text_from_content,
    invoke_with_retry_and_fallback,
)


logger = logging.getLogger("agenticdev.gateway")

try:
    import litellm

    _LITELLM_AVAILABLE = True
except ImportError:  # pragma: no cover - defensive fallback
    litellm = None  # type: ignore[assignment]
    _LITELLM_AVAILABLE = False


# ============================================================
# SMART MODEL ROUTER
# ============================================================

_SIMPLE_EXTENSIONS = {
    ".html",
    ".htm",
    ".css",
    ".json",
    ".md",
    ".txt",
    ".yml",
    ".yaml",
    ".env",
    ".example",
    ".gitignore",
}

_SIMPLE_FILENAMES = {
    "dockerfile",
    "makefile",
    ".gitignore",
    ".env.example",
    "readme.md",
    "package.json",
}


def select_model_for_task(
    *,
    file_path: str | None = None,
    complexity: str | None = None,
) -> str:
    """
    Smart model routing:
    - Simple/boilerplate files (.html, .css, .json, .md, Dockerfile, etc.)
      or complexity='simple' -> `GEMINI_FALLBACK_MODEL` (lite/fast).
    - Complex logic files (.py, .js, .ts, .tsx, .jsx) or complexity='complex'
      -> `GEMINI_MODEL` (primary).
    """
    if complexity == "simple":
        return GEMINI_FALLBACK_MODEL
    if complexity == "complex":
        return GEMINI_MODEL

    if file_path:
        pure = PurePosixPath(file_path.strip().lower())
        if pure.name in _SIMPLE_FILENAMES or pure.suffix in _SIMPLE_EXTENSIONS:
            return GEMINI_FALLBACK_MODEL

    return GEMINI_MODEL


# ============================================================
# LEAST-BUSY LOAD BALANCER
# ============================================================

class LeastBusyBalancer:
    """Tracks active in-flight calls per model and picks the least-busy candidate."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._in_flight: dict[str, int] = {}

    def pick_model(self, candidates: Sequence[str], preferred: str | None = None) -> str:
        ordered = list(dict.fromkeys(c for c in candidates if c))
        if not ordered:
            return GEMINI_MODEL
        if preferred and preferred in ordered:
            # Put preferred first so ties favor the smart-routed model.
            ordered = [preferred, *[m for m in ordered if m != preferred]]

        with self._lock:
            return min(ordered, key=lambda m: self._in_flight.get(m, 0))

    def acquire(self, model: str) -> None:
        with self._lock:
            self._in_flight[model] = self._in_flight.get(model, 0) + 1

    def release(self, model: str) -> None:
        with self._lock:
            cur = self._in_flight.get(model, 0)
            self._in_flight[model] = max(0, cur - 1)

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._in_flight)


_BALANCER = LeastBusyBalancer()


# ============================================================
# IN-MEMORY TTL + LRU RESPONSE CACHE
# ============================================================

class InMemoryLLMCache:
    """Bounded LRU + TTL in-memory cache for LLM gateway responses."""

    def __init__(self, *, max_entries: int = 128, ttl_seconds: int = 300) -> None:
        self._max_entries = max_entries
        self._ttl_seconds = ttl_seconds
        self._lock = Lock()
        self._store: OrderedDict[str, tuple[float, str]] = OrderedDict()

    @staticmethod
    def make_key(model: str, messages: Sequence[BaseMessage]) -> str:
        serialized = json.dumps(
            [{"type": m.type, "content": m.content} for m in messages],
            sort_keys=True,
            default=str,
        )
        digest = hashlib.sha256(f"{model}:{serialized}".encode("utf-8")).hexdigest()
        return digest

    def get(self, key: str) -> str | None:
        now = time.time()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            ts, value = entry
            if (now - ts) >= self._ttl_seconds:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return value

    def set(self, key: str, value: str) -> None:
        now = time.time()
        with self._lock:
            self._store[key] = (now, value)
            self._store.move_to_end(key)
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


_CACHE = InMemoryLLMCache(max_entries=128, ttl_seconds=300)


# ============================================================
# UNIFIED LITELLM GATEWAY
# ============================================================

def _to_litellm_messages(messages: Sequence[BaseMessage]) -> list[dict[str, str]]:
    converted: list[dict[str, str]] = []
    for msg in messages:
        role = "user"
        if isinstance(msg, SystemMessage) or msg.type == "system":
            role = "system"
        elif msg.type in ("ai", "assistant"):
            role = "assistant"
        converted.append({"role": role, "content": str(msg.content)})
    return converted


def _check_messages_guardrails(messages: Sequence[BaseMessage]) -> None:
    for msg in messages:
        if isinstance(msg, HumanMessage) or msg.type == "human":
            enforce_prompt_guardrails(str(msg.content), source="llm_gateway")


async def gateway_complete(
    messages: Sequence[BaseMessage],
    *,
    file_path: str | None = None,
    complexity: str | None = None,
    use_cache: bool = True,
    timeout: int | None = None,
) -> str:
    """
    Unified LLM Gateway entry point:
    1. Runs prompt-injection Guardrails on human messages.
    2. Selects preferred model via Smart Routing.
    3. Picks the least-busy model deployment via LeastBusyBalancer.
    4. Checks in-memory TTL cache.
    5. Calls LiteLLM (`litellm.acompletion`) with fallback to LangChain if needed.
    6. Redacts any accidental secret leaks in output.
    """
    _check_messages_guardrails(messages)

    preferred = select_model_for_task(file_path=file_path, complexity=complexity)
    candidates = [preferred, *SUPPORTED_FALLBACK_MODELS, GEMINI_MODEL]
    chosen_model = _BALANCER.pick_model(candidates, preferred=preferred)

    cache_key = _CACHE.make_key(chosen_model, messages)
    if use_cache:
        cached = _CACHE.get(cache_key)
        if cached is not None:
            logger.info("LLM GATEWAY CACHE HIT | model=%s", chosen_model)
            return cached

    effective_timeout = timeout if timeout is not None else GEMINI_TIMEOUT_SECONDS
    _BALANCER.acquire(chosen_model)
    try:
        if _LITELLM_AVAILABLE and litellm is not None:
            try:
                resp = await litellm.acompletion(
                    model=f"gemini/{chosen_model}",
                    messages=_to_litellm_messages(messages),
                    api_key=GEMINI_API_KEY,
                    timeout=effective_timeout,
                    num_retries=max(1, GEMINI_MAX_RETRIES),
                )
                text = resp.choices[0].message.content or ""
                cleaned = redact_output_secrets(str(text))
                if use_cache and cleaned:
                    _CACHE.set(cache_key, cleaned)
                return cleaned
            except GuardrailViolation:
                raise
            except Exception as exc:
                logger.warning(
                    "LiteLLM gateway call failed (%s) on model=%s; falling back to LangChain.",
                    _redact_secrets(str(exc)),
                    chosen_model,
                )

        # Fallback to existing resilient LangChain invocation
        lc_resp = await invoke_with_retry_and_fallback(messages, timeout=effective_timeout)
        text = extract_text_from_content(getattr(lc_resp, "content", ""))
        cleaned = redact_output_secrets(text)
        if use_cache and cleaned:
            _CACHE.set(cache_key, cleaned)
        return cleaned
    finally:
        _BALANCER.release(chosen_model)
