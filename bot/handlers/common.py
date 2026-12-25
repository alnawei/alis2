"""Base command handler (/start) and main navigation menu."""

from __future__ import annotations

from aiogram import Router, types
from aiogram.filters import CommandStart

from bot.keyboards.main_kb import get_main_keyboard
import config

router = Router()


@router.message(CommandStart())
async def cmd_start(message: types.Message):
    if message.from_user.id != config.ADMIN_ID:
        return
    await message.answer("欢迎进入 MG 终极私有控制台 V2.0", reply_markup=get_main_keyboard())
