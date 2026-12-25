"""Repository for xui_panels table (preserving existing node credentials)."""

from __future__ import annotations

import socket
import sys
from typing import Any, Optional

import config
from core.logging_setup import get_logger
from core.security import sanitize_text
from db.connection import get_connection as _default_get_connection
from db.schema import ensure_xui_panels_table

logger = get_logger("MG_Bot.DB.Panel")


def _open_conn():
    # Respect runtime monkeypatches on db.get_connection without introducing a circular import
    db_mod = sys.modules.get("db")
    fn = getattr(db_mod, "get_connection", None) if db_mod is not None else None
    if callable(fn):
        return fn()
    return _default_get_connection()


def is_valid_ip(ip: Optional[str]) -> bool:
    if not ip:
        return False
    ip_str = str(ip).strip()
    if ip_str in {"0.0.0.0", "", "None", "127.0.0.1"} or "0.0.0" in ip_str or "分配" in ip_str:
        return False
    try:
        socket.inet_aton(ip_str)
        return True
    except OSError:
        return False


def ensure_panel_table() -> None:
    conn = _open_conn()
    try:
        ensure_xui_panels_table(conn)
        conn.execute("DELETE FROM xui_panels WHERE ip = '0.0.0.0' OR ip LIKE '%0.0.0%' OR ip IS NULL")
        conn.commit()
    except Exception as e:
        logger.error("Init panel table failed: %s", sanitize_text(str(e)))
    finally:
        conn.close()


def get_panel_record(instance_id: str) -> Optional[dict[str, Any]]:
    conn = _open_conn()
    try:
        ensure_xui_panels_table(conn)
        cur = conn.execute(
            "SELECT instance_id, ip, username, password, port, base_path, scheme, installed, "
            "version, xray_version, parent_route, panel_commit FROM xui_panels WHERE instance_id = ?",
            (instance_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        keys = [
            "instance_id", "ip", "username", "password", "port",
            "base_path", "scheme", "installed", "version", "xray_version", "parent_route", "panel_commit",
        ]
        return dict(zip(keys, row))
    except Exception as e:
        logger.error("get_panel_record failed (%s): %s", instance_id, sanitize_text(str(e)))
        return None
    finally:
        conn.close()


def remember_node_context(
    instance_id: str,
    ip: Optional[str] = None,
    parent_route: Optional[str] = None,
) -> None:
    """Record node IP and return route without touching existing panel credentials."""
    conn = _open_conn()
    try:
        ensure_xui_panels_table(conn)
        existing = conn.execute(
            "SELECT ip, parent_route FROM xui_panels WHERE instance_id = ?",
            (instance_id,),
        ).fetchone()
        valid_ip = str(ip).strip() if is_valid_ip(ip) else None
        if existing:
            new_ip = valid_ip or existing[0]
            new_route = parent_route or existing[1]
            conn.execute(
                "UPDATE xui_panels SET ip = ?, parent_route = ?, updated_at = CURRENT_TIMESTAMP WHERE instance_id = ?",
                (new_ip, new_route, instance_id),
            )
            conn.commit()
        elif valid_ip:
            conn.execute(
                """
                INSERT INTO xui_panels
                  (instance_id, ip, username, password, port, base_path, scheme,
                   installed, version, xray_version, parent_route, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'http', 0, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    instance_id,
                    valid_ip,
                    config.XUI_DEFAULT_USERNAME,
                    config.XUI_DEFAULT_PASSWORD,
                    config.XUI_DEFAULT_PORT,
                    config.XUI_DEFAULT_BASE_PATH,
                    config.XUI_TARGET_VERSION,
                    config.XUI_XRAY_VERSION,
                    parent_route,
                ),
            )
            conn.commit()
    except Exception as e:
        logger.error("remember_node_context failed (%s): %s", instance_id, sanitize_text(str(e)))
    finally:
        conn.close()


def save_panel_record(
    instance_id: str,
    ip: str,
    username: str,
    password: str,
    port: int,
    base_path: str = "/",
    scheme: str = "http",
    parent_route: Optional[str] = None,
    version: Optional[str] = None,
    xray_version: Optional[str] = None,
    panel_commit: str = "",
) -> None:
    if not is_valid_ip(ip):
        return
    conn = _open_conn()
    try:
        ensure_xui_panels_table(conn)
        conn.execute(
            """
            INSERT INTO xui_panels
              (instance_id, ip, username, password, port, base_path, scheme,
               installed, version, xray_version, parent_route, panel_commit, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(instance_id) DO UPDATE SET
               ip=excluded.ip,
               username=excluded.username,
               password=excluded.password,
               port=excluded.port,
               base_path=excluded.base_path,
               scheme=excluded.scheme,
               installed=1,
               version=excluded.version,
               xray_version=excluded.xray_version,
               parent_route=COALESCE(excluded.parent_route, xui_panels.parent_route),
               panel_commit=COALESCE(NULLIF(excluded.panel_commit, ''), xui_panels.panel_commit),
               updated_at=CURRENT_TIMESTAMP
            """,
            (
                instance_id,
                ip,
                username,
                password,
                port,
                base_path,
                scheme,
                version or config.XUI_TARGET_VERSION,
                xray_version or config.XUI_XRAY_VERSION,
                parent_route,
                panel_commit or "",
            ),
        )
        conn.commit()
    except Exception as e:
        logger.error("save_panel_record failed (%s): %s", instance_id, sanitize_text(str(e)))
    finally:
        conn.close()


def mark_panel_uninstalled(instance_id: str) -> None:
    ensure_panel_table()
    conn = _open_conn()
    try:
        conn.execute(
            "UPDATE xui_panels SET installed=0, updated_at=CURRENT_TIMESTAMP WHERE instance_id=?",
            (instance_id,),
        )
        conn.commit()
    finally:
        conn.close()
