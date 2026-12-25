"""Inline keyboard builder for the ordinary traffic report."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def get_traffic_report_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔄 重新刷新报表", callback_data="refresh_traffic_report"))
    return builder.as_markup()
