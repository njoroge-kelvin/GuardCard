import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings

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


def install(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _unhandled_handler)
    # add_middleware wraps: the last one added is outermost, so headers/request-id cover every response.
    app.add_middleware(BodySizeLimitMiddleware)
