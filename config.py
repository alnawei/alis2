"""Backward-compatible configuration facade forwarding to core.config & core.security."""

from core import config as _core_config
from core.security import SensitiveDataFilter, sanitize_text

# Refresh settings on import/reload so legacy `importlib.reload(config)` works seamlessly
_settings = _core_config.reload_settings()

logger = _core_config.logger
BASE_DIR = _core_config.BASE_DIR
LEGACY_DB_CANDIDATES = _core_config.LEGACY_DB_CANDIDATES

BOT_TOKEN = _settings.bot_token
ADMIN_ID = _settings.admin_id
GLOBAL_ROOT_PASSWORD = _settings.global_root_password

XUI_TARGET_VERSION = _settings.xui_target_version
XUI_XRAY_VERSION = _settings.xui_xray_version
XUI_DEFAULT_USERNAME = _settings.xui_default_username
XUI_DEFAULT_PASSWORD = _settings.xui_default_password
XUI_DEFAULT_PORT = _settings.xui_default_port
XUI_DEFAULT_BASE_PATH = _settings.xui_default_base_path

DB_PATH_EXPLICIT = _settings.db_path_explicit
DB_PATH = _settings.db_path

ECS_INSTANCE_TYPE = _settings.ecs_instance_type
ECS_IMAGE_FAMILY = _settings.ecs_image_family
ECS_IMAGE_ID_FALLBACK = _settings.ecs_image_id_fallback
ECS_BANDWIDTH_OUT = _settings.ecs_bandwidth_out
ECS_INTERNET_CHARGE_TYPE = _settings.ecs_internet_charge_type
ECS_SYSTEM_DISK_CATEGORY = _settings.ecs_system_disk_category
ECS_SYSTEM_DISK_SIZE = _settings.ecs_system_disk_size
ECS_SYSTEM_DISK_PL = _settings.ecs_system_disk_pl
ECS_INSTANCE_CHARGE_TYPE = _settings.ecs_instance_charge_type
ECS_PERIOD = _settings.ecs_period
ECS_PERIOD_UNIT = _settings.ecs_period_unit
ECS_AUTO_RENEW = _settings.ecs_auto_renew
