"""Application error hierarchy and safe FastAPI exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.redaction import redact_value


class AppError(Exception):
    """Base application error serialized safely as ErrorEnvelope."""

    status_code: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}


class AuthError(AppError):
    status_code = 401
    code = "UNAUTHORIZED"


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"


class ValidationAppError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"


class BlockedError(AppError):
    status_code = 424
    code = "BLOCKED"


class ProviderError(AppError):
    status_code = 503
    code = "PROVIDER_UNAVAILABLE"


def _extract_request_id(request: Request) -> str:
    ctx = getattr(request.state, "context", None)
    if ctx is not None and getattr(ctx, "request_id", None):
        return str(ctx.request_id)
    header_rid = request.headers.get("X-Request-Id")
    if header_rid:
        return header_rid
    return "req-unknown"


def _build_error_payload(
    *,
    code: str,
    message: str,
    request_id: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "message": str(redact_value(message)),
        "request_id": request_id,
        "details": redact_value(details or {}),
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Register safe FastAPI exception handlers returning ErrorEnvelope without stack traces or secrets."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_build_error_payload(
                code=exc.code,
                message=exc.message,
                request_id=_extract_request_id(request),
                details=exc.details,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": err.get("msg", "Invalid input"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_build_error_payload(
                code="VALIDATION_ERROR",
                message="Request validation failed",
                request_id=_extract_request_id(request),
                details={"errors": safe_errors},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code = "HTTP_ERROR"
        if exc.status_code == 401:
            code = "UNAUTHORIZED"
        elif exc.status_code == 403:
            code = "FORBIDDEN"
        elif exc.status_code == 404:
            code = "NOT_FOUND"
        elif exc.status_code == 409:
            code = "CONFLICT"
        return JSONResponse(
            status_code=exc.status_code,
            content=_build_error_payload(
                code=code,
                message=str(exc.detail) if exc.detail else "HTTP error",
                request_id=_extract_request_id(request),
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Never expose raw exception message/stack trace to clients in case it carries internals
        return JSONResponse(
            status_code=500,
            content=_build_error_payload(
                code="INTERNAL_ERROR",
                message="Internal server error",
                request_id=_extract_request_id(request),
                details={"error_type": type(exc).__name__},
            ),
        )
