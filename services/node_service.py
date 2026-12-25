"""Node aggregation, custom SSH CRUD, and remote script status probing service."""

from __future__ import annotations

from db.repositories import custom_server_repo, instance_repo
from integrations.ssh.ssh_client import resolve_ssh_target, ssh_exec_sync, test_ssh_connection


def list_managed_nodes() -> list[dict]:
    return instance_repo.get_active_servers()


async def add_verified_custom_ssh_server(ip: str, password: str) -> tuple[bool, str]:
    ok = await test_ssh_connection(ip, password)
    if not ok:
        return False, ""
    instance_id = f"ssh_{ip.replace('.', '_')}"
    custom_server_repo.add_custom_server(instance_id, ip, password)
    return True, instance_id


def remove_custom_ssh_server(instance_id: str) -> None:
    custom_server_repo.delete_custom_server(instance_id)


def probe_node_scripts(instance_id: str, ip_hint: str | None = None) -> dict[str, bool]:
    res = {"bbr": False, "xui": False}
    try:
        target = resolve_ssh_target(instance_id, ip_hint=ip_hint)
        cmd = (
            "if sysctl net.ipv4.tcp_congestion_control 2>/dev/null | grep -qi bbr; then echo 'RES_bbr:1'; else echo 'RES_bbr:0'; fi; "
            "if systemctl is-active --quiet x-ui; then echo 'RES_xui:1'; else echo 'RES_xui:0'; fi"
        )
        _, out, _ = ssh_exec_sync(target, cmd, timeout=10)
        for line in out.splitlines():
            if "RES_bbr:1" in line:
                res["bbr"] = True
            if "RES_xui:1" in line:
                res["xui"] = True
    except Exception:
        pass
    return res
