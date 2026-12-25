"""Application entrypoint: initializes database and starts Telegram bot polling."""

from __future__ import annotations

import asyncio

from aiogram import Bot

from bot.app import build_dispatcher
from bot.middlewares.admin_auth import AdminAuthMiddleware
import config
from db import init_db

__all__ = ["AdminAuthMiddleware", "build_dispatcher", "main"]


async def main():
    init_db()
    config.logger.info("🚀 MG 控制台 V2.0 机器人已启动 (分层模块化架构)...")
    bot = Bot(token=config.BOT_TOKEN)
    dp = build_dispatcher()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
