"""SWAS (Simple Application Server) orchestration service (pure business logic)."""

from __future__ import annotations

import asyncio
import time

from core.constants import POWER_POLL_INTERVAL, POWER_TIMEOUT, REINSTALL_RETRY_INTERVAL, REINSTALL_TIMEOUT, SWAS_REGIONS
from db.repositories import account_repo, config_repo
from integrations.aliyun import swas_gateway


def is_retryable_reinstall_error(error_text: str) -> bool:
    """Only retry explicit SWAS state-transition / task conflict errors (never RequestId)."""
    text = (error_text or "").lower()
    retryable_markers = (
        "incorrectinstancestatus",
        "incorrect instance status",
        "invalidinstance.status",
        "operationconflict",
        "invalidoperation.conflict",
        "ecs task is conflicted",
        "task is conflicted",
        "operation conflict",
        "instance is busy",
        "being reset",
        "resetting",
        "task is running",
        "servicebusy",
        "system operation",
        "正在重置",
        "操作进行中",
        "实例正在处理其他任务",
    )
    return any(marker in text for marker in retryable_markers)


def get_default_root_password() -> str:
    pwd = config_repo.get_global_root_password()
    if not pwd:
        raise ValueError("未配置全局固定 Root 密码，请先在 .env (GLOBAL_ROOT_PASSWORD) 或系统设置中配置。")
    return pwd


def fetch_swas_region_instances(ak: str, sk: str, region_id: str) -> list[dict]:
    try:
        items = swas_gateway.list_instances_with_keys(ak, sk, region_id)
        return [
            {
                "id": inst.instance_id,
                "ip": getattr(inst, "public_ip_address", None) or "0.0.0.0",
                "status": inst.status,
                "region": region_id,
                "is_swas": True,
            }
            for inst in items
        ]
    except Exception:
        return []


async def fetch_all_swas_for_account(account_id: int, concurrency: int = 6) -> list[dict]:
    creds = account_repo.get_account_credentials(account_id)
    if not creds:
        raise ValueError(f"找不到 ID 为 {account_id} 的有效云账号凭据")
    ak, sk = creds
    sem = asyncio.Semaphore(concurrency)

    async def _worker(region_id: str):
        async with sem:
            return await asyncio.to_thread(fetch_swas_region_instances, ak, sk, region_id)

    results = await asyncio.gather(*[_worker(r) for r in SWAS_REGIONS])
    return [inst for sub in results for inst in sub]


async def wait_swas_reboot_complete(
    status_fetcher,
    timeout: int = POWER_TIMEOUT,
    minimum_wait: int = 15,
    required_running_checks: int = 3,
    poll_interval: int = POWER_POLL_INTERVAL,
) -> str:
    """Wait for stable Running state after SWAS RebootInstance (avoiding stale initial Running)."""
    started = time.monotonic()
    last_status = None
    consecutive_running = 0

    while time.monotonic() - started < timeout:
        status = await asyncio.to_thread(status_fetcher)
        last_status = status
        elapsed = time.monotonic() - started

        if status == "Running" and elapsed >= minimum_wait:
            consecutive_running += 1
            if consecutive_running >= required_running_checks:
                return status
        else:
            consecutive_running = 0

        await asyncio.sleep(poll_interval)

    raise TimeoutError(
        f"等待重启后实例稳定运行超时，最后状态: {last_status}；"
        f"连续 Running 检查次数: {consecutive_running}/{required_running_checks}"
    )
