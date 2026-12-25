"""Repository for cloud_accounts and account_assets tables."""

from __future__ import annotations

from db.connection import db_session, get_connection


def list_active_accounts() -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, alias, access_key, access_secret FROM cloud_accounts WHERE is_active = 1 ORDER BY id"
        ).fetchall()
        return [
            {
                "id": r[0],
                "alias": r[1],
                "access_key": str(r[2]).strip(),
                "access_secret": str(r[3]).strip(),
            }
            for r in rows
        ]
    finally:
        conn.close()


def get_account_credentials(account_id: int) -> tuple[str, str] | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT access_key, access_secret FROM cloud_accounts WHERE id = ? AND is_active = 1",
            (account_id,),
        ).fetchone()
        if not row:
            return None
        return str(row[0]).strip(), str(row[1]).strip()
    finally:
        conn.close()


def add_cloud_account(alias: str, access_key: str, access_secret: str) -> int:
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO cloud_accounts (alias, access_key, access_secret, is_active) VALUES (?, ?, ?, 1)",
            (alias.strip(), access_key.strip(), access_secret.strip()),
        )
        return int(cur.lastrowid)


def upsert_account_assets(account_id: int, region_id: str, running_count: int, stopped_count: int) -> None:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO account_assets (account_id, region_id, running_count, stopped_count, last_sync_time)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(account_id, region_id)
            DO UPDATE SET
                running_count=excluded.running_count,
                stopped_count=excluded.stopped_count,
                last_sync_time=CURRENT_TIMESTAMP
            """,
            (account_id, region_id, int(running_count), int(stopped_count)),
        )


def increment_running_assets(account_id: int, region_id: str) -> None:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO account_assets (account_id, region_id, running_count, stopped_count)
            VALUES (?, ?, 1, 0)
            ON CONFLICT(account_id, region_id)
            DO UPDATE SET running_count = running_count + 1
            """,
            (account_id, region_id),
        )
