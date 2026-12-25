"""Repository for custom_servers table (atomic sync with ecs_business)."""

from __future__ import annotations

from db.connection import db_session, get_connection
from db.repositories.instance_repo import get_business_data, update_business_data


def add_custom_server(instance_id: str, ip: str, password: str) -> None:
    with db_session() as conn:
        conn.execute(
            "REPLACE INTO custom_servers (instance_id, ip, root_password) VALUES (?, ?, ?)",
            (instance_id, ip, password),
        )
    get_business_data(instance_id)
    update_business_data(instance_id, "ip", ip)
    update_business_data(instance_id, "instance_type", "ssh")


def get_custom_server_password(instance_id: str) -> str:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT root_password FROM custom_servers WHERE instance_id = ?",
            (instance_id,),
        ).fetchone()
        return row[0] if row and row[0] else ""
    finally:
        conn.close()


def get_custom_server_record(instance_id: str) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT instance_id, ip, root_password FROM custom_servers WHERE instance_id = ?",
            (instance_id,),
        ).fetchone()
        if not row:
            return None
        return {"instance_id": row[0], "ip": row[1], "root_password": row[2] or ""}
    finally:
        conn.close()


def get_all_custom_servers() -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT instance_id, ip FROM custom_servers").fetchall()
        return [{"id": r[0], "ip": r[1], "status": "Running"} for r in rows]
    finally:
        conn.close()


def delete_custom_server(instance_id: str) -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM custom_servers WHERE instance_id = ?", (instance_id,))
        conn.execute("DELETE FROM ecs_business WHERE instance_id = ?", (instance_id,))
