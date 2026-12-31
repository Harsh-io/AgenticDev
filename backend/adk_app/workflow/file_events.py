# adk_app/workflow/file_events.py

import json
import logging
import re
from typing import Any


logger = logging.getLogger("agenticdev.file_events")


# ============================================================
# PUBLIC API
# ============================================================

def parse_coding_result(
    text: str,
) -> dict[str, Any] | None:
    """
    Parse the response returned by the Coding Agent.

    Expected response:

    {
        "summary": "Created a Todo application",
        "files": [
            {
                "path": "package.json",
                "content": "..."
            },
            {
                "path": "src/App.tsx",
                "content": "..."
            }
        ]
    }

    Supports:
        1. Raw JSON
        2. JSON inside ```json ... ```
        3. JSON embedded inside normal text
    """

    if not text:
        return None

    cleaned = text.strip()

    # ========================================================
    # 1. DIRECT JSON
    # ========================================================

    try:
        data = json.loads(cleaned)

        if isinstance(data, dict):
            result = _extract_files(data)

            if result is not None:
                logger.info(
                    "Coder JSON parsed successfully "
                    "from direct JSON response."
                )

                return result

    except json.JSONDecodeError:
        pass

    # ========================================================
    # 2. MARKDOWN JSON CODE BLOCK
    # ========================================================

    matches = re.findall(
        r"```(?:json)?\s*(\{.*?\})\s*```",
        cleaned,
        flags=re.DOTALL | re.IGNORECASE,
    )

    for match in matches:

        try:
            data = json.loads(match.strip())

            if isinstance(data, dict):
                result = _extract_files(data)

                if result is not None:
                    logger.info(
                        "Coder JSON parsed successfully "
                        "from markdown JSON block."
                    )

                    return result

        except json.JSONDecodeError:
            continue

    # ========================================================
    # 3. EMBEDDED JSON OBJECT
    # ========================================================

    json_text = _extract_balanced_json(cleaned)

    if json_text is not None:

        try:
            data = json.loads(json_text)

            if isinstance(data, dict):
                result = _extract_files(data)

                if result is not None:
                    logger.info(
                        "Coder JSON parsed successfully "
                        "from embedded JSON."
                    )

                    return result

        except json.JSONDecodeError as exc:

            logger.warning(
                "Embedded coder JSON could not be decoded: %s",
                exc,
            )

    # ========================================================
    # 4. PARSING FAILED
    # ========================================================

    logger.warning(
        "Could not parse coder JSON from response. "
        "Response preview: %s",
        cleaned[:1000],
    )

    return None


# ============================================================
# FILE EXTRACTION / VALIDATION
# ============================================================

def _extract_files(
    data: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Validate the structure of the coder response.
    """

    files = data.get("files")

    if not isinstance(files, list):
        return None

    valid_files: list[dict[str, str]] = []

    for file_data in files:

        if not isinstance(file_data, dict):
            continue

        path = file_data.get("path")
        content = file_data.get("content")

        # Both path and content are required.
        if path is None:
            continue

        if content is None:
            continue

        path = str(path).strip()

        if not path:
            continue

        valid_files.append(
            {
                "path": path,
                "content": str(content),
            }
        )

    # A successful coding response must contain
    # at least one valid file.
    if not valid_files:
        return None

    return {
        "summary": str(
            data.get(
                "summary",
                "Code generated successfully.",
            )
        ),
        "files": valid_files,
    }


# ============================================================
# BALANCED JSON EXTRACTION
# ============================================================

def _extract_balanced_json(
    text: str,
) -> str | None:
    """
    Extract the first balanced JSON object from text.

    This is safer than:

        text.find("{")
        text.rfind("}")

    because generated source code contains many
    curly braces.

    Example:

        Here is the result:

        {
            "summary": "...",
            "files": [...]
        }

        Hope this helps.

    The function extracts only the JSON object.
    """

    start = text.find("{")

    if start == -1:
        return None

    depth = 0
    in_string = False
    escaped = False

    for index in range(
        start,
        len(text),
    ):

        char = text[index]

        # ----------------------------------------------------
        # Inside JSON string
        # ----------------------------------------------------

        if in_string:

            if escaped:
                escaped = False
                continue

            if char == "\\":
                escaped = True
                continue

            if char == '"':
                in_string = False

            continue

        # ----------------------------------------------------
        # Start JSON string
        # ----------------------------------------------------

        if char == '"':
            in_string = True
            continue

        # ----------------------------------------------------
        # Track object nesting
        # ----------------------------------------------------

        if char == "{":

            depth += 1

        elif char == "}":

            depth -= 1

            if depth == 0:

                return text[
                    start : index + 1
                ]

    return None


# ============================================================
# INCREMENTAL STREAMING FILE EXTRACTOR
# ============================================================

class IncrementalFileExtractor:
    """
    Stateful parser for incrementally streamed Coder JSON responses.

    Feed text chunks via `feed(chunk)`. As soon as each complete file object
    inside `"files": [ { "path": "...", "content": "..." }, ... ]` closes,
    it is parsed, validated, deduplicated by path, and returned immediately.

    Safe against:
    - Partial JSON chunks split across arbitrary token boundaries
    - Escaped quotes, newlines, and curly braces inside source code strings
    - Markdown code fences surrounding the JSON
    - Truncated or interrupted streams (incomplete objects are ignored)
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._seen_paths: set[str] = set()
        self._in_files_array = False
        self._scan_pos = 0

    @property
    def full_text(self) -> str:
        return self._buffer

    def feed(self, chunk: str) -> list[dict[str, str]]:
        if not chunk:
            return []
        self._buffer += chunk
        return self._extract_ready_files()

    def _locate_files_array_start(self) -> bool:
        match = re.search(r'"files"\s*:\s*\[', self._buffer)
        if not match:
            return False
        self._scan_pos = match.end()
        self._in_files_array = True
        return True

    def _extract_ready_files(self) -> list[dict[str, str]]:
        if not self._in_files_array and not self._locate_files_array_start():
            return []

        ready: list[dict[str, str]] = []
        buf = self._buffer
        n = len(buf)
        pos = self._scan_pos

        while pos < n:
            ch = buf[pos]
            if ch in " \t\r\n,":
                pos += 1
                continue
            if ch == "]":
                # Reached end of the files array.
                self._scan_pos = pos + 1
                break
            if ch != "{":
                pos += 1
                continue

            # Scan for the matching closing '}' honoring JSON strings & escapes.
            obj_start = pos
            depth = 0
            in_string = False
            escaped = False
            closed_at: int | None = None

            for idx in range(obj_start, n):
                c = buf[idx]
                if in_string:
                    if escaped:
                        escaped = False
                    elif c == "\\":
                        escaped = True
                    elif c == '"':
                        in_string = False
                    continue

                if c == '"':
                    in_string = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        closed_at = idx
                        break

            if closed_at is None:
                # Object is still streaming — wait for more chunks.
                self._scan_pos = obj_start
                break

            raw_obj = buf[obj_start : closed_at + 1]
            pos = closed_at + 1
            self._scan_pos = pos

            try:
                parsed = json.loads(raw_obj)
            except json.JSONDecodeError:
                continue

            if not isinstance(parsed, dict):
                continue

            path = parsed.get("path")
            content = parsed.get("content")
            if path is None or content is None:
                continue

            clean_path = str(path).strip()
            if not clean_path or clean_path in self._seen_paths:
                continue

            self._seen_paths.add(clean_path)
            ready.append({"path": clean_path, "content": str(content)})

        return ready