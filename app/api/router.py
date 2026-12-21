from typing import Any

from fastapi import APIRouter, Depends

from app.api.endpoints import admin, auth, disputes, reason_codes, tokens
from app.core.rate_limit import default_rate_limit

api_router = APIRouter()
api_router.dependencies.append(Depends(default_rate_limit))  # applies to every route included below

# Errors shared by (nearly) every authenticated endpoint, documented once in the OpenAPI schema.
_COMMON: dict[int | str, dict[str, Any]] = {
    401: {"description": "Missing, invalid or expired access token"},
    422: {"description": "Validation error (the rejected input is never echoed back)"},
    429: {"description": "Rate limit exceeded; see the Retry-After and X-RateLimit-* headers"},
}


@api_router.get("/health", tags=["health"], summary="Liveness probe")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


api_router.include_router(auth.router, prefix="/auth", tags=["auth"], responses=_COMMON)
api_router.include_router(tokens.router, tags=["tokenization"], responses=_COMMON)
api_router.include_router(
    disputes.router,
    tags=["disputes"],
    responses={
        **_COMMON,
        403: {"description": "Not permitted"},
        404: {"description": "Not found (or belongs to another merchant)"},
    },
)
api_router.include_router(reason_codes.router, tags=["reason codes"], responses=_COMMON)
api_router.include_router(
    admin.router,
    prefix="/admin",
    tags=["admin"],
    responses={**_COMMON, 403: {"description": "Administrator access required"}},
)
