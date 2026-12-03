"""Unit tests for InMemoryRateLimiter sliding window, concurrency, and bounded eviction."""

import asyncio
import uuid
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.rate_limit import (
    CONSUMER_PHONE_REVEAL_POLICY,
    LOGIN_ACCOUNT_POLICY,
    LOGIN_COMBINED_POLICY,
    LOGIN_IP_POLICY,
    REFRESH_IP_POLICY,
    InMemoryRateLimiter,
    RateLimiter,
    RateLimitPolicy,
    account_key,
    admin_key,
    combined_key,
    get_rate_limiter,
    ip_key,
)


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def test_within_and_exceeded_limit_with_retry_after() -> None:
    """Requests within limit succeed; exceeding limit returns retry_after_seconds."""
    clock = _FakeClock()
    limiter = InMemoryRateLimiter(clock=clock)
    policy = RateLimitPolicy(limit=3, window_seconds=60)
    key = ip_key("login", "10.0.0.1")

    r1 = await limiter.check(key, policy)
    r2 = await limiter.check(key, policy)
    clock.advance(10)
    r3 = await limiter.check(key, policy)
    r4 = await limiter.check(key, policy)

    assert (r1.allowed, r1.remaining) == (True, 2)
    assert (r2.allowed, r2.remaining) == (True, 1)
    assert (r3.allowed, r3.remaining) == (True, 0)
    assert r4.allowed is False
    assert r4.remaining == 0
    assert r4.retry_after_seconds == 50


async def test_sliding_window_expiration() -> None:
    """Oldest timestamps expire once window_seconds elapses."""
    clock = _FakeClock()
    limiter = InMemoryRateLimiter(clock=clock)
    policy = RateLimitPolicy(limit=2, window_seconds=30)
    key = account_key("login", "user@example.com")

    assert (await limiter.check(key, policy)).allowed is True
    clock.advance(10)
    assert (await limiter.check(key, policy)).allowed is True
    assert (await limiter.check(key, policy)).allowed is False

    clock.advance(21)
    res = await limiter.check(key, policy)
    assert res.allowed is True
    assert res.remaining == 0


async def test_ip_account_and_combined_key_separation() -> None:
    """IP, account, and combined keys track independent counters."""
    limiter = InMemoryRateLimiter(clock=_FakeClock())
    policy = RateLimitPolicy(limit=1, window_seconds=60)

    k_ip = ip_key("login", "1.2.3.4")
    k_acct = account_key("login", "Admin@Example.com")
    k_comb = combined_key("login", "1.2.3.4", "Admin@Example.com")

    assert (await limiter.check(k_ip, policy)).allowed is True
    assert (await limiter.check(k_acct, policy)).allowed is True
    assert (await limiter.check(k_comb, policy)).allowed is True
    assert (await limiter.check(k_comb, policy)).allowed is False


async def test_concurrent_access_is_safe() -> None:
    """Concurrent checks respect exact limit without race conditions."""
    limiter = InMemoryRateLimiter(clock=_FakeClock())
    policy = RateLimitPolicy(limit=5, window_seconds=60)
    key = ip_key("login", "10.0.0.9")

    results = await asyncio.gather(*(limiter.check(key, policy) for _ in range(12)))
    allowed_count = sum(1 for r in results if r.allowed)
    denied_count = sum(1 for r in results if not r.allowed)

    assert allowed_count == 5
    assert denied_count == 7


async def test_max_keys_enforced_with_deterministic_lru_eviction_and_cleanup() -> None:
    """Limiter bounds keys to max_keys, cleans expired buckets, and evicts LRU."""
    clock = _FakeClock()
    limiter = InMemoryRateLimiter(max_keys=3, clock=clock)
    policy = RateLimitPolicy(limit=2, window_seconds=60)

    await limiter.check("k1", policy)
    clock.advance(1)
    await limiter.check("k2", policy)
    clock.advance(1)
    await limiter.check("k3", policy)
    assert limiter.active_key_count == 3

    # Touch k1 so k2 becomes least-recently-used
    clock.advance(1)
    await limiter.check("k1", policy)

    # Adding k4 evicts k2 (LRU) while keeping k1's active window intact
    clock.advance(1)
    await limiter.check("k4", policy)
    assert limiter.active_key_count == 3
    k1_third = await limiter.check("k1", policy)
    assert k1_third.allowed is False

    # After window expires, cleanup_expired removes all stale buckets
    clock.advance(65)
    remaining_keys = await limiter.cleanup_expired()
    assert remaining_keys == 0


async def test_shared_get_rate_limiter_singleton_policies_and_di_override() -> None:
    """get_rate_limiter() returns a singleton, preserves policies, and supports DI overrides."""
    limiter_a = get_rate_limiter()
    limiter_b = get_rate_limiter()
    assert limiter_a is limiter_b

    assert (LOGIN_IP_POLICY.limit, LOGIN_IP_POLICY.window_seconds) == (20, 900)
    assert (LOGIN_ACCOUNT_POLICY.limit, LOGIN_ACCOUNT_POLICY.window_seconds) == (10, 900)
    assert (LOGIN_COMBINED_POLICY.limit, LOGIN_COMBINED_POLICY.window_seconds) == (5, 900)
    assert (REFRESH_IP_POLICY.limit, REFRESH_IP_POLICY.window_seconds) == (30, 900)

    assert account_key("login", "  Admin@Example.COM ") == account_key("login", "admin@example.com")
    assert combined_key("login", "10.0.0.1", "  Admin@Example.COM ") == combined_key(
        "login", "10.0.0.1", "admin@example.com"
    )

    isolated = InMemoryRateLimiter(clock=_FakeClock())
    test_app = FastAPI()

    @test_app.get("/probe")
    async def probe(
        limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    ) -> dict[str, bool]:
        return {"is_isolated": limiter is isolated}

    test_app.dependency_overrides[get_rate_limiter] = lambda: isolated
    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        resp = await client.get("/probe")
    assert resp.status_code == 200
    assert resp.json() == {"is_isolated": True}


async def test_consumer_phone_reveal_policy_and_admin_key_isolation() -> None:
    """Phone-reveal policy enforces 30/min per Admin UUID with independent per-Admin counters."""
    assert (CONSUMER_PHONE_REVEAL_POLICY.limit, CONSUMER_PHONE_REVEAL_POLICY.window_seconds) == (
        30,
        60,
    )

    clock = _FakeClock()
    limiter = InMemoryRateLimiter(clock=clock)
    admin_1 = uuid.uuid4()
    admin_2 = uuid.uuid4()
    k1 = admin_key("reveal_phone", admin_1)
    k2 = admin_key("reveal_phone", str(admin_2))
    assert k1 == f"admin:reveal_phone:{admin_1}"
    assert k2 == f"admin:reveal_phone:{admin_2}"

    with pytest.raises(ValueError):
        admin_key("reveal_phone", "+919876543210")

    for _ in range(30):
        res = await limiter.check(k1, CONSUMER_PHONE_REVEAL_POLICY)
        assert res.allowed is True

    denied = await limiter.check(k1, CONSUMER_PHONE_REVEAL_POLICY)
    assert denied.allowed is False
    assert denied.retry_after_seconds == 60

    # Different Admin has an independent limit
    other_admin_res = await limiter.check(k2, CONSUMER_PHONE_REVEAL_POLICY)
    assert other_admin_res.allowed is True
    assert other_admin_res.remaining == 29

    # Window reset after 60s
    clock.advance(61)
    after_window = await limiter.check(k1, CONSUMER_PHONE_REVEAL_POLICY)
    assert after_window.allowed is True
