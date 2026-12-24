"""Small Redis sliding-window rate limits used by the API routes."""
import hashlib
import ipaddress
import logging
import math
import os
import uuid

import redis.asyncio as redis
from fastapi import HTTPException, Request, Response
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)
client = redis.from_url(
    os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    decode_responses=True,
    socket_timeout=0.2,
    socket_connect_timeout=0.2,
)
TRUST_PROXY = os.getenv("TRUST_PROXY", "0") == "1"

SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local window = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local member = ARGV[3]
local time = redis.call('TIME')
local now = tonumber(time[1]) * 1000 + math.floor(tonumber(time[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count < limit then
  redis.call('ZADD', key, now, member)
  redis.call('PEXPIRE', key, window)
  return {1, limit - count - 1, 0}
end
local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local retry = tonumber(oldest[2]) + window - now
if retry < 1 then retry = 1 end
return {0, 0, retry}
"""
sliding_window = client.register_script(SLIDING_WINDOW_LUA)


def client_ip(request: Request) -> str:
    value = request.client.host if request.client else "unknown"
    if TRUST_PROXY:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            value = forwarded.split(",")[-1].strip()
    try:
        address = ipaddress.ip_address(value)
        if address.version == 6:
            return str(ipaddress.ip_network(f"{address}/64", strict=False).network_address)
        return str(address)
    except ValueError:
        return value


async def check_limit(key: str, limit: int, window_seconds: int, message: str = "Too many requests. Please try again later.") -> int:
    """Record one request or raise 429 with Retry-After; return remaining uses."""
    try:
        allowed, remaining, retry_ms = await sliding_window(
            keys=[f"rate:{key}"],
            args=[window_seconds * 1000, limit, uuid.uuid4().hex],
        )
    except RedisError:
        # Keep request availability if Redis is temporarily unavailable.
        logger.exception("Redis rate limit check failed for %s", key.split(":", 1)[0])
        return limit

    if not allowed:
        retry_after = max(1, math.ceil(retry_ms / 1000))
        raise HTTPException(
            status_code=429,
            detail=message,
            headers={"Retry-After": str(retry_after), "X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": "0"},
        )
    return remaining


async def check_auth_limits(request: Request, email: str, response: Response) -> None:
    """Apply the shared 5/email and 20/IP per 15 minute authentication limits."""
    remaining_ip = await check_limit(f"auth:ip:{client_ip(request)}", 20, 15 * 60)
    email_key = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    remaining_email = await check_limit(f"auth:email:{email_key}", 5, 15 * 60)
    response.headers["X-RateLimit-Remaining"] = str(min(remaining_ip, remaining_email))


async def check_user_limit(user_id: str, response: Response) -> None:
    remaining = await check_limit(f"authenticated:user:{user_id}", 120, 60)
    response.headers["X-RateLimit-Limit"] = "120"
    response.headers["X-RateLimit-Remaining"] = str(remaining)


async def check_redirect_ip_limit(request: Request, response: Response) -> None:
    remaining_ip = await check_limit(f"redirect:ip:{client_ip(request)}", 300, 60)
    response.headers["X-RateLimit-Limit"] = "300"
    response.headers["X-RateLimit-Remaining"] = str(remaining_ip)


async def check_link_click_limit(short_code: str, limit: int, response: Response) -> None:
    remaining = await check_limit(
        f"redirect:link:{short_code}", limit, 60,
        f"This link reached its limit of {limit} clicks per minute.",
    )
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)


async def claim_link_spike_alert(short_code: str) -> bool:
    """Allow one notification when a configured per-link minute limit is hit."""
    try:
        return bool(await client.set(f"rate:link-spike-alert:{short_code}", "1", ex=60, nx=True))
    except RedisError:
        return False


async def release_link_spike_alert(short_code: str) -> None:
    try:
        await client.delete(f"rate:link-spike-alert:{short_code}")
    except RedisError:
        pass


async def check_invite_resend_limit(user_id: str, response: Response) -> None:
    remaining = await check_limit(
        f"invite-resend:user:{user_id}", 5, 24 * 60 * 60,
        "Invite resend limit reached. Try again after the Retry-After period.",
    )
    response.headers["X-RateLimit-Limit"] = "5"
    response.headers["X-RateLimit-Remaining"] = str(remaining)
