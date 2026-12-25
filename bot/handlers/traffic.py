"""Ordinary traffic & billing report handler (delegates to services.traffic_service)."""

from __future__ import annotations

import asyncio
import traceback

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.keyboards.traffic_kb import get_traffic_report_kb
import config
from core.security import sanitize_text
from db.repositories import instance_repo
from services import traffic_service

router = Router()
router.message.filter(F.from_user.id == config.ADMIN_ID)
router.callback_query.filter(F.from_user.id == config.ADMIN_ID)

REFRESH_CALLBACK = "refresh_traffic_report"


def get_progress_bar(used: float, total: float, length: int = 5) -> str:
    """根据使用比例生成可视化的 Emoji 进度条"""
    if total <= 0:
        return "⬜" * length
    percent = min(used / total, 1.0)
    filled = int(percent * length)
    empty = length - filled
    if percent >= 0.95:
        return "🟥" * filled + "⬜" * empty
    if percent >= 0.80:
        return "🟨" * filled + "⬜" * empty
    return "🟩" * filled + "⬜" * empty


async def fetch_server_total_traffic(instance_id: str, start_time_str: str = "") -> float:
    """异步包装器：通过 services.traffic_service 获取实例普通流量展示数据"""
    return await traffic_service.fetch_instance_traffic_gb_async(instance_id, start_time_str)


async def generate_traffic_summary(servers: list[dict] | None = None) -> str:
    """组装普通流量与账期统计展示报表（不含流量风控与自动熔断）"""
    if servers is None:
        rows = await traffic_service.build_traffic_summary_items()
        total_count = len(rows)
        report = (
            f"📊 <b>MG 全局节点实时流量与财务报表</b>\n\n"
            f"🏢 <b>名下托管服务器总数</b>：<code>{total_count}</code> 台\n"
            f"━━━━━━━━━━━━━━━━━━\n"
        )
        for row in rows:
            bar = get_progress_bar(row["used_gb"], 500)
            report += (
                f"💻 <b>[{row['region']}]</b> <code>{row['ip']}</code>\n"
                f" └ 流量: {row['traffic_display']} {bar}\n"
                f" └ 账期: {row['expire_str']} 到期 ({row['days_text']})\n\n"
            )
    else:
        total_count = len(servers)
        report = (
            f"📊 <b>MG 全局节点实时流量与财务报表</b>\n\n"
            f"🏢 <b>名下托管服务器总数</b>：<code>{total_count}</code> 台\n"
            f"━━━━━━━━━━━━━━━━━━\n"
        )
        from datetime import datetime
        from services.billing_service import compute_next_cycle_expire_date

        now = datetime.now()
        for srv in servers:
            inst_id = srv.get("instance_id", "未知ID")
            ip = srv.get("ip", "未知IP")
            region = srv.get("region", "未知区域")
            limit_gb = srv.get("traffic_limit_gb", 500)
            used_gb = await fetch_server_total_traffic(inst_id, srv.get("traffic_start_time") or "") if inst_id != "未知ID" else 0.0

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

            bar = get_progress_bar(used_gb, limit_gb)
            traffic_display = traffic_service.format_traffic_unit(used_gb)
            report += (
                f"💻 <b>[{region}]</b> <code>{ip}</code>\n"
                f" └ 流量: {traffic_display} {bar}\n"
                f" └ 账期: {expire_str} 到期 ({days_text})\n\n"
            )

    report += "━━━━━━━━━━━━━━━━━━\n💡 <i>提示：以上为服务器普通流量与账期统计展示。</i>"
    return report


@router.message(F.text == "📊 流量与计费")
async def show_traffic_report(message: Message):
    wait_msg = await message.answer("🔄 正在向云端拉取全局财务数据，请稍候...")
    try:
        servers = instance_repo.get_active_servers()
        if not servers:
            return await wait_msg.edit_text(
                "📭 <b>当前控制台中未发现任何激活的服务器！</b>\n\n"
                "💡 <i>请先通过主控制台或阿里云 API 开出实例，机器上线后即可自动开始同步流量报表。</i>",
                parse_mode="HTML",
            )

        report_text = await asyncio.wait_for(generate_traffic_summary(servers), timeout=20.0)
        await wait_msg.edit_text(report_text, parse_mode="HTML", reply_markup=get_traffic_report_kb())
    except asyncio.TimeoutError:
        await wait_msg.edit_text(
            "⚠️ <b>连接拉取数据发生响应超时！</b>\n\n这可能是由于网络轻微抖动导致的。建议稍等半分钟后再重试。",
            parse_mode="HTML",
        )
    except Exception as e:
        config.logger.error("[Traffic Report Error]:\n%s", sanitize_text(traceback.format_exc()))
        await wait_msg.edit_text(
            f"❌ <b>拉取流量报表时遭遇异常拦截！</b>\n\n<b>错误信息：</b> <code>{sanitize_text(str(e))}</code>",
            parse_mode="HTML",
        )


@router.callback_query(F.data == REFRESH_CALLBACK)
async def process_refresh_traffic(call: CallbackQuery):
    await call.answer("🔄 正在重新拉取最新数据...")
    await call.message.delete()
    await show_traffic_report(call.message)
