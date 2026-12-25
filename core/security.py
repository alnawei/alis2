"""Sensitive information redaction, masking, and credential validation helpers."""

from __future__ import annotations

import logging
import os
import re

_TOKEN_RE = re.compile(r"\b\d{7,}:[A-Za-z0-9_-]{20,}\b")
_ALIYUN_AK_RE = re.compile(r"\bLTAI[A-Za-z0-9]{12,}\b")
_URI_AUTH_RE = re.compile(r"(https?|socks5?|socks)://([^:\s/@]+):([^@\s/]+)@")
_PLACEHOLDER_MARKERS = ("请修改", "xxxx", "your_", "placeholder")


def collect_runtime_secrets() -> list[str]:
    """Collect configured secret values from environment for redaction."""
    secrets: list[str] = []
    for key in (
        "BOT_TOKEN",
        "ALIYUN_ACCESS_KEY_ID",
        "ALIYUN_ACCESS_KEY_SECRET",
        "GLOBAL_ROOT_PASSWORD",
        "ROOT_PASSWORD",
        "SSH_PASSWORD",
        "XUI_DEFAULT_PASSWORD",
    ):
        val = (os.getenv(key) or "").strip()
        if len(val) >= 4:
            secrets.append(val)
    return secrets


def sanitize_text(text: str) -> str:
    """Redact bot tokens, Aliyun AKs, embedded proxy credentials, and configured secrets."""
    if not text:
        return ""
    masked = str(text)
    masked = _TOKEN_RE.sub("<BOT_TOKEN_REDACTED>", masked)
    masked = _ALIYUN_AK_RE.sub("<ALIYUN_AK_REDACTED>", masked)
    masked = _URI_AUTH_RE.sub(r"\1://\2:****@", masked)
    for secret in collect_runtime_secrets():
        if secret in masked:
            masked = masked.replace(secret, "******")
    return masked


def mask_secret(value: str) -> str:
    """Return display-safe masked form of a secret string."""
    if not value:
        return "-"
    if len(value) <= 8:
        return "********"
    return f"{value[:4]}...{value[-4:]}"


def mask_password_short(value: str) -> str:
    """Short mask for Telegram settings display."""
    if not value:
        return "未配置"
    if len(value) <= 4:
        return "****"
    return f"{value[:2]}****{value[-2:]}"


def is_valid_credential(value: str) -> bool:
    """Validate that an AccessKey / Secret is non-empty and not a template placeholder."""
    cleaned = (value or "").strip()
    if len(cleaned) < 8:
        return False
    lowered = cleaned.lower()
    return not any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


class SensitiveDataFilter(logging.Filter):
    """Global logging filter that redacts credentials before log emission."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            safe_msg = sanitize_text(msg)
            if safe_msg != msg:
                record.msg = safe_msg
                record.args = ()
        except Exception:
            pass
        return True
