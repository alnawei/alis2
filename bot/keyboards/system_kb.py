"""Inline keyboard builders for System Settings & Launch Templates."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def get_system_dashboard_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="📊 中控节点探针 (状态看板)", callback_data="sys_status"))
    builder.row(InlineKeyboardButton(text="🔄 全局资产强制对账", callback_data="sys_sync_assets"))
    builder.row(
        InlineKeyboardButton(text="🔑 全局参数与蓝图", callback_data="sys_global_config"),
        InlineKeyboardButton(text="🌐 网络基建预热", callback_data="sys_tpl_main"),
    )
    builder.row(
        InlineKeyboardButton(text="📁 账本一键备份至本地", callback_data="sys_backup"),
        InlineKeyboardButton(text="🗄️ 初始化数据库表", callback_data="sys_init_db"),
    )
    return builder.as_markup()


def get_sys_region_asia_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="🇯🇵 日本(东京)", callback_data="sys_region_ap-northeast-1_日本东京"),
        InlineKeyboardButton(text="🇰🇷 韩国(首尔)", callback_data="sys_region_ap-northeast-2_韩国首尔"),
    )
    builder.row(
        InlineKeyboardButton(text="🇸🇬 新加坡", callback_data="sys_region_ap-southeast-1_新加坡"),
        InlineKeyboardButton(text="🇲🇾 马来西亚(吉隆坡)", callback_data="sys_region_ap-southeast-3_马来西亚吉隆坡"),
    )
    builder.row(
        InlineKeyboardButton(text="🇲🇾 马来西亚(柔佛州)", callback_data="sys_region_ap-southeast-x_马来西亚柔佛州"),
        InlineKeyboardButton(text="🇮🇩 印尼(雅加达)", callback_data="sys_region_ap-southeast-5_印尼雅加达"),
    )
    builder.row(
        InlineKeyboardButton(text="🇵🇭 菲律宾(马尼拉)", callback_data="sys_region_ap-southeast-6_菲律宾马尼拉"),
        InlineKeyboardButton(text="🇹🇭 泰国(曼谷)", callback_data="sys_region_ap-southeast-7_泰国曼谷"),
    )
    builder.row(InlineKeyboardButton(text="🔙 返回上级", callback_data="sys_tpl_main"))
    return builder.as_markup()


def get_sys_region_eu_us_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="🇩🇪 德国(法兰克福)", callback_data="sys_region_eu-central-1_德国法兰克福"),
        InlineKeyboardButton(text="🇬🇧 英国(伦敦)", callback_data="sys_region_eu-west-1_英国伦敦"),
    )
    builder.row(
        InlineKeyboardButton(text="🇫🇷 法国(巴黎)", callback_data="sys_region_eu-central-x_法国巴黎"),
        InlineKeyboardButton(text="🇺🇸 美国(硅谷)", callback_data="sys_region_us-west-1_美国硅谷"),
    )
    builder.row(
        InlineKeyboardButton(text="🇺🇸 美国(弗吉尼亚)", callback_data="sys_region_us-east-1_美国弗吉尼亚"),
        InlineKeyboardButton(text="🇲🇽 墨西哥", callback_data="sys_region_na-mexico-x_墨西哥"),
    )
    builder.row(InlineKeyboardButton(text="🔙 返回上级", callback_data="sys_tpl_main"))
    return builder.as_markup()


def get_sys_region_others_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="🇦🇪 阿联酋(迪拜)", callback_data="sys_region_me-east-1_阿联酋迪拜"),
        InlineKeyboardButton(text="🇸🇦 沙特(利雅得)", callback_data="sys_region_me-central-1_沙特利雅得"),
    )
    builder.row(InlineKeyboardButton(text="🔙 返回上级", callback_data="sys_tpl_main"))
    return builder.as_markup()


def get_sys_region_main_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🚀 全局一键预热网络基建 (可选)", callback_data="run_global_init"))
    builder.row(
        InlineKeyboardButton(text="🇭🇰 中国香港", callback_data="sys_region_cn-hongkong_中国香港"),
        InlineKeyboardButton(text="🌏 亚太地区", callback_data="sys_tpl_asia"),
    )
    builder.row(
        InlineKeyboardButton(text="🌍 欧美地区", callback_data="sys_tpl_eu_us"),
        InlineKeyboardButton(text="🐪 中东及其他", callback_data="sys_tpl_others"),
    )
    builder.row(InlineKeyboardButton(text="🔙 返回系统设置", callback_data="back_to_sys"))
    return builder.as_markup()
