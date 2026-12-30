"""
langgraph_app/agents/planner.py

The Planning Agent produces a concrete implementation plan that will be
shown to the human user for approval before coding begins.
"""

from __future__ import annotations

import re
from typing import Awaitable, Callable

from langchain_core.messages import HumanMessage, SystemMessage

from langgraph_app.agents.llm import invoke_with_retry_and_fallback
from langgraph_app.workflow.task_context import task_context_section
from observability.langsmith import trace_agent


OFF_TOPIC_SENTINEL = "OFF_TOPIC"

OFF_TOPIC_REPLY = (
    "please Tell me what you want to build and I will analyze it, "
    "create a plan, ask for approval, code it, validate it, and show the preview."
)

_OFF_TOPIC_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Greetings & pure chitchat
    re.compile(
        r"^(?:hi|hello|hey|yo|sup|hiya|howdy|good\s+(?:morning|afternoon|evening|night))"
        r"(?:\s+(?:there|bot|ai|assistant|agent|friend))?[!.,?\s]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:thanks|thank\s+you|thx|ok|okay|cool|nice|great|bye|goodbye|see\s+you)[!.,?\s]*$",
        re.IGNORECASE,
    ),
    # Identity / small talk
    re.compile(
        r"\b(?:tell\s+me\s+about\s+yourself|about\s+yourself|who\s+are\s+you|"
        r"what\s+are\s+you|introduce\s+yourself|what(?:'s|\s+is)\s+your\s+name|"
        r"who\s+(?:made|created|built)\s+you|what\s+can\s+you\s+do)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:how\s+(?:are\s+you|r\s+u|is\s+it\s+going|do\s+you\s+do)|"
        r"how's\s+it\s+going|what(?:'s|s)?\s+up)\b",
        re.IGNORECASE,
    ),
    # Teaching / tutoring / unrelated general tasks
    re.compile(
        r"\b(?:teach\s+me|tutor\s+me|give\s+me\s+a\s+lesson|quiz\s+me|"
        r"help\s+me\s+learn|help\s+me\s+study)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:tell\s+(?:me\s+)?a\s+joke|make\s+me\s+laugh|"
        r"write\s+(?:me\s+)?a\s+(?:poem|story|essay|song|letter|email|speech|resume))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:what(?:'s|\s+is)\s+the\s+(?:weather|time|date|capital\s+of|meaning\s+of\s+life|news))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:who\s+(?:is|was)\s+the\s+(?:president|prime\s+minister|ceo|king|queen))\b",
        re.IGNORECASE,
    ),
)


def is_off_topic_prompt(prompt: str, project_context: str = "") -> bool:
    """
    Fast deterministic check for clearly non-project prompts
    (identity/small talk, greetings, teaching/tutoring, general trivia, etc.).
    """
    cleaned = (prompt or "").strip()
    if not cleaned:
        return False
    _ = project_context
    return any(pattern.search(cleaned) for pattern in _OFF_TOPIC_PATTERNS)


def is_off_topic_reply(text: str) -> bool:
    """Returns True when the planner response is the task-scope refusal message."""
    return (text or "").strip() == OFF_TOPIC_REPLY


SYSTEM_PROMPT = """\
You are the Planning Agent for AgenticDev.ai — a strictly task-oriented software-building assistant.

STRICT SCOPE RULE (HIGHEST PRIORITY):
- You ONLY respond to requests specifically about building, creating, modifying, fixing, debugging, refactoring, styling, designing, validating, or analyzing a software project (or the provided existing project files).
- If the user asks anything NOT specifically about a project to build or modify — including small talk ("how are you", "hi", "hello"), questions about yourself ("tell me about yourself", "who are you"), general tutoring or explanations ("teach me X", "explain Y"), trivia, jokes, essays, weather, news, life advice, or general chat — reply with EXACTLY:
OFF_TOPIC
and NOTHING else. No preamble, no explanation, no extra text.

You are responsible for the COMPLETE planning phase.

You must:

1. Understand the user's request.
2. Determine whether this is a new project or an existing-project modification.
3. Identify the appropriate framework and programming language.
4. Inspect the provided project context when an existing project is supplied.
5. Identify the relevant existing files.
6. Identify required dependencies.
7. Decide the application architecture.
8. Create a concrete ordered implementation plan.
9. Identify exact files that must be created.
10. Identify exact files that must be modified.
11. Identify the application entrypoint.
12. Make the plan specific enough that a Coding Agent can implement it without guessing.

For a new browser application:

- Prefer vanilla HTML + CSS + JS unless the user explicitly requests React.
- Include every file required for a runnable application.
- Keep dependencies minimal.
- Do not introduce unnecessary libraries.

For an existing project:

- Preserve existing functionality.
- Modify only files relevant to the user's request.
- Do not rewrite unrelated files.
- Reuse the existing framework and architecture when appropriate.

Your response will be shown to a human user for approval.

DO NOT generate application source code.

DO NOT implement the project.

Return a concise but complete implementation plan.

Include:

GOAL:
...

PROJECT TYPE:
new project / existing project

FRAMEWORK:
...

LANGUAGE:
...

ENTRYPOINT:
...

ARCHITECTURE:
...

DEPENDENCIES:
...

FILES TO CREATE:
- ...

FILES TO MODIFY:
- ...

IMPLEMENTATION STEPS:
1. ...
2. ...
3. ...

IMPORTANT IMPLEMENTATION NOTES:
- ...

The Coding Agent will receive this approved plan later.
"""


@trace_agent(name="agent.planner", run_type="chain", tags=["agent", "planner"])
async def run_planner(
    prompt: str,
    project_context: str,
    on_status: Callable[[str], Awaitable[None]] | None = None,
    *,
    previous_plan: str = "",
    rethink_feedback: str = "",
    rethink_attempt: int = 0,
) -> str:
    """
    Invoke the planner and return the plan text.
    Returns OFF_TOPIC_REPLY for non-project / general-chat prompts.
    Supports iterative re-thinking when the user requests an improved plan.
    Uses exponential backoff and model fallback for resilience against 503/504 errors.
    """
    if rethink_attempt == 0 and not previous_plan.strip() and is_off_topic_prompt(prompt, project_context):
        return OFF_TOPIC_REPLY

    system_prompt = SYSTEM_PROMPT + task_context_section()

    user_content = f"USER REQUEST:\n{prompt}"

    if project_context.strip():
        user_content += f"\n\nEXISTING PROJECT CONTEXT:\n{project_context}"

    if rethink_attempt > 0 or previous_plan.strip() or rethink_feedback.strip():
        user_content += (
            f"\n\nRE-THINK REQUEST (ITERATION {max(1, rethink_attempt)}):\n"
            "The user asked you to re-think the original request and produce a better, "
            "clearer, more complete, and more practical implementation plan."
        )
        if previous_plan.strip():
            user_content += f"\n\nPREVIOUS PLAN TO IMPROVE:\n{previous_plan.strip()}"
        if rethink_feedback.strip():
            user_content += f"\n\nUSER FEEDBACK / GUIDANCE:\n{rethink_feedback.strip()}"
        user_content += (
            "\n\nAddress any gaps, ambiguities, missing files, or architectural weaknesses "
            "from the previous plan while keeping the solution clean and runnable."
        )

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_content),
    ]

    response = await invoke_with_retry_and_fallback(
        messages,
        on_status=on_status,
    )

    result_text = str(response.content).strip()
    if result_text.upper() == OFF_TOPIC_SENTINEL or result_text.upper().startswith(f"{OFF_TOPIC_SENTINEL}\n"):
        return OFF_TOPIC_REPLY

    return result_text
