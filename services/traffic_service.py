"""Ordinary traffic statistics display service (no risk-control / no auto-shutdown)."""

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
    if not start_time_str:
        start_time_str = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    return await asyncio.to_thread(fetch_ecs_traffic_gb, instance_id, start_time_str)


async def build_traffic_summary_items() -> list[dict]:
    """Assemble ordinary traffic & billing-date summary rows for all managed servers."""
    servers = instance_repo.get_active_servers()
    now = datetime.now()
    rows = []
    for srv in servers:
        inst_id = srv.get("instance_id", "")
        start_time = srv.get("traffic_start_time") or ""
        used_gb = await fetch_instance_traffic_gb_async(inst_id, start_time) if inst_id else 0.0
        expire_str = (srv.get("expire_time") or "").strip()
        if not expire_str or expire_str in {"None", "未知日期"}:
            reset_day = srv.get("reset_day")
            expire_str = compute_next_cycle_expire_date(int(reset_day), now=now) if reset_day else "长期有效"

        if expire_str == "长期有效":
            days_text = "-"
        else:
            try:
                days_left = (datetime.strptime(expire_str, "%Y-%m-%d").date() - now.date()).days
                days_text = f"剩余 {days_left} 天" if days_left >= 0 else "已逾期"
            except ValueError:
                days_text = "日期解析错误"

        rows.append(
            {
                "instance_id": inst_id,
                "ip": srv.get("ip", "未知IP"),
                "region": srv.get("region", "未知区域"),
                "used_gb": used_gb,
                "traffic_display": format_traffic_unit(used_gb),
                "expire_str": expire_str,
                "days_text": days_text,
            }
        )
    return rows
