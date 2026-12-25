"""Cloud account management and paginated global ECS asset reconciliation service."""

from __future__ import annotations

from core.constants import ECS_GLOBAL_REGIONS
from core.security import sanitize_text
from db.connection import get_connection
from db.repositories import account_repo
from integrations.aliyun.client_factory import create_ecs_client
from integrations.aliyun.ecs_gateway import list_instances_paginated


def list_active_accounts() -> list[dict]:
    return account_repo.list_active_accounts()


def add_cloud_account(alias: str, access_key: str, access_secret: str) -> int:
    if not alias.strip() or not access_key.strip() or not access_secret.strip():
        raise ValueError("别名、AccessKey、AccessSecret 均不能为空")
    return account_repo.add_cloud_account(alias, access_key, access_secret)


def sync_all_accounts(regions: tuple[str, ...] | list[str] = ECS_GLOBAL_REGIONS, client_factory=None) -> str:
    """Reconcile all active accounts' ECS instances across regions with pagination and type isolation."""
    _make_client = client_factory or create_ecs_client
    logs: list[str] = ["====== 开始全局资产盘点与对账 ======"]
    conn = get_connection()
    try:
        cursor = conn.cursor()
        accounts = account_repo.list_active_accounts()
        for acc in accounts:
            acc_id = acc["id"]
            acc_alias = acc["alias"]
            logs.append(f"\n🏢 正在盘点账号: {acc_alias} (ID: {acc_id})")

            for region in regions:
                try:
                    client = _make_client(region, acc["access_key"], acc["access_secret"])
                    instance_list = list_instances_paginated(client, region)
                    cloud_ids = {inst.instance_id for inst in instance_list}
                    running = sum(1 for i in instance_list if i.status == "Running")
                    stopped = sum(1 for i in instance_list if i.status == "Stopped")

                    for inst in instance_list:
                        inst_id = inst.instance_id
                        inst_name = inst.instance_name or f"实例-{inst_id[-4:]}"
                        public_ip = "0.0.0.0"
                        if getattr(inst, "public_ip_address", None) and getattr(inst.public_ip_address, "ip_address", []):
                            public_ip = inst.public_ip_address.ip_address[0]
                        elif getattr(inst, "eip_address", None) and getattr(inst.eip_address, "ip_address", None):
                            public_ip = inst.eip_address.ip_address
                        try:
                            reset_day = min(int(inst.creation_time.split("-")[2][:2]), 28)
                        except Exception:
                            reset_day = 1

                        cursor.execute(
                            """
                            INSERT OR IGNORE INTO ecs_business
                              (instance_id, account_id, name, region_id, ip, reset_day, instance_type)
                            VALUES (?, ?, ?, ?, ?, ?, 'ecs')
                            """,
                            (inst_id, acc_id, inst_name, region, public_ip, reset_day),
                        )
                        cursor.execute(
                            """
                            UPDATE ecs_business
                            SET ip = ?, name = ?, account_id = ?, region_id = ?, instance_type = 'ecs'
                            WHERE instance_id = ?
                            """,
                            (public_ip, inst_name, acc_id, region, inst_id),
                        )

                    local_ecs = [
                        r[0]
                        for r in cursor.execute(
                            """
                            SELECT instance_id FROM ecs_business
                            WHERE account_id = ? AND region_id = ?
                              AND instance_id NOT LIKE 'ssh_%'
                              AND COALESCE(instance_type, 'ecs') = 'ecs'
                            """,
                            (acc_id, region),
                        ).fetchall()
                    ]
                    for local_id in local_ecs:
                        if local_id not in cloud_ids:
                            cursor.execute(
                                """
                                DELETE FROM ecs_business
                                WHERE instance_id = ?
                                  AND instance_id NOT LIKE 'ssh_%'
                                  AND COALESCE(instance_type, 'ecs') = 'ecs'
                                """,
                                (local_id,),
                            )
                            logs.append(f"   🧹 清理已释放的幽灵 ECS: {local_id}")

                    conn.commit()
                    account_repo.upsert_account_assets(acc_id, region, running, stopped)
                    if running > 0 or stopped > 0:
                        logs.append(f"   ✅ [对账成功] {region} -> 运行中: {running} 台 | 停机: {stopped} 台")
                except Exception as e:
                    err = sanitize_text(str(e))
                    if "InvalidAccountStatus" not in err and "Forbidden" not in err:
                        logs.append(f"   ❌ [对账失败] {region}: {err}")

        logs.append("\n🎉 全局资产同步完成！本地账本已是最新状态。")
    finally:
        conn.close()
    return "\n".join(logs)


sync_all_ecs_assets = sync_all_accounts
