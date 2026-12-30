"""
observability/evaluation.py

Reusable LangSmith evaluators and dataset evaluation helpers for AgenticDev's
Planner, Coder, Validator, and Reviewer agents.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
import json
import logging
from typing import Any

from observability.langsmith import configure_langsmith, get_langsmith_client


logger = logging.getLogger("agenticdev.observability.evaluation")

_REQUIRED_PLAN_SECTIONS = (
    "GOAL:",
    "ARCHITECTURE:",
    "IMPLEMENTATION STEPS:",
)


def planner_completeness_evaluator(plan_text: str) -> dict[str, Any]:
    """
    Scores a Planner output on presence of core architectural sections and
    explicit file lists.
    """
    text = (plan_text or "").strip()
    if not text:
        return {
            "key": "planner_completeness",
            "score": 0.0,
            "comment": "Plan is empty.",
        }

    upper = text.upper()
    hits = [section for section in _REQUIRED_PLAN_SECTIONS if section in upper]
    has_files = "FILES TO CREATE:" in upper or "FILES TO MODIFY:" in upper
    total_checks = len(_REQUIRED_PLAN_SECTIONS) + 1
    passed_checks = len(hits) + (1 if has_files else 0)
    score = round(passed_checks / total_checks, 2)

    missing = [s for s in _REQUIRED_PLAN_SECTIONS if s not in upper]
    if not has_files:
        missing.append("FILES TO CREATE:/FILES TO MODIFY:")

    comment = (
        "All required planning sections present."
        if not missing
        else f"Missing sections: {', '.join(missing)}"
    )
    return {
        "key": "planner_completeness",
        "score": score,
        "comment": comment,
    }


def coder_json_structure_evaluator(raw_output: str | dict[str, Any]) -> dict[str, Any]:
    """
    Scores a Coder output on valid JSON structure and non-empty file entries
    containing both 'path' and 'content'.
    """
    parsed: Any
    if isinstance(raw_output, dict):
        parsed = raw_output
    else:
        text = (raw_output or "").strip()
        if "```json" in text:
            text = text.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "```" in text:
            text = text.split("```", 1)[1].split("```", 1)[0].strip()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            return {
                "key": "coder_json_structure",
                "score": 0.0,
                "comment": f"Invalid JSON output: {exc.msg}",
            }

    if not isinstance(parsed, dict):
        return {
            "key": "coder_json_structure",
            "score": 0.0,
            "comment": "Expected a JSON object.",
        }

    files = parsed.get("files")
    if not isinstance(files, list) or not files:
        return {
            "key": "coder_json_structure",
            "score": 0.25,
            "comment": "Missing or empty 'files' array.",
        }

    valid_files = [
        f
        for f in files
        if isinstance(f, dict)
        and isinstance(f.get("path"), str)
        and f["path"].strip()
        and isinstance(f.get("content"), str)
    ]
    ratio = len(valid_files) / len(files)
    return {
        "key": "coder_json_structure",
        "score": round(ratio, 2),
        "comment": f"{len(valid_files)}/{len(files)} generated files have valid path and content.",
    }


def validator_status_evaluator(validation_result: dict[str, Any]) -> dict[str, Any]:
    """
    Scores a Validator report: PASSED=1.0, SKIPPED=0.5, FAILED/ERROR=0.0.
    """
    status = str((validation_result or {}).get("status") or "").upper()
    score_map = {
        "PASSED": 1.0,
        "SKIPPED": 0.5,
        "FAILED": 0.0,
        "ERROR": 0.0,
    }
    score = score_map.get(status, 0.0)
    errors = (validation_result or {}).get("errors") or []
    comment = f"Validation status: {status or 'UNKNOWN'}"
    if errors:
        comment += f" ({errors[0]})"
    return {
        "key": "validator_status",
        "score": score,
        "comment": comment,
    }


def reviewer_approval_evaluator(review_result: dict[str, Any]) -> dict[str, Any]:
    """
    Scores a Reviewer result based on its approval decision.
    """
    approved = bool((review_result or {}).get("approved") is True)
    summary = str((review_result or {}).get("summary") or "").strip()
    return {
        "key": "reviewer_approval",
        "score": 1.0 if approved else 0.0,
        "comment": summary or ("Approved by reviewer." if approved else "Rejected by reviewer."),
    }


def run_agenticdev_evaluation(
    target: Callable[[dict[str, Any]], dict[str, Any]],
    *,
    dataset_name: str,
    evaluators: Sequence[Callable[..., Any]] | None = None,
    experiment_prefix: str = "agenticdev",
    description: str | None = None,
) -> Any:
    """
    Executes a LangSmith dataset evaluation experiment for an AgenticDev agent
    or full workflow target function.
    """
    configure_langsmith()
    client = get_langsmith_client()
    if client is None:
        raise RuntimeError(
            "LangSmith is not enabled or LANGSMITH_API_KEY / LANGCHAIN_API_KEY is missing. "
            "Enable LangSmith tracing before running dataset evaluations."
        )

    from langsmith import evaluate

    eval_list = list(evaluators) if evaluators else []
    logger.info(
        "Starting LangSmith evaluation | dataset=%s | prefix=%s | evaluators=%d",
        dataset_name,
        experiment_prefix,
        len(eval_list),
    )

    return evaluate(
        target,
        data=dataset_name,
        evaluators=eval_list,
        experiment_prefix=experiment_prefix,
        description=description,
        client=client,
    )
