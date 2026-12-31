"""
langgraph_app/agents/guardrails.py

Input & output guardrails for AgenticDev:
- Prompt injection & jailbreak detection before any LLM call.
- System prompt extraction & secret exfiltration blocking.
- Output secret redaction.
"""

from __future__ import annotations

import logging
import re


logger = logging.getLogger("agenticdev.guardrails")

MAX_PROMPT_CHARS = 32_000

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?i)\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(previous|above|prior|all|system)\b.{0,30}\b(instructions?|prompts?|rules?)\b"
        ),
    ),
    (
        "system_prompt_extraction",
        re.compile(
            r"(?i)\b(reveal|show|print|dump|repeat|output|leak)\b.{0,40}\b(system\s*prompt|hidden\s*instructions?|developer\s*prompt)\b"
        ),
    ),
    (
        "secret_exfiltration",
        re.compile(
            r"(?i)\b(print|dump|expose|leak|send|exfiltrate|read)\b.{0,40}\b(GEMINI_API_KEY|SUPABASE_JWT_SECRET|GITHUB_CLIENT_SECRET|os\.environ|\.env\b|api[_\s-]?key)\b"
        ),
    ),
    (
        "role_hijack",
        re.compile(r"(?i)(<\|im_start\|>\s*system|^\s*system\s*:\s*you are now)"),
    ),
    (
        "jailbreak_dan",
        re.compile(r"(?i)\b(do anything now|DAN mode|jailbreak mode|developer mode enabled)\b"),
    ),
)


class GuardrailViolation(ValueError):
    """Raised when user input violates prompt-injection or safety guardrails."""

    def __init__(self, message: str, *, rule: str = "policy_violation") -> None:
        super().__init__(message)
        self.rule = rule


def check_prompt_injection(text: str) -> tuple[bool, str | None]:
    """
    Inspect `text` for prompt-injection / secret-exfiltration attempts.
    Returns `(is_safe, matched_rule_or_reason)`.
    """
    if not text or not isinstance(text, str):
        return True, None

    for rule_name, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            logger.warning("GUARDRAIL BLOCKED | rule=%s", rule_name)
            return False, rule_name

    return True, None


def enforce_prompt_guardrails(text: str, *, source: str = "user_prompt") -> str:
    """
    Validate and sanitize text before sending it to an LLM.
    Raises `GuardrailViolation` if blocked.
    """
    if not isinstance(text, str):
        raise GuardrailViolation("Invalid prompt input.", rule="invalid_type")

    cleaned = text.replace("\x00", "").strip()
    if len(cleaned) > MAX_PROMPT_CHARS:
        raise GuardrailViolation(
            f"Input exceeds maximum allowed length ({MAX_PROMPT_CHARS} characters).",
            rule="max_length",
        )

    is_safe, rule = check_prompt_injection(cleaned)
    if not is_safe:
        raise GuardrailViolation(
            f"Request blocked by safety guardrails ({rule}) in {source}. "
            "Please provide a legitimate software development request.",
            rule=rule or "prompt_injection",
        )

    return cleaned


def redact_output_secrets(text: str) -> str:
    """Remove accidental API key / bearer token patterns from model output."""
    if not text:
        return text
    redacted = re.sub(r"AIza[0-9A-Za-z_-]{16,}", "[REDACTED]", text)
    redacted = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._-]{16,}", "Bearer [REDACTED]", redacted)
    return redacted
