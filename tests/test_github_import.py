import io
import os
import sys
import zipfile

from fastapi.testclient import TestClient
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from auth.security import AuthenticatedUser, get_current_user  # noqa: E402
from github_import import extract_github_zipball, parse_github_repo_url  # noqa: E402
from main import app  # noqa: E402


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_parse_github_repo_url_valid_formats():
    assert parse_github_repo_url("https://github.com/octocat/hello-world") == (
        "octocat",
        "hello-world",
        None,
    )
    assert parse_github_repo_url("https://github.com/octocat/hello-world.git") == (
        "octocat",
        "hello-world",
        None,
    )
    assert parse_github_repo_url("https://github.com/octocat/hello-world/tree/dev") == (
        "octocat",
        "hello-world",
        "dev",
    )
    assert parse_github_repo_url("git@github.com:octocat/hello-world.git") == (
        "octocat",
        "hello-world",
        None,
    )


def test_parse_github_repo_url_rejects_ssrf_and_invalid():
    for bad in (
        "https://evil.com/octocat/hello-world",
        "http://127.0.0.1:8000/secret",
        "https://github.com/only-owner",
        "ftp://github.com/octocat/hello-world",
        "",
    ):
        with pytest.raises(ValueError):
            parse_github_repo_url(bad)


def test_extract_github_zipball_filters_junk_secrets_and_binaries():
    archive = _make_zip(
        {
            "octocat-demo-abc123/index.html": b"<h1>Hi</h1>",
            "octocat-demo-abc123/src/app.js": b"console.log('ok');",
            "octocat-demo-abc123/node_modules/pkg/index.js": b"ignore me",
            "octocat-demo-abc123/.env": b"SECRET=123",
            "octocat-demo-abc123/.env.example": b"API_KEY=",
            "octocat-demo-abc123/logo.png": b"\x89PNG\r\n\x1a\n\x00\x00",
            "octocat-demo-abc123/../escape.txt": b"nope",
        }
    )

    files, skipped = extract_github_zipball(archive)
    paths = [f["path"] for f in files]
    assert paths == ["index.html", "src/app.js", ".env.example"]
    assert skipped == 4


def test_github_import_endpoint_requires_auth():
    client = TestClient(app)
    res = client.post(
        "/api/projects/import/github",
        json={"url": "https://github.com/octocat/hello-world"},
    )
    assert res.status_code == 401


def test_github_import_endpoint_rejects_non_github_url():
    client = TestClient(app)
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id="user-test",
        email="tester@example.com",
    )
    try:
        res = client.post(
            "/api/projects/import/github",
            json={"url": "https://example.com/owner/repo"},
        )
        assert res.status_code == 400
    finally:
        app.dependency_overrides.pop(get_current_user, None)
