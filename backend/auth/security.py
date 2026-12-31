"""
auth/security.py

Supabase JWT verification and FastAPI authentication dependencies.

Supports:
- Asymmetric JWKS verification (ES256 / RS256) using Supabase's public
  `/.well-known/jwks.json` endpoint (no secret key required).
- Optional legacy HS256 verification if SUPABASE_JWT_SECRET is explicitly set.
- Lightweight in-memory run ownership tracking to prevent cross-user access to
  approvals and session memory endpoints.
"""

from __future__ import annotations

import logging
from threading import Lock
import time
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import PyJWKClient
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError, PyJWKClientError
from pydantic import BaseModel, Field

from config import (
    SUPABASE_JWKS_URL,
    SUPABASE_JWT_AUDIENCE,
    SUPABASE_JWT_ISSUER,
    SUPABASE_JWT_SECRET,
)


logger = logging.getLogger("agenticdev.auth")

_bearer_scheme = HTTPBearer(auto_error=False)

_jwks_lock = Lock()
_jwks_client: PyJWKClient | None = None
_jwks_client_url: str | None = None

_run_owners_lock = Lock()
_run_owners: dict[str, tuple[str, float]] = {}

_ASYMMETRIC_ALGORITHMS = ("ES256", "ES384", "RS256", "RS384")


class AuthenticatedUser(BaseModel):
    """Verified Supabase user extracted from a JWT access token."""

    id: str
    email: str | None = None
    role: str = "authenticated"
    app_metadata: dict[str, Any] = Field(default_factory=dict)
    user_metadata: dict[str, Any] = Field(default_factory=dict)


def _get_jwks_client() -> PyJWKClient:
    global _jwks_client, _jwks_client_url

    if not SUPABASE_JWKS_URL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase authentication is not configured on the backend (SUPABASE_URL is missing).",
        )

    with _jwks_lock:
        if _jwks_client is None or _jwks_client_url != SUPABASE_JWKS_URL:
            _jwks_client = PyJWKClient(
                SUPABASE_JWKS_URL,
                cache_keys=True,
                lifespan=3600,
                timeout=10,
            )
            _jwks_client_url = SUPABASE_JWKS_URL
        return _jwks_client


def verify_supabase_jwt(token: str) -> AuthenticatedUser:
    """
    Validate a Supabase access token and return the authenticated user.

    Raises HTTPException(401) on missing, malformed, invalid, or expired tokens.
    """
    if not token or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    clean_token = token.strip()

    try:
        unverified_header = jwt.get_unverified_header(clean_token)
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    alg = str(unverified_header.get("alg") or "").upper()

    decode_kwargs: dict[str, Any] = {
        "audience": SUPABASE_JWT_AUDIENCE,
        "options": {
            "require": ["exp", "sub"],
            "verify_aud": bool(SUPABASE_JWT_AUDIENCE),
            "verify_iss": bool(SUPABASE_JWT_ISSUER),
        },
    }
    if SUPABASE_JWT_ISSUER:
        decode_kwargs["issuer"] = SUPABASE_JWT_ISSUER

    try:
        if alg == "HS256":
            if not SUPABASE_JWT_SECRET:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="HS256 token rejected: SUPABASE_JWT_SECRET is not configured.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            payload = jwt.decode(
                clean_token,
                SUPABASE_JWT_SECRET,
                algorithms=["HS256"],
                **decode_kwargs,
            )
        elif alg in _ASYMMETRIC_ALGORITHMS:
            jwks_client = _get_jwks_client()
            signing_key = jwks_client.get_signing_key_from_jwt(clean_token)
            payload = jwt.decode(
                clean_token,
                signing_key.key,
                algorithms=[alg],
                **decode_kwargs,
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Unsupported token signing algorithm: {alg or 'unknown'}.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    except HTTPException:
        raise
    except ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except PyJWKClientError as exc:
        logger.warning("Failed to fetch Supabase JWKS signing key: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to verify authentication token signing key.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except InvalidTokenError as exc:
        logger.info("Invalid Supabase JWT rejected: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user_id = str(payload.get("sub") or "").strip()
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token is missing subject (sub) claim.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthenticatedUser(
        id=user_id,
        email=payload.get("email"),
        role=str(payload.get("role") or "authenticated"),
        app_metadata=dict(payload.get("app_metadata") or {}),
        user_metadata=dict(payload.get("user_metadata") or {}),
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> AuthenticatedUser:
    """FastAPI dependency requiring a valid Supabase Bearer JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide a valid Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_supabase_jwt(credentials.credentials)


def register_run_owner(run_id: str, user_id: str) -> None:
    """Record which authenticated user owns a workflow run (memory + optional DB)."""
    with _run_owners_lock:
        _run_owners[run_id] = (user_id, time.time())
    try:
        from runtime_state import upsert_run

        upsert_run(run_id, user_id, status="active")
    except Exception:
        pass


def get_run_owner(run_id: str) -> str | None:
    """Look up the owner user_id of a workflow run (memory first, then optional DB)."""
    with _run_owners_lock:
        entry = _run_owners.get(run_id)
        if entry is not None:
            return entry[0]
    try:
        from runtime_state import get_run_owner_db

        db_owner = get_run_owner_db(run_id)
        if db_owner:
            with _run_owners_lock:
                _run_owners[run_id] = (db_owner, time.time())
        return db_owner
    except Exception:
        return None


def cleanup_expired_run_owners(ttl_seconds: int = 1800) -> int:
    """Evict run ownership records older than `ttl_seconds`."""
    if ttl_seconds <= 0:
        return 0
    now = time.time()
    with _run_owners_lock:
        expired = [
            rid
            for rid, (_, created_at) in _run_owners.items()
            if (now - created_at) >= ttl_seconds
        ]
        for rid in expired:
            _run_owners.pop(rid, None)
    if expired:
        logger.info("RUN OWNER CLEANUP | evicted=%d", len(expired))
    return len(expired)


def require_run_owner(run_id: str, user: AuthenticatedUser) -> None:
    """
    Ensure the authenticated user owns `run_id`.
    If the run was created by a different user, raise 403 Forbidden.
    """
    owner_id = get_run_owner(run_id)
    if owner_id is not None and owner_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this workflow run.",
        )
