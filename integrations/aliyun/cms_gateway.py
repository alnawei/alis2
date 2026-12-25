"""Aliyun CMS CloudMonitor gateway for ECS InternetOut traffic inspection (read-only display)."""

from __future__ import annotations

import json
import time
from datetime import datetime
from alibabacloud_cms20190101 import models as cms_models

from core.logging_setup import get_logger
from core.security import sanitize_text
from db.repositories import instance_repo
from integrations.aliyun.client_factory import create_cms_client

logger = get_logger("MG_Bot.CMS")


def fetch_ecs_traffic_gb(instance_id: str, start_time_str: str, period: str = "3600") -> float:
    """
    Query Aliyun CMS `acs_ecs_dashboard / InternetOut` with NextToken pagination.
    Note: Exact aggregation field (`Sum` vs `Value` vs `Average`) should be verified against
    live production CMS samples for your account; this preserves existing fallback precedence
    (`Sum` -> `Value` -> `Average`) while adding NextToken pagination and regional endpoints.
    """
    info = instance_repo.get_instance_credentials_and_region(instance_id)
    if not info:
        return 0.0

    ak, sk, region_id = info
    try:
        start_dt = datetime.strptime(start_time_str, "%Y-%m-%d %H:%M:%S")
        start_ts = int(time.mktime(start_dt.timetuple()) * 1000)
        end_ts = int(time.time() * 1000)

        client = create_cms_client(region_id, ak, sk)
        total_bytes = 0.0
        next_token = None

        for _ in range(30):
            req_kwargs = {
                "namespace": "acs_ecs_dashboard",
                "metric_name": "InternetOut",
                "dimensions": json.dumps([{"instanceId": instance_id}]),
                "start_time": str(start_ts),
                "end_time": str(end_ts),
                "period": period,
            }
            if next_token:
                req_kwargs["next_token"] = next_token

            resp = client.describe_metric_list(cms_models.DescribeMetricListRequest(**req_kwargs))
            raw_dp = getattr(resp.body, "datapoints", None)
            if raw_dp:
                datapoints = json.loads(raw_dp) if isinstance(raw_dp, str) else raw_dp
                for dp in datapoints:
                    val = dp.get("Sum") or dp.get("Value") or dp.get("Average") or 0
                    total_bytes += float(val)
            next_token = getattr(resp.body, "next_token", None)
            if not next_token:
                break

        return round(total_bytes / (1024 ** 3), 2)
    except Exception as e:
        logger.warning("获取实例 %s CMS 流量失败: %s", instance_id, sanitize_text(str(e)))
        return 0.0
