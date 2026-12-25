"""Backward-compatible facade re-exporting bot.handlers.system."""

import sys
from bot.handlers import system as _system_impl

sys.modules[__name__] = _system_impl
