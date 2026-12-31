"""
backend/github_oauth.py

GitHub OAuth 2.0 integration for connecting a user's GitHub account
(public & private repositories) to AgenticDev.

Flow:
1. Frontend calls GET /api/github/oauth/url (JWT-protected).
2. Browser redirects to GitHub's official Authorize screen (`repo read:user`).
3. GitHub redirects back to GET /api/github/oauth/callback?code=...&state=...
4. Backend verifies one-time CSRF `state`, exchanges `code` for an access token,
   and stores it in memory keyed by Supabase `user_id` with TTL expiration.
5. Frontend calls GET /api/github/repos and POST /api/projects/import/github
   (automatically reusing the connected token).
"""

from __future__ import annotations

import logging
import secrets
from threading import Lock
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from config import FRONTEND_ORIGIN, GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET, GITHUB_REDIRECT_URI


logger = logging.getLogger("agenticdev.github_oauth")

_STATE_TTL_SECONDS = 600  # 10 minutes
_CONNECTION_TTL_SECONDS = 24 * 3600  # 24 hours

_lock = Lock()
# state -> { user_id, return_to, created_at }
_pending_states: dict[str, dict[str, Any]] = {}
# user_id -> { token, login, avatar_url, updated_at }
_github_connections: dict[str, dict[str, Any]] = {}


def is_github_oauth_configured() -> bool:
    return bool(GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET)


def _cleanup_expired() -> None:
    now = time.time()
    with _lock:
        expired_states = [
            k for k, v in _pending_states.items() if (now - v["created_at"]) >= _STATE_TTL_SECONDS
        ]
        for k in expired_states:
            _pending_states.pop(k, None)

        expired_conns = [
            uid
            for uid, v in _github_connections.items()
            if (now - v["updated_at"]) >= _CONNECTION_TTL_SECONDS
        ]
        for uid in expired_conns:
            _github_connections.pop(uid, None)


def _sanitize_return_to(return_to: str | None) -> str:
    default = (FRONTEND_ORIGIN or "http://localhost:5173").rstrip("/")
    if default == "*":
        default = "http://localhost:5173"
    if not return_to:
        return default
    cleaned = return_to.strip()
    allowed_prefixes = (
        default,
        "http://localhost:",
        "http://127.0.0.1:",
        "https://www.agenticdev.live",
        "https://agenticdev.live",
        "https://agentic-dev-five.vercel.app",
    )
    if any(cleaned.startswith(prefix) for prefix in allowed_prefixes):
        return cleaned.split("?")[0].rstrip("/")
    return default


def build_github_authorize_url(
    user_id: str,
    *,
    return_to: str | None = None,
    default_callback_url: str | None = None,
) -> str:
    if not is_github_oauth_configured():
        raise RuntimeError(
            "GitHub OAuth is not configured on the backend. "
            "Set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET in your environment."
        )

    _cleanup_expired()
    state = secrets.token_urlsafe(32)
    safe_return = _sanitize_return_to(return_to)

    with _lock:
        _pending_states[state] = {
            "user_id": user_id,
            "return_to": safe_return,
            "created_at": time.time(),
        }

    redirect_uri = GITHUB_REDIRECT_URI or (default_callback_url or "")
    params = {
        "client_id": GITHUB_CLIENT_ID,
        "scope": "repo read:user",
        "state": state,
    }
    if redirect_uri:
        params["redirect_uri"] = redirect_uri

    return f"https://github.com/login/oauth/authorize?{urlencode(params)}"


async def handle_github_callback(
    *,
    code: str | None,
    state: str | None,
    error: str | None = None,
) -> str:
    """
    Validate CSRF state, exchange `code` for an access token, fetch the GitHub
    profile, and return the frontend redirect URL.
    """
    _cleanup_expired()

    if not state:
        return f"{_sanitize_return_to(None)}/?github_error=Missing+OAuth+state"

    with _lock:
        state_entry = _pending_states.pop(state, None)

    if state_entry is None:
        return f"{_sanitize_return_to(None)}/?github_error=Invalid+or+expired+GitHub+OAuth+state"

    return_to = state_entry["return_to"]
    user_id = state_entry["user_id"]

    if error:
        logger.info("GitHub OAuth denied | user_id=%s | error=%s", user_id, error)
        return f"{return_to}/?{urlencode({'github_error': error})}"

    if not code:
        return f"{return_to}/?github_error=Missing+authorization+code"

    if not is_github_oauth_configured():
        return f"{return_to}/?github_error=GitHub+OAuth+not+configured"

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            token_resp = await client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": GITHUB_CLIENT_ID,
                    "client_secret": GITHUB_CLIENT_SECRET,
                    "code": code,
                    **({"redirect_uri": GITHUB_REDIRECT_URI} if GITHUB_REDIRECT_URI else {}),
                },
            )
            token_data = token_resp.json()
            access_token = (token_data.get("access_token") or "").strip()

            if not access_token:
                err_desc = token_data.get("error_description") or token_data.get("error") or "OAuth exchange failed"
                logger.warning("GitHub token exchange failed | user_id=%s | error=%s", user_id, err_desc)
                return f"{return_to}/?{urlencode({'github_error': err_desc})}"

            profile_resp = await client.get(
                "https://api.github.com/user",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "AgenticDev-OAuth/1.0",
                },
            )
            profile = profile_resp.json() if profile_resp.status_code == 200 else {}
    except Exception as exc:
        logger.exception("GitHub OAuth callback error | user_id=%s | err=%s", user_id, exc)
        return f"{return_to}/?github_error=Failed+to+connect+GitHub+account"

    with _lock:
        _github_connections[user_id] = {
            "token": access_token,
            "login": profile.get("login") or "github-user",
            "avatar_url": profile.get("avatar_url") or "",
            "updated_at": time.time(),
        }

    try:
        from runtime_state import upsert_github_connection_db

        upsert_github_connection_db(
            user_id,
            access_token=access_token,
            login=profile.get("login") or "github-user",
            avatar_url=profile.get("avatar_url") or "",
        )
    except Exception:
        pass

    logger.info("GITHUB CONNECTED | user_id=%s | login=%s", user_id, profile.get("login"))
    return f"{return_to}/?github_connected=1"


def _hydrate_github_connection(user_id: str) -> dict[str, Any] | None:
    _cleanup_expired()
    with _lock:
        entry = _github_connections.get(user_id)
        if entry:
            return entry
    try:
        from runtime_state import get_github_connection_db

        row = get_github_connection_db(user_id)
        if row and row.get("access_token"):
            hydrated = {
                "token": row["access_token"],
                "login": row.get("login") or "github-user",
                "avatar_url": row.get("avatar_url") or "",
                "updated_at": time.time(),
            }
            with _lock:
                _github_connections[user_id] = hydrated
            return hydrated
    except Exception:
        pass
    return None


def get_github_token(user_id: str) -> str | None:
    entry = _hydrate_github_connection(user_id)
    return entry["token"] if entry else None


def get_github_connection_status(user_id: str) -> dict[str, Any]:
    entry = _hydrate_github_connection(user_id)
    if not entry:
        return {
            "configured": is_github_oauth_configured(),
            "connected": False,
            "login": None,
            "avatar_url": None,
        }
    return {
        "configured": is_github_oauth_configured(),
        "connected": True,
        "login": entry["login"],
        "avatar_url": entry["avatar_url"],
    }


def disconnect_github(user_id: str) -> None:
    with _lock:
        _github_connections.pop(user_id, None)
    try:
        from runtime_state import delete_github_connection_db

        delete_github_connection_db(user_id)
    except Exception:
        pass


async def list_user_github_repos(user_id: str) -> list[dict[str, Any]]:
    token = get_github_token(user_id)
    if not token:
        raise PermissionError("GitHub account is not connected.")

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(
            "https://api.github.com/user/repos",
            params={
                "per_page": 100,
                "sort": "updated",
                "affiliation": "owner,collaborator,organization_member",
            },
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "AgenticDev-OAuth/1.0",
            },
        )

    if resp.status_code == 401:
        disconnect_github(user_id)
        raise PermissionError("GitHub session expired. Please reconnect your GitHub account.")
    if resp.status_code >= 400:
        raise RuntimeError(f"GitHub returned an error ({resp.status_code}) while listing repositories.")

    repos = resp.json() if isinstance(resp.json(), list) else []
    return [
        {
            "id": r.get("id"),
            "name": r.get("name"),
            "full_name": r.get("full_name"),
            "html_url": r.get("html_url"),
            "private": bool(r.get("private")),
            "default_branch": r.get("default_branch") or "main",
            "description": r.get("description") or "",
            "updated_at": r.get("updated_at"),
        }
        for r in repos
        if isinstance(r, dict) and r.get("html_url")
    ]
