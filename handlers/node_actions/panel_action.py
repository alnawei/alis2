# -*- coding: utf-8 -*-
"""
3x-ui Telegram 面板管控模块 (修复 0.0.0.0 脏数据与 IP 自愈版)
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import shlex
import socket
import sqlite3
import time
import uuid
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import quote

from urllib.parse import urlparse, parse_qs
import requests
from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
import db

try:
    import paramiko
except ImportError:
    paramiko = None

logger = logging.getLogger(__name__)
router = Router()

try:
    ADMIN_ID = int(config.ADMIN_ID)
except (TypeError, ValueError):
    ADMIN_ID = 0

router.message.filter(F.from_user.id == ADMIN_ID)
router.callback_query.filter(F.from_user.id == ADMIN_ID)

XUI_VERSION = config.XUI_TARGET_VERSION
XRAY_VERSION = config.XUI_XRAY_VERSION
XUI_PORT = config.XUI_DEFAULT_PORT
XUI_USERNAME = config.XUI_DEFAULT_USERNAME
XUI_PASSWORD = config.XUI_DEFAULT_PASSWORD
XUI_BASE_PATH = config.XUI_DEFAULT_BASE_PATH

REALITY_TOTAL = 200 * 1024 * 1024 * 1024
MTP_TOTAL = 500 * 1024 * 1024 * 1024

REALITY_DEST = "www.cloudflare.com:443"
REALITY_SNI = "www.cloudflare.com"
REALITY_FP = "chrome"
REALITY_SPIDERX = "/"


from services import panel_service as _panel_service


def _get_xui_fixed_credentials() -> tuple[str, str, int, str]:
    """统一读取集中管理的 3x-ui 固定账密、端口与路径（严禁源码硬编码）"""
    return _panel_service.get_fixed_panel_credentials()


def _build_xui_setting_command(username: str, password: str, port: int, base_path: str) -> str:
    return _panel_service.build_setting_command(username, password, port, base_path)


def _build_install_command() -> str:
    return _panel_service.build_install_command()

PANEL_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS xui_panels (
    instance_id TEXT PRIMARY KEY,
    ip TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT 'admin',
    password TEXT NOT NULL DEFAULT 'admin',
    port INTEGER NOT NULL DEFAULT 54321,
    base_path TEXT NOT NULL DEFAULT '/',
    scheme TEXT NOT NULL DEFAULT 'http',
    installed INTEGER NOT NULL DEFAULT 1,
    version TEXT NOT NULL DEFAULT 'v3.5.0',
    xray_version TEXT NOT NULL DEFAULT '26.6.27',
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
)
"""

from db.repositories import panel_repo as _panel_repo


def is_valid_ip(ip: Optional[str]) -> bool:
    return _panel_repo.is_valid_ip(ip)


def _ensure_panel_table() -> None:
    _panel_repo.ensure_panel_table()


def get_panel_record(instance_id: str) -> Optional[dict[str, Any]]:
    return _panel_repo.get_panel_record(instance_id)


def remember_node_context(
    instance_id: str,
    ip: Optional[str] = None,
    parent_route: Optional[str] = None,
) -> None:
    _panel_repo.remember_node_context(instance_id, ip=ip, parent_route=parent_route)


def save_panel_record(
    instance_id: str,
    ip: str,
    username: str = XUI_USERNAME,
    password: str = XUI_PASSWORD,
    port: int = XUI_PORT,
    base_path: str = XUI_BASE_PATH,
    scheme: str = "http",
    parent_route: Optional[str] = None,
) -> None:
    _panel_repo.save_panel_record(
        instance_id=instance_id,
        ip=ip,
        username=username,
        password=password,
        port=port,
        base_path=base_path,
        scheme=scheme,
        parent_route=parent_route,
        version=XUI_VERSION,
        xray_version=XRAY_VERSION,
    )


def mark_panel_uninstalled(instance_id: str) -> None:
    _panel_repo.mark_panel_uninstalled(instance_id)

from integrations.ssh.ssh_client import SSHTarget, resolve_ssh_target, ssh_exec, ssh_exec_sync as _ssh_exec_sync
from integrations.xui.xui_client import XUIClient, XUIError

async def detect_xui_client(instance_id: str, ip_hint: Optional[str] = None) -> XUIClient:
    rec = get_panel_record(instance_id)
    has_installed_record = bool(rec and is_valid_ip(rec.get("ip")) and rec.get("installed") == 1 and rec.get("password"))
    if has_installed_record:
        # 优先使用老节点表内保存的凭据，确保已有节点 100% 兼容且不被篡改
        host, username, password, port, base_path = (
            rec["ip"], rec["username"], rec["password"], int(rec["port"]),
            _panel_service.normalize_base_path(rec["base_path"]),
        )
    else:
        target = resolve_ssh_target(instance_id, ip_hint)
        username, password, port, base_path = _get_xui_fixed_credentials()
        host = target.host

    async def _try_login(h: str, u: str, pw: str, pt: int, bp: str) -> Optional[XUIClient]:
        for scheme in ("http", "https"):
            candidate = XUIClient(h, u, pw, pt, bp)
            candidate.scheme = scheme
            try:
                await candidate.login()
                save_panel_record(instance_id, candidate.ip, candidate.username, candidate.password, candidate.port, bp, scheme)
                return candidate
            except Exception:
                candidate.close()
        return None

    client = await _try_login(host, username, password, port, base_path)
    if client:
        return client

    # 若节点已在 Web 面板升级至 v3.13.0 导致 webBasePath 被随机化，通过只读 SSH 自动同步最新端口与路径（绝不覆写老密码）
    try:
        target = resolve_ssh_target(instance_id, ip_hint or host)
        live = await _panel_service.probe_remote_panel_settings(target)
        live_port = int(live.get("port") or port)
        live_path = _panel_service.normalize_base_path(str(live.get("base_path") or base_path))
        if live_port != port or live_path != base_path:
            client = await _try_login(target.host, username, password, live_port, live_path)
            if client:
                return client
    except Exception:
        pass

    # 仅对尚无已安装老记录的新节点尝试使用集中配置的固定凭据自愈，禁止擅自覆写已有老节点凭据
    if not has_installed_record:
        try:
            target = resolve_ssh_target(instance_id, ip_hint)
            username, password, port, base_path = _get_xui_fixed_credentials()
            code, out, err = await ssh_exec(
                target,
                _build_xui_setting_command(username, password, port, base_path),
                timeout=45,
            )
            if code == 0:
                save_panel_record(instance_id, target.host, username, password, port, base_path, "http")
                client = await _try_login(target.host, username, password, port, base_path)
                if client:
                    return client
        except Exception:
            pass

    raise XUIError("Authentication failed")

def fmt_bytes(value: int | float) -> str:
    value = max(0, int(value or 0))
    units = ("B", "KB", "MB", "GB", "TB")
    n = float(value)
    for unit in units:
        if n < 1024 or unit == units[-1]:
            return f"{int(n)} B" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024
    return f"{n:.2f} TB"

def fmt_total(value: int | float) -> str:
    return "不限" if not value or int(value) <= 0 else fmt_bytes(int(value))

def mask_secret(value: str) -> str:
    if not value: return "-"
    return "********" if len(value) <= 8 else f"{value[:4]}...{value[-4:]}"

def gen_short_id() -> str:
    return secrets.token_hex(4)

def gen_mtproto_secret() -> str:
    return secrets.token_hex(16)

def inline_kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
            for row in rows
        ]
    )

def panel_main_keyboard(
    instance_id: str,
    auth_ok: bool = True,
    parent_route: Optional[str] = None
) -> InlineKeyboardMarkup:
    rows = []
    if auth_ok:
        rows.extend([
            [("⚡️ 一键生成 Reality (200G)", f"p:rel:{instance_id}")],
            [("✨ 一键生成 MTP (500G)", f"p:mtp:{instance_id}")],
            [("🧩 自定义 MTP (端口/流量)", f"p:cus:{instance_id}")],
            [("📋 节点列表与端口管控", f"p:list:{instance_id}:0")],
        ])

    rows.extend([
        [(f"🛠️ 一键安装/升级 3x-ui ({config.XUI_TARGET_VERSION})", f"p:ins:{instance_id}")],
        [
            ("🛑 停止服务", f"p:stop:{instance_id}"),
            ("🚀 重启服务", f"p:rst:{instance_id}"),
        ],
        [
            ("🔑 重置为固定面板账密", f"p:pwd:{instance_id}"),
            ("🗑️ 彻底卸载面板", f"p:un:{instance_id}"),
        ],
        # ▼ 此处已修复：使用动态 parent_route
        [("🔙 返回上一级", parent_route or f"srv_sel:{instance_id}")],
    ])
    return inline_kb(rows)

def make_panel_text(instance_id: str, ip: str, status: str, client: Optional[XUIClient], auth_error: bool = False) -> str:
    rec = get_panel_record(instance_id)
    user = rec["username"] if rec else config.XUI_DEFAULT_USERNAME
    scheme = client.scheme if client else (rec.get("scheme") if rec else "http") or "http"
    port = rec["port"] if rec else config.XUI_DEFAULT_PORT
    base_path = _panel_service.normalize_base_path(
        client.base_path if client else (rec.get("base_path") if rec else config.XUI_DEFAULT_BASE_PATH)
    )
    url = f"{scheme}://{ip}:{port}{base_path}"
    password = rec["password"] if rec else config.XUI_DEFAULT_PASSWORD

    auth_warning = ""
    if auth_error:
        auth_warning = (
            "\n⚠️ **提示：面板账密尚未同步**\n"
            "服务正在运行，但 API 登录尚未通过。\n"
            "👉 请点击下方 **【🔑 恢复默认账密】** 按钮即可一键自愈！\n"
        )

    return (
        "⚡️ **全能代理面板管控中心 (3x-ui)**\n\n"
        f"🖥 操作实例：`{instance_id}`\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🛡️ 运行状态：{status}\n"
        f"🌐 面板地址：[{url}]({url})\n\n"
        f"👤 账号：`{user}` | 🔑 密码：`{mask_secret(password)}`\n"
        f"{auth_warning}"
        "━━━━━━━━━━━━━━━━━━\n"
        "💡 **快捷操作指南**：\n"
        "• **Reality**：固定 200G 流量，一键生成 VLESS+REALITY 节点。\n"
        "• **MTP**：固定 500G 流量，一键生成 Telegram 专属直连代理。\n"
        "• **节点管控**：查看入站端口、一键清零流量、删除节点。"
    )

async def answer_or_edit(call: CallbackQuery, text: str, reply_markup: Optional[InlineKeyboardMarkup] = None) -> None:
    try:
        await call.message.edit_text(text, parse_mode="Markdown", reply_markup=reply_markup, disable_web_page_preview=True)
    except TelegramBadRequest as e:
        if "message is not modified" in str(e):
            await call.answer()
        else:
            await call.message.answer(text, parse_mode="Markdown", reply_markup=reply_markup, disable_web_page_preview=True)

class PanelFSM(StatesGroup):
    custom_port = State()
    custom_uuid = State()
    custom_secret = State()  # 🌟 新增：输入密钥步骤
    custom_traffic = State()

async def install_xui(instance_id: str, ip_hint: Optional[str] = None) -> tuple[bool, str]:
    target = resolve_ssh_target(instance_id, ip_hint)
    username, password, port, base_path = _get_xui_fixed_credentials()
    target_ver = config.XUI_TARGET_VERSION
    xray_ver = (config.XUI_XRAY_VERSION or "").strip()
    code, out, err = await ssh_exec(target, _build_install_command(), timeout=600)
    output = config.sanitize_text((out + "\n" + err).strip())
    if code != 0: return False, output[-2000:]

    await asyncio.sleep(3)
    client = None
    try:
        client = await detect_xui_client(instance_id, target.host)
        # 仅在 .env 显式指定 XUI_XRAY_VERSION 时才切换 Xray 内核；默认保留 3x-ui 自带匹配内核，禁止强行降级
        if xray_ver:
            await client.request_json("POST", f"/panel/api/server/installXray/{xray_ver}")
        save_panel_record(instance_id, target.host, username, password, port, base_path, client.scheme)
        return True, f"✅ 3x-ui {target_ver} 安装/升级完成，已备份旧库并锁定固定账密与路径 `{base_path}`！"
    except Exception:
        save_panel_record(instance_id, target.host, username, password, port, base_path, "http")
        return True, f"✅ 3x-ui {target_ver} 安装/升级已完成，服务已拉起！"
    finally:
        if client is not None:
            client.close()

# ================= 路由与首页 =================

@router.callback_query(F.data.startswith("run_sh:xui:") | F.data.startswith("run_sh:panel:"))
async def show_unified_panel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await call.answer("⏳ 正在探测 3x-ui 面板状态...")
    except Exception:
        pass
    parts = call.data.split(":")
    instance_id = parts[2]
    ip = parts[3] if len(parts) > 3 else None

    # 兼容新 3 段回调（从 DB 读取已保存的 SWAS parent_route）与历史 6 段回调
    rec = get_panel_record(instance_id)
    if len(parts) >= 6 and parts[4] == "swas":
        parent_route = f"node_expand_swas:{parts[5]}"
    elif rec and rec.get("parent_route"):
        parent_route = rec["parent_route"]
    else:
        parent_route = f"srv_sel:{instance_id}"

    # 仅更新 IP 与返回路由，绝不覆盖老节点已保存的面板凭据
    remember_node_context(instance_id, ip=ip, parent_route=parent_route)
    await show_panel(call, instance_id, ip, parent_route=parent_route)

async def show_panel(
    call: CallbackQuery,
    instance_id: str,
    ip_hint: Optional[str] = None,
    parent_route: Optional[str] = None
):
    client = None
    try:
        target = resolve_ssh_target(instance_id, ip_hint)
        code, out, _ = await ssh_exec(target, "systemctl is-active x-ui 2>/dev/null || true", timeout=15)
        running = out.strip() == "active"
        status = "🟢 运行中 (Running)" if running else "🔴 已停止 (Stopped)"

        auth_error = False
        if running:
            try:
                client = await detect_xui_client(instance_id, target.host)
            except Exception:
                auth_error = True

        text = make_panel_text(instance_id, target.host, status, client, auth_error)

        rec = get_panel_record(instance_id)
        route = parent_route or (rec.get("parent_route") if rec else None) or f"srv_sel:{instance_id}"
        markup = panel_main_keyboard(instance_id, auth_ok=(not auth_error and running), parent_route=route)

        await answer_or_edit(call, text, markup)
    except Exception as exc:
        rec = get_panel_record(instance_id)
        route = parent_route or (rec.get("parent_route") if rec else None) or f"srv_sel:{instance_id}"
        await answer_or_edit(
            call,
            f"❌ **无法连接服务器**\n\n错误原因：`{config.sanitize_text(str(exc))}`",
            inline_kb([[("🔙 返回上一级", route)]])
        )
    finally:
        if client is not None:
            client.close()

@router.callback_query(F.data.startswith("p:back:"))
async def cb_back(call: CallbackQuery, state: FSMContext):
    await state.clear()
    instance_id = call.data.split(":")[2]
    await call.answer()
    await show_panel(call, instance_id)

@router.callback_query(F.data.startswith("p:ins:"))
async def cb_install(call: CallbackQuery, state: FSMContext):
    await state.clear()
    instance_id = call.data.split(":")[2]
    target_ver = config.XUI_TARGET_VERSION
    target_port = config.XUI_DEFAULT_PORT
    target_path = _panel_service.normalize_base_path(config.XUI_DEFAULT_BASE_PATH)
    await call.answer(f"正在安装/升级 3x-ui {target_ver}...")
    await answer_or_edit(
        call,
        f"📦 正在部署/升级 3x-ui 面板 (`{instance_id}`)...\n\n"
        f"目标版本：`{target_ver}`\n固定端口：`{target_port}`\n固定路径：`{target_path}`\n"
        f"安全保护：`自动备份 x-ui.db + 清理残留 mtg/xray 子进程`\n\n请稍候 20-40 秒。"
    )

    try:
        ok, result = await install_xui(instance_id)
        if ok:
            await answer_or_edit(call, f"🎉 **操作结果**\n\n{result}", panel_main_keyboard(instance_id, True))
        else:
            await answer_or_edit(
                call,
                f"❌ **安装失败**\n\n```text\n{result}\n```",
                inline_kb([[("🔄 重试安装", f"p:ins:{instance_id}")], [("🔙 返回面板", f"p:back:{instance_id}")]])
            )
    except Exception as exc:
        await answer_or_edit(
            call,
            f"❌ **安装失败**\n\n`{exc}`",
            inline_kb([[("🔄 重试安装", f"p:ins:{instance_id}")], [("🔙 返回面板", f"p:back:{instance_id}")]])
        )

async def ensure_client(instance_id: str) -> XUIClient:
    return await detect_xui_client(instance_id)

async def generate_uuid(client: XUIClient) -> str:
    try:
        data = await client.request_json("GET", "/panel/api/server/getNewUUID")
        obj = data.get("obj")
        if isinstance(obj, str) and obj: return obj
    except Exception: pass
    return str(uuid.uuid4())

async def generate_x25519(client: XUIClient) -> tuple[str, str]:
    data = await client.request_json("GET", "/panel/api/server/getNewX25519Cert")
    obj = data.get("obj") or {}
    pri = obj.get("privateKey") or obj.get("private_key")
    pub = obj.get("publicKey") or obj.get("public_key")
    if not pri or not pub: raise XUIError("生成 X25519 失败")
    return str(pri), str(pub)

async def choose_free_port(client: XUIClient) -> int:
    """查询已有入站端口，避免随机生成已占用的冲突端口"""
    occupied = {22, XUI_PORT, 80, 443}
    try:
        data = await client.request_json("GET", "/panel/api/inbounds/list")
        items = data.get("obj") or []
        if isinstance(items, list):
            for item in items:
                p = item.get("port")
                if isinstance(p, int):
                    occupied.add(p)
    except Exception:
        pass

    for _ in range(50):
        port = secrets.randbelow(50000) + 10000
        if port not in occupied:
            return port
    return 20888

# ================= Reality 200G =================
async def create_reality_200g(instance_id: str) -> tuple[bool, str]:
    async with await ensure_client(instance_id) as client:
        port = await choose_free_port(client)
        client_uuid = await generate_uuid(client)
        private_key, public_key = await generate_x25519(client)
        short_id = gen_short_id()
        email = f"reality_{int(time.time())}"

        inbound = {
            "enable": True, "remark": "Reality-200G", "listen": "", "port": port,
            "protocol": "vless", "expiryTime": 0, "total": REALITY_TOTAL,
            "settings": {
                "clients": [{"id": client_uuid, "flow": "xtls-rprx-vision", "email": email, "limitIp": 0, "totalGB": REALITY_TOTAL, "expiryTime": 0, "enable": True}],
                "decryption": "none", "fallbacks": []
            },
            "streamSettings": {
                "network": "tcp", "security": "reality",
                "realitySettings": {
                    "show": False, "dest": REALITY_DEST, "xver": 0, "serverNames": [REALITY_SNI],
                    "privateKey": private_key, "shortIds": [short_id], "fingerprint": REALITY_FP,
                    "settings": {"publicKey": public_key, "fingerprint": REALITY_FP, "spiderX": REALITY_SPIDERX}
                }
            },
            "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"]}
        }

        await client.request_json("POST", "/panel/api/inbounds/add", json=inbound)
        link = f"vless://{client_uuid}@{client.ip}:{port}?type=tcp&security=reality&pbk={quote(public_key)}&fp={REALITY_FP}&sni={REALITY_SNI}&sid={short_id}&spx=%2F&flow=xtls-rprx-vision#Reality"
        text = (
            f"⚡️ <b>Reality 生成成功</b>\n\n"
            f"服务器IP：<code>{client.ip}</code>\n"
            f"服务器端口：<code>{port}</code>\n\n"
            f"节点链接：\n<code>{link}</code>"
        )
        return True, text

@router.callback_query(F.data.startswith("p:rel:"))
async def cb_add_reality(call: CallbackQuery, state: FSMContext):
    await state.clear()
    instance_id = call.data.split(":")[2]
    await call.answer("正在生成 Reality...")
    try:
        _, text = await create_reality_200g(instance_id)
        # 🌟 核心修改：弃用 answer_or_edit，改用原生方法并加上 HTML 解析
        await call.message.edit_text(
            text,
            reply_markup=inline_kb([[("📋 返回面板", f"p:back:{instance_id}")]]),
            parse_mode="HTML"
        )
    except Exception as exc:
        # 报错的这里不用动
        await answer_or_edit(
            call,
            f"❌ Reality 创建失败：`{exc}`",
            inline_kb([[("🔄 重试生成", f"p:rel:{instance_id}")], [("📋 返回面板", f"p:back:{instance_id}")]])
        )

# ================= MTP 500G =================
async def create_mtp_500g(instance_id: str) -> tuple[bool, str]:
    async with await ensure_client(instance_id) as client:
        port = await choose_free_port(client)
        secret = "ee" + secrets.token_hex(16) + REALITY_SNI.encode("utf-8").hex()
        email = f"mtp_{int(time.time())}"

        inbound = {
            "enable": True, "remark": "MTP-500G", "listen": "", "port": port,
            "protocol": "mtproto", "expiryTime": 0, "total": MTP_TOTAL,
            "settings": {"fakeTlsDomain": "www.cloudflare.com", "clients": [{"email": email, "secret": secret, "enable": True, "totalGB": MTP_TOTAL, "expiryTime": 0, "adTag": ""}]},
            "streamSettings": {}, "sniffing": {"enabled": False}
        }
        await client.request_json("POST", "/panel/api/inbounds/add", json=inbound)
        link = f"tg://proxy?server={client.ip}&port={port}&secret={secret}"
        text = (
            f"✨ <b>MTP 500G 生成成功</b>\n\n"
            f"服务器IP：<code>{client.ip}</code>\n"
            f"服务器端口：<code>{port}</code>\n"
            f"MTProxy Secret：<code>{secret}</code>\n\n"
            f"TG一键链接:\n"
            f"{link}"
        )
        return True, text

@router.callback_query(F.data.startswith("p:mtp:"))
async def cb_add_mtp(call: CallbackQuery, state: FSMContext):
    await state.clear()
    instance_id = call.data.split(":")[2]
    await call.answer("正在生成 MTP...")
    try:
        _, text = await create_mtp_500g(instance_id)
        # 🌟 核心修改：弃用 answer_or_edit，改用原生方法并加上 HTML 解析
        await call.message.edit_text(
            text,
            reply_markup=inline_kb([[("📋 返回面板", f"p:back:{instance_id}")]]),
            parse_mode="HTML"
        )
    except Exception as exc:
        # 报错的这里不用动
        await answer_or_edit(
            call,
            f"❌ MTP 创建失败：`{exc}`",
            inline_kb([[("🔄 重试生成", f"p:mtp:{instance_id}")], [("📋 返回面板", f"p:back:{instance_id}")]])
        )

# ================= 自定义 Reality =================
@router.callback_query(F.data.startswith("p:cus:"))
async def cb_custom_start(call: CallbackQuery, state: FSMContext):
    instance_id = call.data.split(":")[2]
    await state.clear()
    await state.update_data(instance_id=instance_id)
    await state.set_state(PanelFSM.custom_port)
    await call.answer()
    await answer_or_edit(
        call,
        "🧩 **自定义 MTP 节点**\n\n第 1 步：请输入端口 (1-65535)：",
        inline_kb([[("❌ 取消操作", f"p:cus_cancel:{instance_id}")]])
    )

@router.callback_query(F.data.startswith("p:cus_cancel:"))
async def cb_custom_cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    instance_id = call.data.split(":")[2]
    await call.answer("已取消操作")
    await show_panel(call, instance_id)

@router.message(PanelFSM.custom_port)
async def custom_port_message(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if raw == "0":
        await state.clear()
        return await message.answer("已取消自定义节点创建。")
    try:
        port = int(raw)
        if not 1 <= port <= 65535: raise ValueError
    except ValueError:
        return await message.answer("❌ 端口必须是 1-65535 的整数，请重新输入：")

    await state.update_data(port=port)
    await state.set_state(PanelFSM.custom_secret)
    await message.answer(
        "第 2 步：请输入 MTProto 密钥 (Secret)。\n\n"
        "💡 提示：必须符合 3x-ui FakeTLS 规范 (以 `ee` 开头的 16 进制字符串)。\n"
        "👉 **如果不知道怎么填，请直接回复数字 `0`，系统将自动生成！**"
    )
@router.message(PanelFSM.custom_secret)
async def custom_secret_message(message: Message, state: FSMContext):
    raw = (message.text or "").strip()

    # 1. 自动生成
    if raw in ["", "0"]:
        import secrets
        # 注意：这里需要确保你的上下文里定义了 REALITY_SNI 变量
        secret = "ee" + secrets.token_hex(16) + REALITY_SNI.encode("utf-8").hex()

    # 2. 智能解析用户输入
    else:
        # 如果用户手滑粘贴了完整的 TG 代理链接，自动提取 secret
        if "secret=" in raw:
            try:
                parsed = urlparse(raw if "://" in raw else f"http://{raw}")
                qs = parse_qs(parsed.query)
                if "secret" in qs:
                    secret = qs["secret"][0]
                else:
                    secret = raw.split("secret=")[1].split("&")[0].strip()
            except Exception:
                secret = raw.split("secret=")[1].split("&")[0].strip()
        else:
            secret = raw

        # 清除可能带入的空格或换行
        secret = secret.strip()

        # 3. 严格格式校验：MTProto 密钥必须是纯十六进制字符
        if not all(c in "0123456789abcdefABCDEF" for c in secret):
            return await message.answer(
                "❌ **密钥格式不正确**\n\n"
                "MTProto 密钥只能包含数字 (0-9) 和字母 (a-f)。\n"
                "👉 请重新输入，或者直接回复 `0` 让系统为您自动生成："
            )

    # 验证通过，进入下一步
    await state.update_data(secret=secret)
    await state.set_state(PanelFSM.custom_traffic)
    await message.answer("第 3 步：请输入流量限制 (GB)，输入 0 为不限流量：")

@router.message(PanelFSM.custom_traffic)
async def custom_traffic_message(message: Message, state: FSMContext):
    try:
        traffic_gb = int((message.text or "").strip())
        if traffic_gb < 0: raise ValueError
    except ValueError:
        return await message.answer("❌ 流量必须是 >= 0 的整数，请重新输入：")

    data = await state.get_data()
    instance_id, port, secret = data["instance_id"], data["port"], data["secret"]
    total_bytes = traffic_gb * 1024 * 1024 * 1024
    await state.clear()
    wait_msg = await message.answer("🧩 正在创建自定义 MTP 节点...")

    try:
        async with await ensure_client(instance_id) as client:
            email = f"custom_mtp_{port}_{int(time.time())}"

            inbound = {
                "enable": True,
                "remark": f"MTP-Custom-{port}",
                "listen": "",
                "port": port,
                "protocol": "mtproto",
                "expiryTime": 0,
                "total": total_bytes,
                "settings": {
                    "fakeTlsDomain": "www.cloudflare.com",
                    "clients": [{
                        "email": email,
                        "secret": secret,
                        "enable": True,
                        "totalGB": total_bytes,
                        "expiryTime": 0,
                        "adTag": ""
                    }]
                },
                "streamSettings": {},
                "sniffing": {"enabled": False}
            }

            await client.request_json("POST", "/panel/api/inbounds/add", json=inbound)
            link = f"tg://proxy?server={client.ip}&port={port}&secret={secret}"
            text = (
                f"✅ <b>自定义 MTP 创建成功</b>\n\n"
                f"服务器IP：<code>{client.ip}</code>\n"
                f"服务器端口：<code>{port}</code>\n"
                f"MTProxy Secret：<code>{secret}</code>\n\n"
                f"TG一键链接:\n"
                f"{link}"
            )
            await wait_msg.edit_text(
                text,
                reply_markup=inline_kb([[("📋 返回面板", f"p:back:{instance_id}")]]),
                parse_mode="HTML"
            )
    except Exception as exc:
        await wait_msg.edit_text(
            f"❌ 创建失败：`{exc}`",
            reply_markup=inline_kb([[("📋 返回面板", f"p:back:{instance_id}")]])
        )
# ================= 节点管控列表与清零/删除 =================
# 增加设置落地代理的状态机
class OutboundFSM(StatesGroup):
    proxy_uri = State()

async def render_node_list(call: CallbackQuery, instance_id: str, page: int = 0):
    async with await ensure_client(instance_id) as client:
        data = await client.request_json("GET", "/panel/api/inbounds/list")
    items = data.get("obj") or []
    if not isinstance(items, list): items = []

    page_size = 5
    total_pages = max(1, (len(items) + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))
    current = items[page * page_size : (page + 1) * page_size]

    lines = ["📋 **节点列表与端口管控**\n━━━━━━━━━━━━━━━━━━"]
    rows = []

    if not items:
        lines.append("\n📭 当前面板尚未创建任何入站节点。")
    else:
        for item in current:
            iid, protocol, port = item.get("id"), str(item.get("protocol") or "unknown").upper(), item.get("port")
            remark, enable = str(item.get("remark") or f"inbound-{iid}"), item.get("enable", True)
            used = int(item.get("up") or 0) + int(item.get("down") or 0)
            total = int(item.get("total") or 0)
            status = "🟢" if enable else "🔴"

            lines.append(f"{status} **#{iid} {remark}**\n   `{protocol}` · 端口 `{port}` · 流量 `{fmt_bytes(used)}` / `{fmt_total(total)}`\n")

            # 🌟 修复：直接显示真实端口号，满足 "端口 13486 / 重置 / 删除" 的排版要求
            rows.append([
                (f"🔌 端口 {port}", f"pn:out:{instance_id}:{iid}:{page}"),
                (f"🧹 重置", f"pn:rst:{instance_id}:{iid}:{page}"),
                (f"🗑️ 删除", f"pn:del:{instance_id}:{iid}:{page}"),
            ])

    nav = []
    if page > 0: nav.append(("⬅️ 上一页", f"p:list:{instance_id}:{page-1}"))
    nav.append((f"{page+1}/{total_pages}", f"p:page_info:{page+1}:{total_pages}"))
    if page < total_pages - 1: nav.append(("下一页 ➡️", f"p:list:{instance_id}:{page+1}"))
    if nav: rows.append(nav)

    rows.append([("🔙 返回面板", f"p:back:{instance_id}")])
    await answer_or_edit(call, "\n".join(lines), inline_kb(rows))

@router.callback_query(F.data.startswith("p:page_info:"))
async def cb_page_info(call: CallbackQuery):
    parts = call.data.split(":")
    await call.answer(f"ℹ️ 当前处于第 {parts[2]}/{parts[3]} 页", show_alert=False)

@router.callback_query(F.data.startswith("p:list:"))
async def cb_list(call: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = call.data.split(":")
    instance_id, page = parts[2], int(parts[3])
    await call.answer()
    try:
        await render_node_list(call, instance_id, page)
    except Exception as exc:
        await answer_or_edit(
            call,
            f"❌ 节点列表读取失败：`{exc}`",
            inline_kb([[("🔙 返回面板", f"p:back:{instance_id}")]])
        )

# ================= 落地 IP (Outbound) 设置逻辑 =================
@router.callback_query(F.data.startswith("pn:out:"))
async def cb_outbound_start(call: CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    instance_id, inbound_id, page = parts[2], parts[3], parts[4]

    client = None
    try:
        client = await ensure_client(instance_id)
        # 获取该节点的具体配置
        data = await client.request_json("GET", f"/panel/api/inbounds/get/{inbound_id}")
        inbound_obj = data.get("obj", {})
        port = inbound_obj.get("port")
        protocol = inbound_obj.get("protocol")

        if not port:
            return await call.answer("❌ 无法获取该节点端口", show_alert=True)

        # 解析底层 JSON 配置
        settings = inbound_obj.get("settings", {})
        if isinstance(settings, str): settings = json.loads(settings)
        stream_settings = inbound_obj.get("streamSettings", {})
        if isinstance(stream_settings, str): stream_settings = json.loads(stream_settings)

        await state.clear()
        # 将必要参数向下传递给接收器
        await state.update_data(instance_id=instance_id, port=port, page=page, inbound_id=inbound_id, protocol=protocol)
        await state.set_state(OutboundFSM.proxy_uri)

        if protocol == "mtproto":
            # ====== MTP 协议面板 ======
            clients = settings.get("clients", [])
            secret = clients[0].get("secret") if clients else ""
            # 🌟 提取当前的广告标签
            current_ad_tag = clients[0].get("adTag", "") if clients else ""

            # 智能截取核心密钥：跳过开头的 "ee"，提取接下来的 32 位
            core_secret = secret[2:34] if secret.startswith("ee") and len(secret) >= 34 else secret

            link = f"tg://proxy?server={client.ip}&port={port}&secret={secret}"

            text = (
                f"✨ <b>MTP 节点信息</b>\n\n"
                f"服务器IP：<code>{client.ip}</code>\n"
                f"服务器端口：<code>{port}</code>\n"
                f"MTProxy Secret：<code>{secret}</code>\n\n"
                f"TG一键链接:\n"
                f"{link}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"📢 <b>设置广告标签 (赞助频道)</b>\n\n"
                f"<b>1.</b> 官方代理机器人：@MTProxybot，发送命令 <code>/newproxy</code>。\n"
                f"<b>2.</b> IP与端口：<code>{client.ip}:{port}</code>\n"
                f"<b>3.</b> 密钥：<code>{core_secret}</code> (👈点此复制)\n"
                f"<b>4.</b> 注册成功后，机器人会回复一段 Tag（由32位字母数字组成）。(完成后发送 <code>/myproxies</code> 可绑定您的频道)\n\n"
                f"👇 <b>请直接回复获取到的 32 位 Tag</b> (清除回复 <code>0</code>)：\n"
            )

            # 🌟 动态追加当前 Tag 状态
            if current_ad_tag:
                text += f"当前tag：<code>{current_ad_tag}</code>"
            else:
                text += f"当前tag：无"
        else:
            # ====== Reality / VLESS 协议面板 ======
            clients = settings.get("clients", [])
            uuid_str = clients[0].get("id") if clients else ""
            reality_settings = stream_settings.get("realitySettings", {})
            pub_key = reality_settings.get("settings", {}).get("publicKey", "")
            short_id = reality_settings.get("shortIds", [""])[0] if reality_settings.get("shortIds") else ""
            sni = reality_settings.get("serverNames", ["www.cloudflare.com"])[0] if reality_settings.get("serverNames") else ""
            fp = reality_settings.get("fingerprint", "chrome")

            link = f"vless://{uuid_str}@{client.ip}:{port}?type=tcp&security=reality&pbk={quote(pub_key)}&fp={fp}&sni={sni}&sid={short_id}&spx=%2F&flow=xtls-rprx-vision#Reality"

            # 🌟 新增逻辑：拉取底层 Xray 路由配置，查找当前端口的落地 IP
            current_outbound_uri = "无 (默认直连)"
            try:
                settings_resp = await client.request_json("GET", "/panel/api/setting/all")
                xray_config_str = settings_resp.get("obj", {}).get("xrayTemplateConfig", "{}")
                xray_config = json.loads(xray_config_str)
                outbound_tag = f"outbound-{port}"

                # 遍历寻找有没有当前端口专属的转发规则
                for out in xray_config.get("outbounds", []):
                    if out.get("tag") == outbound_tag:
                        proto = out.get("protocol", "")
                        servers = out.get("settings", {}).get("servers", [])
                        if servers:
                            addr = servers[0].get("address", "")
                            p = servers[0].get("port", "")
                            users = servers[0].get("users", [])

                            auth = ""
                            if users and users[0].get("user"):
                                u = users[0].get("user")
                                pw = users[0].get("pass", "")
                                auth = f"{u}:****@" if pw else f"{u}@"

                            current_outbound_uri = f"{proto}://{auth}{addr}:{p}"
                        break
            except Exception:
                pass # 解析失败时静默，保持显示“无 (默认直连)”

            text = (
                f"⚡️ <b>Reality 节点信息</b>\n\n"
                f"服务器IP：<code>{client.ip}</code>\n"
                f"服务器端口：<code>{port}</code>\n\n"
                f"节点链接：\n<code>{link}</code>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🔌 <b>设置节点 #{inbound_id} (端口 {port}) 的落地 IP</b>\n\n"
                f"支持 <code>socks5</code> 或 <code>http</code> 协议代理。\n"
                f"👉 <b>格式示例：</b>\n"
                f"<code>socks5://用户名:密码@192.168.1.1:1080</code>\n"
                f"<code>http://192.168.1.1:8080</code> (无密码直写)\n\n"
                f"请直接回复以上格式的代理 URI。如果需要<b>清除落地代理并恢复直连</b>，请回复数字 <code>0</code>：\n\n"
                f"当前落地IP：<code>{current_outbound_uri}</code>"
            )

        # 这里使用 HTML 解析模式
        await call.message.edit_text(
            text,
            reply_markup=inline_kb([[("❌ 取消操作", f"p:list:{instance_id}:{page}")]]),
            parse_mode="HTML"
        )
    except Exception as e:
        await call.answer(f"❌ 发生错误: {config.sanitize_text(str(e))}", show_alert=True)
    finally:
        if client is not None:
            client.close()

@router.message(OutboundFSM.proxy_uri)
async def cb_outbound_process(message: Message, state: FSMContext):
    uri = (message.text or "").strip()
    data = await state.get_data()
    instance_id, port, page = data["instance_id"], data["port"], data["page"]
    inbound_id, protocol = data["inbound_id"], data["protocol"]
    await state.clear()

    if protocol == "mtproto":
        # ====== 处理 MTP 广告标签注入 ======
        wait_msg = await message.answer("🔄 正在修改 MTP 广告标签并同步至面板...")
        try:
            async with await ensure_client(instance_id) as client:
                resp = await client.request_json("GET", f"/panel/api/inbounds/get/{inbound_id}")
                inbound_data = resp.get("obj", {})

                settings = inbound_data.get("settings", {})
                if isinstance(settings, str): settings = json.loads(settings)

                ad_tag = "" if uri == "0" else uri
                if "clients" in settings and len(settings["clients"]) > 0:
                    settings["clients"][0]["adTag"] = ad_tag

                inbound_data["settings"] = settings

                await client.request_json("POST", f"/panel/api/inbounds/update/{inbound_id}", json=inbound_data)

            action = "清除广告标签" if uri == "0" else "设置广告标签"
            await wait_msg.edit_text(
                f"✅ <b>端口 {port} {action}成功！</b>",
                reply_markup=inline_kb([[("🔙 返回列表", f"p:list:{instance_id}:{page}")]]),
                parse_mode="HTML"
            )
        except Exception as exc:
            await wait_msg.edit_text(f"❌ 修改失败：`{exc}`", reply_markup=inline_kb([[("🔙 返回列表", f"p:list:{instance_id}:{page}")]]))

    else:
        # ====== 处理 Reality 落地 IP 路由配置 ======
        wait_msg = await message.answer("🔄 正在修改 Xray 底层路由配置并重启核心...")
        try:
            async with await ensure_client(instance_id) as client:
                settings_resp = await client.request_json("GET", "/panel/api/setting/all")
                settings = settings_resp.get("obj", {})
                xray_config_str = settings.get("xrayTemplateConfig", "{}")
                xray_config = json.loads(xray_config_str)

                inbound_tag = f"inbound-{port}"
                outbound_tag = f"outbound-{port}"

                if "routing" not in xray_config: xray_config["routing"] = {"rules": []}
                if "rules" not in xray_config["routing"]: xray_config["routing"]["rules"] = []
                if "outbounds" not in xray_config: xray_config["outbounds"] = []

                xray_config["routing"]["rules"] = [r for r in xray_config["routing"]["rules"] if r.get("outboundTag") != outbound_tag]
                xray_config["outbounds"] = [o for o in xray_config["outbounds"] if o.get("tag") != outbound_tag]

                if uri != "0":
                    parsed = urlparse(uri if "://" in uri else f"http://{uri}")
                    if parsed.scheme not in ["socks5", "socks", "http"]:
                        return await wait_msg.edit_text("❌ 仅支持 socks5 或 http 协议代理！", reply_markup=inline_kb([[("🔙 返回列表", f"p:list:{instance_id}:{page}")]]))
                    if not parsed.hostname or not parsed.port:
                        return await wait_msg.edit_text("❌ 代理地址格式不完整，必须包含主机和端口（例如 `socks5://1.2.3.4:1080`）！", reply_markup=inline_kb([[("🔙 返回列表", f"p:list:{instance_id}:{page}")]]))

                    users = []
                    if parsed.username:
                        users.append({"user": parsed.username, "pass": parsed.password or ""})

                    new_outbound = {
                        "tag": outbound_tag,
                        "protocol": "socks" if "socks" in parsed.scheme else "http",
                        "settings": {
                            "servers": [{
                                "address": parsed.hostname,
                                "port": parsed.port,
                                "users": users
                            }]
                        }
                    }
                    new_rule = {
                        "type": "field",
                        "inboundTag": [inbound_tag],
                        "outboundTag": outbound_tag
                    }

                    xray_config["outbounds"].append(new_outbound)
                    xray_config["routing"]["rules"].append(new_rule)

                settings["xrayTemplateConfig"] = json.dumps(xray_config, indent=2)
                await client.request_json("POST", "/panel/api/setting/update", json=settings)
                try:
                    await client.request_json("POST", "/panel/api/setting/restart")
                except XUIError:
                    await client.request_json("POST", "/panel/api/server/restartXrayService")

            action = "清除落地直连" if uri == "0" else "设置落地代理"
            await wait_msg.edit_text(
                f"✅ <b>端口 {port} {action}成功！</b>\nXray 核心已重启生效。",
                reply_markup=inline_kb([[("🔙 返回列表", f"p:list:{instance_id}:{page}")]]),
                parse_mode="HTML"
            )
        except Exception as exc:
            await wait_msg.edit_text(f"❌ 路由修改失败：`{exc}`", reply_markup=inline_kb([[("🔙 返回列表", f"p:list:{instance_id}:{page}")]]))
# ================= 3x-ui 节点入站流量重置 (保留) =================
@router.callback_query(F.data.startswith("pn:rst:"))
async def cb_reset_node(call: CallbackQuery, state: FSMContext):
    # 每个回调仅应答一次，避免二次 answer 触发 TelegramBadRequest
    await call.answer("🔄 正在向面板发送重置指令…")

    parts = call.data.split(":")
    instance_id = parts[2]
    inbound_id = parts[3]
    page = int(parts[4])

    try:
        async with await ensure_client(instance_id) as client:
            api_path = f"/panel/api/inbounds/{inbound_id}/resetTraffic"
            await client.request_json("POST", api_path)

        await render_node_list(call, instance_id, page)

    except Exception as exc:
        await answer_or_edit(
            call,
            f"❌ 重置失败：`{config.sanitize_text(str(exc))}`",
            inline_kb([[("🔙 返回列表", f"p:list:{instance_id}:{page}")]])
        )

@router.callback_query(F.data.startswith("pn:del:"))
async def cb_del_node(call: CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    instance_id, inbound_id, page = parts[2], parts[3], int(parts[4])
    await call.answer()

    confirm_markup = inline_kb([
        [
            ("⚠️ 确认删除", f"pn:del_cf:{instance_id}:{inbound_id}:{page}"),
            ("❌ 取消", f"p:list:{instance_id}:{page}")
        ]
    ])
    await answer_or_edit(call, f"⚠️ **确认删除节点 #{inbound_id}？**\n\n删除后该入站端口和链接将立即失效。", confirm_markup)

@router.callback_query(F.data.startswith("pn:del_cf:"))
async def cb_del_node_confirm(call: CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    instance_id, inbound_id, page = parts[2], parts[3], int(parts[4])
    await call.answer("正在删除节点…")
    try:
        async with await ensure_client(instance_id) as client:
            await client.request_json("POST", f"/panel/api/inbounds/del/{inbound_id}")
        await render_node_list(call, instance_id, page)
    except Exception as exc:
        await answer_or_edit(
            call,
            f"❌ 删除失败：`{config.sanitize_text(str(exc))}`",
            inline_kb([[("🔙 返回列表", f"p:list:{instance_id}:{page}")]])
        )

# ================= 启停 / 重置账密 / 卸载 =================

async def systemctl_xui(instance_id: str, action: str) -> tuple[bool, str]:
    target = resolve_ssh_target(instance_id)
    cmd = _panel_service.build_systemctl_command(action)
    code, out, err = await ssh_exec(target, cmd, timeout=60)
    return code == 0, config.sanitize_text((out + "\n" + err).strip())

@router.callback_query(F.data.startswith("p:stop:"))
async def cb_stop(call: CallbackQuery, state: FSMContext):
    instance_id = call.data.split(":")[2]
    await call.answer("正在停止服务并清理残留节点进程…")
    try:
        ok, result = await systemctl_xui(instance_id, "stop")
        if ok:
            await answer_or_edit(call, "🛑 **3x-ui 服务及托管的 mtg / xray 进程已全部停止。**", inline_kb([[("🔄 刷新面板", f"p:back:{instance_id}")]]))
        else:
            await answer_or_edit(call, f"❌ 停止失败：`{result}`", inline_kb([[("🔙 返回面板", f"p:back:{instance_id}")]]))
    except Exception as exc:
        await answer_or_edit(call, f"❌ 操作异常：`{config.sanitize_text(str(exc))}`", inline_kb([[("🔙 返回面板", f"p:back:{instance_id}")]]))

@router.callback_query(F.data.startswith("p:rst:"))
async def cb_restart(call: CallbackQuery, state: FSMContext):
    instance_id = call.data.split(":")[2]
    await call.answer("正在清理残留进程并重启服务…")
    try:
        ok, result = await systemctl_xui(instance_id, "restart")
        if ok:
            await answer_or_edit(call, "🚀 **3x-ui 服务已重启并恢复运行（已清理残留 mtg / xray 子进程）！**", inline_kb([[("🔄 刷新面板", f"p:back:{instance_id}")]]))
        else:
            await answer_or_edit(call, f"❌ 重启失败：`{result}`", inline_kb([[("🔙 返回面板", f"p:back:{instance_id}")]]))
    except Exception as exc:
        await answer_or_edit(call, f"❌ 操作异常：`{config.sanitize_text(str(exc))}`", inline_kb([[("🔙 返回面板", f"p:back:{instance_id}")]]))

async def reset_credentials(instance_id: str) -> tuple[bool, str]:
    target = resolve_ssh_target(instance_id)
    username, password, port, base_path = _get_xui_fixed_credentials()
    cmd = _build_xui_setting_command(username, password, port, base_path)
    code, out, err = await ssh_exec(target, cmd, timeout=30)
    if code == 0:
        save_panel_record(instance_id, target.host, username, password, port, base_path, "http")
        return True, f"管理员账密已按集中配置重置，端口为 `{port}`，路径为 `{base_path}`。"
    return False, config.sanitize_text((out + err))[-1000:]

@router.callback_query(F.data.startswith("p:pwd:"))
async def cb_reset_credentials(call: CallbackQuery, state: FSMContext):
    instance_id = call.data.split(":")[2]
    await call.answer("正在强制重置账密…")
    await answer_or_edit(call, "⏳ **正在调用底层命令强制重置账密，请稍候...**")
    try:
        ok, result = await reset_credentials(instance_id)
        if ok:
            await answer_or_edit(call, f"✅ **账密重置完成**\n\n{result}", inline_kb([[("🔙 返回面板", f"p:back:{instance_id}")]]))
        else:
            await answer_or_edit(call, f"❌ 恢复失败：`{result}`", inline_kb([[("🔙 返回面板", f"p:back:{instance_id}")]]))
    except Exception as exc:
        await answer_or_edit(call, f"❌ 异常失败：`{exc}`", inline_kb([[("🔙 返回面板", f"p:back:{instance_id}")]]))

@router.callback_query(F.data.startswith("p:un:"))
async def cb_uninstall(call: CallbackQuery, state: FSMContext):
    instance_id = call.data.split(":")[2]
    await call.answer()
    markup = inline_kb([
        [("⚠️ 确认彻底卸载", f"p:un_cf:{instance_id}"), ("❌ 取消", f"p:back:{instance_id}")]
    ])
    await answer_or_edit(
        call,
        "🗑️ **彻底卸载 3x-ui**\n\n此操作将停止服务并彻底删除所有入站与配置数据库，是否继续？",
        markup
    )

@router.callback_query(F.data.startswith("p:un_cf:"))
async def cb_uninstall_confirm(call: CallbackQuery, state: FSMContext):
    instance_id = call.data.split(":")[2]
    await call.answer("正在卸载…")
    await answer_or_edit(call, "⏳ **正在远程清理 3x-ui 服务与文件，请稍候 5-10 秒...**")

    try:
        target = resolve_ssh_target(instance_id)
        command = (
            "systemctl stop x-ui 2>/dev/null || true; "
            "systemctl disable x-ui 2>/dev/null || true; "
            "pkill -9 -f x-ui 2>/dev/null || true; "
            "pkill -9 -f xray-linux 2>/dev/null || true; "
            "pkill -9 -f mtg-linux 2>/dev/null || true; "
            "rm -rf /usr/local/x-ui /etc/x-ui /usr/bin/x-ui /etc/systemd/system/x-ui.service /lib/systemd/system/x-ui.service 2>/dev/null || true; "
            "systemctl daemon-reload 2>/dev/null || true; "
            "echo UNINSTALL_DONE"
        )
        code, out, _ = await ssh_exec(target, command, timeout=60)
        mark_panel_uninstalled(instance_id)
        await answer_or_edit(
            call,
            "✅ **3x-ui 已彻底卸载！**\n\n所有相关服务与数据已安全清理完毕。",
            inline_kb([
                [("🛠️ 重新安装 3x-ui", f"p:ins:{instance_id}")],
                [("🔙 返回节点配置列表", "back_to_srv_list")]
            ])
        )
    except Exception as exc:
        logger.exception("uninstall failed")
        await answer_or_edit(
            call,
            f"❌ **卸载失败**\n\n原因：`{exc}`",
            inline_kb([
                [("🔄 重试卸载", f"p:un_cf:{instance_id}")],
                [("🔙 返回面板", f"p:back:{instance_id}")]
            ])
        )

def get_panel_router() -> Router:
    return router

__all__ = ["router", "PanelFSM", "show_panel", "get_panel_router"]
