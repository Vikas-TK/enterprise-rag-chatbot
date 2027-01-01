import json
from functools import lru_cache
from typing import Any

import redis

from app.core.config import Settings, get_settings


@lru_cache
def _cached_redis_client(redis_url: str) -> redis.Redis:
    return redis.from_url(redis_url, decode_responses=True)


def get_redis_client(settings: Settings | None = None) -> redis.Redis:
    """Create or return a cached Redis client configured from environment settings."""
    cfg = settings or get_settings()
    return _cached_redis_client(cfg.REDIS_URL)


def get_queue_redis_client() -> redis.Redis:
    """FastAPI dependency returning the configured Redis queue client."""
    return get_redis_client()


def enqueue_ingestion_job(
    payload: dict[str, Any],
    *,
    redis_client: redis.Redis | None = None,
    settings: Settings | None = None,
) -> None:
    """Serialize an ingestion job payload to JSON and push it via RPUSH."""
    cfg = settings or get_settings()
    client = redis_client or get_redis_client(cfg)
    serialized = json.dumps(payload, default=str)
    client.rpush(cfg.REDIS_QUEUE_NAME, serialized)


def dequeue_ingestion_job(
    timeout: int = 5,
    *,
    redis_client: redis.Redis | None = None,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Pop the next ingestion job via BLPOP and return parsed JSON, or None on timeout."""
    cfg = settings or get_settings()
    client = redis_client or get_redis_client(cfg)
    result = client.blpop([cfg.REDIS_QUEUE_NAME], timeout=timeout)
    if result is None:
        return None

    _, raw_payload = result
    if isinstance(raw_payload, bytes):
        raw_payload = raw_payload.decode("utf-8")
    parsed = json.loads(raw_payload)
    if not isinstance(parsed, dict):
        raise ValueError("Ingestion queue payload must decode to a JSON object")
    return parsed
