"""Typed HTTP error classes and FastAPI exception handlers for Agent Session Manager modules."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """Base HTTP-mapped domain error raised by module services."""

    status_code: int = 400

    def __init__(self, detail: str, status_code: int | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code


class BadRequest(ApiError):
    status_code = 400


class Forbidden(ApiError):
    status_code = 403


class NotFound(ApiError):
    status_code = 404


class Conflict(ApiError):
    status_code = 409


def register_error_handlers(app: FastAPI) -> None:
    """Register FastAPI handlers for typed `ApiError` subclasses (never bare `ValueError`)."""

    async def _handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    for exc_cls in (BadRequest, Forbidden, NotFound, Conflict, ApiError):
        app.add_exception_handler(exc_cls, _handle_api_error)
