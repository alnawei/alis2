"""Unified exception hierarchy for aaali-s."""

from __future__ import annotations


class AppError(RuntimeError):
    """Base application error."""


class ConfigError(AppError):
    """Configuration or missing required settings error."""


class DatabaseError(AppError):
    """Database access or integrity error."""


class CloudAPIError(AppError):
    """Aliyun OpenAPI call error."""


class SSHExecError(AppError):
    """Remote SSH connection or execution error."""


class XUIError(AppError):
    """3x-ui HTTP API or panel management error."""


class OrderConflictError(AppError):
    """Idempotency / duplicate paid order conflict error."""
