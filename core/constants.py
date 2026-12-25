"""Single authoritative registry of Aliyun regions, labels, short codes, and runtime defaults."""

from __future__ import annotations

# ECS global region registry (id -> Chinese display name)
ECS_REGION_MAP: dict[str, str] = {
    "cn-hongkong": "中国香港",
    "ap-northeast-1": "日本(东京)",
    "ap-northeast-2": "韩国(首尔)",
    "ap-southeast-1": "新加坡",
    "ap-southeast-3": "马来西亚(吉隆坡)",
    "ap-southeast-5": "印尼(雅加达)",
    "ap-southeast-6": "菲律宾(马尼拉)",
    "ap-southeast-7": "泰国(曼谷)",
    "eu-central-1": "德国(法兰克福)",
    "eu-west-1": "英国(伦敦)",
    "eu-west-2": "法国(巴黎)",
    "eu-west-3": "欧洲(巴黎/西欧)",
    "us-west-1": "美国(硅谷)",
    "us-east-1": "美国(弗吉尼亚)",
    "me-east-1": "阿联酋(迪拜)",
    "me-central-1": "沙特(利雅得)",
    "na-south-1": "墨西哥",
}

ECS_GLOBAL_REGIONS: tuple[str, ...] = tuple(ECS_REGION_MAP.keys())

# IaC auto-provisioning regions (default 15 active overseas regions)
ECS_IAC_REGIONS: dict[str, str] = {
    k: v for k, v in ECS_REGION_MAP.items() if k not in {"eu-west-2", "eu-west-3"}
}

# Short 2-letter display tags
REGION_SHORT_MAP: dict[str, str] = {
    "cn-hongkong": "HK",
    "hongkong": "HK",
    "ap-northeast-1": "JP",
    "tokyo": "JP",
    "ap-northeast-2": "KR",
    "seoul": "KR",
    "ap-southeast-1": "SG",
    "singapore": "SG",
    "ap-southeast-3": "MY",
    "ap-southeast-5": "ID",
    "ap-southeast-6": "PH",
    "ap-southeast-7": "TH",
    "eu-central-1": "DE",
    "frankfurt": "DE",
    "eu-west-1": "UK",
    "eu-west-2": "FR",
    "eu-west-3": "FR",
    "us-west-1": "US",
    "us-east-1": "US",
    "me-east-1": "AE",
    "me-central-1": "SA",
    "na-south-1": "MX",
    "cn-shanghai": "SH",
}

# SWAS supported regions
SWAS_REGIONS: tuple[str, ...] = (
    "cn-hongkong",
    "ap-southeast-1",
    "ap-northeast-1",
    "ap-northeast-2",
    "us-east-1",
    "us-west-1",
    "eu-central-1",
    "eu-west-1",
    "cn-hangzhou",
    "cn-beijing",
    "cn-shanghai",
    "cn-shenzhen",
    "cn-chengdu",
    "cn-qingdao",
    "cn-guangzhou",
    "cn-heyuan",
    "cn-huhehaote",
    "cn-wulanchabu",
    "ap-southeast-6",
    "ap-southeast-7",
    "ap-southeast-5",
    "ap-southeast-3",
)

SWAS_DEFAULT_FALLBACK_REGIONS: tuple[str, ...] = (
    "cn-hongkong",
    "ap-southeast-1",
    "us-east-1",
    "ap-northeast-1",
)

SWAS_PLAN_PRICE_LABEL: dict[float, str] = {
    0.5: "通用型 $4/月 (2核 0.5G)",
    1.0: "通用型 $5/月 (2核 1.0G)",
    2.0: "通用型 $8/月 (2核 2.0G)",
}

# ECS Global Blueprint defaults (Plan 1: direct RunInstances without LaunchTemplate)
DEFAULT_ECS_INSTANCE_TYPE = "ecs.e-c1m1.large"
DEFAULT_ECS_IMAGE_FAMILY = "acs:debian_12"
DEFAULT_ECS_IMAGE_ID = "debian_12_14_x64_20G_alibase_20260609.vhd"
DEFAULT_ECS_BANDWIDTH_OUT = 200
DEFAULT_ECS_INTERNET_CHARGE_TYPE = "PayByTraffic"
DEFAULT_ECS_SYSTEM_DISK_CATEGORY = "cloud_essd"
DEFAULT_ECS_SYSTEM_DISK_SIZE = 20
DEFAULT_ECS_SYSTEM_DISK_PL = "PL0"
DEFAULT_ECS_INSTANCE_CHARGE_TYPE = "PrePaid"
DEFAULT_ECS_PERIOD = 1
DEFAULT_ECS_PERIOD_UNIT = "Month"
DEFAULT_ECS_AUTO_RENEW = False

# Polling & timeout constants
POWER_POLL_INTERVAL = 5
POWER_TIMEOUT = 180
REINSTALL_TIMEOUT = 900
REINSTALL_RETRY_INTERVAL = 8
BBR_CACHE_TTL_SECONDS = 300
