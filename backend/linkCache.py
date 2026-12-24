"""Short-lived Redis cache for public redirect metadata."""
import asyncio
import json
import math
import os
from datetime import datetime, timezone

import redis.asyncio as redis
from redis.exceptions import RedisError
from sqlmodel import Session, select

from db import engine
from models import Link

CACHE_TTL_SECONDS = 60
client = redis.from_url(
    os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    decode_responses=True,
    socket_timeout=0.2,
    socket_connect_timeout=0.2,
)


def _key(short_code: str) -> str:
    return f"link:redirect:{short_code}"


def _serialize(link: Link) -> dict:
    return {
        "link_id": str(link.link_id),
        "short_code": link.short_code,
        "destination_url": link.destination_url,
        "creator_id": str(link.creator_id),
        "workspace_id": str(link.workspace_id),
        "max_clicks_per_min": link.max_clicks_per_min,
        "expiry_timestamp": link.expiry_timestamp.isoformat() if link.expiry_timestamp else None,
        "trashed_at": link.trashed_at.isoformat() if link.trashed_at else None,
    }


async def get_cached_link(short_code: str) -> dict | None:
    try:
        raw = await client.get(_key(short_code))
        if not raw:
            return None
        value = json.loads(raw)
        required = {
            "link_id", "short_code", "destination_url", "creator_id", "workspace_id",
            "max_clicks_per_min", "expiry_timestamp", "trashed_at",
        }
        return value if required.issubset(value) and value["short_code"] == short_code else None
    except (RedisError, ValueError, TypeError):
        return None


async def cache_link(link: Link) -> bool:
    ttl = CACHE_TTL_SECONDS
    if link.expiry_timestamp:
        remaining = (link.expiry_timestamp - datetime.now(timezone.utc)).total_seconds()
        ttl = min(ttl, max(1, math.ceil(remaining)))
    try:
        await client.set(_key(link.short_code), json.dumps(_serialize(link)), ex=ttl)
        return True
    except RedisError:
        print(f"[link-cache] write unavailable short_code={link.short_code}; PostgreSQL remains authoritative", flush=True)
        return False


async def delete_link_cache(short_code: str) -> bool:
    try:
        await client.delete(_key(short_code))
        return True
    except RedisError:
        return False


async def warm_active_link_cache() -> int:
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        links = session.exec(select(Link)).all()
    cached = 0
    for start in range(0, len(links), 250):
        results = await asyncio.gather(*(cache_link(link) for link in links[start:start + 250]))
        cached += sum(results)
    return cached
