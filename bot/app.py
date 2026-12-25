"""Telegram Bot Dispatcher assembly (middlewares, error handler, routers)."""

from __future__ import annotations

from aiogram import Dispatcher

from bot.middlewares.admin_auth import AdminAuthMiddleware
import config
from core.security import sanitize_text


def build_dispatcher(admin_id: int | None = None) -> Dispatcher:
    """装配 Dispatcher、全局鉴权中间件、全局异常处理与全部子路由"""
    dp = Dispatcher()
    auth_middleware = AdminAuthMiddleware(config.ADMIN_ID if admin_id is None else admin_id)
    dp.message.outer_middleware(auth_middleware)
    dp.callback_query.outer_middleware(auth_middleware)

    @dp.error()
    async def global_error_handler(event):
        safe_err = sanitize_text(str(event.exception))
        config.logger.error("❌ [全局异常拦截] 捕获到未处理异常: %s", safe_err)
        return True

    from bot.handlers import bbr, common, ecs, node, panel, swas, system, traffic

    for mod in (common, ecs, traffic, system, swas, node, bbr, panel):
        dp.include_router(mod.router)

    return dp
