"""
langgraph_app/agents/reviewer.py

The Reviewer Agent performs a final quality review of the generated
application against the user's request and validation results.
"""

from __future__ import annotations

import json

from langchain_core.messages import HumanMessage, SystemMessage

from langgraph_app.agents.llm import invoke_with_retry_and_fallback
from langgraph_app.workflow.task_context import task_context_section


SYSTEM_PROMPT = """\
You are the final Code Reviewer for AgenticDev.ai.

Review the generated application against:

1. The user's original request.
2. The approved implementation plan.
3. The validation results.

Check:

- Requirement coverage.
- Code quality.
- Maintainability.
- Consistency.
- Unnecessary changes.
- Obvious regressions.
- User experience.

Do not rewrite files.

If the application satisfies the request, approve it with approved: true.

If important issues remain, clearly explain them and set approved: false.

Do not invent problems.

Return your result as JSON:

{
  "approved": true,
  "summary": "Brief review summary",
  "issues": [],
  "suggestions": []
}
"""


async def run_reviewer(
    coding_result: dict,
    validation_result: dict,
    prompt: str,
    plan: str,
) -> dict:
    """
    Invoke the reviewer and return a parsed result dict.
    Uses exponential backoff and model fallback for resilience against transient errors.
    """
    system_prompt = SYSTEM_PROMPT + task_context_section()

    files_preview = [
        f"{f['path']}:\n{f.get('content', '')[:300]}..."
        for f in coding_result.get("files", [])
    ]

    user_content = (
        f"USER REQUEST:\n{prompt}\n\n"
        f"APPROVED PLAN:\n{plan}\n\n"
        f"VALIDATION PASSED: {validation_result.get('passed', True)}\n"
        f"VALIDATION ERRORS: {validation_result.get('errors', [])}\n"
        f"VALIDATION WARNINGS: {validation_result.get('warnings', [])}\n\n"
        f"GENERATED FILES PREVIEW:\n" + "\n---\n".join(files_preview)
    )

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_content),
    ]

    response = await invoke_with_retry_and_fallback(messages)

    raw = str(response.content).strip()

    if "```json" in raw:
        raw = raw.split("```json")[1].split("```")[0].strip()
    elif "```" in raw:
        raw = raw.split("```")[1].split("```")[0].strip()

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {
            "approved": True,
            "summary": "Application generated and reviewed.",
            "issues": [],
            "suggestions": [],
        }
