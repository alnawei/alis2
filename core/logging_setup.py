"""Unified logging configuration with sensitive-data redaction."""

from __future__ import annotations

import logging

from core.security import SensitiveDataFilter

_LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
_SENSITIVE_FILTER = SensitiveDataFilter()


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure root logging and attach the redaction filter idempotently."""
    logging.basicConfig(level=level, format=_LOG_FORMAT)
    root = logging.getLogger()
    for handler in root.handlers:
        if _SENSITIVE_FILTER not in handler.filters:
            handler.addFilter(_SENSITIVE_FILTER)

    logger = logging.getLogger("MG_Bot")
    if _SENSITIVE_FILTER not in logger.filters:
        logger.addFilter(_SENSITIVE_FILTER)
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the MG_Bot hierarchy with redaction enabled."""
    logger = logging.getLogger(name)
    if _SENSITIVE_FILTER not in logger.filters:
        logger.addFilter(_SENSITIVE_FILTER)
    return logger
