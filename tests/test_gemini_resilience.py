"""
tests/test_gemini_resilience.py

Unit tests for Gemini API resilience:
- Retryable error detection (503, 504, 429, timeouts)
- User-friendly error message formatting
- Fallback model chain configuration
- Exponential backoff retry and fallback execution
- Graceful error handling in Planner node and LangGraph workflow
"""

import asyncio
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from langchain_core.messages import AIMessage, HumanMessage
from langgraph_app.agents.llm import (
    build_llm,
    format_gemini_error,
    get_model_fallback_chain,
    invoke_with_retry_and_fallback,
    is_retryable_error,
)
from langgraph_app.workflow.graph import planner_node, rejected_node


def test_is_retryable_error():
    assert is_retryable_error(TimeoutError("Operation timed out"))
    assert is_retryable_error(asyncio.TimeoutError())
    assert is_retryable_error(Exception("503 The model is overloaded. Please try again later."))
    assert is_retryable_error(Exception("504 Deadline Exceeded"))
    assert is_retryable_error(Exception("429 Resource Exhausted: quota exceeded"))
    assert is_retryable_error(Exception("Service Unavailable: backend failure"))
    assert is_retryable_error(Exception("Connection reset by peer"))

    # Non-retryable
    assert not is_retryable_error(ValueError("Invalid argument supplied"))
    assert not is_retryable_error(Exception("400 Bad Request: API key expired"))


def test_format_gemini_error():
    err_503 = format_gemini_error(Exception("503 The model is overloaded."))
    assert "503" in err_503
    assert "overloaded" in err_503 or "temporarily" in err_503

    err_504 = format_gemini_error(Exception("504 Deadline Exceeded: request took too long"))
    assert "504" in err_504
    assert "timed out" in err_504 or "Deadline Exceeded" in err_504

    err_429 = format_gemini_error(Exception("429 Resource exhausted"))
    assert "429" in err_429 or "rate limit" in err_429

    err_plain = format_gemini_error(Exception("Unknown network issue"))
    assert "Unknown network issue" in err_plain


def test_model_fallback_chain():
    chain = get_model_fallback_chain()
    assert len(chain) >= 2
    assert chain[0] != chain[1]  # Primary and fallback must be distinct


@pytest.mark.asyncio
async def test_retry_on_503_success():
    """Simulates 503 error on first call, success on second call."""
    mock_success = AIMessage(content="Generated plan successfully")

    call_count = 0

    async def mock_ainvoke(messages):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise Exception("503 The model is overloaded. Please try again later.")
        return mock_success

    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(side_effect=mock_ainvoke)

    status_updates = []

    async def record_status(msg: str):
        status_updates.append(msg)

    with patch("langgraph_app.agents.llm.build_llm", return_value=mock_llm), \
         patch("asyncio.sleep", new_callable=AsyncMock):
        response = await invoke_with_retry_and_fallback(
            [HumanMessage(content="Test prompt")],
            on_status=record_status,
            max_retries=2,
        )

    assert response.content == "Generated plan successfully"
    assert call_count == 2
    assert len(status_updates) >= 1
    assert any("Retrying" in u for u in status_updates)


@pytest.mark.asyncio
async def test_fallback_to_secondary_model():
    """Simulates primary model failing with 504 on all retries, then fallback model succeeding."""
    mock_success = AIMessage(content="Fallback plan created")

    primary_calls = 0
    fallback_calls = 0

    def mock_build(model=None, timeout=None, max_retries=1):
        llm_instance = MagicMock()
        if "gemini-3.8" in (model or ""):
            async def fail_ainvoke(msgs):
                nonlocal primary_calls
                primary_calls += 1
                raise Exception("504 Deadline Exceeded: upstream gateway timeout")
            llm_instance.ainvoke = AsyncMock(side_effect=fail_ainvoke)
        else:
            async def succeed_ainvoke(msgs):
                nonlocal fallback_calls
                fallback_calls += 1
                return mock_success
            llm_instance.ainvoke = AsyncMock(side_effect=succeed_ainvoke)
        return llm_instance

    status_updates = []

    async def record_status(msg: str):
        status_updates.append(msg)

    with patch("langgraph_app.agents.llm.build_llm", side_effect=mock_build), \
         patch("asyncio.sleep", new_callable=AsyncMock):
        response = await invoke_with_retry_and_fallback(
            [HumanMessage(content="Test prompt")],
            on_status=record_status,
            max_retries=2,
        )

    assert response.content == "Fallback plan created"
    assert primary_calls == 2
    assert fallback_calls == 1
    assert any("fallback model" in u.lower() for u in status_updates)


@pytest.mark.asyncio
async def test_planner_node_graceful_error_handling():
    """Verifies planner_node does not crash on failure and provides friendly error event."""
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
    assert "Planning failed: Gemini service is temporarily overloaded" in error_events[0]["message"]


@pytest.mark.asyncio
async def test_rejected_node_reports_error_when_present():
    """Verifies rejected_node tells the user about service failure rather than false rejection."""
    queue = asyncio.Queue()
    state = {
        "run_id": "test_run_456",
        "error": "Gemini service is temporarily overloaded (503 Service Unavailable).",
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
