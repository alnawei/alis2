"""Unified SQLite schema definition and incremental backward-compatible migrations."""

from __future__ import annotations

import os

import config
from core.logging_setup import get_logger
from core.security import is_valid_credential, sanitize_text
from db.connection import get_connection, guard_against_silent_empty_db

logger = get_logger("MG_Bot.DB")

PANEL_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS xui_panels (
    instance_id TEXT PRIMARY KEY,
    ip TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT 'admin',
    password TEXT NOT NULL DEFAULT '',
    port INTEGER NOT NULL DEFAULT 54321,
    base_path TEXT NOT NULL DEFAULT '/',
    scheme TEXT NOT NULL DEFAULT 'http',
    installed INTEGER NOT NULL DEFAULT 1,
    version TEXT NOT NULL DEFAULT 'v3.5.0',
    xray_version TEXT NOT NULL DEFAULT '26.6.27',
    parent_route TEXT,
    panel_commit TEXT DEFAULT '',
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
)
"""

BILLING_ORDERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS billing_orders (
    order_id TEXT PRIMARY KEY,
    order_type TEXT NOT NULL,
    dedup_key TEXT NOT NULL,
    account_id INTEGER DEFAULT 0,
    region_id TEXT DEFAULT '',
    instance_id TEXT DEFAULT '',
    plan_summary TEXT DEFAULT '',
    client_token TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    cloud_request_id TEXT DEFAULT '',
    cloud_order_id TEXT DEFAULT '',
    result_instance_id TEXT DEFAULT '',
    error_msg TEXT DEFAULT '',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
)
"""

REGION_NETWORK_INFRA_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS region_network_infra (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    region_id TEXT NOT NULL,
    region_name TEXT DEFAULT '',
    zone_id TEXT NOT NULL,
    vpc_id TEXT NOT NULL,
    vswitch_id TEXT NOT NULL,
    security_group_id TEXT NOT NULL,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(account_id, region_id)
)
"""


def ensure_region_network_table(conn) -> None:
    conn.execute(REGION_NETWORK_INFRA_TABLE_SQL)


def ensure_billing_orders_table(conn) -> None:
    conn.execute(BILLING_ORDERS_TABLE_SQL)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_billing_orders_dedup_status ON billing_orders(dedup_key, status)"
    )


def ensure_xui_panels_table(conn) -> None:
    conn.execute(PANEL_TABLE_SQL)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(xui_panels)").fetchall()}
    if "parent_route" not in cols:
        conn.execute("ALTER TABLE xui_panels ADD COLUMN parent_route TEXT")
    if "panel_commit" not in cols:
        conn.execute("ALTER TABLE xui_panels ADD COLUMN panel_commit TEXT DEFAULT ''")


def init_db() -> None:
    """Initialize all tables with WAL mode and incremental migrations (never overwrites accounts)."""
    guard_against_silent_empty_db()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")

        # 0. account_assets
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS account_assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER,
                region_id TEXT,
                running_count INTEGER DEFAULT 0,
                stopped_count INTEGER DEFAULT 0,
                last_sync_time DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(account_id, region_id)
            )
            """
        )

        # 1. cloud_accounts
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS cloud_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alias TEXT NOT NULL,
                access_key TEXT NOT NULL,
                access_secret TEXT NOT NULL,
                is_active INTEGER DEFAULT 1
            )
            """
        )

        # 2. ecs_business
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS ecs_business (
                instance_id TEXT PRIMARY KEY,
                account_id INTEGER DEFAULT 1,
                name TEXT DEFAULT '无名节点',
                region_id TEXT DEFAULT 'cn-hongkong',
                ip TEXT DEFAULT '0.0.0.0',
                reset_day INTEGER DEFAULT 1,
                traffic_limit_gb INTEGER DEFAULT 500,
                expire_time TEXT DEFAULT '',
                traffic_start_time TEXT DEFAULT '',
                instance_type TEXT DEFAULT 'ecs'
            )
            """
        )
        ecs_cols = {row[1] for row in cursor.execute("PRAGMA table_info(ecs_business)").fetchall()}
        if "instance_type" not in ecs_cols:
            cursor.execute("ALTER TABLE ecs_business ADD COLUMN instance_type TEXT DEFAULT 'ecs'")
            cursor.execute("UPDATE ecs_business SET instance_type = 'ssh' WHERE instance_id LIKE 'ssh_%'")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ecs_business_acc_region ON ecs_business(account_id, region_id)")

        # 3. launch_templates
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS launch_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                region_id TEXT NOT NULL,
                region_name TEXT,
                template_id TEXT,
                UNIQUE(account_id, region_id)
            )
            """
        )

        # 4. sys_config
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS sys_config (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )

        # 5. custom_servers
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS custom_servers (
                instance_id TEXT PRIMARY KEY,
                ip TEXT,
                root_password TEXT
            )
            """
        )

        # 6. billing_orders
        ensure_billing_orders_table(conn)

        # 7. xui_panels
        ensure_xui_panels_table(conn)

        # 8. region_network_infra (Plan 1: cached VPC/VSwitch/SG per account+region)
        ensure_region_network_table(conn)

        # Seed default global root password ONLY if provided via env (never overwrites existing)
        if config.GLOBAL_ROOT_PASSWORD:
            cursor.execute(
                "INSERT OR IGNORE INTO sys_config (key, value) VALUES ('default_password', ?)",
                (config.GLOBAL_ROOT_PASSWORD,),
            )

        # Seed initial cloud account ONLY if table is empty and env has valid non-placeholder AK/SK
        cursor.execute("SELECT COUNT(*) FROM cloud_accounts")
        if cursor.fetchone()[0] == 0:
            env_ak = (os.getenv("ALIYUN_ACCESS_KEY_ID") or "").strip()
            env_sk = (os.getenv("ALIYUN_ACCESS_KEY_SECRET") or "").strip()
            if is_valid_credential(env_ak) and is_valid_credential(env_sk):
                cursor.execute(
                    """
                    INSERT INTO cloud_accounts (alias, access_key, access_secret, is_active)
                    VALUES ('默认主账号', ?, ?, 1)
                    """,
                    (env_ak, env_sk),
                )
                logger.info("✅ 检测到空账号表，已从环境变量初始化默认主账号。")
            else:
                logger.info("ℹ️ cloud_accounts 为空且未配置有效初始 AK/SK，请通过机器人控制台添加云账号。")

        conn.commit()
        logger.info("✅ 数据库表结构与 WAL 高并发优化模式已成功加载 (多账号版)！")
    except Exception as e:
        logger.error("❌ 数据库初始化失败: %s", sanitize_text(str(e)))
        raise
    finally:
        conn.close()
