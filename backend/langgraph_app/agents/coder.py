"""
langgraph_app/agents/coder.py

The Coding Agent takes the approved plan and the project context,
then produces a complete JSON response with all project files.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from adk_app.workflow.file_events import IncrementalFileExtractor
from langgraph_app.agents.gateway import gateway_complete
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


_FILE_PATH_RE = re.compile(
    r"(?:[\w.-]+/)*[\w.-]+\.(?:tsx|ts|jsx|js|mjs|cjs|html|htm|css|json|py|md|yml|yaml)"
    r"|Dockerfile",
    re.IGNORECASE,
)


def parse_plan_file_tasks(plan: str, *, max_tasks: int = 15) -> list[dict[str, str]]:
    """
    Extract a deduplicated list of file tasks from the approved implementation plan.
    Returns `[{"path": "...", "description": "..."}]`.
    """
    if not plan or not plan.strip():
        return []

    seen: set[str] = set()
    tasks: list[dict[str, str]] = []
    for raw_line in plan.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for match in _FILE_PATH_RE.findall(line):
            clean = match.strip("`'\".,:;()[]")
            if not clean or clean in seen:
                continue
            seen.add(clean)
            tasks.append({"path": clean, "description": line[:200]})
            if len(tasks) >= max_tasks:
                return tasks
    return tasks


_SINGLE_FILE_SYSTEM_PROMPT = """\
You are a specialized File Coder for AgenticDev.ai.

Generate ONLY the single requested file while strictly following the shared
implementation plan (IDs, classes, imports, routes, and contracts).

Return ONLY valid JSON:
{
  "path": "exact/file/path",
  "content": "complete file content"
}

Do NOT use markdown fences or explanations outside the JSON.
"""


async def _generate_single_file(
    *,
    task: dict[str, str],
    plan: str,
    project_context: str,
    prompt: str,
    semaphore: asyncio.Semaphore,
    on_file_ready: Callable[[dict[str, str]], Awaitable[None]] | None = None,
) -> dict[str, str]:
    file_path = task["path"]
    user_content = (
        f"TARGET FILE: {file_path}\n"
        f"TASK NOTE: {task.get('description', '')}\n\n"
        f"USER REQUEST:\n{prompt}\n\n"
        f"SHARED CONTRACT / IMPLEMENTATION PLAN:\n{plan}"
    )
    if project_context.strip():
        user_content += f"\n\nEXISTING PROJECT CONTEXT:\n{project_context[:6000]}"

    messages = [
        SystemMessage(content=_SINGLE_FILE_SYSTEM_PROMPT + task_context_section()),
        HumanMessage(content=user_content),
    ]

    async with semaphore:
        raw = await gateway_complete(
            messages,
            file_path=file_path,
            use_cache=False,
        )

    cleaned = raw.strip()
    if "```json" in cleaned:
        cleaned = cleaned.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in cleaned:
        cleaned = cleaned.split("```", 1)[1].split("```", 1)[0].strip()

    content = cleaned
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and parsed.get("content") is not None:
            content = str(parsed["content"])
    except json.JSONDecodeError:
        pass

    file_obj = {"path": file_path, "content": content}
    if on_file_ready is not None:
        await on_file_ready(file_obj)
    return file_obj


@trace_agent(name="agent.coder.parallel", run_type="chain", tags=["agent", "coder", "parallel"])
async def run_parallel_coder(
    *,
    tasks: list[dict[str, str]],
    plan: str,
    project_context: str,
    prompt: str,
    max_concurrency: int = 3,
    on_file_ready: Callable[[dict[str, str]], Awaitable[None]] | None = None,
) -> str:
    """
    Dynamically fan out one `file_coder` worker per planned file using
    Smart Routing + Least-Busy Load Balancing + Semaphore rate-limit protection.
    Returns a JSON string matching `parse_coding_result()`.
    """
    semaphore = asyncio.Semaphore(max(1, max_concurrency))
    files = await asyncio.gather(
        *[
            _generate_single_file(
                task=t,
                plan=plan,
                project_context=project_context,
                prompt=prompt,
                semaphore=semaphore,
                on_file_ready=on_file_ready,
            )
            for t in tasks
        ]
    )
    return json.dumps(
        {
            "summary": f"Generated {len(files)} files in parallel.",
            "files": list(files),
        }
    )
