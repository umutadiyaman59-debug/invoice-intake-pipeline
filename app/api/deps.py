"""Request dependencies: API-key authentication (tenant resolution) and rate limiting."""

import hmac

from fastapi import Depends, Header, HTTPException, status

from app.config import get_settings
from app.infra import RateLimiter

_limiter: RateLimiter | None = None


def limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter(get_settings().rate_limit_per_minute)
    return _limiter


def current_tenant(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> str:
    if not x_api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing X-API-Key header")
    for key, tenant in get_settings().tenants_by_key.items():
        if hmac.compare_digest(key, x_api_key):  # constant-time comparison
            return tenant
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid API key")


def rate_limited_tenant(tenant: str = Depends(current_tenant)) -> str:
    if not limiter().allow(tenant):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "rate limit exceeded", headers={"Retry-After": "60"}
        )
    return tenant
