"""Unified Paramiko SSH target resolution and command execution with guaranteed cleanup."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Optional

from core.security import sanitize_text
from db.repositories import config_repo, custom_server_repo, instance_repo, panel_repo

try:
    import paramiko
except ImportError:
    paramiko = None


@dataclass
class SSHTarget:
    instance_id: str
    host: str
    username: str
    password: str
    port: int = 22


def resolve_ssh_target(instance_id: str, ip_hint: Optional[str] = None) -> SSHTarget:
    """
    Resolve SSH host and password:
    1. Always check custom_servers first for per-server custom password.
    2. Resolve valid IP: ip_hint -> custom_servers -> xui_panels -> ecs_business -> ssh_ name.
    3. Never overwrite existing xui_panels credentials.
    """
    default_pwd = config_repo.get_global_root_password()
    resolved_pwd = default_pwd
    custom_ip: Optional[str] = None

    custom_rec = custom_server_repo.get_custom_server_record(instance_id)
    if custom_rec:
        if panel_repo.is_valid_ip(custom_rec.get("ip")):
            custom_ip = str(custom_rec["ip"]).strip()
        if custom_rec.get("root_password"):
            resolved_pwd = str(custom_rec["root_password"]).strip()

    ecs_ip: Optional[str] = None
    servers = instance_repo.get_active_servers()
    for srv in servers:
        if srv["instance_id"] == instance_id and panel_repo.is_valid_ip(srv.get("ip")):
            ecs_ip = str(srv["ip"]).strip()
            break

    host: Optional[str] = None
    if panel_repo.is_valid_ip(ip_hint):
        host = str(ip_hint).strip()
        panel_repo.remember_node_context(instance_id, ip=host)
    elif custom_ip:
        host = custom_ip
    else:
        rec = panel_repo.get_panel_record(instance_id)
        if rec and panel_repo.is_valid_ip(rec.get("ip")):
            host = str(rec["ip"]).strip()
        elif ecs_ip:
            host = ecs_ip
        elif instance_id.startswith("ssh_"):
            derived = instance_id[4:].replace("_", ".")
            if panel_repo.is_valid_ip(derived):
                host = derived

    if host:
        return SSHTarget(instance_id, host, "root", resolved_pwd, 22)

    raise ValueError(f"实例 `{instance_id}` 未分配公网 IP，请先返回【⚙️ 节点配置】重新进入！")


def ssh_exec_sync(target: SSHTarget, command: str, timeout: int = 300) -> tuple[int, str, str]:
    """Execute a shell command over SSH with fallback to global fixed password and guaranteed close."""
    if paramiko is None:
        raise RuntimeError("缺少 paramiko 库，请执行：pip install paramiko")

    passwords_to_try = [p for p in [target.password] if p]
    global_pwd = config_repo.get_global_root_password()
    if global_pwd and global_pwd not in passwords_to_try:
        passwords_to_try.append(global_pwd)
    if not passwords_to_try:
        raise RuntimeError("未配置全局固定 Root 密码或自定义服务器 SSH 密码。")

    last_exc = None
    client = None
    for pwd in passwords_to_try:
        try:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(
                hostname=target.host,
                port=target.port,
                username=target.username,
                password=pwd,
                timeout=12,
                banner_timeout=15,
                auth_timeout=12,
                look_for_keys=False,
                allow_agent=False,
            )
            break
        except paramiko.AuthenticationException as auth_e:
            last_exc = auth_e
            if client:
                client.close()
                client = None
            continue
        except Exception as e:
            last_exc = e
            if client:
                client.close()
                client = None
            break

    if not client:
        raise RuntimeError(f"SSH 远程鉴权失败 ({target.host}:22)：{sanitize_text(str(last_exc))}")

    try:
        _, stdout, stderr = client.exec_command(command, timeout=timeout)
        out = stdout.read().decode("utf-8", "ignore")
        err = stderr.read().decode("utf-8", "ignore")
        code = stdout.channel.recv_exit_status()
        return code, out, err
    finally:
        try:
            client.close()
        except Exception:
            pass


async def ssh_exec(target: SSHTarget, command: str, timeout: int = 300) -> tuple[int, str, str]:
    return await asyncio.to_thread(ssh_exec_sync, target, command, timeout)


async def test_ssh_connection(ip: str, password: str, port: int = 22) -> bool:
    if paramiko is None:
        return False
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        await asyncio.to_thread(
            client.connect,
            hostname=ip,
            port=port,
            username="root",
            password=password,
            timeout=5.0,
        )
        return True
    except Exception:
        return False
    finally:
        try:
            client.close()
        except Exception:
            pass
