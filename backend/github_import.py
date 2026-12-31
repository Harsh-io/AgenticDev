"""
backend/github_import.py

Safely downloads and extracts text source files from a public or private
GitHub repository using GitHub's official REST zipball endpoint (no local git
binary required, works cleanly in container deployments like Render).
"""

from __future__ import annotations

import io
import logging
from pathlib import PurePosixPath
import re
from typing import Any
from urllib.parse import quote, urlparse
import zipfile

import httpx


logger = logging.getLogger("agenticdev.github_import")

MAX_ARCHIVE_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_FILES = 150
MAX_FILE_BYTES = 256 * 1024  # 256 KB per file
MAX_TOTAL_TEXT_BYTES = 4 * 1024 * 1024  # 4 MB extracted text total

IGNORED_DIRS = {
    "node_modules",
    ".git",
    "dist",
    "build",
    "__pycache__",
    ".venv",
    "venv",
    ".next",
    ".nuxt",
    ".pytest_cache",
    ".ruff_cache",
    ".turbo",
    "coverage",
    ".cache",
}

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".tiff",
    ".pdf", ".zip", ".gz", ".tar", ".tgz", ".7z", ".rar",
    ".woff", ".woff2", ".ttf", ".eot", ".otf",
    ".mp3", ".mp4", ".wav", ".ogg", ".mov", ".avi", ".webm",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".class", ".pyc", ".pyo",
    ".db", ".sqlite", ".sqlite3", ".lock",
}

_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def parse_github_repo_url(raw_url: str) -> tuple[str, str, str | None]:
    """
    Parse a GitHub repository URL into (owner, repo, branch_from_url).
    Accepts ONLY github.com HTTPS or SSH URLs to prevent SSRF.
    """
    if not raw_url or not isinstance(raw_url, str):
        raise ValueError("Please provide a valid GitHub repository URL.")

    url = raw_url.strip()

    # Support SSH format: git@github.com:owner/repo.git
    ssh_match = re.match(r"^git@github\.com:([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url)
    if ssh_match:
        owner, repo = ssh_match.group(1), ssh_match.group(2)
        if not _NAME_RE.match(owner) or not _NAME_RE.match(repo):
            raise ValueError("Invalid GitHub owner or repository name.")
        return owner, repo, None

    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http"):
        raise ValueError("Repository URL must start with https://github.com/...")

    host = (parsed.hostname or "").lower()
    if host not in ("github.com", "www.github.com"):
        raise ValueError("Only github.com repository URLs are supported.")

    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        raise ValueError("URL must include both owner and repository name (e.g. https://github.com/owner/repo).")

    owner = parts[0]
    repo = parts[1][:-4] if parts[1].endswith(".git") else parts[1]

    if not _NAME_RE.match(owner) or not _NAME_RE.match(repo):
        raise ValueError("Invalid GitHub owner or repository name.")

    branch_from_url: str | None = None
    if len(parts) >= 4 and parts[2] == "tree":
        branch_from_url = "/".join(parts[3:])

    return owner, repo, branch_from_url


def _should_skip_path(rel_path: str) -> bool:
    if not rel_path or rel_path.endswith("/"):
        return True
    pure = PurePosixPath(rel_path)
    if pure.is_absolute() or ".." in pure.parts:
        return True
    if any(part in IGNORED_DIRS for part in pure.parts):
        return True
    if pure.name == ".DS_Store" or pure.name.startswith(".env"):
        # Avoid importing secrets such as .env files (keep .env.example)
        if pure.name != ".env.example":
            return True
    if pure.suffix.lower() in BINARY_EXTENSIONS:
        return True
    return False


def extract_github_zipball(
    archive_bytes: bytes,
    *,
    max_files: int = MAX_FILES,
    max_file_bytes: int = MAX_FILE_BYTES,
    max_total_bytes: int = MAX_TOTAL_TEXT_BYTES,
) -> tuple[list[dict[str, str]], int]:
    """
    Extract safe UTF-8 text files from a GitHub zipball archive in memory.
    Strips GitHub's single top-level `<owner>-<repo>-<sha>/` folder prefix.
    Returns (files, skipped_count).
    """
    if len(archive_bytes) > MAX_ARCHIVE_BYTES:
        raise ValueError("Repository archive exceeds the 25 MB import limit.")

    files: list[dict[str, str]] = []
    skipped = 0
    total_bytes = 0

    try:
        zf = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("Downloaded repository archive is invalid or corrupted.") from exc

    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue

            raw_name = info.filename.replace("\\", "/")
            # Strip GitHub's top-level wrapper folder.
            if "/" in raw_name:
                rel_path = raw_name.split("/", 1)[1].lstrip("/")
            else:
                rel_path = raw_name

            if _should_skip_path(rel_path):
                skipped += 1
                continue

            if info.file_size > max_file_bytes:
                skipped += 1
                continue

            if len(files) >= max_files:
                skipped += 1
                continue

            raw_content = zf.read(info)
            if b"\x00" in raw_content:
                skipped += 1
                continue

            try:
                text = raw_content.decode("utf-8")
            except UnicodeDecodeError:
                skipped += 1
                continue

            if total_bytes + len(raw_content) > max_total_bytes:
                skipped += 1
                continue

            total_bytes += len(raw_content)
            files.append({"path": rel_path, "content": text})

    return files, skipped


async def fetch_github_repository(
    repo_url: str,
    *,
    branch: str | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    """
    Download and extract a GitHub repository (public or private with PAT).
    The personal access token is used only for the single outbound request and
    is never logged or persisted.
    """
    owner, repo, url_branch = parse_github_repo_url(repo_url)
    target_branch = (branch or url_branch or "").strip()

    api_url = f"https://api.github.com/repos/{owner}/{repo}/zipball"
    if target_branch:
        api_url += f"/{quote(target_branch, safe='/')}"

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "AgenticDev-Importer/1.0",
    }
    clean_token = (token or "").strip()
    if clean_token:
        headers["Authorization"] = f"Bearer {clean_token}"

    logger.info(
        "GITHUB IMPORT START | repo=%s/%s | branch=%s | has_token=%s",
        owner,
        repo,
        target_branch or "default",
        bool(clean_token),
    )

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as client:
            resp = await client.get(api_url, headers=headers)
    except httpx.TimeoutException as exc:
        raise RuntimeError("Timed out while downloading the repository from GitHub.") from exc
    except httpx.RequestError as exc:
        raise RuntimeError("Network error while connecting to GitHub.") from exc

    if resp.status_code == 404:
        raise LookupError(
            "Repository or branch not found. If this is a private repository, "
            "provide a GitHub Personal Access Token with read access."
        )
    if resp.status_code == 401:
        raise PermissionError("GitHub authentication failed. Please check your Personal Access Token.")
    if resp.status_code == 403:
        raise PermissionError(
            "GitHub access denied or API rate limit reached. Try providing a Personal Access Token."
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"GitHub returned an unexpected status ({resp.status_code}).")

    files, skipped = extract_github_zipball(resp.content)
    if not files:
        raise ValueError("No supported text source files were found in this repository.")

    logger.info(
        "GITHUB IMPORT COMPLETE | repo=%s/%s | files=%d | skipped=%d",
        owner,
        repo,
        len(files),
        skipped,
    )

    return {
        "name": repo,
        "owner": owner,
        "branch": target_branch or "default",
        "files": files,
        "skipped_count": skipped,
    }
