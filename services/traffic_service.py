"""Local billing & expiry overview service (instant local SQLite query, no CMS calls)."""

from __future__ import annotations

import asyncio
from datetime import datetime

from db.repositories import instance_repo
from integrations.aliyun.cms_gateway import fetch_ecs_traffic_gb
from services.billing_service import compute_next_cycle_expire_date


def format_traffic_unit(used_gb: float) -> str:
    if used_gb < (1 / 1024):
        return f"{used_gb * 1024 * 1024:.2f} KB"
    if used_gb < 1:
        return f"{used_gb * 1024:.2f} MB"
    return f"{used_gb:.2f} GB"


async def fetch_instance_traffic_gb_async(instance_id: str, start_time_str: str = "") -> float:
    """Backward-compatible helper retained for legacy callers."""
    if not start_time_str:
        start_time_str = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    return await asyncio.to_thread(fetch_ecs_traffic_gb, instance_id, start_time_str)


def build_billing_overview_items(
    servers: list[dict] | None = None,
    now: datetime | None = None,
) -> list[dict]:
    """
    Assemble pure billing & expiry overview rows purely from local SQLite records.
    Sorted by urgency: overdue -> expiring soon -> normal -> long-term.
    Zero external cloud API calls so the overview opens instantaneously.
    """
    if servers is None:
        servers = instance_repo.get_active_servers()
    current = now or datetime.now()
    rows: list[dict] = []

    for srv in servers:
        inst_id = srv.get("instance_id", "") or "未知ID"
        ip = srv.get("ip") or "未知IP"
        region = srv.get("region") or srv.get("region_id") or "未知区域"

        expire_str = (srv.get("expire_time") or "").strip()
        if not expire_str or expire_str in {"None", "未知日期"}:
            reset_day = srv.get("reset_day")
            expire_str = compute_next_cycle_expire_date(int(reset_day), now=current) if reset_day else "长期有效"

        days_left: int | None = None
        if expire_str == "长期有效":
            days_text = "长期有效"
            status_icon = "⚪"
            sort_key = (2, 10**9, ip)
        else:
            try:
                days_left = (datetime.strptime(expire_str, "%Y-%m-%d").date() - current.date()).days
                if days_left < 0:
                    days_text = f"已逾期 {abs(days_left)} 天"
                    status_icon = "🔴"
                elif days_left == 0:
                    days_text = "今日到期"
                    status_icon = "🟠"
                elif days_left <= 3:
                    days_text = f"剩余 {days_left} 天"
                    status_icon = "🟠"
                elif days_left <= 7:
                    days_text = f"剩余 {days_left} 天"
                    status_icon = "🟡"
                else:
                    days_text = f"剩余 {days_left} 天"
                    status_icon = "🟢"
                sort_key = (0, days_left, ip)
            except ValueError:
                days_text = "日期解析错误"
                status_icon = "⚪"
                sort_key = (1, 10**9, ip)

        rows.append(
            {
                "instance_id": inst_id,
                "ip": ip,
                "region": region,
                "expire_str": expire_str,
                "days_left": days_left,
                "days_text": days_text,
                "status_icon": status_icon,
                "_sort_key": sort_key,
            }
        )

    rows.sort(key=lambda item: item["_sort_key"])
    for item in rows:
        item.pop("_sort_key", None)
    return rows


async def build_traffic_summary_items() -> list[dict]:
    """Backward-compatible alias returning pure local billing overview rows."""
    return build_billing_overview_items()
