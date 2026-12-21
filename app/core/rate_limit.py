"""Rate limiting (slowapi). Limits come from settings and are read at request time.

Keyed by client IP. Behind a reverse proxy/ALB run uvicorn with --proxy-headers and
--forwarded-allow-ips set to the proxy, otherwise every request appears to come from the proxy and
shares one bucket. Use a shared store (RATE_LIMIT_STORAGE_URI=redis://...) when running >1 process.
"""

import time

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from limits import parse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.core.config import settings

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=settings.RATE_LIMIT_STORAGE_URI,
    headers_enabled=True,  # X-RateLimit-Limit / -Remaining / -Reset, Retry-After
    enabled=settings.RATE_LIMIT_ENABLED,
)


def login_limit() -> str:
    return settings.RATE_LIMIT_LOGIN


def tokenize_limit() -> str:
    return settings.RATE_LIMIT_TOKENIZE


async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    response = JSONResponse({"detail": f"Rate limit exceeded: {exc.detail}"}, status_code=429)
    view_limit = getattr(request.state, "view_rate_limit", None)
    if view_limit is not None:
        response = request.app.state.limiter._inject_headers(response, view_limit)
    return response


async def default_rate_limit(request: Request) -> None:
    """Router-level dependency applying RATE_LIMIT_DEFAULT per client IP.

    slowapi's SlowAPIMiddleware cannot see routes nested under FastAPI's lazily included routers
    (it finds no handler and silently exempts every request), so the default limit is enforced here.
    Endpoints with their own @limiter.limit (login, refresh, tokenize) are also counted against it.
    """
    if not limiter.enabled:
        return
    item = parse(settings.RATE_LIMIT_DEFAULT)
    key = get_remote_address(request)
    if not limiter.limiter.hit(item, "default", key):
        stats = limiter.limiter.get_window_stats(item, "default", key)
        retry = max(1, int(stats.reset_time - time.time()))
        raise HTTPException(
            429,
            f"Rate limit exceeded: {settings.RATE_LIMIT_DEFAULT}",
            headers={
                "Retry-After": str(retry),
                "X-RateLimit-Limit": str(item.amount),
                "X-RateLimit-Remaining": "0",
            },
        )
