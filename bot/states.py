"""Centralized aiogram FSM StatesGroup definitions."""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class GlobalConfigFSM(StatesGroup):
    wait_for_password = State()


class TemplateFSM(StatesGroup):
    wait_for_template_id = State()
