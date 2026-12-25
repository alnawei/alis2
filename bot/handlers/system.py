"""System settings, probe, hot backup, global sync, root password & IaC template handler."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.keyboards.system_kb import (
    get_sys_region_asia_menu,
    get_sys_region_eu_us_menu,
    get_sys_region_main_menu,
    get_sys_region_others_menu,
    get_system_dashboard_kb,
)
from bot.states import GlobalConfigFSM, TemplateFSM
import config
from core.security import sanitize_text
import db
from db.repositories import network_repo, template_repo
from services import account_service, ecs_service, region_iac_service, system_service

router = Router()
router.message.filter(F.from_user.id == config.ADMIN_ID)
router.callback_query.filter(F.from_user.id == config.ADMIN_ID)


def create_safe_backup_sync(src_path: str, dst_path: str) -> bool:
    return system_service.create_sqlite_hot_backup(dst_path, src_path=src_path)


def _mask_pwd_display(pwd: str) -> str:
    return system_service.mask_password(pwd)


@router.message(F.text.contains("系统设置"))
async def system_dashboard(message: types.Message):
    text = "🛠️ **系统设置与高级管理**\n\n请选择您要进行的操作："
    await message.answer(text, reply_markup=get_system_dashboard_kb(), parse_mode="Markdown")


@router.callback_query(F.data == "sys_status")
async def show_sys_status(callback: types.CallbackQuery):
    await callback.answer("⏳ 正在采集底层负载指标...")
    metrics = await asyncio.to_thread(system_service.collect_host_metrics)
    text = (
        f"📊 **中控服务器 (1Panel机) 探针**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🖥️ **CPU 占用率**: `{metrics['cpu_percent']}%`\n"
        f"🧠 **内存 占用率**: `{metrics['mem_percent']}%` ({metrics['mem_used_mb']}MB / {metrics['mem_total_mb']}MB)\n"
        f"💾 **SQLite 账本体积**: `{metrics['db_size_kb']:.2f} KB`\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"✅ 状态正常。异步并发架构资源余量充足。"
    )
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 返回", callback_data="back_to_sys"))
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="Markdown")


@router.callback_query(F.data == "sys_backup")
async def do_sys_backup(callback: types.CallbackQuery):
    await callback.answer("⏳ 正在生成热数据一致性镜像并打包...")
    if not os.path.exists(db.DB_PATH):
        await callback.message.answer("❌ 数据库文件不存在！")
        return

    date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    temp_backup_filename = f"IDC_Backup_Safe_{date_str}.db"
    success = await asyncio.to_thread(create_safe_backup_sync, db.DB_PATH, temp_backup_filename)
    if not success:
        return await callback.message.answer("❌ 生成系统热备份镜像失败，可能是因为遇到大耗时锁冲突，请稍候重试！")

    try:
        db_file = FSInputFile(temp_backup_filename, filename=f"MG_Console_Backup_{date_str}.db")
        await callback.message.answer_document(
            document=db_file,
            caption=f"📁 **账本数据库已安全热备份**\n时间: `{date_str}`\n\n💡 *提示：本文件属于热镜像同步安全快照，无锁损坏风险，可随时用于生产系统恢复。*",
            parse_mode="Markdown",
        )
    finally:
        if os.path.exists(temp_backup_filename):
            try:
                os.remove(temp_backup_filename)
            except Exception:
                pass


@router.callback_query(F.data == "sys_sync_assets")
async def execute_sync_assets(callback: types.CallbackQuery):
    await callback.message.edit_text("🔄 **正在启动全局资产盘点...**\n\n正在向阿里云核对所有账号与地域的真实快照，请稍候...")
    await callback.answer()
    try:
        log_result = await asyncio.to_thread(account_service.sync_all_ecs_assets)
        short_log = log_result[-3000:] if len(log_result) > 3000 else log_result
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="🔙 返回系统设置", callback_data="back_to_sys"))
        await callback.message.edit_text(
            f"✅ **全局资产对账完成！**\n\n**执行日志摘要：**\n```text\n{short_log}\n```",
            reply_markup=builder.as_markup(),
            parse_mode="Markdown",
        )
    except Exception as e:
        await callback.message.edit_text(f"❌ **对账执行异常:**\n`{sanitize_text(str(e))}`")


@router.callback_query(F.data == "sys_global_config")
async def show_sys_global_config(callback: types.CallbackQuery):
    await callback.answer()
    current_password = system_service.get_global_root_password()
    bp = ecs_service.get_ecs_blueprint()
    text = (
        f"⚙️ **全局参数与 ECS 统一蓝图**\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🔑 **默认重装/开服密码**: `{_mask_pwd_display(current_password)}`\n"
        f"💻 **ECS 默认规格**: `{bp['instance_type']}`\n"
        f"💿 **ECS 镜像族**: `{bp['image_family']}`\n"
        f"🚀 **ECS 公网带宽**: `{bp['bandwidth_out']} Mbps ({bp['internet_charge_type']})`\n"
        f"💾 **ECS 系统盘**: `{bp['system_disk_size']} GB {bp['system_disk_category']} ({bp['system_disk_pl']})`\n"
        f"💰 **ECS 计费模式**: `{bp['instance_charge_type']} · {bp['period']} {bp['period_unit']}`\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"*(注：采用全局蓝图直开模式，修改 .env 蓝图或全局密码后立即对所有账号与地域生效，无需配置云端启动模板。)*"
    )
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="✏️ 修改重装密码", callback_data="sys_edit_password"))
    builder.row(InlineKeyboardButton(text="🔙 返回", callback_data="back_to_sys"))
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="Markdown")


@router.callback_query(F.data == "sys_edit_password")
async def ask_new_password(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.set_state(GlobalConfigFSM.wait_for_password)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="❌ 取消", callback_data="sys_global_config"))
    await callback.message.edit_text(
        "🔑 **请输入新的默认重装密码：**\n\n*(建议包含大小写字母和数字)*",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown",
    )


@router.message(GlobalConfigFSM.wait_for_password)
async def receive_new_password(message: types.Message, state: FSMContext):
    if message.from_user.id != config.ADMIN_ID:
        return
    new_pwd = (message.text or "").strip()
    try:
        system_service.update_global_root_password(new_pwd)
    except ValueError as exc:
        return await message.answer(f"❌ {exc}")
    await state.clear()

    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 返回参数配置", callback_data="sys_global_config"))
    await message.answer(
        f"✅ **全局重装密码已持久化更新**: `{_mask_pwd_display(new_pwd)}`\n*(仅作用于后续新开与重装的服务器，不影响历史机器)*",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown",
    )


@router.callback_query(F.data == "sys_tpl_main")
async def show_sys_tpl_main(callback: CallbackQuery):
    bp = ecs_service.get_ecs_blueprint()
    await callback.message.edit_text(
        "🌐 **地域网络基建管理 (全局蓝图直开模式)**\n\n"
        f"当前全局 ECS 蓝图：`{bp['instance_type']}` | `{bp['image_family']}` | `{bp['bandwidth_out']}M` | `{bp['system_disk_size']}G`\n\n"
        "✅ **无需再为每个账号/地域配置启动模板**：首次在某地域开服时会自动幂等创建并缓存 VPC、交换机与全端口安全组。\n"
        "您也可以在此按地域提前预热网络基建，或重置本地网络缓存：",
        reply_markup=get_sys_region_main_menu(),
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data == "sys_tpl_asia")
async def show_sys_tpl_asia(callback: CallbackQuery):
    await callback.message.edit_text(
        "🌏 **亚洲地区 - 模板管理**\n\n请选择具体地域：",
        reply_markup=get_sys_region_asia_menu(),
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data == "sys_tpl_eu_us")
async def show_eu_us_menu(callback: CallbackQuery):
    await callback.message.edit_text(
        "🌍 **欧美地区 - 模板管理**\n\n请选择具体节点：",
        reply_markup=get_sys_region_eu_us_menu(),
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data == "sys_tpl_others")
async def show_others_menu(callback: CallbackQuery):
    await callback.message.edit_text(
        "🐪 **中东及其他 - 模板管理**\n\n请选择具体节点：",
        reply_markup=get_sys_region_others_menu(),
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sys_region_"))
async def manage_specific_region(callback: CallbackQuery):
    parts = callback.data.split("_")
    region_id = parts[2]
    region_name = parts[3]

    results = await asyncio.to_thread(network_repo.list_account_network_status, region_id)
    text = f"🌍 **地域**: `{region_name}` (`{region_id}`)\n\n"
    if not results:
        text += "⚠️ 当前系统中没有处于激活状态的云账号，请先添加。"
    else:
        text += "📊 **各云账号网络基建缓存状态 (VPC / VSwitch / SG)**：\n\n"
        for row in results:
            if row.get("vpc_id") and row.get("vswitch_id") and row.get("security_group_id"):
                text += f"🏢 `{row['alias']}`: ✅ `{row['vpc_id']}` / `{row['security_group_id']}`\n"
            else:
                text += f"🏢 `{row['alias']}`: ⚡ `未预热（首次开服自动创建）`\n"
        text += "\n*(注：已启用全局蓝图直开模式，开服无需云端启动模板，此处仅管理网络基建缓存。)*"

    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text=f"🚀 预热网络基建 {region_name}", callback_data=f"init_single:{region_id}"))
    builder.row(InlineKeyboardButton(text="🧹 清理本地网络缓存 (强制重新探测)", callback_data=f"force_clean_tpl_{region_id}"))
    builder.row(InlineKeyboardButton(text="🔙 返回目录", callback_data="sys_tpl_main"))
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="Markdown")
    await callback.answer()


@router.callback_query(F.data.startswith("init_single:"))
async def trigger_single_region_init(call: types.CallbackQuery):
    if call.from_user.id != config.ADMIN_ID:
        return await call.answer()
    region_id = call.data.split(":")[1]
    await call.message.edit_text(
        f"⏳ **正在后台为所有未配置的账号初始化 `{region_id}` 节点...**\n\n这通常需要一两分钟，请稍作等待。完成后机器人会发送通知。",
        parse_mode="Markdown",
    )
    await call.answer()

    async def bg_single_task():
        try:
            new_configured, failed_count = await asyncio.to_thread(region_iac_service.run_single_region, region_id)
            if failed_count > 0:
                await call.message.answer(
                    f"❌ **`{region_id}` 开荒遭遇失败！**\n\n有 {failed_count} 个账号未能成功配置。请查看服务器日志获取详细原因！"
                )
            elif new_configured == 0:
                await call.message.answer(f"✅ `{region_id}` 扫描完毕，所有账号此前均已成功配置完毕。")
            else:
                await call.message.answer(
                    f"🎉 **单地域网络基建预热完成**\n\n成功为 {new_configured} 个账号配置并缓存了 `{region_id}` 的 VPC / 交换机 / 全端口安全组！"
                )
        except Exception as e:
            await call.message.answer(f"❌ **后台执行严重异常**\n\n原因: `{sanitize_text(str(e))}`")

    asyncio.create_task(bg_single_task())


@router.callback_query(F.data == "run_global_init")
async def trigger_global_init(call: CallbackQuery):
    await call.message.edit_text(
        "⏳ **正在后台执行 [全局] 自动化开荒...**\n\n预计需要几分钟时间，请稍作等待。完成后机器人会主动向您发送通知。",
        parse_mode="Markdown",
    )
    await call.answer()

    async def bg_task():
        success, msg = await asyncio.to_thread(region_iac_service.run_all_regions)
        await call.message.answer(f"🎉 **全局开荒报告**\n\n{msg}" if success else f"❌ **开荒异常**\n\n{msg}", parse_mode="Markdown")

    asyncio.create_task(bg_task())


@router.callback_query(F.data == "back_to_sys")
async def back_to_sys_main(callback: types.CallbackQuery):
    await system_dashboard(callback.message)
    await callback.message.delete()
    await callback.answer()


@router.callback_query(F.data.startswith("force_clean_tpl_"))
async def execute_force_clean_tpl(callback: types.CallbackQuery):
    region_id = callback.data.replace("force_clean_tpl_", "")
    try:
        await callback.message.edit_text(f"🧹 正在抹除 `{region_id}` 的本地网络基建缓存记录...")
        await asyncio.to_thread(network_repo.clear_region_networks, region_id)
        await asyncio.to_thread(template_repo.clear_region_templates, region_id)
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="🔙 返回目录", callback_data="sys_tpl_main"))
        await callback.message.edit_text(
            f"✅ **清理彻底完成！**\n\n已清除 `{region_id}` 的本地网络缓存。\n"
            f"下次在该地域开服（或点击预热）时，系统会自动重新校验/创建 VPC、交换机与全端口安全组。",
            parse_mode="Markdown",
            reply_markup=builder.as_markup(),
        )
    except Exception as e:
        await callback.message.edit_text(f"❌ 清理失败: {sanitize_text(str(e))}")
    await callback.answer()


@router.callback_query(F.data == "sys_init_db")
async def execute_init_db(callback: types.CallbackQuery):
    await callback.answer("⏳ 正在执行底层建表作业...")
    try:
        await asyncio.to_thread(db.init_db)
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="🔙 返回系统设置", callback_data="back_to_sys"))
        await callback.message.edit_text(
            "✅ **数据库底层初始化已完成！**\n\n资产账本表 (`account_assets`) 与全部核心表已确认就绪，现在可以安全执行全局对账了。",
            reply_markup=builder.as_markup(),
            parse_mode="Markdown",
        )
    except Exception as e:
        await callback.message.edit_text(f"❌ **初始化数据库失败:**\n`{sanitize_text(str(e))}`")
