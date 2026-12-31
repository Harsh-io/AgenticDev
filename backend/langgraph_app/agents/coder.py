"""
langgraph_app/agents/coder.py

The Coding Agent takes the approved plan and the project context,
then produces a complete JSON response with all project files.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import json

from langchain_core.messages import HumanMessage, SystemMessage

from adk_app.workflow.file_events import IncrementalFileExtractor
from langgraph_app.agents.llm import (
    invoke_with_retry_and_fallback,
    stream_with_retry_and_fallback,
)
from langgraph_app.workflow.task_context import task_context_section
from observability.langsmith import trace_agent


SYSTEM_PROMPT = """\
You are the Coding Agent for AgenticDev.ai.

Implement the approved implementation plan.

Return ONLY valid JSON using this exact structure:

{
  "summary": "short implementation summary",
  "files": [
    {
      "path": "index.html",
      "content": "complete file content"
    }
  ]
}

Rules:

1. Return complete file contents.
2. Never return placeholder code.
3. Never use TODO implementation placeholders.
4. Create every required file.
5. Keep dependencies minimal.
6. Preserve existing functionality when editing an existing project.
7. Do not modify unrelated files.
8. Make the project immediately runnable.
9. Use vanilla HTML + CSS + JS for browser projects unless the approved plan specifies otherwise.
10. Ensure all imports reference real files.
11. Ensure the application has a valid entrypoint.
12. Return only files that need to be created or modified.

IMPORTANT:

- Do NOT use markdown fences.
- Do NOT add explanations outside the JSON.
- The backend parses your response automatically.
"""


@trace_agent(name="agent.coder", run_type="chain", tags=["agent", "coder"])
async def run_coder(
    plan: str,
    project_context: str,
    prompt: str,
    *,
    previous_files: list[dict] | None = None,
    fix_feedback: str = "",
    fix_attempt: int = 0,
    on_file_ready: Callable[[dict[str, str]], Awaitable[None]] | None = None,
    on_status: Callable[[str], Awaitable[None]] | None = None,
) -> str:
    """
    Invoke the coder and return the raw JSON string response.
    When `on_file_ready` is provided, streams output via LangChain `astream()`
    and invokes `on_file_ready(file)` immediately as each file object completes.
    """
    system_prompt = SYSTEM_PROMPT + task_context_section()

    user_content = (
        f"USER REQUEST:\n{prompt}\n\n"
        f"APPROVED IMPLEMENTATION PLAN:\n{plan}"
    )

    if project_context.strip():
        user_content += f"\n\nEXISTING PROJECT CONTEXT:\n{project_context}"

    if fix_feedback.strip():
        user_content += (
            f"\n\nAUTO-FIX PASS (attempt {max(1, fix_attempt)}):\n"
            "The previous generated code failed validation or review. "
            "Fix every issue listed below and return the COMPLETE corrected JSON "
            "with all project files:\n"
            f"{fix_feedback.strip()}"
        )
        if previous_files:
            user_content += (
                "\n\nPREVIOUS GENERATED FILES TO FIX:\n"
                f"{json.dumps(previous_files, indent=2)}"
            )

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_content),
    ]

    if on_file_ready is not None:
        extractor = IncrementalFileExtractor()

        async def _handle_chunk(chunk: str) -> None:
            for file_obj in extractor.feed(chunk):
                await on_file_ready(file_obj)

        return await stream_with_retry_and_fallback(
            messages,
            on_chunk=_handle_chunk,
            on_status=on_status,
        )

    response = await invoke_with_retry_and_fallback(messages, on_status=on_status)

    return str(response.content)
