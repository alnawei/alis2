"""Repository for billing_orders table (atomic SQLite idempotency locks & cloud RequestId audit)."""

from __future__ import annotations

import secrets
import sqlite3
import uuid

from core.security import sanitize_text
from db.connection import db_session, get_connection, get_db_path
from db.schema import ensure_billing_orders_table

_BILLING_ORDER_COLUMNS = (
    "order_id",
    "order_type",
    "dedup_key",
    "account_id",
    "region_id",
    "instance_id",
    "plan_summary",
    "client_token",
    "status",
    "cloud_request_id",
    "cloud_order_id",
    "result_instance_id",
    "error_msg",
    "created_at",
    "updated_at",
)

_AMBIGUOUS_ERROR_MARKERS = (
    "timed out",
    "timeout",
    "readtimeout",
    "connecttimeout",
    "connection aborted",
    "connection reset",
    "remotedisconnected",
    "broken pipe",
    "unexpected eof",
)


def is_ambiguous_cloud_error(exc_or_msg) -> bool:
    if isinstance(exc_or_msg, TimeoutError):
        return True
    text = str(exc_or_msg or "").lower()
    return any(marker in text for marker in _AMBIGUOUS_ERROR_MARKERS)


def _row_to_order(row) -> dict | None:
    if not row:
        return None
    return dict(zip(_BILLING_ORDER_COLUMNS, row))


def get_billing_order(order_id: str) -> dict | None:
    conn = get_connection()
    try:
        ensure_billing_orders_table(conn)
        cur = conn.execute(
            f"SELECT {', '.join(_BILLING_ORDER_COLUMNS)} FROM billing_orders WHERE order_id = ?",
            (order_id,),
        )
        return _row_to_order(cur.fetchone())
    finally:
        conn.close()


def find_blocking_order(dedup_key: str) -> dict | None:
    conn = get_connection()
    try:
        ensure_billing_orders_table(conn)
        cur = conn.execute(
            f"SELECT {', '.join(_BILLING_ORDER_COLUMNS)} FROM billing_orders "
            "WHERE dedup_key = ? AND status IN ('SUBMITTING', 'UNKNOWN') "
            "ORDER BY created_at DESC LIMIT 1",
            (dedup_key,),
        )
        return _row_to_order(cur.fetchone())
    finally:
        conn.close()


def create_billing_order(
    order_type: str,
    dedup_key: str,
    account_id: int = 0,
    region_id: str = "",
    instance_id: str = "",
    plan_summary: str = "",
) -> dict:
    order_id = f"ord_{secrets.token_hex(6)}"
    client_token = uuid.uuid4().hex
    with db_session() as conn:
        ensure_billing_orders_table(conn)
        conn.execute(
            """
            INSERT INTO billing_orders (
                order_id, order_type, dedup_key, account_id, region_id,
                instance_id, plan_summary, client_token, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_CONFIRM')
            """,
            (
                order_id,
                order_type,
                dedup_key,
                int(account_id or 0),
                region_id or "",
                instance_id or "",
                plan_summary or "",
                client_token,
            ),
        )
    return get_billing_order(order_id)


def claim_billing_order_for_submit(order_id: str) -> tuple[bool, dict | None, str]:
    conn = sqlite3.connect(get_db_path(), timeout=5.0, isolation_level=None)
    try:
        ensure_billing_orders_table(conn)
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            f"SELECT {', '.join(_BILLING_ORDER_COLUMNS)} FROM billing_orders WHERE order_id = ?",
            (order_id,),
        )
        order = _row_to_order(cur.fetchone())
        if not order:
            conn.execute("ROLLBACK")
            return False, None, "订单不存在或已过期，请重新发起。"

        if order["status"] != "PENDING_CONFIRM":
            conn.execute("ROLLBACK")
            return False, order, f"该订单当前状态为 {order['status']}，已阻止重复提交。"

        block_cur = conn.execute(
            f"SELECT {', '.join(_BILLING_ORDER_COLUMNS)} FROM billing_orders "
            "WHERE dedup_key = ? AND order_id != ? AND status IN ('SUBMITTING', 'UNKNOWN') "
            "ORDER BY created_at DESC LIMIT 1",
            (order["dedup_key"], order_id),
        )
        blocking = _row_to_order(block_cur.fetchone())
        if blocking:
            conn.execute("ROLLBACK")
            return (
                False,
                blocking,
                f"检测到存在未完成或状态不明确的同类订单 ({blocking['order_id']}，状态: {blocking['status']})，"
                "为防止重复扣费已阻断下单，请先核实阿里云控制台订单状态。",
            )

        upd = conn.execute(
            "UPDATE billing_orders SET status = 'SUBMITTING', updated_at = CURRENT_TIMESTAMP "
            "WHERE order_id = ? AND status = 'PENDING_CONFIRM'",
            (order_id,),
        )
        if upd.rowcount != 1:
            conn.execute("ROLLBACK")
            return False, order, "订单状态已变化，已阻止并发重复提交。"

        conn.execute("COMMIT")
        order["status"] = "SUBMITTING"
        return True, order, ""
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def cancel_billing_order(order_id: str) -> tuple[bool, dict | None]:
    conn = sqlite3.connect(get_db_path(), timeout=5.0, isolation_level=None)
    try:
        ensure_billing_orders_table(conn)
        conn.execute("BEGIN IMMEDIATE")
        upd = conn.execute(
            "UPDATE billing_orders SET status = 'CANCELLED', updated_at = CURRENT_TIMESTAMP "
            "WHERE order_id = ? AND status = 'PENDING_CONFIRM'",
            (order_id,),
        )
        cur = conn.execute(
            f"SELECT {', '.join(_BILLING_ORDER_COLUMNS)} FROM billing_orders WHERE order_id = ?",
            (order_id,),
        )
        order = _row_to_order(cur.fetchone())
        conn.execute("COMMIT")
        return upd.rowcount == 1, order
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def finalize_billing_order(
    order_id: str,
    status: str,
    cloud_request_id: str = "",
    cloud_order_id: str = "",
    result_instance_id: str = "",
    error_msg: str = "",
) -> None:
    """Finalize an in-flight billing order. Terminal SUCCESS/CANCELLED records are immutable."""
    safe_err = sanitize_text(error_msg)[:1000] if error_msg else ""
    with db_session() as conn:
        ensure_billing_orders_table(conn)
        conn.execute(
            """
            UPDATE billing_orders
            SET status = ?,
                cloud_request_id = COALESCE(NULLIF(?, ''), cloud_request_id),
                cloud_order_id = COALESCE(NULLIF(?, ''), cloud_order_id),
                result_instance_id = COALESCE(NULLIF(?, ''), result_instance_id),
                error_msg = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE order_id = ?
              AND status NOT IN ('SUCCESS', 'CANCELLED')
            """,
            (
                status,
                str(cloud_request_id or ""),
                str(cloud_order_id or ""),
                str(result_instance_id or ""),
                safe_err,
                order_id,
            ),
        )
