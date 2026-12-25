"""Inline keyboard builder for the BBR control center."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def build_bbr_keyboard(instance_id: str, active_status: str, back_route: str | None = None) -> InlineKeyboardMarkup:
    templates = [
        {"id": "fq", "name": "BBR+FQ (标准)"},
        {"id": "fq_pie", "name": "BBR+FQ_PIE (新内核)"},
        {"id": "cake", "name": "BBR+CAKE (抗丢包)"},
        {"id": "bbrplus", "name": "BBRplus 魔改"},
    ]
    if active_status in {"cubic", "unknown"}:
        top_btn_text = "🔴 当前状态: 默认 Cubic (请在下方选择模版开启)"
        top_btn_data = f"bbr_noop:{instance_id}"
    else:
        active_name = next((t["name"].split()[0] for t in templates if t["id"] == active_status), "BBR")
        top_btn_text = f"🟢 运行中: {active_name} ［ 🔴 点击停用 / 恢复Cubic ］"
        top_btn_data = f"bbr_set:cubic:{instance_id}"

    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=top_btn_text, callback_data=top_btn_data)]
    ]
    row_temp: list[InlineKeyboardButton] = []
    for t in templates:
        icon = "🟢" if active_status == t["id"] else "⚪"
        row_temp.append(
            InlineKeyboardButton(text=f"{icon} {t['name']}", callback_data=f"bbr_set:{t['id']}:{instance_id}")
        )
        if len(row_temp) == 2:
            rows.append(row_temp)
            row_temp = []

    back_cb = back_route or f"srv_sel:{instance_id}"
    rows.append([InlineKeyboardButton(text="🔙 返回上一级 (脚本清单)", callback_data=back_cb)])
    return InlineKeyboardMarkup(inline_keyboard=rows)
