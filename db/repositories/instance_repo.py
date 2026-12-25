"""Repository for ecs_business table (ECS, SWAS, and custom SSH metadata & billing)."""

from __future__ import annotations

import calendar
from datetime import datetime

from core.logging_setup import get_logger
from core.security import sanitize_text
from db.connection import db_session, get_connection

logger = get_logger("MG_Bot.DB")

ALLOWED_BUSINESS_FIELDS = frozenset(
    {
        "name",
        "region_id",
        "ip",
        "reset_day",
        "traffic_limit_gb",
        "expire_time",
        "traffic_start_time",
        "account_id",
        "instance_type",
    }
)


def get_active_servers(user_id: int = 0) -> list[dict]:
    """Return managed servers including billing fields for both node center and traffic summary."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT instance_id, name, region_id, ip, account_id, reset_day, traffic_limit_gb, expire_time, traffic_start_time "
            "FROM ecs_business"
        ).fetchall()
        return [
            {
                "instance_id": r[0],
                "name": r[1] or f"实例-{r[0][-4:]}",
                "region": r[2] or "cn-hongkong",
                "region_id": r[2] or "cn-hongkong",
                "ip": r[3] or "0.0.0.0",
                "account_id": r[4] or 1,
                "reset_day": r[5],
                "traffic_limit_gb": r[6] if r[6] is not None else 500,
                "expire_time": r[7] or "",
                "traffic_start_time": r[8] or "",
            }
            for r in rows
        ]
    except Exception as e:
        logger.error("查询服务器列表失败: %s", sanitize_text(str(e)))
        return []
    finally:
        conn.close()


def get_business_data(instance_id: str) -> dict:
    """Fetch local billing metadata for an instance, auto-initializing natural month defaults if missing."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT reset_day, traffic_limit_gb, expire_time, traffic_start_time "
            "FROM ecs_business WHERE instance_id = ?",
            (instance_id,),
        )
        row = cursor.fetchone()
        if row:
            return {
                "reset_day": row[0],
                "traffic_limit_gb": row[1],
                "expire_time": row[2],
                "traffic_start_time": row[3],
            }

        now = datetime.now()
        year, month, day = now.year, now.month, now.day
        if month == 12:
            next_month, next_year = 1, year + 1
        else:
            next_month, next_year = month + 1, year
        last_day_of_next = calendar.monthrange(next_year, next_month)[1]
        next_day = min(day, last_day_of_next)

        default_expire = now.replace(year=next_year, month=next_month, day=next_day).strftime("%Y-%m-%d")
        default_reset = min(day, 28)
        default_start = now.strftime("%Y-%m-%d %H:%M:%S")

        cursor.execute(
            """
            INSERT INTO ecs_business (instance_id, reset_day, traffic_limit_gb, expire_time, traffic_start_time)
            VALUES (?, ?, ?, ?, ?)
            """,
            (instance_id, default_reset, 500, default_expire, default_start),
        )
        conn.commit()
        return {
            "reset_day": default_reset,
            "traffic_limit_gb": 500,
            "expire_time": default_expire,
            "traffic_start_time": default_start,
        }
    except Exception as e:
        logger.error("获取/初始化业务数据失败 instance_id=%s: %s", instance_id, sanitize_text(str(e)))
        return {}
    finally:
        conn.close()


def update_business_data(instance_id: str, field: str, value) -> None:
    """Update a single whitelisted column in ecs_business."""
    if field not in ALLOWED_BUSINESS_FIELDS:
        logger.error("非法尝试修改非白名单字段: %s", field)
        raise ValueError(f"Invalid field name: {field}")

    with db_session() as conn:
        conn.execute(f"UPDATE ecs_business SET {field} = ? WHERE instance_id = ?", (value, instance_id))


def get_instance_location(instance_id: str) -> tuple[int, str] | None:
    """Return (account_id, region_id) hint for an instance if recorded."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT account_id, region_id FROM ecs_business WHERE instance_id = ? LIMIT 1",
            (instance_id,),
        ).fetchone()
        if row and row[0] and row[1]:
            return int(row[0]), str(row[1])
        return None
    finally:
        conn.close()


def get_instance_credentials_and_region(instance_id: str) -> tuple[str, str, str] | None:
    """Join ecs_business with cloud_accounts to fetch (ak, sk, region_id)."""
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT c.access_key, c.access_secret, e.region_id
            FROM ecs_business e
            JOIN cloud_accounts c ON e.account_id = c.id
            WHERE TRIM(e.instance_id) = TRIM(?)
            """,
            (instance_id,),
        ).fetchone()
        if not row or not row[0] or not row[1]:
            return None
        return str(row[0]).strip(), str(row[1]).strip(), str(row[2] or "cn-hongkong")
    finally:
        conn.close()


def delete_instance_record(instance_id: str) -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM ecs_business WHERE instance_id = ?", (instance_id,))
