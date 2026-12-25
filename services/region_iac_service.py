"""Aliyun IaC region network bootstrap service (Plan 1: VPC / VSwitch / allow-all SG without LaunchTemplate)."""

from __future__ import annotations

import time
from alibabacloud_ecs20140526 import models as ecs_models

from core.constants import ECS_IAC_REGIONS, ECS_REGION_MAP
from core.security import sanitize_text
from db.repositories import account_repo, network_repo
from integrations.aliyun.client_factory import create_ecs_client


def ensure_region_network_for_account(
    account_id: int,
    alias: str,
    ak: str,
    sk: str,
    region_id: str,
    force_refresh: bool = False,
) -> dict:
    """Idempotently find or create VPC, VSwitch, and allow-all SecurityGroup and cache in SQLite."""
    if not force_refresh:
        cached = network_repo.get_region_network(account_id, region_id)
        if cached and cached.get("vpc_id") and cached.get("vswitch_id") and cached.get("security_group_id"):
            return cached

    client = create_ecs_client(region_id, ak, sk)

    # 1. Zone
    zones_resp = client.describe_zones(ecs_models.DescribeZonesRequest(region_id=region_id))
    zone_list = getattr(getattr(zones_resp.body, "zones", None), "zone", [])
    if not zone_list:
        raise RuntimeError(f"地域 {region_id} 未返回任何可用区！")
    zone_id = zone_list[0].zone_id

    # 2. VPC (find-or-create Node-VPC-Auto)
    vpc_id = None
    resp_vpc = client.describe_vpcs(ecs_models.DescribeVpcsRequest(region_id=region_id))
    for v in getattr(getattr(resp_vpc.body, "vpcs", None), "vpc", []):
        if getattr(v, "vpc_name", "") == "Node-VPC-Auto":
            vpc_id = v.vpc_id
            break
    if not vpc_id:
        vpc_id = client.create_vpc(
            ecs_models.CreateVpcRequest(region_id=region_id, vpc_name="Node-VPC-Auto", cidr_block="192.168.0.0/16")
        ).body.vpc_id
        time.sleep(3)

    # 3. VSwitch (find-or-create Node-VSwitch-{zone_id})
    vswitch_id = None
    vsw_name = f"Node-VSwitch-{zone_id}"
    resp_vsw = client.describe_vswitches(ecs_models.DescribeVSwitchesRequest(region_id=region_id, vpc_id=vpc_id))
    vsws_obj = getattr(resp_vsw.body, "v_switches", getattr(resp_vsw.body, "vswitches", None))
    for v in getattr(vsws_obj, "v_switch", getattr(vsws_obj, "vswitch", [])) if vsws_obj else []:
        if getattr(v, "v_switch_name", getattr(v, "vswitch_name", "")) == vsw_name:
            vswitch_id = getattr(v, "v_switch_id", getattr(v, "vswitch_id", None))
            break
    if not vswitch_id:
        vswitch_id = client.create_vswitch(
            ecs_models.CreateVSwitchRequest(
                region_id=region_id,
                vpc_id=vpc_id,
                zone_id=zone_id,
                v_switch_name=vsw_name,
                cidr_block="192.168.1.0/24",
            )
        ).body.v_switch_id

    # 4. SecurityGroup (preserve confirmed business rule: allow all ports on 0.0.0.0/0)
    sg_id = None
    resp_sg = client.describe_security_groups(
        ecs_models.DescribeSecurityGroupsRequest(region_id=region_id, vpc_id=vpc_id)
    )
    for sg in getattr(getattr(resp_sg.body, "security_groups", None), "security_group", []):
        if getattr(sg, "security_group_name", getattr(sg, "security_groupname", "")) == "Node-SG-Auto":
            sg_id = sg.security_group_id
            break
    if not sg_id:
        sg_id = client.create_security_group(
            ecs_models.CreateSecurityGroupRequest(
                region_id=region_id, vpc_id=vpc_id, security_group_name="Node-SG-Auto"
            )
        ).body.security_group_id
        for rule in (
            {"protocol": "icmp", "port": "-1/-1"},
            {"protocol": "tcp", "port": "22/22"},
            {"protocol": "tcp", "port": "443/443"},
            {"protocol": "tcp", "port": "80/80"},
            {"protocol": "all", "port": "-1/-1"},
        ):
            client.authorize_security_group(
                ecs_models.AuthorizeSecurityGroupRequest(
                    region_id=region_id,
                    security_group_id=sg_id,
                    ip_protocol=rule["protocol"],
                    port_range=rule["port"],
                    source_cidr_ip="0.0.0.0/0",
                )
            )

    region_name = ECS_REGION_MAP.get(region_id, region_id)
    network_repo.upsert_region_network(
        account_id=account_id,
        region_id=region_id,
        region_name=region_name,
        zone_id=zone_id,
        vpc_id=vpc_id,
        vswitch_id=vswitch_id,
        security_group_id=sg_id,
    )
    return {
        "account_id": account_id,
        "region_id": region_id,
        "region_name": region_name,
        "zone_id": zone_id,
        "vpc_id": vpc_id,
        "vswitch_id": vswitch_id,
        "security_group_id": sg_id,
    }


def ensure_region_network(account_id: int, region_id: str, force_refresh: bool = False) -> dict:
    """Resolve credentials for account_id and ensure VPC/VSwitch/SG exist in region_id."""
    if not force_refresh:
        cached = network_repo.get_region_network(account_id, region_id)
        if cached and cached.get("vpc_id") and cached.get("vswitch_id") and cached.get("security_group_id"):
            return cached

    creds = account_repo.get_account_credentials(account_id)
    if not creds:
        raise ValueError(f"找不到 ID 为 {account_id} 的有效云账号凭据")
    ak, sk = creds
    return ensure_region_network_for_account(
        account_id=account_id,
        alias=f"账号{account_id}",
        ak=ak,
        sk=sk,
        region_id=region_id,
        force_refresh=force_refresh,
    )


def init_single_region_for_account(account_id: int, alias: str, ak: str, sk: str, region_id: str) -> bool:
    """Backward-compatible wrapper: pre-warms VPC/VSwitch/SG network infra (no cloud LaunchTemplate needed)."""
    try:
        ensure_region_network_for_account(account_id, alias, ak, sk, region_id, force_refresh=False)
        return True
    except Exception as e:
        print(f"   ❌ [账号: {alias}] 地域 {region_id} 网络基建初始化失败: {sanitize_text(str(e))}")
        return False


def run_single_region(region_id: str) -> tuple[int, int]:
    """Pre-warm VPC/VSwitch/SG network infra in region_id for active accounts lacking cached infra."""
    accounts = account_repo.list_active_accounts()
    new_configured = 0
    failed_count = 0
    for acc in accounts:
        if network_repo.get_region_network(acc["id"], region_id):
            continue
        ok = init_single_region_for_account(
            acc["id"], acc["alias"], acc["access_key"], acc["access_secret"], region_id
        )
        if ok:
            new_configured += 1
        else:
            failed_count += 1
    return new_configured, failed_count


def run_global_region_bootstrap() -> tuple[bool, str]:
    """Optional global pre-warm of VPC/VSwitch/SG network infra across all active accounts & regions."""
    accounts = account_repo.list_active_accounts()
    if not accounts:
        return False, "未找到任何激活的云账号，请先在 Telegram 里添加账号。"

    success_logs: list[str] = []
    failed_logs: list[str] = []
    for acc in accounts:
        for region_id in ECS_IAC_REGIONS:
            if network_repo.get_region_network(acc["id"], region_id):
                continue
            ok = init_single_region_for_account(
                acc["id"], acc["alias"], acc["access_key"], acc["access_secret"], region_id
            )
            if ok:
                success_logs.append(f"✅ [{acc['alias']}] - {region_id}")
            else:
                failed_logs.append(f"❌ [{acc['alias']}] - {region_id}")
            time.sleep(5)

    if not success_logs and not failed_logs:
        return True, "✅ 扫描完毕。所有账号和地域的 VPC/交换机/安全组网络基建均已缓存就绪！"
    report = ""
    if success_logs:
        report += f"【🎉 网络基建预热成功】({len(success_logs)}个)\n" + "\n".join(success_logs) + "\n\n"
    if failed_logs:
        report += f"【⚠️ 遭遇失败】({len(failed_logs)}个)\n" + "\n".join(failed_logs)
    return True, f"🚀 全局网络基建巡检完毕（方案一：全局蓝图直开，无需启动模板）！\n\n{report}"


run_all_regions = run_global_region_bootstrap
