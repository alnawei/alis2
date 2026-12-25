"""Global admin authorization middleware blocking all non-ADMIN_ID Telegram events."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject

from core.config import logger


class AdminAuthMiddleware(BaseMiddleware):
    """全局管理员鉴权中间件：拦截所有非 ADMIN_ID 的消息与回调请求"""

    def __init__(self, admin_id: int):
        super().__init__()
        self.admin_id = int(admin_id or 0)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None)
        user_id = getattr(from_user, "id", None)
        if self.admin_id == 0 or user_id != self.admin_id:
            logger.warning("🚫 拒绝未授权访问: user_id=%s", user_id)
            if isinstance(event, CallbackQuery):
                try:
                    await event.answer("⛔ 无权操作", show_alert=False)
                except Exception:
                    pass
            return None
        return await handler(event, data)
