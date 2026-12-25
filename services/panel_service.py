"""3x-ui panel management service (fixed credentials, legacy node compatibility, inbound CRUD)."""

from __future__ import annotations

import secrets
import shlex
from typing import Optional

import config
from core.exceptions import XUIError
from db.repositories import panel_repo
from integrations.ssh.ssh_client import resolve_ssh_target, ssh_exec
from integrations.xui.xui_client import XUIClient


def get_fixed_panel_credentials() -> tuple[str, str, int, str]:
    """Read centralized fixed 3x-ui credentials from config (never hardcoded in source)."""
    username = (config.XUI_DEFAULT_USERNAME or "admin").strip()
    password = (config.XUI_DEFAULT_PASSWORD or "").strip()
    if not password:
        raise XUIError("未配置 3x-ui 固定密码，请先在 .env 中设置 XUI_DEFAULT_PASSWORD。")
    return username, password, int(config.XUI_DEFAULT_PORT), config.XUI_DEFAULT_BASE_PATH or "/"


def build_setting_command(username: str, password: str, port: int, base_path: str) -> str:
    return (
        f"/usr/local/x-ui/x-ui setting "
        f"-username {shlex.quote(username)} "
        f"-password {shlex.quote(password)} "
        f"-port {int(port)} "
        f"-webBasePath {shlex.quote(base_path)} && x-ui restart"
    )


def build_install_command() -> str:
    username, password, port, base_path = get_fixed_panel_credentials()
    ver = shlex.quote(config.XUI_TARGET_VERSION)
    return (
        f"printf '1\\nn\\n4\\n' | bash <(curl -Ls 'https://raw.githubusercontent.com/mhsanaei/3x-ui/master/install.sh') {ver} && "
        f"{build_setting_command(username, password, port, base_path)}"
    )


async def detect_panel_client(instance_id: str, ip_hint: Optional[str] = None) -> XUIClient:
    """Connect to an installed 3x-ui panel while preserving existing node credentials."""
    rec = panel_repo.get_panel_record(instance_id)
    has_installed_record = bool(
        rec and panel_repo.is_valid_ip(rec.get("ip")) and rec.get("installed") == 1 and rec.get("password")
    )
    if has_installed_record:
        host, username, password, port, base_path = (
            rec["ip"],
            rec["username"],
            rec["password"],
            rec["port"],
            rec["base_path"],
        )
    else:
        target = resolve_ssh_target(instance_id, ip_hint)
        username, password, port, base_path = get_fixed_panel_credentials()
        host = target.host

    for scheme in ("http", "https"):
        candidate = XUIClient(host, username, password, port, base_path)
        candidate.scheme = scheme
        try:
            await candidate.login()
            panel_repo.save_panel_record(
                instance_id, candidate.ip, candidate.username, candidate.password, candidate.port, candidate.base_path, scheme
            )
            return candidate
        except Exception:
            candidate.close()

    if not has_installed_record:
        try:
            target = resolve_ssh_target(instance_id, ip_hint)
            username, password, port, base_path = get_fixed_panel_credentials()
            code, _, _ = await ssh_exec(
                target,
                build_setting_command(username, password, port, base_path),
                timeout=45,
            )
            if code == 0:
                panel_repo.save_panel_record(instance_id, target.host, username, password, port, base_path, "http")
                for scheme in ("http", "https"):
                    candidate = XUIClient(target.host, username, password, port, base_path)
                    candidate.scheme = scheme
                    try:
                        await candidate.login()
                        panel_repo.save_panel_record(
                            instance_id, candidate.ip, candidate.username, candidate.password, candidate.port, candidate.base_path, scheme
                        )
                        return candidate
                    except Exception:
                        candidate.close()
        except Exception:
            pass

    raise XUIError("Authentication failed")


async def choose_free_inbound_port(client: XUIClient) -> int:
    occupied = {22, int(config.XUI_DEFAULT_PORT), 80, 443}
    try:
        data = await client.request_json("GET", "/panel/api/inbounds/list")
        items = data.get("obj") or []
        if isinstance(items, list):
            for item in items:
                p = item.get("port")
                if isinstance(p, int):
                    occupied.add(p)
    except Exception:
        pass
    for _ in range(50):
        port = secrets.randbelow(50000) + 10000
        if port not in occupied:
            return port
    return 20888
