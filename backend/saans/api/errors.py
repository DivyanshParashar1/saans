"""API errors: each maps to a status code and the ``{"error": {"code", "message"}}`` body."""

from __future__ import annotations


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}


def bad_request(message: str, **extra) -> ApiError:
    return ApiError(400, "BAD_REQUEST", message, extra)


def forbidden(message: str) -> ApiError:
    return ApiError(403, "FORBIDDEN", message)


def not_found(message: str) -> ApiError:
    return ApiError(404, "NOT_FOUND", message)
