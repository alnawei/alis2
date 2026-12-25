"""Unified db package facade maintaining 100% backward compatibility with legacy `import db`."""

from __future__ import annotations

import config
from db.connection import db_session, get_connection, get_db_path
from db.schema import init_db
from db.repositories.account_repo import (
    add_cloud_account,
    get_account_credentials,
    increment_running_assets,
    list_active_accounts,
    upsert_account_assets,
)
from db.repositories.config_repo import (
    get_global_root_password,
    get_sys_config,
    set_global_root_password,
    set_sys_config,
)
from db.repositories.custom_server_repo import (
    add_custom_server,
    delete_custom_server,
    get_all_custom_servers,
    get_custom_server_password,
    get_custom_server_record,
)
from db.repositories.instance_repo import (
    delete_instance_record,
    get_active_servers,
    get_business_data,
    get_instance_credentials_and_region,
    get_instance_location,
    update_business_data,
)
from db.repositories.network_repo import (
    clear_region_networks,
    delete_region_network,
    get_region_network,
    list_account_network_status,
    upsert_region_network,
)
from db.repositories.order_repo import (
    cancel_billing_order,
    claim_billing_order_for_submit,
    create_billing_order,
    finalize_billing_order,
    find_blocking_order,
    get_billing_order,
    is_ambiguous_cloud_error,
)
from db.repositories.panel_repo import (
    ensure_panel_table,
    get_panel_record,
    mark_panel_uninstalled,
    remember_node_context,
    save_panel_record,
)
from db.repositories.template_repo import (
    add_template,
    delete_template,
    get_all_templates,
    get_template,
    get_template_id,
)

DB_PATH = config.DB_PATH

__all__ = [
    "DB_PATH",
    "get_db_path",
    "get_connection",
    "db_session",
    "init_db",
    "list_active_accounts",
    "get_account_credentials",
    "add_cloud_account",
    "upsert_account_assets",
    "increment_running_assets",
    "get_sys_config",
    "set_sys_config",
    "get_global_root_password",
    "set_global_root_password",
    "add_custom_server",
    "get_custom_server_password",
    "get_custom_server_record",
    "get_all_custom_servers",
    "delete_custom_server",
    "get_active_servers",
    "get_business_data",
    "update_business_data",
    "get_instance_location",
    "get_instance_credentials_and_region",
    "delete_instance_record",
    "add_template",
    "get_template_id",
    "get_all_templates",
    "get_template",
    "delete_template",
    "get_region_network",
    "upsert_region_network",
    "delete_region_network",
    "clear_region_networks",
    "list_account_network_status",
    "ensure_panel_table",
    "get_panel_record",
    "remember_node_context",
    "save_panel_record",
    "mark_panel_uninstalled",
    "is_ambiguous_cloud_error",
    "get_billing_order",
    "find_blocking_order",
    "create_billing_order",
    "claim_billing_order_for_submit",
    "cancel_billing_order",
    "finalize_billing_order",
]
