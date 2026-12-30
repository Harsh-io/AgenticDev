"""
tests/test_validator.py

Unit tests for static validation execution, explicit status handling
(PASSED, FAILED, SKIPPED, ERROR), LangGraph validator_node state propagation,
and prevention of false-positive validation success messages.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from langgraph_app.agents.validator import (
    STATUS_ERROR,
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_SKIPPED,
    run_validator,
    validate_generated_files,
)
from langgraph_app.workflow.graph import validator_node


def test_valid_python_file_passes():
    coding_result = {
        "summary": "Valid python script",
        "files": [
            {
                "path": "app.py",
                "content": "def greet(name: str) -> str:\n    return f'Hello, {name}'\n",
            }
        ],
    }
    result = validate_generated_files(coding_result)
    assert result["status"] == STATUS_PASSED
    assert result["passed"] is True
    assert result["validated_files"] == ["app.py"]
    assert result["errors"] == []
    assert result["exit_code"] == 0


def test_python_file_with_syntax_error_fails():
    coding_result = {
        "summary": "Broken python script",
        "files": [
            {
                "path": "broken.py",
                "content": "def broken(:\n    return 1\n",
            }
        ],
    }
    result = validate_generated_files(coding_result)
    assert result["status"] == STATUS_FAILED
    assert result["passed"] is False
    assert result["exit_code"] != 0
    assert len(result["errors"]) >= 1
    assert "broken.py" in result["errors"][0]


def test_missing_generated_file_returns_error(tmp_path: Path):
    coding_result = {
        "summary": "Missing file on disk",
        "files": [
            {"path": "does_not_exist.py"},
        ],
    }
    result = validate_generated_files(coding_result, workspace_dir=str(tmp_path))
    assert result["status"] == STATUS_ERROR
    assert result["passed"] is False
    assert result["reason"]
    assert "does_not_exist.py" in result["errors"][0]


def test_missing_validation_dependency_returns_skipped():
    coding_result = {
        "summary": "Valid python script",
        "files": [{"path": "app.py", "content": "x = 1\n"}],
    }

    res_mod = validate_generated_files(
        coding_result,
        required_modules=["nonexistent_validator_pkg_xyz_123"],
    )
    assert res_mod["status"] == STATUS_SKIPPED
    assert res_mod["passed"] is False
    assert "missing" in (res_mod["reason"] or "").lower()

    res_exe = validate_generated_files(
        coding_result,
        python_executable="nonexistent_python_binary_xyz_123",
    )
    assert res_exe["status"] == STATUS_SKIPPED
    assert res_exe["passed"] is False
    assert "not found" in (res_exe["reason"] or "").lower()


def test_subprocess_nonzero_exit_code_fails():
    coding_result = {
        "summary": "Subprocess failure",
        "files": [{"path": "main.py", "content": "x = 1\n"}],
    }
    fake_proc = subprocess.CompletedProcess(
        args=["python", "-m", "py_compile", "main.py"],
        returncode=2,
        stdout="",
        stderr="SyntaxError: invalid syntax in main.py",
    )
    with patch("langgraph_app.agents.validator._run_subprocess", return_value=fake_proc):
        result = validate_generated_files(coding_result)

    assert result["status"] == STATUS_FAILED
    assert result["passed"] is False
    assert result["exit_code"] == 2
    assert "SyntaxError" in result["errors"][0]


def test_subprocess_timeout_returns_error():
    coding_result = {
        "summary": "Timeout test",
        "files": [{"path": "slow.py", "content": "x = 1\n"}],
    }
    with patch(
        "langgraph_app.agents.validator._run_subprocess",
        side_effect=subprocess.TimeoutExpired(cmd=["python"], timeout=1.0),
    ):
        result = validate_generated_files(coding_result, timeout_seconds=1.0)

    assert result["status"] == STATUS_ERROR
    assert result["passed"] is False
    assert "timed out" in (result["reason"] or "").lower()


def test_unexpected_validator_exception_returns_error():
    async def _run():
        queue = asyncio.Queue()
        state = {
            "prompt": "Build app",
            "project_context": "",
            "plan": "1. Create app.py",
            "coding_result": {"files": [{"path": "app.py", "content": "x = 1\n"}]},
            "run_id": "run_err_1",
            "event_queue": queue,
        }
        with patch(
            "langgraph_app.workflow.graph.run_validator",
            side_effect=RuntimeError("boom inside validator"),
        ):
            out = await validator_node(state)

        assert out["validation_result"]["status"] == STATUS_ERROR
        assert out["validation_result"]["passed"] is False
        assert "RuntimeError: boom inside validator" in out["validation_result"]["errors"][0]

        events = []
        while not queue.empty():
            events.append(await queue.get())

        val_events = [e for e in events if e.get("type") == "validation"]
        assert len(val_events) == 1
        assert val_events[0]["data"]["status"] == STATUS_ERROR
        assert val_events[0]["data"]["passed"] is False
        assert "passed" not in val_events[0]["message"].lower()

    asyncio.run(_run())


def test_validator_returns_none_never_passed():
    async def _run():
        queue = asyncio.Queue()
        state = {
            "prompt": "Build app",
            "project_context": "",
            "plan": "1. Create app.py",
            "coding_result": {"files": [{"path": "app.py", "content": "x = 1\n"}]},
            "run_id": "run_none_1",
            "event_queue": queue,
        }
        with patch("langgraph_app.workflow.graph.run_validator", return_value=None):
            out = await validator_node(state)

        assert out["validation_result"]["status"] == STATUS_ERROR
        assert out["validation_result"]["passed"] is False

        events = []
        while not queue.empty():
            events.append(await queue.get())
        val_events = [e for e in events if e.get("type") == "validation"]
        assert val_events[0]["data"]["passed"] is False
        assert val_events[0]["data"]["status"] == STATUS_ERROR

    asyncio.run(_run())


def test_empty_generated_files_list_returns_skipped(caplog):
    async def _run():
        queue = asyncio.Queue()
        state = {
            "prompt": "Build app",
            "project_context": "",
            "plan": "",
            "coding_result": {"summary": "Nothing", "files": []},
            "run_id": "run_empty_1",
            "event_queue": queue,
        }
        out = await validator_node(state)
        assert out["validation_result"]["status"] == STATUS_SKIPPED
        assert out["validation_result"]["passed"] is False

        events = []
        while not queue.empty():
            events.append(await queue.get())
        val_events = [e for e in events if e.get("type") == "validation"]
        assert val_events[0]["status"] == "skipped"
        assert val_events[0]["data"]["status"] == STATUS_SKIPPED
        assert val_events[0]["data"]["passed"] is False
        assert "passed" not in val_events[0]["message"].lower()

    with caplog.at_level(logging.INFO, logger="agenticdev.langgraph.workflow"):
        asyncio.run(_run())
    assert "[Validator] Status: SKIPPED" in caplog.text
    assert "Validation passed." not in caplog.text


def test_validator_node_accepts_plan_kwarg_and_validates_web_files(caplog):
    async def _run():
        queue = asyncio.Queue()
        state = {
            "prompt": "Create tiny html counter",
            "project_context": "",
            "plan": "Create index.html, style.css, and package.json",
            "coding_result": {
                "summary": "Counter app",
                "files": [
                    {
                        "path": "index.html",
                        "content": "<!DOCTYPE html><html><body><h1>Counter</h1></body></html>",
                    },
                    {
                        "path": "style.css",
                        "content": "body { margin: 0; color: #fff; }",
                    },
                    {
                        "path": "package.json",
                        "content": '{"name": "counter", "scripts": {"dev": "vite"}}',
                    },
                ],
            },
            "run_id": "run_web_1",
            "event_queue": queue,
        }
        out = await validator_node(state)
        assert out["validation_result"]["status"] == STATUS_PASSED
        assert out["validation_result"]["passed"] is True
        assert set(out["validation_result"]["validated_files"]) == {
            "index.html",
            "style.css",
            "package.json",
        }

    with caplog.at_level(logging.INFO, logger="agenticdev.langgraph.workflow"):
        asyncio.run(_run())
    assert "[Validator] Status: PASSED" in caplog.text


def test_run_validator_invalid_json_fails():
    async def _run():
        result = await run_validator(
            coding_result={
                "files": [{"path": "package.json", "content": "{bad json"}]
            },
            prompt="test",
            plan="test plan",
        )
        assert result["status"] == STATUS_FAILED
        assert result["passed"] is False
        assert "JSONDecodeError" in result["errors"][0]

    asyncio.run(_run())
