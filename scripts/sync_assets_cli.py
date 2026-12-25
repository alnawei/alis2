"""CLI entrypoint for global ECS asset reconciliation."""

from __future__ import annotations

from core.constants import ECS_GLOBAL_REGIONS
from integrations.aliyun.client_factory import create_ecs_client
from services.account_service import sync_all_accounts as _service_sync

TARGET_REGIONS = list(ECS_GLOBAL_REGIONS)


def create_client(region_id: str, ak: str, sk: str):
    return create_ecs_client(region_id, ak, sk)


def sync_all_accounts(return_log: bool = False, regions=None, client_factory=None):
    log_text = _service_sync(
        regions=regions if regions is not None else TARGET_REGIONS,
        client_factory=client_factory or create_client,
    )
    if return_log:
        return log_text
    print(log_text)
    return None


if __name__ == "__main__":
    sync_all_accounts(return_log=False)
