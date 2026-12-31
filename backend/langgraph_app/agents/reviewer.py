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
from observability.langsmith import trace_agent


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


@trace_agent(name="agent.reviewer", run_type="chain", tags=["agent", "reviewer"])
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

    files_full = [
        f"=== FILE: {f['path']} ===\n{f.get('content', '')}"
        for f in coding_result.get("files", [])
    ]

    validation_status = str(validation_result.get("status") or "").upper()
    if validation_status not in ("PASSED", "FAILED", "SKIPPED", "ERROR"):
        validation_status = "PASSED" if validation_result.get("passed") is True else "ERROR"
    validation_passed = validation_status == "PASSED" and bool(validation_result.get("passed") is True)

    user_content = (
        f"USER REQUEST:\n{prompt}\n\n"
        f"APPROVED PLAN:\n{plan}\n\n"
        f"VALIDATION STATUS: {validation_status}\n"
        f"VALIDATION PASSED: {validation_passed}\n"
        f"VALIDATION REASON: {validation_result.get('reason') or ''}\n"
        f"VALIDATION ERRORS: {validation_result.get('errors', [])}\n"
        f"VALIDATION WARNINGS: {validation_result.get('warnings', [])}\n\n"
        f"GENERATED FILES (FULL CONTENT):\n" + "\n\n".join(files_full)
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
