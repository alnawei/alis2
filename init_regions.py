"""Backward-compatible CLI entrypoint delegating to scripts.init_regions_cli."""

from __future__ import annotations

import config
from scripts.init_regions_cli import (
    IMAGE_ID,
    INSTANCE_TYPE,
    REGION_MAP,
    TARGET_REGIONS,
    create_client,
    init_region_for_account,
    run_all,
)

DB_PATH = config.DB_PATH

__all__ = [
    "DB_PATH",
    "REGION_MAP",
    "TARGET_REGIONS",
    "INSTANCE_TYPE",
    "IMAGE_ID",
    "create_client",
    "init_region_for_account",
    "run_all",
]

if __name__ == "__main__":
    _, msg = run_all()
    print(msg)
