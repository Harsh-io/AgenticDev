"""
backend/rate_limit.py

Thread-safe in-memory per-user sliding-window rate limiter for FastAPI
endpoints (keyed by authenticated Supabase `user.id`).
"""

from __future__ import annotations

from collections import deque
from threading import Lock
import time

from fastapi import Depends, HTTPException, status

from auth.security import AuthenticatedUser, get_current_user
from config import AGENT_RATE_LIMIT_MAX_REQUESTS, AGENT_RATE_LIMIT_WINDOW_SECONDS


class SlidingWindowRateLimiter:
    """Tracks per-key request timestamps inside a rolling time window."""

    def __init__(self, *, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self._lock = Lock()
        self._hits: dict[str, deque[float]] = {}

    def check(self, key: str) -> tuple[bool, int]:
        """
        Record a hit for `key` if under the limit.
        Returns `(allowed, retry_after_seconds)`.
        """
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                oldest = bucket[0]
                retry_after = max(1, int((oldest + self.window_seconds) - now) + 1)
                return False, retry_after

            bucket.append(now)
            return True, 0

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


agent_rate_limiter = SlidingWindowRateLimiter(
    max_requests=AGENT_RATE_LIMIT_MAX_REQUESTS,
    window_seconds=AGENT_RATE_LIMIT_WINDOW_SECONDS,
)


async def enforce_agent_rate_limit(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    """FastAPI dependency enforcing per-user rate limits on AI/import endpoints."""
    allowed, retry_after = agent_rate_limiter.check(current_user.id)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Rate limit exceeded ({agent_rate_limiter.max_requests} requests per "
                f"{agent_rate_limiter.window_seconds}s). Please retry in {retry_after}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )
    return current_user
