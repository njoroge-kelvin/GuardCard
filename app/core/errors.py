import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.core.logging import request_id_var
from app.core.rate_limit import limiter, rate_limit_handler

access_log = logging.getLogger("guardcard.access")
error_log = logging.getLogger("guardcard.error")


async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's default 422 body echoes the rejected ``input`` -- which for the tokenize
    endpoint would be the raw PAN (or a CVV). Return only location + message + type."""
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


async def _unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
    error_log.error("unhandled exception", exc_info=exc)  # formatter redacts PAN/secret-shaped text
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# Headroom over the per-file limit for multipart framing and form fields.
_REQUEST_OVERHEAD_BYTES = 64 * 1024


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Refuse oversized bodies up front: Starlette would otherwise spool the whole upload to disk
    before our per-file check runs. Bodies sent without Content-Length (chunked) are not covered
    here; cap those at the reverse proxy (e.g. nginx client_max_body_size)."""

    async def dispatch(self, request: Request, call_next):
        declared = request.headers.get("content-length")
        if (
            declared
            and declared.isdigit()
            and int(declared) > settings.EVIDENCE_MAX_FILE_BYTES + _REQUEST_OVERHEAD_BYTES
        ):
            return JSONResponse(status_code=413, content={"detail": "Request body too large"})
        return await call_next(request)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Request ids + access logging (method/path/status only: never bodies or query strings)."""

    async def dispatch(self, request: Request, call_next):
        rid = (request.headers.get("x-request-id") or uuid.uuid4().hex)[:64]
        token = request_id_var.set(rid)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            access_log.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "client": request.client.host if request.client else None,
                },
            )
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            request_id_var.reset(token)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith(settings.API_V1_PREFIX):
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )
        if settings.hsts_enabled:
            # TLS is terminated upstream (nginx/ALB); browsers ignore HSTS received over plain HTTP.
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        return response


def install(app: FastAPI) -> None:
    app.state.limiter = limiter
    app.add_exception_handler(RequestValidationError, _validation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _unhandled_handler)
    # add_middleware wraps: the last one added is outermost, so headers/request-id cover every response.
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
