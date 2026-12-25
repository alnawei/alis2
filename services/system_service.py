"""Host probe, SQLite hot backup, global Root password, and template management service."""

from __future__ import annotations

import os
import sqlite3

import psutil

from db.connection import get_db_path
from db.repositories import config_repo, template_repo
from db.schema import init_db


def collect_host_metrics() -> dict:
    cpu = psutil.cpu_percent(0.5)
    mem = psutil.virtual_memory()
    db_path = get_db_path()
    db_size_kb = (os.path.getsize(db_path) / 1024) if os.path.exists(db_path) else 0.0
    return {
        "cpu_percent": cpu,
        "mem_percent": mem.percent,
        "mem_used_mb": mem.used // 1048576,
        "mem_total_mb": mem.total // 1048576,
        "db_size_kb": round(db_size_kb, 2),
    }


def create_sqlite_hot_backup(dst_path: str, src_path: str | None = None) -> bool:
    src_file = src_path or get_db_path()
    if not os.path.exists(src_file):
        return False
    src = None
    dst = None
    try:
        src = sqlite3.connect(src_file)
        dst = sqlite3.connect(dst_path)
        with dst:
            src.backup(dst)
        return True
    except Exception:
        return False
    finally:
        if dst is not None:
            dst.close()
        if src is not None:
            src.close()


def mask_password(pwd: str) -> str:
    if not pwd:
        return "未配置"
    if len(pwd) <= 4:
        return "****"
    return f"{pwd[:2]}****{pwd[-2:]}"


def get_global_root_password() -> str:
    return config_repo.get_global_root_password()


def update_global_root_password(new_pwd: str) -> None:
    if len((new_pwd or "").strip()) < 8:
        raise ValueError("密码长度至少为 8 位")
    config_repo.set_global_root_password(new_pwd)


def force_clean_region_templates(region_id: str) -> None:
    template_repo.delete_template(region_id)


def initialize_database_tables() -> None:
    init_db()
