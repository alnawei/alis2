"""Repository for launch_templates table."""

from __future__ import annotations

from core.logging_setup import get_logger
from core.security import sanitize_text
from db.connection import db_session, get_connection

logger = get_logger("MG_Bot.DB")


def add_template(account_id: int, region_id: str, region_name: str, template_id: str) -> None:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO launch_templates (account_id, region_id, region_name, template_id)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(account_id, region_id) DO UPDATE SET
                region_name = excluded.region_name,
                template_id = excluded.template_id
            """,
            (account_id, region_id, region_name, template_id),
        )


def get_template_id(account_id: int, region_id: str) -> str | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT template_id FROM launch_templates WHERE account_id = ? AND (region_id = ? OR region_name = ?)",
            (account_id, region_id, region_id),
        ).fetchone()
        return row[0] if row else None
    except Exception as e:
        logger.error("查询模板失败: %s", sanitize_text(str(e)))
        return None
    finally:
        conn.close()


def get_all_templates() -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT region_id, region_name, template_id, account_id FROM launch_templates").fetchall()
        return [
            {"region_id": r[0], "region_name": r[1], "template_id": r[2], "account_id": r[3]}
            for r in rows
        ]
    except Exception as e:
        logger.error("获取所有模板失败: %s", sanitize_text(str(e)))
        return []
    finally:
        conn.close()


def get_template(region_id: str) -> str | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT template_id FROM launch_templates WHERE region_id = ?", (region_id,)).fetchone()
        return row[0] if row else None
    except Exception as e:
        logger.error("获取模板失败 region_id=%s: %s", region_id, sanitize_text(str(e)))
        return None
    finally:
        conn.close()


def list_account_template_status(region_id: str) -> list[tuple[str, str | None]]:
    """Return [(account_alias, template_id_or_None), ...] for all active cloud accounts in region_id."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT c.alias, l.template_id
            FROM cloud_accounts c
            LEFT JOIN launch_templates l
              ON c.id = l.account_id AND l.region_id = ?
            WHERE c.is_active = 1
            ORDER BY c.id ASC
            """,
            (region_id,),
        ).fetchall()
        return [(r[0], r[1]) for r in rows]
    finally:
        conn.close()


def delete_template(region_id: str) -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM launch_templates WHERE region_id = ?", (region_id,))


clear_region_templates = delete_template
