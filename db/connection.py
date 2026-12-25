"""Unified SQLite connection management, transaction context, and empty-DB safety guard."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager

import config


def get_db_path() -> str:
    """Return active DB path from centralized config."""
    return config.DB_PATH


def get_connection(timeout: float = 5.0) -> sqlite3.Connection:
    """Open a SQLite connection with busy timeout (auto-creating parent dir if needed)."""
    db_path = get_db_path()
    parent = os.path.dirname(db_path)
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)
    return sqlite3.connect(db_path, timeout=timeout)


@contextmanager
def db_session(timeout: float = 5.0):
    """Context manager guaranteeing commit on success, rollback on error, and close always."""
    conn = get_connection(timeout=timeout)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def guard_against_silent_empty_db() -> None:
    """
    Prevent silently creating an empty DB when DB_PATH is not explicitly set
    and a legacy production DB file already exists on the host.
    """
    db_path = get_db_path()
    if getattr(config, "DB_PATH_EXPLICIT", False) or os.path.exists(db_path):
        return
    if os.getenv("ALLOW_NEW_DB_WITH_LEGACY_PRESENT") == "1":
        return
    existing_legacy = [
        p
        for p in getattr(config, "LEGACY_DB_CANDIDATES", ())
        if os.path.abspath(p) != os.path.abspath(db_path) and os.path.exists(p)
    ]
    if existing_legacy:
        raise RuntimeError(
            f"检测到历史数据库文件 {existing_legacy}，但当前 DB_PATH={db_path} 尚未创建。"
            "为防止意外创建空库导致数据错位，请在 .env 中显式配置正确的 DB_PATH。"
        )
