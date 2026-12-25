"""Customer billing cycle calculation, natural-month renewal, and paid-order idempotency service."""

from __future__ import annotations

import calendar
from datetime import datetime
from dateutil.relativedelta import relativedelta

from db.repositories import instance_repo, order_repo


def compute_next_cycle_expire_date(reset_day: int, now: datetime | None = None) -> str:
    """Compute next natural-month expiration date anchored at reset_day (1-28)."""
    now = now or datetime.now()
    anchor_day = max(1, min(int(reset_day or 1), 28))
    target_month = now.month
    target_year = now.year
    if now.day >= anchor_day:
        target_month += 1
        if target_month > 12:
            target_month = 1
            target_year += 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    return datetime(target_year, target_month, min(anchor_day, last_day)).strftime("%Y-%m-%d")


def format_reset_day_display(reset_day: int, creation_day: int) -> str:
    rd = int(reset_day or creation_day or 1)
    if rd == 1:
        return "自然月 (每月 1 号)"
    if rd == creation_day:
        return f"跟随开机日 (每月 {rd} 号)"
    return f"自定义 (每月 {rd} 号)"


def extend_client_expire_one_month(instance_id: str, now: datetime | None = None) -> str:
    """Extend local customer expire_time by 1 natural month without losing days."""
    now = now or datetime.now()
    biz_data = instance_repo.get_business_data(instance_id)
    current_expire = biz_data.get("expire_time", "")

    if not current_expire:
        base_date = now
    else:
        try:
            base_date = datetime.strptime(current_expire, "%Y-%m-%d")
            if base_date < now:
                base_date = now
        except ValueError:
            base_date = now

    new_expire_str = (base_date + relativedelta(months=1)).strftime("%Y-%m-%d")
    instance_repo.update_business_data(instance_id, "expire_time", new_expire_str)
    instance_repo.update_business_data(instance_id, "traffic_start_time", now.strftime("%Y-%m-%d %H:%M:%S"))
    return new_expire_str


def update_billing_anchor_day(instance_id: str, new_day: int) -> None:
    if not (1 <= int(new_day) <= 28):
        raise ValueError("账单锚点日必须在 1 到 28 之间")
    instance_repo.update_business_data(instance_id, "reset_day", int(new_day))


def create_paid_order(
    order_type: str,
    dedup_key: str,
    account_id: int = 0,
    region_id: str = "",
    instance_id: str = "",
    plan_summary: str = "",
) -> tuple[dict | None, dict | None]:
    """Return (new_order, blocking_order). If blocking_order is not None, caller must reject."""
    blocking = order_repo.find_blocking_order(dedup_key)
    if blocking:
        return None, blocking
    order = order_repo.create_billing_order(
        order_type=order_type,
        dedup_key=dedup_key,
        account_id=account_id,
        region_id=region_id,
        instance_id=instance_id,
        plan_summary=plan_summary,
    )
    return order, None


claim_order = order_repo.claim_billing_order_for_submit
cancel_order = order_repo.cancel_billing_order
finalize_order = order_repo.finalize_billing_order
get_order = order_repo.get_billing_order
is_ambiguous_error = order_repo.is_ambiguous_cloud_error
