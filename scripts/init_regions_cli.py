"""CLI entrypoint for multi-account Aliyun IaC region bootstrap."""

from __future__ import annotations

from core.constants import DEFAULT_ECS_IMAGE_ID, DEFAULT_ECS_INSTANCE_TYPE, ECS_IAC_REGIONS
from integrations.aliyun.client_factory import create_ecs_client
from services.region_iac_service import (
    init_single_region_for_account,
    run_global_region_bootstrap,
)

REGION_MAP = dict(ECS_IAC_REGIONS)
TARGET_REGIONS = list(REGION_MAP.keys())
INSTANCE_TYPE = DEFAULT_ECS_INSTANCE_TYPE
IMAGE_ID = DEFAULT_ECS_IMAGE_ID


def create_client(region_id: str, ak: str, sk: str):
    return create_ecs_client(region_id, ak, sk)


def init_region_for_account(account_id: int, alias: str, ak: str, sk: str, region_id: str) -> bool:
    return init_single_region_for_account(account_id, alias, ak, sk, region_id)


def run_all() -> tuple[bool, str]:
    return run_global_region_bootstrap()


if __name__ == "__main__":
    ok, msg = run_all()
    print(msg)
