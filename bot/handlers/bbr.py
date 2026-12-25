"""BBR congestion control Telegram handler (delegates 100% to services.bbr_service)."""

from __future__ import annotations

import asyncio
import time

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup

from bot.keyboards.bbr_kb import build_bbr_keyboard as _build_bbr_kb
import config
from core.constants import BBR_CACHE_TTL_SECONDS
from db.repositories import config_repo, custom_server_repo, panel_repo
from integrations.ssh.ssh_client import resolve_ssh_target
from services import bbr_service

router = Router()
router.message.filter(F.from_user.id == config.ADMIN_ID)
router.callback_query.filter(F.from_user.id == config.ADMIN_ID)

BBR_CACHE = bbr_service.BBR_CACHE
CACHE_TTL_SECONDS = BBR_CACHE_TTL_SECONDS


def get_server_ip(instance_id: str, ip_hint: str | None = None) -> str:
    try:
        return resolve_ssh_target(instance_id, ip_hint=ip_hint).host
    except Exception:
        return "127.0.0.1"


def _get_bbr_back_route(instance_id: str) -> str:
    rec = panel_repo.get_panel_record(instance_id)
    if rec and rec.get("parent_route"):
        return str(rec["parent_route"])
    return f"srv_sel:{instance_id}"


def get_ssh_pwd(instance_id: str) -> str:
    pwd = config_repo.get_global_root_password()
    if instance_id and instance_id.startswith("ssh_"):
        custom_pwd = custom_server_repo.get_custom_server_password(instance_id)
        if custom_pwd:
            return custom_pwd
    return pwd


def sync_check_bbr_status(instance_id: str, ip: str) -> str:
    return bbr_service.check_bbr_status_sync(instance_id, ip_hint=ip)


async def get_bbr_status_cached(instance_id: str, ip: str, force_refresh: bool = False) -> str:
    return await bbr_service.get_bbr_status_cached(instance_id, ip, force_refresh=force_refresh)


def sync_apply_bbr_script(instance_id: str, ip: str, target_template: str) -> tuple[bool, str]:
    return bbr_service.apply_bbr_template_sync(instance_id, ip, target_template)


def build_bbr_keyboard(instance_id: str, active_status: str) -> InlineKeyboardMarkup:
    return _build_bbr_kb(instance_id, active_status, back_route=_get_bbr_back_route(instance_id))


@router.callback_query(F.data.startswith("run_sh:bbr:"))
async def show_bbr_center(call: CallbackQuery):
    # 兼容新旧 3 段 (run_sh:bbr:{id}) 与 4 段 (run_sh:bbr:{id}:{ip}) 回调协议
    parts = call.data.split(":")
    if len(parts) < 3 or not parts[2]:
        return await call.answer("数据异常！", show_alert=True)
    instance_id = parts[2]
    ip_hint = parts[3] if len(parts) >= 4 else None

    ip = get_server_ip(instance_id, ip_hint)

    cached_data = BBR_CACHE.get(ip)
    if cached_data and time.time() < cached_data["expire"]:
        active_status = cached_data["status"]
        progress_msg = call.message
    else:
        progress_msg = await call.message.edit_text(
            f"⚡️ **BBR 网络控制中心**\n\n🖥 实例：`{instance_id}`\n🌐 IP：`{ip}`\n\n⏳ *正在极速探测远端内核...*",
            parse_mode="Markdown",
        )
        active_status = await get_bbr_status_cached(instance_id, ip)

    keyboard = build_bbr_keyboard(instance_id, active_status)
    status_tip = "\n⚠️ *注：远端获取超时，系统已切换至兜底选单。*\n" if active_status == "unknown" else ""
    text = (
        f"⚡️ **BBR 网络吞吐与拥塞控制中心**\n\n"
        f"🖥 当前操作实例：`{instance_id}`\n🌐 当前 IP：`{ip}`\n━━━━━━━━━━━━━━━━━━{status_tip}\n"
        f"💡 **参数说明与运维指南：**\n"
        f"• **标准 BBR+FQ**：极大压榨带宽、平稳抗丢包。\n"
        f"• **FQ-PIE / CAKE**：针对高并发与丢包优化的现代 AQM 算法。\n"
        f"• **极速热加载**：无缝注入，**瞬间生效，无需重启**！\n\n👇 *请点击下方模版动态切换：*"
    )
    try:
        if hasattr(progress_msg, "edit_text"):
            await progress_msg.edit_text(text, reply_markup=keyboard, parse_mode="Markdown")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("bbr_set:"))
async def execute_bbr_switch(call: CallbackQuery):
    try:
        _, target_template, instance_id = call.data.split(":")
    except ValueError:
        return await call.answer("解析异常", show_alert=True)

    ip = get_server_ip(instance_id)
    temp_msg = await call.message.edit_text(
        f"🔄 **正在向远端 `{ip}` 热加载内核...**\n请稍候 1-2 秒...",
        parse_mode="Markdown",
    )

    success, msg = await asyncio.to_thread(sync_apply_bbr_script, instance_id, ip, target_template)
    if success:
        await call.answer("🎉 内核参数已热加载生效！", show_alert=True)
        BBR_CACHE[ip] = {"status": target_template, "expire": time.time() + CACHE_TTL_SECONDS}
        new_status = target_template
    else:
        await call.answer(f"⚠️ {msg}", show_alert=True)
        new_status = await get_bbr_status_cached(instance_id, ip, force_refresh=True)

    keyboard = build_bbr_keyboard(instance_id, new_status)
    text = (
        f"⚡️ **BBR 网络吞吐与拥塞控制中心**\n\n"
        f"🖥 当前操作实例：`{instance_id}`\n🌐 当前 IP：`{ip}`\n━━━━━━━━━━━━━━━━━━\n"
        f"💡 **参数说明与运维指南：**\n"
        f"• **标准 BBR+FQ**：极大压榨带宽、平稳抗丢包。\n"
        f"• **FQ-PIE / CAKE**：针对高并发与丢包优化的现代 AQM 算法。\n"
        f"• **极速热加载**：无缝注入，**瞬间生效，无需重启**！\n\n👇 *请点击下方模版动态切换：*"
    )
    try:
        await temp_msg.edit_text(text, reply_markup=keyboard, parse_mode="Markdown")
    except Exception:
        await temp_msg.edit_text(text.replace("*", "").replace("`", ""), reply_markup=keyboard)


@router.callback_query(F.data.startswith("bbr_noop:"))
async def bbr_noop_handler(call: CallbackQuery):
    await call.answer("💡 当前未开启加速，请点击下方中间两排的 ⚪ 模版按钮开启！", show_alert=True)
