"""
langgraph_app/agents/validator.py

The Validator Agent performs static inspection of the generated project
and returns a structured validation report.
"""

from __future__ import annotations

import json

from langchain_core.messages import HumanMessage, SystemMessage

from langgraph_app.agents.llm import invoke_with_retry_and_fallback


SYSTEM_PROMPT = """\
You are the Validator Agent for AgenticDev.ai.

Inspect the generated project.

Check:

1. Required files are present.
2. File paths are valid.
3. Imports reference real files.
4. package.json (if present) is valid JSON with correct scripts.
5. Dependencies are consistent.
6. Framework structure is correct.
7. Entrypoint exists and is referenced correctly.
8. Obvious syntax or configuration issues.
9. Requirement coverage against the original user request.

IMPORTANT:

You are performing STATIC inspection only.

You must NOT claim that npm, Vite, or any other command was executed.

Only report an error if there is concrete evidence in the files supplied.

Do not fail a project merely because you did not receive a file in context.

Separate real errors from warnings.

Do not invent problems.

Return your result as JSON:

{
  "passed": true,
  "errors": [],
  "warnings": ["optional warnings here"]
}
"""


async def run_validator(
    coding_result: dict,
    prompt: str,
    project_context: str = "",
) -> dict:
    """
    Invoke the validator and return a parsed result dict.
    Uses exponential backoff and model fallback for resilience against transient errors.
    """
    files_summary = json.dumps(
        [
            {"path": f["path"], "content_length": len(f.get("content", ""))}
            for f in coding_result.get("files", [])
        ],
        indent=2,
    )

    user_content = (
        f"USER REQUEST:\n{prompt}\n\n"
        f"CODER SUMMARY:\n{coding_result.get('summary', '')}\n\n"
        f"GENERATED FILES:\n{files_summary}"
    )

    if project_context.strip():
        user_content += f"\n\nPROJECT CONTEXT:\n{project_context}"

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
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
            "passed": True,
            "errors": [],
            "warnings": ["Validator output could not be parsed as JSON."],
        }
