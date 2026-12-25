"""Backward-compatible facade re-exporting bot.handlers.common & ECS client factory."""

from bot.handlers.common import cmd_start, router
from bot.keyboards.main_kb import get_main_keyboard
from integrations.aliyun.client_factory import get_account_ecs_client


def get_dynamic_ecs_client(account_id: int, region_id: str):
    return get_account_ecs_client(account_id, region_id)


__all__ = ["router", "get_main_keyboard", "cmd_start", "get_dynamic_ecs_client"]
