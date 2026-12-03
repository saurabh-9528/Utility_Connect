"""Bounded, async-safe in-memory sliding-window rate limiter.

Note: `InMemoryRateLimiter` is designed for single-process deployments (Phase 2).
In multi-worker deployments, each worker process maintains its own independent
counters until a shared backend (e.g. Redis) is introduced in Phase 12.
"""

import asyncio
import math
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class RateLimitPolicy:
    """Sliding-window rate-limit policy."""

    limit: int
    window_seconds: int


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    """Outcome of a single rate-limit check."""

    allowed: bool
    remaining: int
    retry_after_seconds: int


LOGIN_IP_POLICY = RateLimitPolicy(limit=20, window_seconds=900)
LOGIN_ACCOUNT_POLICY = RateLimitPolicy(limit=10, window_seconds=900)
LOGIN_COMBINED_POLICY = RateLimitPolicy(limit=5, window_seconds=900)
REFRESH_IP_POLICY = RateLimitPolicy(limit=30, window_seconds=900)
CONSUMER_PHONE_REVEAL_POLICY = RateLimitPolicy(limit=30, window_seconds=60)
WHATSAPP_WEBHOOK_PHONE_POLICY = RateLimitPolicy(limit=30, window_seconds=60)
WHATSAPP_VERIFY_FAIL_POLICY = RateLimitPolicy(limit=5, window_seconds=900)

DEFAULT_MAX_KEYS = 10_000


def ip_key(scope: str, ip_address: str) -> str:
    """Build a namespaced rate-limit key for an IP address."""
    return f"ip:{scope}:{ip_address.strip() or 'unknown'}"


def account_key(scope: str, normalized_email: str) -> str:
    """Build a namespaced rate-limit key for a normalized account email."""
    return f"acct:{scope}:{normalized_email.strip().lower()}"


def combined_key(scope: str, ip_address: str, normalized_email: str) -> str:
    """Build a namespaced rate-limit key for a combined (IP, account) pair."""
    return f"comb:{scope}:{ip_address.strip() or 'unknown'}:{normalized_email.strip().lower()}"


def admin_key(scope: str, admin_id: uuid.UUID | str) -> str:
    """Build a namespaced rate-limit key scoped strictly to an authenticated Admin UUID."""
    parsed_id = (
        admin_id if isinstance(admin_id, uuid.UUID) else uuid.UUID(str(admin_id).strip())
    )
    return f"admin:{scope}:{parsed_id}"


def phone_key(scope: str, phone_number: str) -> str:
    """Build a namespaced rate-limit key for a WhatsApp phone number."""
    return f"phone:{scope}:{phone_number.strip() or 'unknown'}"


class RateLimiter(Protocol):
    """Protocol for async sliding-window rate limiters."""

    async def check(self, key: str, policy: RateLimitPolicy) -> RateLimitResult:
        """Evaluate and record one request against `key` and `policy`."""
        ...


class InMemoryRateLimiter:
    """Async-safe sliding-window rate limiter with bounded key storage and LRU eviction."""

    def __init__(
        self,
        *,
        max_keys: int = DEFAULT_MAX_KEYS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_keys < 1:
            raise ValueError("max_keys must be at least 1.")
        self._max_keys = max_keys
        self._clock = clock
        self._lock = asyncio.Lock()
        self._buckets: OrderedDict[str, tuple[deque[float], int]] = OrderedDict()

    def _prune_bucket(
        self,
        timestamps: deque[float],
        cutoff: float,
    ) -> None:
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

    def _cleanup_expired_locked(self, now: float) -> None:
        """Remove all buckets whose entries have completely expired."""
        expired_keys: list[str] = []
        for key, (timestamps, window_seconds) in self._buckets.items():
            self._prune_bucket(timestamps, now - window_seconds)
            if not timestamps:
                expired_keys.append(key)
        for key in expired_keys:
            del self._buckets[key]

    async def check(self, key: str, policy: RateLimitPolicy) -> RateLimitResult:
        """Check whether a request is allowed under `policy` and record it if allowed."""
        if policy.limit < 1 or policy.window_seconds < 1:
            raise ValueError("RateLimitPolicy limit and window_seconds must be >= 1.")

        async with self._lock:
            now = self._clock()
            cutoff = now - policy.window_seconds

            existing = self._buckets.get(key)
            if existing is not None:
                timestamps, _ = existing
                self._prune_bucket(timestamps, cutoff)
                if not timestamps:
                    del self._buckets[key]
                    existing = None
                else:
                    self._buckets.move_to_end(key)

            if existing is None:
                if len(self._buckets) >= self._max_keys:
                    self._cleanup_expired_locked(now)
                while len(self._buckets) >= self._max_keys:
                    self._buckets.popitem(last=False)
                timestamps = deque()
                self._buckets[key] = (timestamps, policy.window_seconds)
            else:
                timestamps, _ = existing
                self._buckets[key] = (timestamps, policy.window_seconds)

            if len(timestamps) >= policy.limit:
                oldest = timestamps[0]
                retry_after = max(1, math.ceil((oldest + policy.window_seconds) - now))
                return RateLimitResult(
                    allowed=False,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            timestamps.append(now)
            remaining = max(0, policy.limit - len(timestamps))
            return RateLimitResult(
                allowed=True,
                remaining=remaining,
                retry_after_seconds=0,
            )

    async def cleanup_expired(self) -> int:
        """Explicitly prune expired buckets and return the number of active keys remaining."""
        async with self._lock:
            self._cleanup_expired_locked(self._clock())
            return len(self._buckets)

    @property
    def active_key_count(self) -> int:
        """Return current number of tracked buckets."""
        return len(self._buckets)


_rate_limiter = InMemoryRateLimiter()


def get_rate_limiter() -> RateLimiter:
    """Return the shared application-level rate limiter instance (overridable in tests)."""
    return _rate_limiter
