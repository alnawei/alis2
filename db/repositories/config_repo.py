"""Repository for sys_config table and centralized global Root password storage."""

from __future__ import annotations

import config
from core.logging_setup import get_logger
from core.security import sanitize_text
from db.connection import db_session, get_connection

logger = get_logger("MG_Bot.DB")


def get_sys_config(key: str, default: str = "") -> str:
    conn = get_connection()
    try:
        row = conn.execute("SELECT value FROM sys_config WHERE key = ?", (key,)).fetchone()
        if row and row[0] is not None and str(row[0]).strip() != "":
            return str(row[0]).strip()
        return default
    except Exception as e:
        logger.error("读取系统配置失败 key=%s: %s", key, sanitize_text(str(e)))
        return default
    finally:
        conn.close()


def set_sys_config(key: str, value: str) -> None:
    with db_session() as conn:
        conn.execute(
            "INSERT INTO sys_config (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )


def get_global_root_password() -> str:
    """Read global fixed Root password from sys_config first, falling back to .env."""
    db_pwd = get_sys_config("default_password", "")
    if db_pwd:
        return db_pwd
    return config.GLOBAL_ROOT_PASSWORD


def set_global_root_password(new_password: str) -> None:
    cleaned = (new_password or "").strip()
    if not cleaned:
        raise ValueError("全局 Root 密码不能为空")
    set_sys_config("default_password", cleaned)
