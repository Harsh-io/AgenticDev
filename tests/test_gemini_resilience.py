"""
tests/test_gemini_resilience.py

Unit tests for Gemini API resilience:
- Retryable error detection (503, 504, 429, timeouts)
- User-friendly error message formatting
- Fallback model chain configuration & legacy 2.5 model filtering
- Automatic fallback when a model returns 404 NOT_FOUND (discontinued model)
- Safe content extraction from list/dict responses
- Exponential backoff retry and fallback execution
- Graceful error handling in Planner node and LangGraph workflow
"""

import asyncio
import logging
import os
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from langchain_core.messages import AIMessage, HumanMessage
from langgraph_app.agents import llm as llm_module
from langgraph_app.agents.llm import (
    build_llm,
    extract_text_from_content,
    format_gemini_error,
    get_model_fallback_chain,
    invoke_with_retry_and_fallback,
    is_retryable_error,
    is_supported_text_model,
)
from langgraph_app.workflow.graph import planner_node, rejected_node


def test_is_retryable_error():
    assert is_retryable_error(TimeoutError("Operation timed out"))
    assert is_retryable_error(asyncio.TimeoutError())
    assert is_retryable_error(Exception("503 The model is overloaded. Please try again later."))
    assert is_retryable_error(Exception("504 Deadline Exceeded"))
    assert is_retryable_error(Exception("Service Unavailable: backend failure"))
    assert is_retryable_error(Exception("Connection reset by peer"))
    assert is_retryable_error(Exception("high demand"))

    # Non-retryable
    assert not is_retryable_error(ValueError("Invalid argument supplied"))


def test_format_gemini_error():
    err_503 = format_gemini_error(Exception("503 The model is overloaded."))
    assert "503" in err_503

    err_504 = format_gemini_error(Exception("504 Deadline Exceeded: request took too long"))
    assert "504" in err_504

    err_404 = format_gemini_error(Exception("404 NOT_FOUND: model is no longer available"))
    assert "no longer available" in err_404 or "Switched" in err_404


def test_model_fallback_chain():
    chain = get_model_fallback_chain()
    assert len(chain) >= 2
    assert "2.5" not in chain[0]
    assert "2.5" not in chain[1]
    assert chain[0] != chain[1]
    assert "gemini-3.8-flash" in chain or "gemini-3.5-flash-lite" in chain


def test_extract_text_from_content():
    # Plain string
    assert extract_text_from_content("Simple string") == "Simple string"

    # List of strings
    assert extract_text_from_content(["Hello ", "World"]) == "Hello World"

    # List of dicts (LangChain Google GenAI v4 format)
    block_content = [
        {"type": "text", "text": "Plan: 1. Build app", "extras": {"sig": "123"}}
    ]
    assert extract_text_from_content(block_content) == "Plan: 1. Build app"


def test_fallback_on_404_not_found():
    """Simulates discontinued model returning 404 NOT_FOUND, immediately falling back to next model."""
    async def _run():
        mock_success = AIMessage(content="Generated plan via active model")
        calls = []

        def mock_build(model=None, timeout=None, max_retries=1):
            llm_instance = MagicMock()
            model_name = model or ""

            async def ainvoke(msgs):
                calls.append(model_name)
                if "discontinued" in model_name or "3.8" in model_name:
                    raise Exception("404 NOT_FOUND: This model is no longer available to new users.")
                return mock_success

            llm_instance.ainvoke = ainvoke
            return llm_instance

        with patch("langgraph_app.agents.llm.get_model_fallback_chain", return_value=["discontinued-model", "gemini-3.5-flash-lite"]), \
             patch("langgraph_app.agents.llm.build_llm", side_effect=mock_build):
            response = await invoke_with_retry_and_fallback(
                [HumanMessage(content="Test prompt")],
                max_retries=2,
                timeout=5,
            )

        assert response.content == "Generated plan via active model"
        assert "discontinued-model" in calls
        assert "gemini-3.5-flash-lite" in calls

    asyncio.run(_run())


def test_retry_on_503_success():
    """Simulates 503 error on first call, success on second call with backoff."""
    async def _run():
        mock_success = AIMessage(content="Generated plan successfully")
        call_count = 0

        async def mock_ainvoke(messages):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("503 The model is overloaded. Please try again later.")
            return mock_success

        mock_llm = MagicMock()
        mock_llm.ainvoke = mock_ainvoke
        status_updates = []

        async def record_status(msg: str):
            status_updates.append(msg)

        async def fake_sleep(secs):
            pass

        with patch("langgraph_app.agents.llm.build_llm", return_value=mock_llm), \
             patch("langgraph_app.agents.llm.asyncio.sleep", side_effect=fake_sleep):
            response = await invoke_with_retry_and_fallback(
                [HumanMessage(content="Test prompt")],
                on_status=record_status,
                max_retries=2,
                timeout=5,
            )

        assert response.content == "Generated plan successfully"
        assert call_count == 2
        assert len(status_updates) >= 1
        assert any("Retrying" in u for u in status_updates)

    asyncio.run(_run())


def test_planner_node_graceful_error_handling():
    """Verifies planner_node does not crash on failure and provides friendly error event."""
    async def _run():
        queue = asyncio.Queue()
        state = {
            "prompt": "Create todo app",
            "project_context": "",
            "run_id": "test_run_123",
            "event_queue": queue,
        }

        with patch("langgraph_app.workflow.graph.run_planner", side_effect=Exception("503 Model overloaded")):
            result = await planner_node(state)

        assert result["plan"] == ""
        assert "503" in result["error"]

        events = []
        while not queue.empty():
            events.append(await queue.get())

        error_events = [e for e in events if e.get("type") == "error"]
        assert len(error_events) == 1
        assert "Planning failed:" in error_events[0]["message"]

    asyncio.run(_run())


def test_rejected_node_reports_error_when_present():
    """Verifies rejected_node tells the user about service failure rather than false rejection."""
    async def _run():
        queue = asyncio.Queue()
        state = {
            "run_id": "test_run_456",
            "error": "Gemini service is temporarily experiencing high demand (503 Service Unavailable).",
            "event_queue": queue,
        }

        result = await rejected_node(state)
        assert result == {}

        events = []
        while not queue.empty():
            events.append(await queue.get())

        terminal_event = events[0]
        assert terminal_event["type"] == "run_completed"
        assert terminal_event["status"] == "failed"
        assert "Workflow halted:" in terminal_event["message"]
        assert "503" in terminal_event["message"]

    asyncio.run(_run())


def test_configured_model_not_silently_replaced():
    """Configured models (including 2.5 series) must not be silently rewritten."""
    llm_25 = build_llm(model="gemini-2.5-flash")
    assert llm_25.model == "gemini-2.5-flash"

    with patch.object(llm_module, "GEMINI_MODEL", "gemini-2.5-flash"), \
         patch.object(llm_module, "GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"), \
         patch.object(llm_module, "GEMINI_ADDITIONAL_FALLBACK_MODELS", ["gemini-3.5-flash-lite", "gemini-2.5-flash-image", "gemini-embedding-001", "lyria-4", "deep-research-preview-04-2026"]):
        chain = get_model_fallback_chain()
        assert chain == ["gemini-2.5-flash", "gemini-3.5-flash-lite"]


def test_non_text_models_rejected_from_fallback_chain():
    assert is_supported_text_model("gemini-3.8-flash")
    assert is_supported_text_model("gemini-3.5-flash-lite")
    assert not is_supported_text_model("gemini-2.5-flash-image")
    assert not is_supported_text_model("gemini-nano-banana-3")
    assert not is_supported_text_model("gemini-embedding-001")
    assert not is_supported_text_model("lyria-4")
    assert not is_supported_text_model("deep-research-preview-04-2026")


def test_auth_401_and_403_and_400_do_not_retry_or_fallback(caplog):
    """401/403/400 errors must fail fast without retrying or switching models."""
    async def _run(err_msg: str, expected_text: str):
        calls = []

        def mock_build(model=None, timeout=None, max_retries=1):
            llm_instance = MagicMock()

            async def ainvoke(msgs):
                calls.append(model)
                raise Exception(err_msg)

            llm_instance.ainvoke = ainvoke
            return llm_instance

        with patch("langgraph_app.agents.llm.get_model_fallback_chain", return_value=["gemini-3.8-flash", "gemini-3.5-flash-lite"]), \
             patch("langgraph_app.agents.llm.build_llm", side_effect=mock_build):
            with pytest.raises(RuntimeError) as exc_info:
                await invoke_with_retry_and_fallback(
                    [HumanMessage(content="Hello")],
                    max_retries=3,
                    timeout=5,
                )
            assert expected_text in str(exc_info.value)

        assert calls == ["gemini-3.8-flash"]

    with caplog.at_level(logging.ERROR, logger="agenticdev.llm"):
        asyncio.run(_run("401 UNAUTHENTICATED: API key not valid", "401 Unauthorized"))
        assert "GEMINI ERROR | Model: gemini-3.8-flash | Type: Exception | Details:" in caplog.text
        asyncio.run(_run("403 PERMISSION_DENIED: insufficient permission", "403 Forbidden"))
        asyncio.run(_run("400 INVALID_ARGUMENT: invalid payload", "400 Bad Request"))


def test_transient_429_respects_retry_after_and_succeeds():
    """Transient 429 rate limit retries respecting bounded retryDelay and succeeds."""
    async def _run():
        calls = []
        sleep_calls = []

        def mock_build(model=None, timeout=None, max_retries=1):
            llm_instance = MagicMock()

            async def ainvoke(msgs):
                calls.append(model)
                if len(calls) == 1:
                    raise Exception("429 RESOURCE_EXHAUSTED: Too many requests per minute. 'retryDelay': '2s'")
                return AIMessage(content="Recovered after rate limit")

            llm_instance.ainvoke = ainvoke
            return llm_instance

        async def fake_sleep(secs):
            sleep_calls.append(secs)

        with patch("langgraph_app.agents.llm.get_model_fallback_chain", return_value=["gemini-3.8-flash", "gemini-3.5-flash-lite"]), \
             patch("langgraph_app.agents.llm.build_llm", side_effect=mock_build), \
             patch("langgraph_app.agents.llm.asyncio.sleep", side_effect=fake_sleep):
            resp = await invoke_with_retry_and_fallback(
                [HumanMessage(content="Test")],
                max_retries=2,
                timeout=5,
            )

        assert resp.content == "Recovered after rate limit"
        assert calls == ["gemini-3.8-flash", "gemini-3.8-flash"]
        assert len(sleep_calls) == 1
        assert sleep_calls[0] >= 2.0

    asyncio.run(_run())


def test_daily_429_quota_exhausted_immediately_falls_back():
    """Daily/per-model 429 quota exhaustion skips sleeping and immediately switches models."""
    async def _run():
        calls = []
        sleep_calls = []

        def mock_build(model=None, timeout=None, max_retries=1):
            llm_instance = MagicMock()

            async def ainvoke(msgs):
                calls.append(model)
                if model == "gemini-3.8-flash":
                    raise Exception(
                        "429 RESOURCE_EXHAUSTED: Generate content requests per day limit exceeded on Free Tier. "
                        "'retryDelay': '66801s'"
                    )
                return AIMessage(content="Fallback model succeeded")

            llm_instance.ainvoke = ainvoke
            return llm_instance

        async def fake_sleep(secs):
            sleep_calls.append(secs)

        with patch("langgraph_app.agents.llm.get_model_fallback_chain", return_value=["gemini-3.8-flash", "gemini-3.5-flash-lite"]), \
             patch("langgraph_app.agents.llm.build_llm", side_effect=mock_build), \
             patch("langgraph_app.agents.llm.asyncio.sleep", side_effect=fake_sleep):
            resp = await invoke_with_retry_and_fallback(
                [HumanMessage(content="Test")],
                max_retries=3,
                timeout=5,
            )

        assert resp.content == "Fallback model succeeded"
        assert calls == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
        assert sleep_calls == []

    asyncio.run(_run())


def test_retry_on_500_504_timeout_and_network_errors():
    """500, 504, timeout, and network errors are retryable and formatted cleanly."""
    assert is_retryable_error(Exception("500 Internal Server Error"))
    assert is_retryable_error(ConnectionResetError("Connection reset by peer"))
    assert not is_retryable_error(Exception("401 UNAUTHENTICATED: API key not valid"))
    assert not is_retryable_error(Exception("403 PERMISSION_DENIED"))
    assert not is_retryable_error(Exception("400 INVALID_ARGUMENT"))
    assert not is_retryable_error(Exception("404 NOT_FOUND"))

    assert "504" in format_gemini_error(asyncio.TimeoutError())
    assert "401" in format_gemini_error(Exception("401 UNAUTHENTICATED"))
    assert "403" in format_gemini_error(Exception("403 PERMISSION_DENIED"))
    assert "500" in format_gemini_error(Exception("500 Internal Server Error"))

