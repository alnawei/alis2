"""Aliyun SWAS (Simple Application Server) OpenAPI atomic operations."""

from __future__ import annotations

import json
import uuid
from alibabacloud_swas_open20200601 import models as swas_models

from integrations.aliyun.client_factory import create_swas_client, get_account_swas_client


def list_instances(account_id: int, region_id: str, instance_ids: list[str] | None = None, page_size: int = 100) -> list:
    client = get_account_swas_client(account_id, region_id)
    kwargs = {"region_id": region_id, "page_size": page_size}
    if instance_ids:
        kwargs["instance_ids"] = json.dumps(instance_ids)
    resp = client.list_instances(swas_models.ListInstancesRequest(**kwargs))
    return getattr(resp.body, "instances", None) or []


def list_instances_with_keys(ak: str, sk: str, region_id: str, page_size: int = 100) -> list:
    client = create_swas_client(region_id, ak, sk)
    resp = client.list_instances(swas_models.ListInstancesRequest(region_id=region_id, page_size=page_size))
    return getattr(resp.body, "instances", None) or []


def create_instance(
    account_id: int,
    region_id: str,
    image_id: str,
    plan_id: str,
    period: int = 1,
    client_token: str | None = None,
):
    client = get_account_swas_client(account_id, region_id)
    req = swas_models.CreateInstancesRequest(
        region_id=region_id,
        image_id=image_id,
        plan_id=plan_id,
        period=period,
        charge_type="PrePaid",
        client_token=client_token or str(uuid.uuid4()),
    )
    return client.create_instances(req)


def create_allow_all_firewall_rule(account_id: int, region_id: str, instance_id: str):
    """Preserve business rule: allow TCP+UDP 1/65535 on newly created SWAS instances."""
    client = get_account_swas_client(account_id, region_id)
    req = swas_models.CreateFirewallRuleRequest(
        region_id=region_id,
        instance_id=instance_id,
        rule_protocol="TCP+UDP",
        port="1/65535",
        remark="全开",
    )
    return client.create_firewall_rule(req)
