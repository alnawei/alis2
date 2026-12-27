"""Main reply keyboard builder."""

from __future__ import annotations

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup


def get_main_keyboard() -> ReplyKeyboardMarkup:
    """生成底部的四大功能导航栏"""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="💻 服务器管理"), KeyboardButton(text="📅 账期与到期总览")],
            [KeyboardButton(text="⚙️ 节点配置"), KeyboardButton(text="🛠 系统设置")],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="请选择控制台功能...",
    )
