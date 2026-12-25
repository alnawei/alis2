"""Repository for region_network_infra table (cached VPC / VSwitch / SecurityGroup per account+region)."""

from __future__ import annotations

from core.logging_setup import get_logger
from core.security import sanitize_text
from db.connection import db_session, get_connection
from db.schema import ensure_region_network_table

logger = get_logger("MG_Bot.DB.Network")


def get_region_network(account_id: int, region_id: str) -> dict | None:
    conn = get_connection()
    try:
        ensure_region_network_table(conn)
        row = conn.execute(
            """
            SELECT account_id, region_id, region_name, zone_id, vpc_id, vswitch_id, security_group_id
            FROM region_network_infra
            WHERE account_id = ? AND region_id = ?
            LIMIT 1
            """,
            (int(account_id), str(region_id).strip()),
        ).fetchone()
        if not row:
            return None
        return {
            "account_id": row[0],
            "region_id": row[1],
            "region_name": row[2],
            "zone_id": row[3],
            "vpc_id": row[4],
            "vswitch_id": row[5],
            "security_group_id": row[6],
        }
    except Exception as e:
        logger.error("读取地域网络缓存失败 (%s/%s): %s", account_id, region_id, sanitize_text(str(e)))
        return None
    finally:
        conn.close()


def upsert_region_network(
    account_id: int,
    region_id: str,
    region_name: str,
    zone_id: str,
    vpc_id: str,
    vswitch_id: str,
    security_group_id: str,
) -> None:
    with db_session() as conn:
        ensure_region_network_table(conn)
        conn.execute(
            """
            INSERT INTO region_network_infra
              (account_id, region_id, region_name, zone_id, vpc_id, vswitch_id, security_group_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(account_id, region_id) DO UPDATE SET
              region_name = excluded.region_name,
              zone_id = excluded.zone_id,
              vpc_id = excluded.vpc_id,
              vswitch_id = excluded.vswitch_id,
              security_group_id = excluded.security_group_id,
              updated_at = CURRENT_TIMESTAMP
            """,
            (
                int(account_id),
                str(region_id).strip(),
                str(region_name or region_id).strip(),
                str(zone_id).strip(),
                str(vpc_id).strip(),
                str(vswitch_id).strip(),
                str(security_group_id).strip(),
            ),
        )


def delete_region_network(account_id: int, region_id: str) -> None:
    with db_session() as conn:
        ensure_region_network_table(conn)
        conn.execute(
            "DELETE FROM region_network_infra WHERE account_id = ? AND region_id = ?",
            (int(account_id), str(region_id).strip()),
        )


def clear_region_networks(region_id: str) -> None:
    with db_session() as conn:
        ensure_region_network_table(conn)
        conn.execute("DELETE FROM region_network_infra WHERE region_id = ?", (str(region_id).strip(),))


def list_account_network_status(region_id: str) -> list[dict]:
    """Return active accounts joined with cached VPC/VSwitch/SG infra for region_id."""
    conn = get_connection()
    try:
        ensure_region_network_table(conn)
        rows = conn.execute(
            """
            SELECT c.id, c.alias, n.vpc_id, n.vswitch_id, n.security_group_id, n.zone_id
            FROM cloud_accounts c
            LEFT JOIN region_network_infra n
              ON c.id = n.account_id AND n.region_id = ?
            WHERE c.is_active = 1
            ORDER BY c.id ASC
            """,
            (str(region_id).strip(),),
        ).fetchall()
        return [
            {
                "account_id": r[0],
                "alias": r[1],
                "vpc_id": r[2],
                "vswitch_id": r[3],
                "security_group_id": r[4],
                "zone_id": r[5],
            }
            for r in rows
        ]
    finally:
        conn.close()
