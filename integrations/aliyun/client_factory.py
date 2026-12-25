"""Unified Aliyun SDK client factory (ECS / SWAS / CMS) with credential sanitization."""

from __future__ import annotations

import re

from alibabacloud_tea_openapi import models as open_api_models
from db.repositories import account_repo


def clean_key(raw: str) -> str:
    """Strip whitespace and accidental non-alphanumeric characters from AK/SK."""
    return re.sub(r"[^a-zA-Z0-9]", "", str(raw or "").strip())


def create_ecs_client(region_id: str, access_key: str, access_secret: str):
    from alibabacloud_ecs20140526.client import Client as EcsClient

    cfg = open_api_models.Config(
        access_key_id=clean_key(access_key),
        access_key_secret=clean_key(access_secret),
        region_id=region_id,
    )
    cfg.endpoint = f"ecs.{region_id}.aliyuncs.com"
    return EcsClient(cfg)


def create_swas_client(region_id: str, access_key: str, access_secret: str):
    from alibabacloud_swas_open20200601.client import Client as SwasClient

    cfg = open_api_models.Config(
        access_key_id=clean_key(access_key),
        access_key_secret=clean_key(access_secret),
        endpoint=f"swas.{region_id}.aliyuncs.com",
    )
    return SwasClient(cfg)


def create_cms_client(region_id: str, access_key: str, access_secret: str):
    from alibabacloud_cms20190101.client import Client as CmsClient

    cfg = open_api_models.Config(
        access_key_id=clean_key(access_key),
        access_key_secret=clean_key(access_secret),
        endpoint=f"metrics.{region_id}.aliyuncs.com",
    )
    return CmsClient(cfg)


def get_account_ecs_client(account_id: int, region_id: str):
    creds = account_repo.get_account_credentials(account_id)
    if not creds:
        raise ValueError(f"❌ 实例化失败: 找不到 ID 为 {account_id} 的有效云账号凭证！")
    return create_ecs_client(region_id, creds[0], creds[1])


def get_account_swas_client(account_id: int, region_id: str):
    creds = account_repo.get_account_credentials(account_id)
    if not creds:
        raise ValueError(f"未找到账号 ID {account_id} 的密钥信息")
    return create_swas_client(region_id, creds[0], creds[1])
