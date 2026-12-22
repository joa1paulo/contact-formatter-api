"""Global FastAPI exception handlers producing standardized ErrorResponse JSON."""

import logging
from datetime import UTC, datetime
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from br_contact_formatter.api.schemas import ErrorResponse
from br_contact_formatter.exceptions.domain_errors import AppError

_LOGGER = logging.getLogger("br_contact_formatter.exceptions")


def _reason_phrase(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "Error"


def build_error_response(
    status_code: int,
    message: str,
    path: str,
    field_errors: dict[str, str] | None = None,
) -> JSONResponse:
    """Create a JSONResponse adhering strictly to ErrorResponse."""
    payload = ErrorResponse(
        timestamp=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        status=status_code,
        error=_reason_phrase(status_code),
        message=message,
        path=path,
        field_errors=field_errors or {},
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump())


def register_exception_handlers(app: FastAPI) -> None:
    """Attach global error handlers to the FastAPI application."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return build_error_response(
            status_code=exc.status_code,
            message=exc.message,
            path=request.url.path,
            field_errors=exc.field_errors,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        field_errors: dict[str, str] = {}
        for err in exc.errors():
            loc = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path")]
            key = ".".join(loc) if loc else "request"
            field_errors[key] = err.get("msg", "Valor inválido.")
        return build_error_response(
            status_code=422,
            message="Os dados enviados são inválidos. Confira os campos e tente novamente.",
            path=request.url.path,
            field_errors=field_errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = str(exc.detail) if exc.detail else _reason_phrase(exc.status_code)
        return build_error_response(
            status_code=exc.status_code,
            message=message,
            path=request.url.path,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        _LOGGER.exception("Unhandled error on %s %s", request.method, request.url.path)
        return build_error_response(
            status_code=500,
            message="Ocorreu um erro interno inesperado. Tente novamente em instantes.",
            path=request.url.path,
        )
