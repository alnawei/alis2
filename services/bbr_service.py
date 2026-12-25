"""BBR congestion control probing, TTL caching, and live sysctl reload service."""

from __future__ import annotations

import asyncio
import time

from core.constants import BBR_CACHE_TTL_SECONDS
from core.security import sanitize_text
from integrations.ssh.ssh_client import resolve_ssh_target, ssh_exec_sync

BBR_CACHE: dict[str, dict] = {}

BBR_TEMPLATES: dict[str, tuple[str, str]] = {
    "cubic": ("cubic", "fq_codel"),
    "fq": ("bbr", "fq"),
    "fq_pie": ("bbr", "fq_pie"),
    "cake": ("bbr", "cake"),
    "bbrplus": ("bbrplus", "fq"),
}


def check_bbr_status_sync(instance_id: str, ip_hint: str | None = None) -> str:
    try:
        target = resolve_ssh_target(instance_id, ip_hint=ip_hint)
        _, output, _ = ssh_exec_sync(
            target,
            "sysctl net.ipv4.tcp_congestion_control net.core.default_qdisc",
            timeout=6,
        )
        lowered = output.lower()
        if "cubic" in lowered:
            return "cubic"
        if "bbrplus" in lowered:
            return "bbrplus"
        if "bbr" in lowered:
            if "fq_pie" in lowered:
                return "fq_pie"
            if "cake" in lowered:
                return "cake"
            return "fq"
        return "cubic"
    except Exception:
        return "unknown"


async def get_bbr_status_cached(instance_id: str, ip: str, force_refresh: bool = False) -> str:
    now = time.time()
    if not force_refresh and ip in BBR_CACHE and now < BBR_CACHE[ip]["expire"]:
        return BBR_CACHE[ip]["status"]
    try:
        status = await asyncio.wait_for(asyncio.to_thread(check_bbr_status_sync, instance_id, ip), timeout=6.0)
    except Exception:
        status = "unknown"
    ttl = BBR_CACHE_TTL_SECONDS if status != "unknown" else 10
    BBR_CACHE[ip] = {"status": status, "expire": now + ttl}
    return status


def apply_bbr_template_sync(instance_id: str, ip: str, target_template: str) -> tuple[bool, str]:
    if target_template not in BBR_TEMPLATES:
        return False, "未识别的目标参数"
    cc, qdisc = BBR_TEMPLATES[target_template]
    clean_part = "sed -i '/net.core.default_qdisc/d' /etc/sysctl.conf && sed -i '/net.ipv4.tcp_congestion_control/d' /etc/sysctl.conf"
    add_part = f"echo 'net.ipv4.tcp_congestion_control={cc}' >> /etc/sysctl.conf && echo 'net.core.default_qdisc={qdisc}' >> /etc/sysctl.conf"
    cmd = f"{clean_part} && {add_part} && sysctl -p"
    try:
        target = resolve_ssh_target(instance_id, ip_hint=ip)
        _, out_str, err_str = ssh_exec_sync(target, cmd, timeout=10)
        if "No such file" in err_str or "cannot stat" in err_str or "No such file" in out_str:
            return False, "当前系统内核不支持该算法"
        if "sysctl: cannot" in err_str:
            return False, f"加载失败: {err_str.strip()}"
        BBR_CACHE[ip] = {"status": target_template, "expire": time.time() + BBR_CACHE_TTL_SECONDS}
        return True, "配置已生效！"
    except Exception as e:
        err_msg = str(e).lower()
        if any(k in err_msg for k in ("no existing session", "closed", "timeout")):
            BBR_CACHE[ip] = {"status": target_template, "expire": time.time() + BBR_CACHE_TTL_SECONDS}
            return True, "配置已生效！(网络重载导致瞬断)"
        return False, f"异常: {sanitize_text(str(e))}"
