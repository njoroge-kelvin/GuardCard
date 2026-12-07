import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


error_log = logging.getLogger("guardcard.error")


async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's default 422 body echoes the rejected ``input`` -- which for the tokenize
    endpoint would be the raw PAN (or a CVV). Return only location + message + type."""
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


async def _unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
    error_log.error("unhandled exception", exc_info=exc)  # formatter redacts PAN/secret-shaped text
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def install(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _unhandled_handler)
