"""Aliyun ECS OpenAPI atomic operations (with pagination and ClientToken idempotency)."""

from __future__ import annotations

import json
from alibabacloud_ecs20140526 import models as ecs_models

from integrations.aliyun.client_factory import get_account_ecs_client


def list_instances_paginated(client, region_id: str, max_pages: int = 50) -> list:
    """Fetch all ECS instances in a region using next_token pagination."""
    all_instances = []
    next_token = None
    for _ in range(max_pages):
        req_kwargs = {"region_id": region_id, "max_results": 100}
        if next_token:
            req_kwargs["next_token"] = next_token
        resp = client.describe_instances(ecs_models.DescribeInstancesRequest(**req_kwargs))
        instances_obj = getattr(resp.body, "instances", None)
        page_list = getattr(instances_obj, "instance", []) if instances_obj else []
        if page_list:
            all_instances.extend(page_list)
        next_token = getattr(resp.body, "next_token", None)
        if not next_token:
            break
    return all_instances


def describe_single_instance(account_id: int, region_id: str, instance_id: str):
    client = get_account_ecs_client(account_id, region_id)
    req = ecs_models.DescribeInstancesRequest(
        region_id=region_id,
        instance_ids=json.dumps([instance_id]),
    )
    resp = client.describe_instances(req)
    instances_obj = getattr(resp.body, "instances", None)
    items = getattr(instances_obj, "instance", []) if instances_obj else []
    return items[0] if items else None


def resolve_latest_image_id(
    client,
    region_id: str,
    image_family: str,
    fallback_image_id: str = "",
) -> str:
    """Resolve the newest Available official Aliyun image for image_family in region_id."""
    if image_family:
        try:
            req_cls = getattr(ecs_models, "DescribeImagesRequest", None)
            if req_cls is not None:
                req = req_cls(
                    region_id=region_id,
                    image_owner_alias="system",
                    image_family=image_family,
                    status="Available",
                    page_size=10,
                )
                resp = client.describe_images(req)
                images_obj = getattr(getattr(resp, "body", None), "images", None)
                items = getattr(images_obj, "image", []) if images_obj else []
                if items:
                    items_sorted = sorted(
                        items,
                        key=lambda x: str(getattr(x, "creation_time", "") or ""),
                        reverse=True,
                    )
                    chosen = getattr(items_sorted[0], "image_id", "") or ""
                    if chosen:
                        return str(chosen).strip()
        except Exception:
            pass
    if fallback_image_id:
        return str(fallback_image_id).strip()
    raise ValueError(f"无法在地域 {region_id} 解析到可用的系统镜像 (image_family={image_family})")


def run_instance(account_id: int, region_id: str, template_id: str, password: str, client_token: str | None = None):
    client = get_account_ecs_client(account_id, region_id)
    kwargs = {
        "region_id": region_id,
        "launch_template_id": template_id,
        "amount": 1,
        "password": password,
    }
    if client_token:
        kwargs["client_token"] = client_token
    return client.run_instances(ecs_models.RunInstancesRequest(**kwargs))


def run_instance_direct(
    account_id: int,
    region_id: str,
    *,
    v_switch_id: str,
    security_group_id: str,
    image_id: str,
    instance_type: str,
    instance_name: str,
    password: str,
    user_data: str = "",
    internet_max_bandwidth_out: int = 200,
    internet_charge_type: str = "PayByTraffic",
    system_disk_category: str = "cloud_essd",
    system_disk_size: int = 20,
    system_disk_pl: str = "PL0",
    instance_charge_type: str = "PrePaid",
    period: int = 1,
    period_unit: str = "Month",
    auto_renew: bool = False,
    client_token: str | None = None,
    client=None,
):
    """Create an ECS instance directly from the global blueprint without a cloud LaunchTemplate."""
    ecs_client = client or get_account_ecs_client(account_id, region_id)
    sys_disk_cls = getattr(ecs_models, "RunInstancesRequestSystemDisk", None)
    if sys_disk_cls is not None:
        system_disk = sys_disk_cls(
            category=system_disk_category,
            size=str(system_disk_size),
            performance_level=system_disk_pl,
        )
    else:
        system_disk = {
            "category": system_disk_category,
            "size": str(system_disk_size),
            "performance_level": system_disk_pl,
        }

    kwargs = {
        "region_id": region_id,
        "v_switch_id": v_switch_id,
        "security_group_id": security_group_id,
        "image_id": image_id,
        "instance_type": instance_type,
        "instance_name": instance_name,
        "internet_max_bandwidth_out": int(internet_max_bandwidth_out),
        "internet_charge_type": internet_charge_type,
        "instance_charge_type": instance_charge_type,
        "system_disk": system_disk,
        "password": password,
        "amount": 1,
    }
    if user_data:
        kwargs["user_data"] = user_data
    if instance_charge_type == "PrePaid":
        kwargs["period"] = int(period)
        kwargs["period_unit"] = period_unit
        kwargs["auto_renew"] = bool(auto_renew)
    if client_token:
        kwargs["client_token"] = client_token

    return ecs_client.run_instances(ecs_models.RunInstancesRequest(**kwargs))


def renew_instance(account_id: int, region_id: str, instance_id: str, period: int = 1, client_token: str | None = None):
    client = get_account_ecs_client(account_id, region_id)
    kwargs = {
        "instance_id": instance_id,
        "period": period,
        "period_unit": "Month",
    }
    if client_token:
        kwargs["client_token"] = client_token
    return client.renew_instance(ecs_models.RenewInstanceRequest(**kwargs))


def stop_instance(account_id: int, region_id: str, instance_id: str, force_stop: bool = False):
    client = get_account_ecs_client(account_id, region_id)
    return client.stop_instance(ecs_models.StopInstanceRequest(instance_id=instance_id, force_stop=force_stop))


def start_instance(account_id: int, region_id: str, instance_id: str):
    client = get_account_ecs_client(account_id, region_id)
    return client.start_instance(ecs_models.StartInstanceRequest(instance_id=instance_id))


def replace_system_disk(account_id: int, region_id: str, instance_id: str, image_id: str, password: str):
    client = get_account_ecs_client(account_id, region_id)
    return client.replace_system_disk(
        ecs_models.ReplaceSystemDiskRequest(instance_id=instance_id, image_id=image_id, password=password)
    )


def modify_bandwidth(account_id: int, region_id: str, instance_id: str, bandwidth_mbps: int):
    client = get_account_ecs_client(account_id, region_id)
    return client.modify_instance_network_spec(
        ecs_models.ModifyInstanceNetworkSpecRequest(
            instance_id=instance_id,
            internet_max_bandwidth_out=int(bandwidth_mbps),
        )
    )


def convert_to_postpaid(account_id: int, region_id: str, instance_id: str):
    client = get_account_ecs_client(account_id, region_id)
    return client.modify_instance_charge_type(
        ecs_models.ModifyInstanceChargeTypeRequest(
            region_id=region_id,
            instance_ids=json.dumps([instance_id]),
            instance_charge_type="PostPaid",
        )
    )


def delete_instance(account_id: int, region_id: str, instance_id: str, force: bool = True):
    client = get_account_ecs_client(account_id, region_id)
    return client.delete_instance(ecs_models.DeleteInstanceRequest(instance_id=instance_id, force=force))
