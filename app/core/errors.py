from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings


async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's default 422 body echoes the rejected ``input`` -- which for the tokenize
    endpoint would be the raw PAN (or a CVV). Return only location + message + type."""
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


# Headroom over the per-file limit for multipart framing and form fields.
_REQUEST_OVERHEAD_BYTES = 64 * 1024


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Refuse oversized bodies up front: Starlette would otherwise spool the whole upload to
        # disk before our per-file check runs. Bodies sent without Content-Length (chunked) are
        # not covered here; cap those at the reverse proxy (e.g. nginx client_max_body_size).
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > settings.EVIDENCE_MAX_FILE_BYTES + _REQUEST_OVERHEAD_BYTES:
            return JSONResponse(status_code=413, content={"detail": "Request body too large"})
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response


def install(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_middleware(SecurityHeadersMiddleware)
