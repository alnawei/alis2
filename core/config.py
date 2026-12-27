"""Centralized environment-driven configuration for aaali-s."""

from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

from core.constants import (
    DEFAULT_ECS_AUTO_RENEW,
    DEFAULT_ECS_BANDWIDTH_OUT,
    DEFAULT_ECS_IMAGE_FAMILY,
    DEFAULT_ECS_IMAGE_ID,
    DEFAULT_ECS_INSTANCE_CHARGE_TYPE,
    DEFAULT_ECS_INSTANCE_TYPE,
    DEFAULT_ECS_INTERNET_CHARGE_TYPE,
    DEFAULT_ECS_PERIOD,
    DEFAULT_ECS_PERIOD_UNIT,
    DEFAULT_ECS_SYSTEM_DISK_CATEGORY,
    DEFAULT_ECS_SYSTEM_DISK_PL,
    DEFAULT_ECS_SYSTEM_DISK_SIZE,
)
from core.logging_setup import setup_logging

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEGACY_DB_CANDIDATES = ("/srv/Ali/bot_data.db", "/srv/aali/bot_data.db")

logger = setup_logging()


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_id: int
    db_path: str
    db_path_explicit: bool
    global_root_password: str
    xui_target_version: str
    xui_xray_version: str
    xui_default_username: str
    xui_default_password: str
    xui_default_port: int
    xui_default_base_path: str
    ecs_instance_type: str
    ecs_image_family: str
    ecs_image_id_fallback: str
    ecs_bandwidth_out: int
    ecs_internet_charge_type: str
    ecs_system_disk_category: str
    ecs_system_disk_size: int
    ecs_system_disk_pl: str
    ecs_instance_charge_type: str
    ecs_period: int
    ecs_period_unit: str
    ecs_auto_renew: bool


def load_settings() -> Settings:
    """Read and validate settings from .env / process environment."""
    load_dotenv()

    bot_token = os.getenv("BOT_TOKEN")
    if not bot_token:
        logger.critical("❌ 致命错误: 未在 .env 文件中检测到 BOT_TOKEN！程序拒绝启动。")
        raise ValueError("Missing BOT_TOKEN in environment variables.")

    raw_admin = os.getenv("ADMIN_ID", "0")
    admin_id = int(raw_admin) if raw_admin.strip().lstrip("-").isdigit() else 0
    if admin_id == 0:
        logger.warning("⚠️ 警告: ADMIN_ID 未配置或无效，机器人将拒绝任何用户的指令！")

    global_root_password = (
        os.getenv("GLOBAL_ROOT_PASSWORD")
        or os.getenv("ROOT_PASSWORD")
        or os.getenv("SSH_PASSWORD")
        or ""
    ).strip()

    xui_target_version = (os.getenv("XUI_TARGET_VERSION") or "v3.13.0").strip()
    # 留空表示直接使用 3x-ui 配套自带的 Xray 内核，严禁升级后强制降级
    xui_xray_version = (os.getenv("XUI_XRAY_VERSION") or "").strip()
    xui_default_username = (os.getenv("XUI_DEFAULT_USERNAME") or "admin").strip()
    xui_default_password = (os.getenv("XUI_DEFAULT_PASSWORD") or "").strip()

    raw_port = (os.getenv("XUI_DEFAULT_PORT") or "54321").strip()
    xui_default_port = int(raw_port) if raw_port.isdigit() else 54321

    raw_base_path = (os.getenv("XUI_DEFAULT_BASE_PATH") or "/").strip()
    cleaned_bp = "/" + raw_base_path.strip("/")
    xui_default_base_path = "/" if cleaned_bp == "/" else f"{cleaned_bp}/"

    if xui_default_password.lower() in {"", "admin", "123456"}:
        logger.warning(
            "⚠️ 安全提示: XUI_DEFAULT_PASSWORD 未配置或为弱密码，建议在 .env 中设置固定高强度密码（仅作用于新装节点，不影响存量老节点）。"
        )

    raw_db_path = (os.getenv("DB_PATH") or "").strip()
    db_path_explicit = bool(raw_db_path)
    db_path = raw_db_path or os.path.join(BASE_DIR, "bot_data.db")

    # Global ECS Blueprint (applies uniformly to all accounts and all regions)
    ecs_instance_type = (os.getenv("ECS_INSTANCE_TYPE") or DEFAULT_ECS_INSTANCE_TYPE).strip()
    ecs_image_family = (os.getenv("ECS_IMAGE_FAMILY") or DEFAULT_ECS_IMAGE_FAMILY).strip()
    ecs_image_id_fallback = (os.getenv("ECS_IMAGE_ID_FALLBACK") or DEFAULT_ECS_IMAGE_ID).strip()

    raw_bw = (os.getenv("ECS_BANDWIDTH_OUT") or str(DEFAULT_ECS_BANDWIDTH_OUT)).strip()
    ecs_bandwidth_out = int(raw_bw) if raw_bw.isdigit() and int(raw_bw) > 0 else DEFAULT_ECS_BANDWIDTH_OUT

    ecs_internet_charge_type = (os.getenv("ECS_INTERNET_CHARGE_TYPE") or DEFAULT_ECS_INTERNET_CHARGE_TYPE).strip()
    ecs_system_disk_category = (os.getenv("ECS_SYSTEM_DISK_CATEGORY") or DEFAULT_ECS_SYSTEM_DISK_CATEGORY).strip()

    raw_disk = (os.getenv("ECS_SYSTEM_DISK_SIZE") or str(DEFAULT_ECS_SYSTEM_DISK_SIZE)).strip()
    ecs_system_disk_size = int(raw_disk) if raw_disk.isdigit() and int(raw_disk) >= 20 else DEFAULT_ECS_SYSTEM_DISK_SIZE

    ecs_system_disk_pl = (os.getenv("ECS_SYSTEM_DISK_PL") or DEFAULT_ECS_SYSTEM_DISK_PL).strip()
    ecs_instance_charge_type = (os.getenv("ECS_INSTANCE_CHARGE_TYPE") or DEFAULT_ECS_INSTANCE_CHARGE_TYPE).strip()

    raw_period = (os.getenv("ECS_PERIOD") or str(DEFAULT_ECS_PERIOD)).strip()
    ecs_period = int(raw_period) if raw_period.isdigit() and int(raw_period) >= 1 else DEFAULT_ECS_PERIOD

    ecs_period_unit = (os.getenv("ECS_PERIOD_UNIT") or DEFAULT_ECS_PERIOD_UNIT).strip()
    raw_auto_renew = (os.getenv("ECS_AUTO_RENEW") or str(DEFAULT_ECS_AUTO_RENEW)).strip().lower()
    ecs_auto_renew = raw_auto_renew in {"1", "true", "yes", "on"}

    return Settings(
        bot_token=bot_token,
        admin_id=admin_id,
        db_path=db_path,
        db_path_explicit=db_path_explicit,
        global_root_password=global_root_password,
        xui_target_version=xui_target_version,
        xui_xray_version=xui_xray_version,
        xui_default_username=xui_default_username,
        xui_default_password=xui_default_password,
        xui_default_port=xui_default_port,
        xui_default_base_path=xui_default_base_path,
        ecs_instance_type=ecs_instance_type,
        ecs_image_family=ecs_image_family,
        ecs_image_id_fallback=ecs_image_id_fallback,
        ecs_bandwidth_out=ecs_bandwidth_out,
        ecs_internet_charge_type=ecs_internet_charge_type,
        ecs_system_disk_category=ecs_system_disk_category,
        ecs_system_disk_size=ecs_system_disk_size,
        ecs_system_disk_pl=ecs_system_disk_pl,
        ecs_instance_charge_type=ecs_instance_charge_type,
        ecs_period=ecs_period,
        ecs_period_unit=ecs_period_unit,
        ecs_auto_renew=ecs_auto_renew,
    )


settings = load_settings()

BOT_TOKEN = settings.bot_token
ADMIN_ID = settings.admin_id
GLOBAL_ROOT_PASSWORD = settings.global_root_password
XUI_TARGET_VERSION = settings.xui_target_version
XUI_XRAY_VERSION = settings.xui_xray_version
XUI_DEFAULT_USERNAME = settings.xui_default_username
XUI_DEFAULT_PASSWORD = settings.xui_default_password
XUI_DEFAULT_PORT = settings.xui_default_port
XUI_DEFAULT_BASE_PATH = settings.xui_default_base_path
DB_PATH_EXPLICIT = settings.db_path_explicit
DB_PATH = settings.db_path
ECS_INSTANCE_TYPE = settings.ecs_instance_type
ECS_IMAGE_FAMILY = settings.ecs_image_family
ECS_IMAGE_ID_FALLBACK = settings.ecs_image_id_fallback
ECS_BANDWIDTH_OUT = settings.ecs_bandwidth_out
ECS_INTERNET_CHARGE_TYPE = settings.ecs_internet_charge_type
ECS_SYSTEM_DISK_CATEGORY = settings.ecs_system_disk_category
ECS_SYSTEM_DISK_SIZE = settings.ecs_system_disk_size
ECS_SYSTEM_DISK_PL = settings.ecs_system_disk_pl
ECS_INSTANCE_CHARGE_TYPE = settings.ecs_instance_charge_type
ECS_PERIOD = settings.ecs_period
ECS_PERIOD_UNIT = settings.ecs_period_unit
ECS_AUTO_RENEW = settings.ecs_auto_renew


def reload_settings() -> Settings:
    """Refresh module-level settings from current environment (used by compatibility facade & tests)."""
    global settings, BOT_TOKEN, ADMIN_ID, GLOBAL_ROOT_PASSWORD
    global XUI_TARGET_VERSION, XUI_XRAY_VERSION, XUI_DEFAULT_USERNAME, XUI_DEFAULT_PASSWORD
    global XUI_DEFAULT_PORT, XUI_DEFAULT_BASE_PATH, DB_PATH_EXPLICIT, DB_PATH
    global ECS_INSTANCE_TYPE, ECS_IMAGE_FAMILY, ECS_IMAGE_ID_FALLBACK, ECS_BANDWIDTH_OUT
    global ECS_INTERNET_CHARGE_TYPE, ECS_SYSTEM_DISK_CATEGORY, ECS_SYSTEM_DISK_SIZE
    global ECS_SYSTEM_DISK_PL, ECS_INSTANCE_CHARGE_TYPE, ECS_PERIOD, ECS_PERIOD_UNIT, ECS_AUTO_RENEW

    settings = load_settings()
    BOT_TOKEN = settings.bot_token
    ADMIN_ID = settings.admin_id
    GLOBAL_ROOT_PASSWORD = settings.global_root_password
    XUI_TARGET_VERSION = settings.xui_target_version
    XUI_XRAY_VERSION = settings.xui_xray_version
    XUI_DEFAULT_USERNAME = settings.xui_default_username
    XUI_DEFAULT_PASSWORD = settings.xui_default_password
    XUI_DEFAULT_PORT = settings.xui_default_port
    XUI_DEFAULT_BASE_PATH = settings.xui_default_base_path
    DB_PATH_EXPLICIT = settings.db_path_explicit
    DB_PATH = settings.db_path
    ECS_INSTANCE_TYPE = settings.ecs_instance_type
    ECS_IMAGE_FAMILY = settings.ecs_image_family
    ECS_IMAGE_ID_FALLBACK = settings.ecs_image_id_fallback
    ECS_BANDWIDTH_OUT = settings.ecs_bandwidth_out
    ECS_INTERNET_CHARGE_TYPE = settings.ecs_internet_charge_type
    ECS_SYSTEM_DISK_CATEGORY = settings.ecs_system_disk_category
    ECS_SYSTEM_DISK_SIZE = settings.ecs_system_disk_size
    ECS_SYSTEM_DISK_PL = settings.ecs_system_disk_pl
    ECS_INSTANCE_CHARGE_TYPE = settings.ecs_instance_charge_type
    ECS_PERIOD = settings.ecs_period
    ECS_PERIOD_UNIT = settings.ecs_period_unit
    ECS_AUTO_RENEW = settings.ecs_auto_renew
    return settings
