"""Pure billing & expiry overview handler (instant local SQLite read, no CMS polling)."""

from __future__ import annotations

import traceback

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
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
BILLING_OVERVIEW_BUTTONS = {"📅 账期与到期总览", "📊 流量与计费"}


def get_progress_bar(used: float, total: float, length: int = 5) -> str:
    """Backward-compatible helper retained for legacy imports."""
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
    """Backward-compatible wrapper retained for legacy imports."""
    return await traffic_service.fetch_instance_traffic_gb_async(instance_id, start_time_str)


async def generate_traffic_summary(servers: list[dict] | None = None) -> str:
    """组装纯本地「账期与到期总览」（无 CMS 网络请求，秒开不卡顿）"""
    rows = traffic_service.build_billing_overview_items(servers)
    total_count = len(rows)
    overdue_count = sum(1 for r in rows if r["days_left"] is not None and r["days_left"] < 0)
    soon_count = sum(1 for r in rows if r["days_left"] is not None and 0 <= r["days_left"] <= 7)

    report = (
        f"📅 <b>MG 托管机器账期与到期总览</b>\n\n"
        f"🏢 <b>托管机器总数</b>：<code>{total_count}</code> 台"
        f"（🔴 逾期 {overdue_count} ｜ 🟡 7天内到期 {soon_count}）\n"
        f"━━━━━━━━━━━━━━━━━━\n"
    )
    for row in rows:
        if row["expire_str"] == "长期有效":
            expiry_line = "长期有效"
        else:
            expiry_line = f"<code>{row['expire_str']}</code> 到期 ({row['days_text']})"
        report += (
            f"{row['status_icon']} <b>[{row['region']}]</b> <code>{row['ip']}</code>\n"
            f" └ 账期: {expiry_line}\n\n"
        )

    report += (
        "━━━━━━━━━━━━━━━━━━\n"
        "💡 <i>提示：按到期时间由近到远排序；如需同步最新云端实例，可在「系统设置」执行全局资产对账。</i>"
    )
    return report


async def _render_overview_text() -> tuple[str, bool]:
    """Return (html_text, has_servers) from local SQLite."""
    servers = instance_repo.get_active_servers()
    if not servers:
        return (
            "📭 <b>当前控制台中未发现任何托管机器！</b>\n\n"
            "💡 <i>请先在「服务器管理」查看或创建实例，或在「系统设置」执行全局资产对账。</i>",
            False,
        )
    return await generate_traffic_summary(servers), True


@router.message(F.text == "📅 账期与到期总览")
@router.message(F.text == "📊 流量与计费")
async def show_traffic_report(message: Message):
    try:
        report_text, has_servers = await _render_overview_text()
        await message.answer(
            report_text,
            parse_mode="HTML",
            reply_markup=get_traffic_report_kb() if has_servers else None,
        )
    except Exception as e:
        config.logger.error("[Billing Overview Error]:\n%s", sanitize_text(traceback.format_exc()))
        await message.answer(
            f"❌ <b>加载账期与到期总览失败！</b>\n\n<b>错误信息：</b> <code>{sanitize_text(str(e))}</code>",
            parse_mode="HTML",
        )


@router.callback_query(F.data == REFRESH_CALLBACK)
async def process_refresh_traffic(call: CallbackQuery):
    await call.answer("🔄 已刷新最新到期总览")
    try:
        report_text, has_servers = await _render_overview_text()
        await call.message.edit_text(
            report_text,
            parse_mode="HTML",
            reply_markup=get_traffic_report_kb() if has_servers else None,
        )
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e).lower():
            config.logger.warning("[Billing Overview Refresh Warning]: %s", sanitize_text(str(e)))
    except Exception as e:
        config.logger.error("[Billing Overview Refresh Error]:\n%s", sanitize_text(traceback.format_exc()))
        await call.message.answer(
            f"❌ <b>刷新账期与到期总览失败！</b>\n\n<b>错误信息：</b> <code>{sanitize_text(str(e))}</code>",
            parse_mode="HTML",
        )
