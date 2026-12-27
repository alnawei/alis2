"""Pure 3x-ui HTTP + CSRF API client with guaranteed requests.Session lifecycle management."""

from __future__ import annotations

import asyncio
from typing import Any

import requests

from core.exceptions import XUIError
from core.logging_setup import get_logger
from core.security import sanitize_text

logger = get_logger("MG_Bot.XUI")


class XUIClient:
    def __init__(self, ip: str, username: str, password: str, port: int = 54321, base_path: str = "/"):
        self.ip = ip
        self.username = username
        self.password = password
        self.port = int(port)
        self.base_path = base_path or "/"
        self.session = requests.Session()
        self.session.verify = False
        self.session.headers.update({"User-Agent": "aaali-s/3x-ui-manager"})
        self.scheme = "http"
        self._csrf = ""

    @property
    def base_url(self) -> str:
        base = f"{self.scheme}://{self.ip}:{self.port}"
        path = (self.base_path or "").strip()
        if path and path != "/":
            base += f"/{path.strip('/')}"
        return base

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return self.base_url.rstrip("/") + path

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        headers = kwargs.pop("headers", {}) or {}
        if self._csrf and method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            headers.setdefault("X-CSRF-Token", self._csrf)
        return self.session.request(method, self._url(path), timeout=15, headers=headers, **kwargs)

    @staticmethod
    def _json(response: requests.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except Exception:
            raise XUIError(f"HTTP {response.status_code}: {response.text[:300]}")
        if response.status_code >= 400:
            raise XUIError(f"HTTP {response.status_code}: {data}")
        if isinstance(data, dict) and data.get("success") is False:
            raise XUIError(str(data.get("msg") or data))
        return data if isinstance(data, dict) else {"obj": data}

    def _refresh_csrf_sync(self) -> str:
        csrf_resp = self.session.get(self._url("/csrf-token"), timeout=10)
        try:
            csrf_data = csrf_resp.json()
        except Exception:
            csrf_data = {}
        token = csrf_data.get("obj") if isinstance(csrf_data, dict) else None
        if not token:
            raise XUIError(f"获取 3x-ui CSRF Token 失败：HTTP {csrf_resp.status_code}")
        self._csrf = str(token)
        return self._csrf

    def login_sync(self) -> dict[str, Any]:
        self._refresh_csrf_sync()

        response = self.session.post(
            self._url("/login"),
            json={"username": self.username, "password": self.password},
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Requested-With": "XMLHttpRequest",
                "X-CSRF-Token": self._csrf,
            },
            timeout=15,
        )
        data = self._json(response)

        try:
            self._refresh_csrf_sync()
        except Exception as csrf_exc:
            logger.warning("Post-login /csrf-token refresh failed (%s): %s", self.ip, sanitize_text(str(csrf_exc)))

        return data

    async def login(self) -> dict[str, Any]:
        return await asyncio.to_thread(self.login_sync)

    def request_json_sync(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        resp = self._request(method, path, **kwargs)
        # v3.12+/v3.13.0 rotates CSRF token strictly after session changes; auto-refresh once on 403 CSRF
        if resp.status_code == 403 and method.upper() not in {"GET", "HEAD", "OPTIONS"} and "csrf" in (resp.text or "").lower():
            try:
                self._refresh_csrf_sync()
                resp = self._request(method, path, **kwargs)
            except Exception as exc:
                logger.warning("Retry after CSRF refresh failed (%s): %s", self.ip, sanitize_text(str(exc)))
        return self._json(resp)

    async def request_json(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        return await asyncio.to_thread(self.request_json_sync, method, path, **kwargs)

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    def __enter__(self) -> "XUIClient":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    async def __aenter__(self) -> "XUIClient":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
