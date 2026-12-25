"""Centralized Telegram callback_data prefix registry and 64-byte UTF-8 validator.

Preserves 100% of historical callback prefixes so legacy Telegram messages remain clickable.
New features must use new non-conflicting prefixes (e.g. ``pay_cf:``, ``swas_pay_cf:``).
"""

from __future__ import annotations

MAX_CALLBACK_BYTES = 64

# Preserved historical callback prefixes grouped by domain
HISTORICAL_CALLBACK_PREFIXES: dict[str, tuple[str, ...]] = {
    "account": (
        "select_acc:",
        "acc_action_add",
        "acc_action_del_menu",
        "acc_do_del:",
        "back_to_accounts",
    ),
    "ecs": (
        "manage_ecs_",
        "list_ecs_",
        "ecs_create_",
        "buy_region_",
        "detail_ecs_",
        "action_stop_",
        "action_start_",
        "action_reinstall_",
        "action_release_",
        "confirm_release_",
        "action_bw_",
        "action_renew_all_",
        "action_renew_ali_",
        "action_renew_client_",
        "set_resetday_",
        "input_resetday_",
        "back_to_ecs_list_",
    ),
    "swas": (
        "manage_swas_",
        "swas_create_start:",
        "swas_menu_",
        "swas_reg:",
        "swas_plan:",
        "swas_list:",
        "swas_detail:",
        "swas_action_start_",
        "swas_action_stop_",
        "swas_action_reboot_",
        "swas_action_pwd_",
        "swas_action_reinstall_",
        "swas_reinstall_img:",
    ),
    "node": (
        "node_expand_ecs:",
        "node_expand_swas:",
        "node_expand_ssh",
        "srv_sel:",
        "swas_setup:",
        "add_custom_ssh",
        "del_custom_ssh:",
        "back_to_node_main",
    ),
    "bbr": (
        "run_sh:bbr:",
        "bbr_set:",
        "bbr_noop:",
    ),
    "panel": (
        "run_sh:xui:",
        "p:",
        "pn:",
    ),
    "traffic": (
        "refresh_traffic_report",
    ),
    "system": (
        "sys_status",
        "sys_sync_assets",
        "sys_global_config",
        "sys_edit_password",
        "sys_tpl_main",
        "sys_tpl_asia",
        "sys_tpl_eu_us",
        "sys_tpl_others",
        "sys_region_",
        "init_single:",
        "run_global_init",
        "force_clean_tpl_",
        "sys_backup",
        "sys_init_db",
        "back_to_sys",
    ),
}

# New confirmation & idempotency callback prefixes introduced in Batch 2
PAID_CONFIRM_PREFIXES: tuple[str, ...] = (
    "pay_cf:",
    "pay_cc:",
    "swas_pay_cf:",
    "swas_pay_cc:",
)


def ensure_callback_len(callback_data: str) -> str:
    """Validate Telegram's strict 64-byte UTF-8 callback_data limit."""
    raw = callback_data.encode("utf-8")
    if len(raw) > MAX_CALLBACK_BYTES:
        raise ValueError(
            f"callback_data exceeds Telegram 64-byte limit ({len(raw)} bytes): {callback_data!r}"
        )
    return callback_data
