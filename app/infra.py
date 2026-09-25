"""Redis-backed rate limiter and dead-letter queue, with in-process fallbacks for local runs."""

import json
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime
from functools import lru_cache

from app.config import get_settings

DLQ_KEY = "intake:dead_letter"


@lru_cache
def redis_client():
    url = get_settings().redis_url
    if not url:
        return None
    import redis

    return redis.Redis.from_url(url, decode_responses=True, socket_timeout=2)


class RateLimiter:
    """Fixed-window limiter keyed by tenant. Redis when configured, otherwise per-process memory."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._local: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    def allow(self, tenant: str) -> bool:
        window = int(time.time() // 60)
        key = f"intake:rl:{tenant}:{window}"
        r = redis_client()
        if r is not None:
            pipe = r.pipeline()
            pipe.incr(key)
            pipe.expire(key, 120)
            count, _ = pipe.execute()
        else:
            with self._lock:
                self._local[key] += 1
                count = self._local[key]
        return int(count) <= self.per_minute


_memory_dlq: list[dict] = []


def dead_letter(job_id: str, kind: str, reason: str) -> None:
    entry = {"job_id": job_id, "kind": kind, "reason": reason, "at": datetime.now(UTC).isoformat()}
    r = redis_client()
    if r is not None:
        r.lpush(DLQ_KEY, json.dumps(entry))
    else:
        _memory_dlq.append(entry)


def dead_letters(limit: int = 100) -> list[dict]:
    r = redis_client()
    if r is not None:
        return [json.loads(x) for x in r.lrange(DLQ_KEY, 0, limit - 1)]
    return list(reversed(_memory_dlq))[:limit]
