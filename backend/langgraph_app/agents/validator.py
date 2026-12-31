"""
langgraph_app/agents/validator.py

Performs real static validation on generated project files and returns a
structured validation report with explicit status semantics:
  - PASSED:  Validation executed, all checks completed, zero errors.
  - FAILED:  Validation executed and detected one or more errors.
  - SKIPPED: Validation could not run (empty files, missing dependency, unsupported types).
  - ERROR:   An unexpected internal error or timeout prevented completion.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
import importlib.util
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

from observability.langsmith import trace_agent


logger = logging.getLogger("agenticdev.langgraph.validator")

STATUS_PASSED = "PASSED"
STATUS_FAILED = "FAILED"
STATUS_SKIPPED = "SKIPPED"
STATUS_ERROR = "ERROR"
VALID_STATUSES = {STATUS_PASSED, STATUS_FAILED, STATUS_SKIPPED, STATUS_ERROR}

_SUPPORTED_STATIC_EXTENSIONS = {
    ".py",
    ".json",
    ".html",
    ".htm",
    ".css",
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
    ".ts",
    ".tsx",
    ".yml",
    ".yaml",
    ".md",
    ".txt",
}

_DEFAULT_TIMEOUT_SECONDS = 15.0


def _make_validation_result(
    *,
    status: str,
    validated_files: list[str] | None = None,
    errors: list[str] | None = None,
    warnings: list[str] | None = None,
    reason: str | None = None,
    stdout: str = "",
    stderr: str = "",
    exit_code: int | None = None,
    duration_ms: float | None = None,
) -> dict[str, Any]:
    normalized_status = status if status in VALID_STATUSES else STATUS_ERROR
    return {
        "status": normalized_status,
        "passed": normalized_status == STATUS_PASSED,
        "validated_files": validated_files or [],
        "errors": errors or [],
        "warnings": warnings or [],
        "reason": reason,
        "stdout": stdout,
        "stderr": stderr,
        "exit_code": exit_code,
        "duration_ms": duration_ms,
    }


def _safe_resolve_under(base_dir: Path, rel_path: str) -> Path:
    """Resolves rel_path inside base_dir, rejecting path traversal outside base_dir."""
    cleaned = rel_path.replace("\\", "/").lstrip("/")
    if not cleaned:
        raise ValueError("Empty file path in generated files.")
    base_resolved = base_dir.resolve()
    target = (base_resolved / cleaned).resolve()
    if target != base_resolved and base_resolved not in target.parents:
        raise ValueError(f"Unsafe file path outside workspace: {rel_path}")
    return target


def _run_subprocess(
    cmd: list[str],
    *,
    cwd: Path,
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    """Runs a static validation subprocess capturing stdout, stderr, and exit code."""
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _format_subprocess_error(rel_path: str, proc: subprocess.CompletedProcess[str]) -> str:
    detail = (proc.stderr or proc.stdout or "").strip()
    if detail:
        last_lines = " | ".join(line.strip() for line in detail.splitlines()[-3:] if line.strip())
        return f"Validation error in {rel_path} (exit code {proc.returncode}): {last_lines}"
    return f"Validation failed for {rel_path} (exit code {proc.returncode})"


def _validate_css_braces(rel_path: str, content: str) -> str | None:
    """Checks for balanced curly braces in CSS outside comments and quoted strings."""
    depth = 0
    in_comment = False
    in_string: str | None = None
    escaped = False
    i = 0
    n = len(content)

    while i < n:
        ch = content[i]
        nxt = content[i + 1] if i + 1 < n else ""

        if in_comment:
            if ch == "*" and nxt == "/":
                in_comment = False
                i += 2
                continue
            i += 1
            continue

        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_string:
                in_string = None
            i += 1
            continue

        if ch == "/" and nxt == "*":
            in_comment = True
            i += 2
            continue
        if ch in ('"', "'"):
            in_string = ch
            i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return f"CSS syntax error in {rel_path}: unexpected closing '}}'."
        i += 1

    if depth != 0:
        return f"CSS syntax error in {rel_path}: unclosed '{{' block."
    return None


def _validate_code_delimiters(rel_path: str, content: str) -> str | None:
    """
    Lightweight static syntax check for JS/JSX/TS/TSX files: verifies balanced
    curly braces, parentheses, and square brackets outside strings and comments.
    """
    if not content.strip():
        return f"Source file {rel_path} is empty."

    pairs = {")": "(", "}": "{", "]": "["}
    openers = set(pairs.values())
    stack: list[str] = []

    in_line_comment = False
    in_block_comment = False
    in_string: str | None = None
    escaped = False
    i = 0
    n = len(content)

    while i < n:
        ch = content[i]
        nxt = content[i + 1] if i + 1 < n else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue

        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_string:
                in_string = None
            i += 1
            continue

        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch in ('"', "'", "`"):
            in_string = ch
            i += 1
            continue

        if ch in openers:
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack[-1] != pairs[ch]:
                return f"Syntax error in {rel_path}: unmatched closing '{ch}'."
            stack.pop()
        i += 1

    if stack:
        return f"Syntax error in {rel_path}: unclosed '{stack[-1]}'."
    return None


def _validate_cross_file_dom_ids(
    html_contents: dict[str, str],
    js_contents: dict[str, str],
) -> list[str]:
    """
    Verify that static `document.getElementById("...")` and
    `document.querySelector("#...")` references in JS exist in HTML
    (or are created dynamically inside JS). Returns error messages for
    missing IDs so the auto-fix loop can repair broken wiring.
    """
    if not html_contents or not js_contents:
        return []

    defined_ids: set[str] = set()
    for content in html_contents.values():
        defined_ids.update(re.findall(r"""\bid\s*=\s*["']([A-Za-z0-9_-]+)["']""", content))

    # Also treat IDs dynamically assigned inside JS template strings / DOM calls as defined.
    for content in js_contents.values():
        defined_ids.update(re.findall(r"""\bid\s*=\s*["']([A-Za-z0-9_-]+)["']""", content))
        defined_ids.update(re.findall(r"""\.id\s*=\s*["']([A-Za-z0-9_-]+)["']""", content))
        defined_ids.update(
            re.findall(r"""setAttribute\(\s*["']id["']\s*,\s*["']([A-Za-z0-9_-]+)["']""", content)
        )

    errors: list[str] = []
    for js_path, content in js_contents.items():
        refs: set[str] = set()
        refs.update(re.findall(r"""getElementById\(\s*["']([A-Za-z0-9_-]+)["']\s*\)""", content))
        refs.update(
            re.findall(
                r"""querySelector\(\s*["']#([A-Za-z0-9_-]+)["']\s*\)""",
                content,
            )
        )
        missing = sorted(r for r in refs if r not in defined_ids)
        for missing_id in missing:
            errors.append(
                f"Broken DOM reference in {js_path}: element id '{missing_id}' "
                "was not found in any HTML file."
            )
    return errors


def _has_eslint_config(base_dir: Path) -> bool:
    candidates = (
        "eslint.config.js",
        "eslint.config.mjs",
        "eslint.config.cjs",
        ".eslintrc",
        ".eslintrc.js",
        ".eslintrc.cjs",
        ".eslintrc.json",
        ".eslintrc.yml",
        ".eslintrc.yaml",
    )
    return any((base_dir / name).exists() for name in candidates)


def _validate_html_references(
    rel_path: str,
    content: str,
    known_paths: set[str],
    base_dir: Path,
) -> list[str]:
    """Checks that local <script src> and <link href> references exist."""
    warnings: list[str] = []
    if not content.strip():
        return [f"HTML file {rel_path} is empty."]

    refs = re.findall(
        r"""<(?:script|link)\b[^>]*?\b(?:src|href)\s*=\s*["']([^"']+)["']""",
        content,
        flags=re.IGNORECASE,
    )
    rel_parent = Path(rel_path).parent
    for ref in refs:
        if re.match(r"^(?:https?:|//|data:|mailto:|#)", ref, flags=re.IGNORECASE):
            continue
        clean_ref = ref.split("?", 1)[0].split("#", 1)[0].lstrip("/")
        if not clean_ref:
            continue
        candidate = (rel_parent / clean_ref).as_posix()
        normalized = os.path.normpath(candidate).replace("\\", "/")
        if normalized not in known_paths and clean_ref not in known_paths:
            disk_candidate = (base_dir / normalized)
            if not disk_candidate.exists():
                warnings.append(
                    f"HTML file {rel_path} references '{ref}', which was not found in generated files."
                )
    return warnings


def validate_generated_files(
    coding_result: dict[str, Any] | None,
    *,
    workspace_dir: str | None = None,
    timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
    python_executable: str | None = None,
    required_modules: Sequence[str] | None = None,
) -> dict[str, Any]:
    """
    Executes static validation synchronously on generated files and returns a
    structured result with explicit PASSED / FAILED / SKIPPED / ERROR status.
    """
    start_time = time.perf_counter()

    if coding_result is None or not isinstance(coding_result, dict):
        return _make_validation_result(
            status=STATUS_ERROR,
            errors=["Invalid coding_result payload: expected dict."],
            reason="Invalid coding_result payload.",
        )

    files = coding_result.get("files")
    if not isinstance(files, list) or len(files) == 0:
        return _make_validation_result(
            status=STATUS_SKIPPED,
            reason="No generated files to validate.",
        )

    if required_modules:
        for mod_name in required_modules:
            if importlib.util.find_spec(mod_name) is None:
                return _make_validation_result(
                    status=STATUS_SKIPPED,
                    reason=f"Required validation dependency is missing: {mod_name}",
                )

    py_exec = python_executable or sys.executable
    node_exec = shutil.which("node")
    tsc_exec = shutil.which("tsc")
    eslint_exec = shutil.which("eslint")

    validated_files: list[str] = []
    errors: list[str] = []
    warnings: list[str] = []
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    last_exit_code: int | None = 0
    unsupported_files: list[str] = []
    html_contents: dict[str, str] = {}
    js_contents: dict[str, str] = {}

    temp_ctx: tempfile.TemporaryDirectory[str] | None = None
    try:
        if workspace_dir is not None:
            base_dir = Path(workspace_dir).resolve()
        else:
            temp_ctx = tempfile.TemporaryDirectory(prefix="agenticdev_val_")
            base_dir = Path(temp_ctx.name).resolve()

        resolved_entries: list[tuple[str, Path]] = []
        known_paths: set[str] = set()

        for entry in files:
            if not isinstance(entry, dict) or not entry.get("path"):
                return _make_validation_result(
                    status=STATUS_ERROR,
                    errors=["Malformed generated file entry without a valid 'path'."],
                    reason="Malformed generated file entry.",
                )

            rel_path = str(entry["path"]).strip().replace("\\", "/").lstrip("/")
            known_paths.add(rel_path)
            target_path = _safe_resolve_under(base_dir, rel_path)

            if "content" in entry and entry["content"] is not None:
                if workspace_dir is None:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target_path.write_text(str(entry["content"]), encoding="utf-8")
            elif not target_path.exists() or not target_path.is_file():
                return _make_validation_result(
                    status=STATUS_ERROR,
                    errors=[f"Generated file not found: {rel_path}"],
                    reason=f"Generated file does not exist: {rel_path}",
                )

            if not target_path.exists() or not target_path.is_file():
                return _make_validation_result(
                    status=STATUS_ERROR,
                    errors=[f"Generated file not found: {rel_path}"],
                    reason=f"Generated file does not exist: {rel_path}",
                )

            resolved_entries.append((rel_path, target_path))

        for rel_path, target_path in resolved_entries:
            ext = target_path.suffix.lower()
            if ext not in _SUPPORTED_STATIC_EXTENSIONS:
                unsupported_files.append(rel_path)
                continue

            logger.info("[Validator] Validating: %s", rel_path)
            content = target_path.read_text(encoding="utf-8")

            if ext == ".py":
                try:
                    proc = _run_subprocess(
                        [py_exec, "-m", "py_compile", str(target_path)],
                        cwd=base_dir,
                        timeout=timeout_seconds,
                    )
                except FileNotFoundError:
                    return _make_validation_result(
                        status=STATUS_SKIPPED,
                        validated_files=validated_files,
                        reason=f"Required Python validator executable not found: {py_exec}",
                    )
                except subprocess.TimeoutExpired as exc:
                    err_msg = f"Validation timed out for {rel_path} after {timeout_seconds}s"
                    return _make_validation_result(
                        status=STATUS_ERROR,
                        validated_files=validated_files,
                        errors=[err_msg],
                        reason=err_msg,
                        stdout=str(exc.stdout or ""),
                        stderr=str(exc.stderr or ""),
                    )

                if proc.stdout:
                    stdout_parts.append(proc.stdout.strip())
                if proc.stderr:
                    stderr_parts.append(proc.stderr.strip())
                last_exit_code = proc.returncode
                if proc.returncode != 0:
                    errors.append(_format_subprocess_error(rel_path, proc))

            elif ext == ".json":
                try:
                    parsed = json.loads(content)
                except json.JSONDecodeError as exc:
                    errors.append(
                        f"JSONDecodeError in {rel_path} (line {exc.lineno}, col {exc.colno}): {exc.msg}"
                    )
                else:
                    if rel_path.endswith("package.json") and isinstance(parsed, dict):
                        if "scripts" not in parsed:
                            warnings.append(f"{rel_path} does not define a 'scripts' section.")

            elif ext in (".html", ".htm"):
                html_contents[rel_path] = content
                html_warnings = _validate_html_references(rel_path, content, known_paths, base_dir)
                if not content.strip():
                    errors.append(f"HTML file {rel_path} is empty.")
                else:
                    warnings.extend(html_warnings)

            elif ext == ".css":
                css_err = _validate_css_braces(rel_path, content)
                if css_err:
                    errors.append(css_err)

            elif ext in (".js", ".mjs", ".cjs"):
                js_contents[rel_path] = content
                if node_exec:
                    try:
                        proc = _run_subprocess(
                            [node_exec, "--check", str(target_path)],
                            cwd=base_dir,
                            timeout=timeout_seconds,
                        )
                    except FileNotFoundError:
                        warnings.append(f"Node executable unavailable; skipped JS syntax check for {rel_path}.")
                    except subprocess.TimeoutExpired as exc:
                        err_msg = f"Validation timed out for {rel_path} after {timeout_seconds}s"
                        return _make_validation_result(
                            status=STATUS_ERROR,
                            validated_files=validated_files,
                            errors=[err_msg],
                            reason=err_msg,
                            stdout=str(exc.stdout or ""),
                            stderr=str(exc.stderr or ""),
                        )
                    else:
                        if proc.stdout:
                            stdout_parts.append(proc.stdout.strip())
                        if proc.stderr:
                            stderr_parts.append(proc.stderr.strip())
                        last_exit_code = proc.returncode
                        if proc.returncode != 0:
                            errors.append(_format_subprocess_error(rel_path, proc))
                elif not content.strip():
                    warnings.append(f"JavaScript file {rel_path} is empty.")

            elif ext in (".ts", ".tsx", ".jsx"):
                if not content.strip():
                    errors.append(f"Source file {rel_path} is empty.")
                else:
                    delim_err = _validate_code_delimiters(rel_path, content)
                    if delim_err:
                        errors.append(delim_err)

                    if ext in (".ts", ".tsx") and tsc_exec and not delim_err:
                        try:
                            tsc_cmd = (
                                [tsc_exec, "--noEmit", "--skipLibCheck"]
                                if (base_dir / "tsconfig.json").exists()
                                else [
                                    tsc_exec,
                                    "--noEmit",
                                    "--skipLibCheck",
                                    "--jsx",
                                    "react-jsx",
                                    str(target_path),
                                ]
                            )
                            proc = _run_subprocess(
                                tsc_cmd,
                                cwd=base_dir,
                                timeout=timeout_seconds,
                            )
                        except FileNotFoundError:
                            warnings.append(
                                f"TypeScript compiler (tsc) unavailable; ran delimiter check only for {rel_path}."
                            )
                        except subprocess.TimeoutExpired as exc:
                            err_msg = f"Validation timed out for {rel_path} after {timeout_seconds}s"
                            return _make_validation_result(
                                status=STATUS_ERROR,
                                validated_files=validated_files,
                                errors=[err_msg],
                                reason=err_msg,
                                stdout=str(exc.stdout or ""),
                                stderr=str(exc.stderr or ""),
                            )
                        else:
                            if proc.stdout:
                                stdout_parts.append(proc.stdout.strip())
                            if proc.stderr:
                                stderr_parts.append(proc.stderr.strip())
                            last_exit_code = proc.returncode
                            if proc.returncode != 0:
                                errors.append(_format_subprocess_error(rel_path, proc))
                    elif ext in (".ts", ".tsx") and not tsc_exec:
                        warnings.append(
                            f"TypeScript compiler (tsc) unavailable; ran static delimiter check for {rel_path}."
                        )
                    elif ext == ".jsx" and not eslint_exec:
                        warnings.append(
                            f"ESLint unavailable; ran static delimiter check for {rel_path}."
                        )

                    if eslint_exec and _has_eslint_config(base_dir) and not delim_err:
                        try:
                            proc = _run_subprocess(
                                [eslint_exec, "--no-color", str(target_path)],
                                cwd=base_dir,
                                timeout=timeout_seconds,
                            )
                        except FileNotFoundError:
                            warnings.append(f"ESLint unavailable; skipped lint check for {rel_path}.")
                        except subprocess.TimeoutExpired as exc:
                            err_msg = f"Validation timed out for {rel_path} after {timeout_seconds}s"
                            return _make_validation_result(
                                status=STATUS_ERROR,
                                validated_files=validated_files,
                                errors=[err_msg],
                                reason=err_msg,
                                stdout=str(exc.stdout or ""),
                                stderr=str(exc.stderr or ""),
                            )
                        else:
                            if proc.stdout:
                                stdout_parts.append(proc.stdout.strip())
                            if proc.stderr:
                                stderr_parts.append(proc.stderr.strip())
                            if proc.returncode != 0:
                                errors.append(_format_subprocess_error(rel_path, proc))

            elif ext in (".yml", ".yaml"):
                try:
                    import yaml
                except ImportError:
                    warnings.append(f"PyYAML unavailable; skipped YAML parsing for {rel_path}.")
                else:
                    try:
                        yaml.safe_load(content)
                    except yaml.YAMLError as exc:
                        errors.append(f"YAMLError in {rel_path}: {exc}")

            validated_files.append(rel_path)

        if unsupported_files:
            warnings.append(
                f"Skipped unsupported file types for static check: {', '.join(unsupported_files)}"
            )

        dom_errors = _validate_cross_file_dom_ids(html_contents, js_contents)
        if dom_errors:
            errors.extend(dom_errors)

        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        stdout_text = "\n".join(p for p in stdout_parts if p)
        stderr_text = "\n".join(p for p in stderr_parts if p)

        if errors:
            return _make_validation_result(
                status=STATUS_FAILED,
                validated_files=validated_files,
                errors=errors,
                warnings=warnings,
                reason=errors[0],
                stdout=stdout_text,
                stderr=stderr_text,
                exit_code=last_exit_code if last_exit_code != 0 else 1,
                duration_ms=duration_ms,
            )

        if not validated_files:
            return _make_validation_result(
                status=STATUS_SKIPPED,
                validated_files=[],
                warnings=warnings,
                reason="No supported file types found to validate.",
                stdout=stdout_text,
                stderr=stderr_text,
                duration_ms=duration_ms,
            )

        return _make_validation_result(
            status=STATUS_PASSED,
            validated_files=validated_files,
            errors=[],
            warnings=warnings,
            stdout=stdout_text,
            stderr=stderr_text,
            exit_code=0,
            duration_ms=duration_ms,
        )

    except Exception as exc:
        logger.exception("[Validator] Unexpected validation error: %s", exc)
        return _make_validation_result(
            status=STATUS_ERROR,
            validated_files=validated_files,
            errors=[f"{type(exc).__name__}: {exc}"],
            warnings=warnings,
            reason=f"{type(exc).__name__}: {exc}",
            duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
        )
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


@trace_agent(name="agent.validator", run_type="tool", tags=["agent", "validator"])
async def run_validator(
    coding_result: dict,
    prompt: str = "",
    project_context: str = "",
    *,
    plan: str = "",
    workspace_dir: str | None = None,
    timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
    python_executable: str | None = None,
    required_modules: Sequence[str] | None = None,
) -> dict[str, Any]:
    """
    Runs static validation on generated files and returns a structured result dict
    with explicit status (`PASSED`, `FAILED`, `SKIPPED`, or `ERROR`).
    """
    _ = (prompt, project_context, plan)
    return await asyncio.to_thread(
        validate_generated_files,
        coding_result,
        workspace_dir=workspace_dir,
        timeout_seconds=timeout_seconds,
        python_executable=python_executable,
        required_modules=required_modules,
    )
