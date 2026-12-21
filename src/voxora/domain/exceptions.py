"""Typed exceptions for Voxora AI."""

from __future__ import annotations


class VoxoraError(Exception):
    code: str = "internal_error"
    status_code: int = 500

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code


# Backward-compat alias
AegisError = VoxoraError


class AuthError(VoxoraError):
    code = "unauthorized"
    status_code = 401


class ForbiddenError(VoxoraError):
    code = "forbidden"
    status_code = 403


class NotFoundError(VoxoraError):
    code = "not_found"
    status_code = 404


class RateLimitError(VoxoraError):
    code = "rate_limited"
    status_code = 429


class ProviderError(VoxoraError):
    code = "provider_error"
    status_code = 502


class CircuitOpenError(ProviderError):
    code = "circuit_open"
    status_code = 503


class ValidationError(VoxoraError):
    code = "validation_error"
    status_code = 400
