import asyncio
import concurrent.futures
import importlib
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _install_full_stubs():
    if "dotenv" not in sys.modules:
        m = types.ModuleType("dotenv")
        m.load_dotenv = lambda *a, **k: True
        sys.modules["dotenv"] = m

    if "resend" not in sys.modules:
        m = types.ModuleType("resend")
        m.Emails = types.SimpleNamespace(send=lambda params: {"id": "mock"})
        sys.modules["resend"] = m

    if "dateutil" not in sys.modules:
        du = types.ModuleType("dateutil")
        rel = types.ModuleType("dateutil.relativedelta")
        rel.relativedelta = lambda **kw: __import__("datetime").timedelta(days=30 * kw.get("months", 1))
        sys.modules["dateutil"] = du
        sys.modules["dateutil.relativedelta"] = rel

    # Aliyun SDK stubs
    for mod_name in (
        "alibabacloud_tea_openapi",
        "alibabacloud_tea_openapi.models",
        "alibabacloud_ecs20140526",
        "alibabacloud_ecs20140526.client",
        "alibabacloud_ecs20140526.models",
        "alibabacloud_cms20190101",
        "alibabacloud_cms20190101.client",
        "alibabacloud_cms20190101.models",
        "alibabacloud_swas_open20200601",
        "alibabacloud_swas_open20200601.client",
        "alibabacloud_swas_open20200601.models",
    ):
        if mod_name not in sys.modules:
            m = types.ModuleType(mod_name)
            m.Client = object
            m.Config = lambda **kw: types.SimpleNamespace(**kw)
            sys.modules[mod_name] = m

    # Aiogram stubs
    class _HookRegistry:
        def filter(self, *a, **k):
            pass

        def outer_middleware(self, mw):
            return mw

        def __call__(self, *a, **k):
            return lambda fn: fn

    class Router:
        def __init__(self):
            self.message = _HookRegistry()
            self.callback_query = _HookRegistry()

    class _FExpr:
        def __getattr__(self, item):
            return self

        def __eq__(self, other):
            return self

        def __or__(self, other):
            return self

        def startswith(self, prefix):
            return self

        def contains(self, sub):
            return self

    class InlineKeyboardButton:
        def __init__(self, text="", callback_data=""):
            self.text = text
            self.callback_data = callback_data

    class InlineKeyboardMarkup:
        def __init__(self, inline_keyboard=None):
            self.inline_keyboard = inline_keyboard or []

    class InlineKeyboardBuilder:
        def __init__(self):
            self.rows = []

        def row(self, *btns):
            self.rows.append(list(btns))

        def as_markup(self):
            return InlineKeyboardMarkup(inline_keyboard=self.rows)

    class State:
        pass

    class StatesGroup:
        pass

    aiogram_mod = types.ModuleType("aiogram")
    aiogram_mod.Router = Router
    aiogram_mod.F = _FExpr()
    aiogram_mod.BaseMiddleware = object
    aiogram_mod.Bot = object
    aiogram_mod.Dispatcher = Router

    types_mod = types.ModuleType("aiogram.types")
    types_mod.Message = object
    types_mod.CallbackQuery = object
    types_mod.InlineKeyboardMarkup = InlineKeyboardMarkup
    types_mod.InlineKeyboardButton = InlineKeyboardButton
    types_mod.ReplyKeyboardMarkup = object
    types_mod.KeyboardButton = object
    types_mod.FSInputFile = object
    types_mod.TelegramObject = object
    aiogram_mod.types = types_mod

    filters_mod = types.ModuleType("aiogram.filters")
    filters_mod.CommandStart = lambda: object()
    filters_mod.StateFilter = lambda *a, **k: object()

    fsm_mod = types.ModuleType("aiogram.fsm")
    fsm_ctx = types.ModuleType("aiogram.fsm.context")
    fsm_ctx.FSMContext = object
    fsm_state = types.ModuleType("aiogram.fsm.state")
    fsm_state.State = State
    fsm_state.StatesGroup = StatesGroup

    utils_mod = types.ModuleType("aiogram.utils")
    kb_mod = types.ModuleType("aiogram.utils.keyboard")
    kb_mod.InlineKeyboardBuilder = InlineKeyboardBuilder

    sys.modules["aiogram"] = aiogram_mod
    sys.modules["aiogram.types"] = types_mod
    sys.modules["aiogram.filters"] = filters_mod
    sys.modules["aiogram.fsm"] = fsm_mod
    sys.modules["aiogram.fsm.context"] = fsm_ctx
    sys.modules["aiogram.fsm.state"] = fsm_state
    sys.modules["aiogram.utils"] = utils_mod
    sys.modules["aiogram.utils.keyboard"] = kb_mod


class FakeMessage:
    def __init__(self):
        self.edits = []
        self.answers = []

    async def edit_text(self, text, reply_markup=None, parse_mode=None):
        self.edits.append((text, reply_markup, parse_mode))
        return self

    async def answer(self, text, reply_markup=None, parse_mode=None):
        self.answers.append((text, reply_markup, parse_mode))
        return self


class FakeCallback:
    def __init__(self, data, user_id=999888777):
        self.data = data
        self.from_user = types.SimpleNamespace(id=user_id)
        self.message = FakeMessage()
        self.answered = []

    async def answer(self, text="", show_alert=False):
        self.answered.append((text, show_alert))


class FakeFSM:
    def __init__(self, data=None):
        self.data = dict(data or {})
        self.cleared = False

    async def get_data(self):
        return dict(self.data)

    async def update_data(self, **kw):
        self.data.update(kw)

    async def clear(self):
        self.cleared = True
        self.data.clear()

    async def set_state(self, st):
        self.state = st


class TestBatch2BillingSafety(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "billing_test.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "TestFixedRoot#2026"
        _install_full_stubs()

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        self.db.init_db()

        # Reload handlers cleanly against test db
        for mod in ("handlers", "handlers.common", "handlers.server", "handlers.swas_action"):
            sys.modules.pop(mod, None)
        self.server_mod = importlib.import_module("handlers.server")
        self.swas_mod = importlib.import_module("handlers.swas_action")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_concurrent_claims_only_allow_one_execution(self):
        order = self.db.create_billing_order(
            order_type="ecs_create",
            dedup_key="ecs_create:1:cn-hongkong",
            account_id=1,
            region_id="cn-hongkong",
            plan_summary="template=lt-test",
        )
        self.assertLessEqual(len(order["client_token"].encode("ascii")), 64)
        self.assertLessEqual(len(f"pay_cf:{order['order_id']}".encode("utf-8")), 64)
        self.assertLessEqual(len(f"swas_pay_cf:{order['order_id']}".encode("utf-8")), 64)

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            futs = [
                pool.submit(self.db.claim_billing_order_for_submit, order["order_id"])
                for _ in range(10)
            ]
            results = [f.result() for f in futs]

        wins = [r for r in results if r[0] is True]
        losses = [r for r in results if r[0] is False]
        self.assertEqual(len(wins), 1)
        self.assertEqual(len(losses), 9)

    def test_unknown_order_blocks_duplicate_reorder(self):
        ord1 = self.db.create_billing_order("ecs_renew_all", "ecs_renew:i-abc", instance_id="i-abc")
        ok, _, _ = self.db.claim_billing_order_for_submit(ord1["order_id"])
        self.assertTrue(ok)
        self.db.finalize_billing_order(ord1["order_id"], "UNKNOWN", error_msg="ReadTimeout")

        blocking = self.db.find_blocking_order("ecs_renew:i-abc")
        self.assertIsNotNone(blocking)
        self.assertEqual(blocking["order_id"], ord1["order_id"])

        ord2 = self.db.create_billing_order("ecs_renew_all", "ecs_renew:i-abc", instance_id="i-abc")
        ok2, blk, msg = self.db.claim_billing_order_for_submit(ord2["order_id"])
        self.assertFalse(ok2)
        self.assertEqual(blk["order_id"], ord1["order_id"])
        self.assertIn("防止重复扣费", msg)

    def test_ecs_create_requires_confirm_and_prevents_double_charge(self):
        call_tokens = []

        def fake_create(account_id, region_id, template_id, client_token=None):
            call_tokens.append(client_token)
            return {
                "success": True,
                "instance_id": "i-mock001",
                "ip": "1.2.3.4",
                "request_id": "REQ-ECS-001",
                "cloud_order_id": "ORD-CLOUD-001",
            }

        cb_sel = FakeCallback("region_cn-hongkong")
        fsm = FakeFSM({"current_account_id": 1})
        with patch.object(self.server_mod, "get_template_id", return_value="lt-mock123"), \
             patch.object(self.server_mod, "create_ecs_instance_sync", side_effect=fake_create):
            asyncio.run(self.server_mod.execute_run_instances(cb_sel, fsm))
            # Must NOT call cloud API before confirmation
            self.assertEqual(len(call_tokens), 0)
            markup = cb_sel.message.edits[-1][1]
            confirm_cb_data = markup.inline_keyboard[0][0].callback_data
            self.assertTrue(confirm_cb_data.startswith("pay_cf:"))

            # Double-click confirm concurrently
            c1 = FakeCallback(confirm_cb_data)
            c2 = FakeCallback(confirm_cb_data)

            async def run_both():
                await asyncio.gather(
                    self.server_mod.process_confirm_billing_order(c1),
                    self.server_mod.process_confirm_billing_order(c2),
                )

            asyncio.run(run_both())
            self.assertEqual(len(call_tokens), 1)

            order_id = confirm_cb_data.split(":", 1)[1]
            saved = self.db.get_billing_order(order_id)
            self.assertEqual(saved["status"], "SUCCESS")
            self.assertEqual(saved["cloud_request_id"], "REQ-ECS-001")
            self.assertEqual(saved["result_instance_id"], "i-mock001")
            self.assertEqual(call_tokens[0], saved["client_token"])

    def test_ecs_renew_cancel_incurs_zero_calls_and_timeout_marks_unknown(self):
        calls = []

        def fake_renew_timeout(instance_id, client_token=None):
            calls.append((instance_id, client_token))
            raise TimeoutError("Read timed out while waiting for Aliyun")

        # 1. Cancel path -> zero cloud calls
        cb1 = FakeCallback("action_renew_ali_i-test99")
        asyncio.run(self.server_mod.execute_renew_ali(cb1))
        cancel_cb_data = cb1.message.edits[-1][1].inline_keyboard[0][1].callback_data
        cb_cancel = FakeCallback(cancel_cb_data)
        asyncio.run(self.server_mod.process_cancel_billing_order(cb_cancel))
        self.assertEqual(len(calls), 0)
        self.assertEqual(self.db.get_billing_order(cancel_cb_data.split(":")[1])["status"], "CANCELLED")

        # 2. Timeout path -> UNKNOWN & blocks re-order
        cb2 = FakeCallback("action_renew_all_i-test99")
        asyncio.run(self.server_mod.execute_renew_all(cb2))
        confirm_cb_data = cb2.message.edits[-1][1].inline_keyboard[0][0].callback_data
        with patch.object(self.server_mod, "_renew_aliyun_instance", side_effect=fake_renew_timeout):
            asyncio.run(self.server_mod.process_confirm_billing_order(FakeCallback(confirm_cb_data)))

        self.assertEqual(len(calls), 1)
        ord_id = confirm_cb_data.split(":")[1]
        self.assertEqual(self.db.get_billing_order(ord_id)["status"], "UNKNOWN")

        # Attempting renew again must be blocked
        cb3 = FakeCallback("action_renew_all_i-test99")
        asyncio.run(self.server_mod.execute_renew_all(cb3))
        self.assertTrue(cb3.answered[-1][1])  # show_alert=True blocking notice
        self.assertEqual(len(cb3.message.edits), 0)

    def test_swas_create_confirm_and_idempotency(self):
        calls = []

        def fake_swas_create(account_id, region_id, memory, client_token=None):
            calls.append((account_id, region_id, memory, client_token))
            return {
                "success": True,
                "instance_id": "swas-mock-001",
                "request_id": "REQ-SWAS-001",
                "region": region_id,
                "account_id": account_id,
            }

        cb_plan = FakeCallback("swas_plan_1.0")
        fsm = FakeFSM({"current_account_id": 2, "swas_region": "cn-hongkong"})
        asyncio.run(self.swas_mod.swas_execute_create(cb_plan, fsm))
        self.assertEqual(len(calls), 0)

        confirm_data = cb_plan.message.edits[-1][1].inline_keyboard[0][0].callback_data
        self.assertTrue(confirm_data.startswith("swas_pay_cf:"))

        with patch.object(self.swas_mod, "_create_swas_sync", side_effect=fake_swas_create):
            asyncio.run(self.swas_mod.swas_confirm_create_order(FakeCallback(confirm_data)))
            # Replay same confirm button must be blocked
            cb_dup = FakeCallback(confirm_data)
            asyncio.run(self.swas_mod.swas_confirm_create_order(cb_dup))
            self.assertTrue(cb_dup.answered[-1][1])

        self.assertEqual(len(calls), 1)
        ord_id = confirm_data.split(":")[1]
        saved = self.db.get_billing_order(ord_id)
        self.assertEqual(saved["status"], "SUCCESS")
        self.assertEqual(saved["cloud_request_id"], "REQ-SWAS-001")
        self.assertEqual(calls[0][3], saved["client_token"])


if __name__ == "__main__":
    unittest.main()
