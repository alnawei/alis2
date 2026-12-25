"""Backward-compatible facade re-exporting bot.handlers.bbr."""

import sys
from bot.handlers import bbr as _bbr_impl

sys.modules[__name__] = _bbr_impl
