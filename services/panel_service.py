"""3x-ui panel management service (fixed credentials, v3.13.0+ compatibility, sidecar cleanup)."""

from __future__ import annotations

import re
import secrets
import shlex
from typing import Optional

import config
from core.exceptions import XUIError
from db.repositories import panel_repo
from integrations.ssh.ssh_client import SSHTarget, resolve_ssh_target, ssh_exec
from integrations.xui.xui_client import XUIClient

# Graceful then forced cleanup for 3x-ui managed sidecar binaries (mtg-linux & xray-linux)
SIDECAR_CLEANUP_CMD = (
    "pkill -f '/usr/local/x-ui/bin/mtg-linux' 2>/dev/null || true; "
    "pkill -f '/usr/local/x-ui/bin/xray-linux' 2>/dev/null || true; "
    "sleep 1; "
    "pkill -9 -f '/usr/local/x-ui/bin/mtg-linux' 2>/dev/null || true; "
    "pkill -9 -f '/usr/local/x-ui/bin/xray-linux' 2>/dev/null || true"
)


def normalize_base_path(base_path: str | None) -> str:
    raw = (base_path or "/").strip()
    cleaned = "/" + raw.strip("/")
    return "/" if cleaned == "/" else f"{cleaned}/"


def get_fixed_panel_credentials() -> tuple[str, str, int, str]:
    """Read centralized fixed 3x-ui credentials from config (never hardcoded in source)."""
    username = (config.XUI_DEFAULT_USERNAME or "admin").strip()
    password = (config.XUI_DEFAULT_PASSWORD or "").strip()
    if not password:
        raise XUIError("未配置 3x-ui 固定密码，请先在 .env 中设置 XUI_DEFAULT_PASSWORD。")
    return username, password, int(config.XUI_DEFAULT_PORT), normalize_base_path(config.XUI_DEFAULT_BASE_PATH)


def build_setting_command(username: str, password: str, port: int, base_path: str) -> str:
    norm_path = normalize_base_path(base_path)
    return (
        f"/usr/local/x-ui/x-ui setting "
        f"-username {shlex.quote(username)} "
        f"-password {shlex.quote(password)} "
        f"-port {int(port)} "
        f"-webBasePath {shlex.quote(norm_path)} && "
        f"systemctl stop x-ui 2>/dev/null || true; {SIDECAR_CLEANUP_CMD}; "
        f"systemctl start x-ui && systemctl is-active x-ui"
    )


def build_install_command() -> str:
    """
    Safe install/upgrade command for 3x-ui (v3.13.0+ compatible):
    1. Automatically backs up /etc/x-ui/x-ui.db before touching binaries;
    2. Stops x-ui and cleans orphan mtg-linux / xray-linux sidecars to prevent port 443 conflicts;
    3. Installs target version and locks fixed credentials/port/webBasePath (preventing random 404 path).
    """
    username, password, port, base_path = get_fixed_panel_credentials()
    ver = shlex.quote(config.XUI_TARGET_VERSION)
    backup_cmd = (
        "if [ -f /etc/x-ui/x-ui.db ]; then "
        "cp -a /etc/x-ui/x-ui.db /etc/x-ui/x-ui.db.bak.$(date +%Y%m%d_%H%M%S); "
        "fi"
    )
    pre_stop_cmd = f"systemctl stop x-ui 2>/dev/null || true; {SIDECAR_CLEANUP_CMD}"
    return (
        f"{backup_cmd} && {pre_stop_cmd} && "
        f"printf '1\\nn\\n4\\n' | bash <(curl -Ls 'https://raw.githubusercontent.com/mhsanaei/3x-ui/master/install.sh') {ver} && "
        f"{build_setting_command(username, password, port, base_path)}"
    )


def build_systemctl_command(action: str) -> str:
    """Build stop/restart commands that clean residual mtg-linux/xray-linux sidecars and return accurate exit codes."""
    if action == "stop":
        return (
            f"systemctl stop x-ui 2>/dev/null || true; "
            f"{SIDECAR_CLEANUP_CMD}; "
            f"! systemctl is-active --quiet x-ui && echo STOPPED"
        )
    if action == "restart":
        return (
            f"systemctl stop x-ui 2>/dev/null || true; "
            f"{SIDECAR_CLEANUP_CMD}; "
            f"systemctl start x-ui && systemctl is-active x-ui"
        )
    return f"systemctl {shlex.quote(action)} x-ui && systemctl is-active x-ui"


def parse_xui_setting_output(output: str) -> dict[str, str | int]:
    """Parse `/usr/local/x-ui/x-ui setting -show` output for live port & webBasePath."""
    parsed: dict[str, str | int] = {}
    for line in (output or "").splitlines():
        m_port = re.match(r"^\s*port\s*:\s*(\d+)\s*$", line, re.IGNORECASE)
        if m_port:
            parsed["port"] = int(m_port.group(1))
            continue
        m_path = re.match(r"^\s*webBasePath\s*:\s*(\S+)\s*$", line, re.IGNORECASE)
        if m_path:
            parsed["base_path"] = normalize_base_path(m_path.group(1))
    return parsed


async def probe_remote_panel_settings(target: SSHTarget) -> dict[str, str | int]:
    """Read live port & webBasePath from remote host (handles v3.13.0 auto-randomized webBasePath without touching credentials)."""
    try:
        code, out, err = await ssh_exec(target, "/usr/local/x-ui/x-ui setting -show 2>&1 || true", timeout=15)
        return parse_xui_setting_output(out + "\n" + err)
    except Exception:
        return {}


async def detect_panel_client(instance_id: str, ip_hint: Optional[str] = None) -> XUIClient:
    """Connect to an installed 3x-ui panel while preserving existing node credentials & auto-syncing updated webBasePath."""
    rec = panel_repo.get_panel_record(instance_id)
    has_installed_record = bool(
        rec and panel_repo.is_valid_ip(rec.get("ip")) and rec.get("installed") == 1 and rec.get("password")
    )
    if has_installed_record:
        host, username, password, port, base_path = (
            rec["ip"],
            rec["username"],
            rec["password"],
            int(rec["port"]),
            normalize_base_path(rec["base_path"]),
        )
    else:
        target = resolve_ssh_target(instance_id, ip_hint)
        username, password, port, base_path = get_fixed_panel_credentials()
        host = target.host

    async def _try_schemes(h: str, u: str, pw: str, pt: int, bp: str) -> Optional[XUIClient]:
        for scheme in ("http", "https"):
            candidate = XUIClient(h, u, pw, pt, bp)
            candidate.scheme = scheme
            try:
                await candidate.login()
                panel_repo.save_panel_record(
                    instance_id, candidate.ip, candidate.username, candidate.password, candidate.port, bp, scheme
                )
                return candidate
            except Exception:
                candidate.close()
        return None

    client = await _try_schemes(host, username, password, port, base_path)
    if client:
        return client

    # Auto-detect live port/webBasePath via SSH (e.g. user upgraded to v3.13.0 via Web UI and got randomized webBasePath)
    try:
        target = resolve_ssh_target(instance_id, ip_hint or host)
        live = await probe_remote_panel_settings(target)
        live_port = int(live.get("port") or port)
        live_path = normalize_base_path(str(live.get("base_path") or base_path))
        if live_port != port or live_path != base_path:
            client = await _try_schemes(target.host, username, password, live_port, live_path)
            if client:
                return client
    except Exception:
        pass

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
                client = await _try_schemes(target.host, username, password, port, base_path)
                if client:
                    return client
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
