"""
tests/test_planner_scope.py

Unit tests for strictly task-oriented planner gating:
- Non-project prompts (identity, greetings, small talk, teaching/general queries)
  return the exact task-oriented redirect reply without asking for plan approval
  or invoking downstream coding/validation/review agents.
- LLM-returned OFF_TOPIC sentinel maps to the exact redirect reply.
- Legitimate project-building / project-editing prompts continue normally.
"""

from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from langchain_core.messages import AIMessage

from langgraph_app.agents.planner import (
    OFF_TOPIC_REPLY,
    is_off_topic_prompt,
    is_off_topic_reply,
    run_planner,
)
from langgraph_app.workflow.graph import build_graph


EXPECTED_REPLY = (
    "please Tell me what you want to build and I will analyze it, "
    "create a plan, ask for approval, code it, validate it, and show the preview."
)


def test_exact_off_topic_reply_text():
    assert OFF_TOPIC_REPLY == EXPECTED_REPLY
    assert is_off_topic_reply(EXPECTED_REPLY)
    assert not is_off_topic_reply("GOAL: Build a counter app")


def test_off_topic_heuristic_classification():
    off_topic_samples = [
        "tell me about yourself",
        "Tell me about yourself.",
        "who are you?",
        "how are you",
        "How are you doing today?",
        "hi",
        "hello!",
        "teach me python",
        "teach me react hooks",
        "tell me a joke",
        "write a poem about rain",
        "what is the weather today?",
        "who is the president of France?",
    ]
    for sample in off_topic_samples:
        assert is_off_topic_prompt(sample), f"Expected off-topic: {sample!r}"

    project_samples = [
        "create a tiny html counter",
        "build a react todo app with dark mode",
        "add a search bar to index.html",
        "fix the bug in script.js",
        "make a portfolio website",
        "refactor style.css for mobile layout",
    ]
    for sample in project_samples:
        assert not is_off_topic_prompt(sample), f"Expected project-related: {sample!r}"


def test_run_planner_short_circuits_off_topic_without_llm_call():
    async def _run():
        with patch("langgraph_app.agents.planner.invoke_with_retry_and_fallback") as mock_llm:
            reply = await run_planner("tell me about yourself", "")
            assert reply == EXPECTED_REPLY
            mock_llm.assert_not_called()

    asyncio.run(_run())


def test_run_planner_converts_llm_off_topic_sentinel():
    async def _run():
        with patch(
            "langgraph_app.agents.planner.invoke_with_retry_and_fallback",
            return_value=AIMessage(content="OFF_TOPIC"),
        ):
            reply = await run_planner("explain quantum entanglement briefly", "")
            assert reply == EXPECTED_REPLY

    asyncio.run(_run())


def test_graph_routes_off_topic_without_approval_or_coder():
    async def _run():
        queue: asyncio.Queue = asyncio.Queue()
        compiled = build_graph()

        initial_state = {
            "prompt": "how are you?",
            "project_context": "",
            "run_id": "test-off-topic-run",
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
            "error": "",
            "event_queue": queue,
        }

        with patch("langgraph_app.workflow.graph.run_coder") as mock_coder, \
             patch("langgraph_app.agents.planner.invoke_with_retry_and_fallback") as mock_llm:
            await compiled.ainvoke(initial_state)
            mock_coder.assert_not_called()
            mock_llm.assert_not_called()

        events = []
        while not queue.empty():
            item = await queue.get()
            if item is not None:
                events.append(item)

        assert not any(e.get("type") == "approval_required" for e in events)
        off_topic_events = [e for e in events if e.get("type") == "off_topic"]
        assert len(off_topic_events) == 1
        assert off_topic_events[0]["message"] == EXPECTED_REPLY

        terminal = [e for e in events if e.get("type") == "run_completed"]
        assert len(terminal) == 1
        assert terminal[0]["data"]["summary"] == EXPECTED_REPLY
        assert terminal[0]["data"]["ready_for_preview"] is False
        assert terminal[0]["data"]["off_topic"] is True

    asyncio.run(_run())
