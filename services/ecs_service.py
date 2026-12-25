"""ECS instance lifecycle orchestration service (pure business logic)."""

from __future__ import annotations

import base64
import time
from datetime import datetime

import config
from core.constants import ECS_GLOBAL_REGIONS, POWER_POLL_INTERVAL, POWER_TIMEOUT
from core.security import sanitize_text
from db.connection import db_session
from db.repositories import account_repo, config_repo, instance_repo, network_repo, order_repo, template_repo
from integrations.aliyun import ecs_gateway
from integrations.aliyun.client_factory import get_account_ecs_client
from services import region_iac_service


def get_ecs_blueprint() -> dict:
    """Return the unified global ECS specification blueprint (sys_config override -> .env -> defaults)."""
    def _cfg_str(key: str, fallback: str) -> str:
        val = (config_repo.get_sys_config(key) or "").strip()
        return val or fallback

    def _cfg_int(key: str, fallback: int, minimum: int = 1) -> int:
        raw = (config_repo.get_sys_config(key) or "").strip()
        if raw.isdigit() and int(raw) >= minimum:
            return int(raw)
        return fallback

    return {
        "instance_type": _cfg_str("ecs_instance_type", config.ECS_INSTANCE_TYPE),
        "image_family": _cfg_str("ecs_image_family", config.ECS_IMAGE_FAMILY),
        "image_id_fallback": _cfg_str("ecs_image_id_fallback", config.ECS_IMAGE_ID_FALLBACK),
        "bandwidth_out": _cfg_int("ecs_bandwidth_out", config.ECS_BANDWIDTH_OUT, minimum=1),
        "internet_charge_type": _cfg_str("ecs_internet_charge_type", config.ECS_INTERNET_CHARGE_TYPE),
        "system_disk_category": _cfg_str("ecs_system_disk_category", config.ECS_SYSTEM_DISK_CATEGORY),
        "system_disk_size": _cfg_int("ecs_system_disk_size", config.ECS_SYSTEM_DISK_SIZE, minimum=20),
        "system_disk_pl": _cfg_str("ecs_system_disk_pl", config.ECS_SYSTEM_DISK_PL),
        "instance_charge_type": _cfg_str("ecs_instance_charge_type", config.ECS_INSTANCE_CHARGE_TYPE),
        "period": _cfg_int("ecs_period", config.ECS_PERIOD, minimum=1),
        "period_unit": _cfg_str("ecs_period_unit", config.ECS_PERIOD_UNIT),
        "auto_renew": bool(config.ECS_AUTO_RENEW),
    }


def build_ecs_userdata_b64(root_pwd: str) -> str:
    boot_script = (
        "#!/bin/bash\n"
        f'echo "root:{root_pwd}" | chpasswd\n'
        "sed -i 's/^#*PermitRootLogin.*/PermitRootLogin yes/g' /etc/ssh/sshd_config\n"
        "sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication yes/g' /etc/ssh/sshd_config\n"
        "systemctl restart sshd\n"
        "apt-get update -y\n"
        "apt-get install -y curl wget git\n"
    )
    return base64.b64encode(boot_script.encode("utf-8")).decode("utf-8")


def _is_stale_network_error(exc: Exception) -> bool:
    txt = str(exc or "").lower()
    return any(
        marker in txt
        for marker in (
            "invalidvswitchid.notfound",
            "invalidsecuritygroupid.notfound",
            "invalidvpcid.notfound",
            "vswitch does not exist",
            "securitygroup does not exist",
        )
    )


def resolve_launch_template(account_id: int, region_id: str) -> str:
    tpl = template_repo.get_template_id(account_id, region_id)
    if tpl and str(tpl).strip().startswith("lt-") and "xxxx" not in str(tpl):
        return str(tpl).strip()
    raise ValueError(
        f"提示：未在系统数据库中找到 [账号ID:{account_id}] 在 [{region_id}] 的启动模板 ID！请在面板的「启动模板管理」中重新配置。"
    )


def find_single_ecs_instance(instance_id: str) -> dict | None:
    """O(1) DB-hinted ECS lookup with active-account fallback."""
    def _query(acc_id: int, region_id: str) -> dict | None:
        try:
            inst = ecs_gateway.describe_single_instance(acc_id, region_id, instance_id)
            if not inst:
                return None
            ip = (
                inst.public_ip_address.ip_address[0]
                if (getattr(inst, "public_ip_address", None) and inst.public_ip_address.ip_address)
                else "无公网IP"
            )
            creation_time = inst.creation_time.split("T")[0] if getattr(inst, "creation_time", None) else "未知"
            return {
                "id": inst.instance_id,
                "ip": ip,
                "status": inst.status,
                "region": region_id,
                "account_id": acc_id,
                "creation_time": creation_time,
                "image_id": getattr(inst, "image_id", ""),
            }
        except Exception:
            return None

    hint = instance_repo.get_instance_location(instance_id)
    if hint:
        found = _query(hint[0], hint[1])
        if found:
            return found

    for acc in account_repo.list_active_accounts():
        for region_id in ECS_GLOBAL_REGIONS:
            if hint and (acc["id"], region_id) == hint:
                continue
            found = _query(acc["id"], region_id)
            if found:
                return found
    return None


def create_ecs_instance_direct(
    account_id: int,
    region_id: str,
    client_token: str | None = None,
    blueprint: dict | None = None,
    sync_db: bool = True,
) -> dict:
    """
    Plan 1 direct ECS creation:
    - No cloud LaunchTemplate required;
    - Lazy-ensures VPC / VSwitch / allow-all SG per (account_id, region_id);
    - Dynamically resolves latest official image via image_family;
    - Applies current global fixed Root password & full global blueprint directly to RunInstances.
    """
    request_id = ""
    cloud_order_id = ""
    try:
        root_pwd = config_repo.get_global_root_password()
        if not root_pwd:
            return {"success": False, "error": "未配置全局固定 Root 密码，请先在 .env 或系统设置中配置。"}

        bp = blueprint or get_ecs_blueprint()
        net = region_iac_service.ensure_region_network(account_id, region_id, force_refresh=False)
        client = get_account_ecs_client(account_id, region_id)
        image_id = ecs_gateway.resolve_latest_image_id(
            client, region_id, bp["image_family"], bp["image_id_fallback"]
        )
        user_data_b64 = build_ecs_userdata_b64(root_pwd)

        def _invoke_run(target_net: dict):
            return ecs_gateway.run_instance_direct(
                account_id,
                region_id,
                v_switch_id=target_net["vswitch_id"],
                security_group_id=target_net["security_group_id"],
                image_id=image_id,
                instance_type=bp["instance_type"],
                instance_name=f"Node-Acc{account_id}",
                password=root_pwd,
                user_data=user_data_b64,
                internet_max_bandwidth_out=bp["bandwidth_out"],
                internet_charge_type=bp["internet_charge_type"],
                system_disk_category=bp["system_disk_category"],
                system_disk_size=bp["system_disk_size"],
                system_disk_pl=bp["system_disk_pl"],
                instance_charge_type=bp["instance_charge_type"],
                period=bp["period"],
                period_unit=bp["period_unit"],
                auto_renew=bp["auto_renew"],
                client_token=client_token,
                client=client,
            )

        try:
            resp = _invoke_run(net)
        except Exception as run_exc:
            if _is_stale_network_error(run_exc):
                network_repo.delete_region_network(account_id, region_id)
                net = region_iac_service.ensure_region_network(account_id, region_id, force_refresh=True)
                resp = _invoke_run(net)
            else:
                raise

        request_id = getattr(resp.body, "request_id", "") or ""
        cloud_order_id = getattr(resp.body, "order_id", "") or ""
        instance_id = resp.body.instance_id_sets.instance_id_set[0]

        for _ in range(15):
            time.sleep(POWER_POLL_INTERVAL)
            inst = ecs_gateway.describe_single_instance(account_id, region_id, instance_id)
            if not inst:
                continue
            if inst.status == "Running":
                ip = (
                    inst.public_ip_address.ip_address[0]
                    if (getattr(inst, "public_ip_address", None) and inst.public_ip_address.ip_address)
                    else "无公网IP"
                )
                if sync_db:
                    current_day = min(datetime.now().day, 28)
                    with db_session() as conn:
                        conn.execute(
                            """
                            INSERT INTO ecs_business (instance_id, account_id, region_id, ip, name, reset_day, instance_type)
                            VALUES (?, ?, ?, ?, ?, ?, 'ecs')
                            ON CONFLICT(instance_id) DO UPDATE SET ip=excluded.ip
                            """,
                            (instance_id, account_id, region_id, ip, f"实例-{instance_id[-4:]}", current_day),
                        )
                    account_repo.increment_running_assets(account_id, region_id)
                return {
                    "success": True,
                    "instance_id": instance_id,
                    "ip": ip,
                    "request_id": request_id,
                    "cloud_order_id": cloud_order_id,
                    "image_id": image_id,
                    "vpc_id": net["vpc_id"],
                    "vswitch_id": net["vswitch_id"],
                    "security_group_id": net["security_group_id"],
                }
            if inst.status in {"Stopped", "Deleted"}:
                return {
                    "success": False,
                    "instance_id": instance_id,
                    "request_id": request_id,
                    "cloud_order_id": cloud_order_id,
                    "ambiguous": True,
                    "error": f"实例已创建 ({instance_id}) 但状态异常: {inst.status}",
                }

        return {
            "success": False,
            "instance_id": instance_id,
            "request_id": request_id,
            "cloud_order_id": cloud_order_id,
            "ambiguous": True,
            "error": f"实例已下单 ({instance_id}) 但轮询超时，请先去阿里云控制台确认，切勿重复下单。",
        }
    except Exception as e:
        return {
            "success": False,
            "request_id": request_id,
            "cloud_order_id": cloud_order_id,
            "ambiguous": order_repo.is_ambiguous_cloud_error(e),
            "error": sanitize_text(str(e)),
        }


def create_ecs_instance(
    account_id: int,
    region_id: str,
    template_id: str,
    client_token: str,
    sync_db: bool = True,
) -> dict:
    """Create ECS instance using global fixed Root password & idempotent ClientToken."""
    request_id = ""
    cloud_order_id = ""
    try:
        root_pwd = config_repo.get_global_root_password()
        if not root_pwd:
            return {"success": False, "error": "未配置全局固定 Root 密码，请先在 .env 或系统设置中配置。"}

        resp = ecs_gateway.run_instance(account_id, region_id, template_id, root_pwd, client_token=client_token)
        request_id = getattr(resp.body, "request_id", "") or ""
        cloud_order_id = getattr(resp.body, "order_id", "") or ""
        instance_id = resp.body.instance_id_sets.instance_id_set[0]

        for _ in range(15):
            time.sleep(POWER_POLL_INTERVAL)
            inst = ecs_gateway.describe_single_instance(account_id, region_id, instance_id)
            if not inst:
                continue
            if inst.status == "Running":
                ip = (
                    inst.public_ip_address.ip_address[0]
                    if (getattr(inst, "public_ip_address", None) and inst.public_ip_address.ip_address)
                    else "无公网IP"
                )
                if sync_db:
                    current_day = min(datetime.now().day, 28)
                    with db_session() as conn:
                        conn.execute(
                            """
                            INSERT INTO ecs_business (instance_id, account_id, region_id, ip, name, reset_day, instance_type)
                            VALUES (?, ?, ?, ?, ?, ?, 'ecs')
                            ON CONFLICT(instance_id) DO UPDATE SET ip=excluded.ip
                            """,
                            (instance_id, account_id, region_id, ip, f"实例-{instance_id[-4:]}", current_day),
                        )
                    account_repo.increment_running_assets(account_id, region_id)
                return {
                    "success": True,
                    "instance_id": instance_id,
                    "ip": ip,
                    "request_id": request_id,
                    "cloud_order_id": cloud_order_id,
                }
            if inst.status in {"Stopped", "Deleted"}:
                return {
                    "success": False,
                    "instance_id": instance_id,
                    "request_id": request_id,
                    "cloud_order_id": cloud_order_id,
                    "ambiguous": True,
                    "error": f"实例已创建 ({instance_id}) 但状态异常: {inst.status}",
                }

        return {
            "success": False,
            "instance_id": instance_id,
            "request_id": request_id,
            "cloud_order_id": cloud_order_id,
            "ambiguous": True,
            "error": f"实例已下单 ({instance_id}) 但轮询超时，请先去阿里云控制台确认，切勿重复下单。",
        }
    except Exception as e:
        return {
            "success": False,
            "request_id": request_id,
            "cloud_order_id": cloud_order_id,
            "ambiguous": order_repo.is_ambiguous_cloud_error(e),
            "error": sanitize_text(str(e)),
        }


def renew_ecs_aliyun(instance_id: str, client_token: str) -> dict:
    info = find_single_ecs_instance(instance_id)
    if not info:
        raise RuntimeError("无法在云端定位到该实例")
    resp = ecs_gateway.renew_instance(info["account_id"], info["region"], instance_id, period=1, client_token=client_token)
    return {
        "request_id": getattr(resp.body, "request_id", "") or "",
        "cloud_order_id": getattr(resp.body, "order_id", "") or "",
    }


def stop_ecs(instance_id: str, force_stop: bool = True) -> None:
    info = find_single_ecs_instance(instance_id)
    if not info:
        raise RuntimeError("无法在云端定位到该实例所属账号/地域")
    ecs_gateway.stop_instance(info["account_id"], info["region"], instance_id, force_stop=force_stop)


def start_ecs(instance_id: str) -> None:
    info = find_single_ecs_instance(instance_id)
    if not info:
        raise RuntimeError("无法在云端定位到该实例所属账号/地域")
    ecs_gateway.start_instance(info["account_id"], info["region"], instance_id)


def modify_ecs_bandwidth(instance_id: str, bandwidth_mbps: int) -> None:
    if int(bandwidth_mbps) <= 0:
        raise ValueError("带宽必须为大于 0 的整数")
    info = find_single_ecs_instance(instance_id)
    if not info:
        raise RuntimeError("无法在云端定位到该实例")
    ecs_gateway.modify_bandwidth(info["account_id"], info["region"], instance_id, int(bandwidth_mbps))


def release_ecs(instance_id: str) -> None:
    info = find_single_ecs_instance(instance_id)
    if not info:
        raise RuntimeError(f"无法在云端定位到该实例 {instance_id}")
    try:
        ecs_gateway.convert_to_postpaid(info["account_id"], info["region"], instance_id)
    except Exception:
        pass
    time.sleep(2)
    ecs_gateway.delete_instance(info["account_id"], info["region"], instance_id, force=True)
    instance_repo.delete_instance_record(instance_id)


def reinstall_ecs(instance_id: str, timeout: int = POWER_TIMEOUT) -> None:
    info = find_single_ecs_instance(instance_id)
    if not info:
        raise RuntimeError("无法在云端定位到该实例")
    root_pwd = config_repo.get_global_root_password()
    if not root_pwd:
        raise ValueError("未配置全局固定 Root 密码，请先在 .env 或系统设置中配置。")

    status = info["status"]
    image_id = info.get("image_id") or ""
    if status == "Running":
        ecs_gateway.stop_instance(info["account_id"], info["region"], instance_id, force_stop=False)
        waited = 0
        while waited < timeout:
            time.sleep(POWER_POLL_INTERVAL)
            waited += POWER_POLL_INTERVAL
            cur = ecs_gateway.describe_single_instance(info["account_id"], info["region"], instance_id)
            if cur and cur.status == "Stopped":
                status = "Stopped"
                image_id = getattr(cur, "image_id", image_id)
                break
        if status != "Stopped":
            raise TimeoutError(f"等待实例关机超时 ({timeout}s)，当前状态: {status}")

    ecs_gateway.replace_system_disk(info["account_id"], info["region"], instance_id, image_id, root_pwd)
    time.sleep(5)
    ecs_gateway.start_instance(info["account_id"], info["region"], instance_id)
