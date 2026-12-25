import asyncio
import importlib
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _install_stubs():
    from tests.test_batch2_billing_safety import _install_full_stubs
    _install_full_stubs()

    # aiogram.exceptions
    if "aiogram.exceptions" not in sys.modules:
        exc_mod = types.ModuleType("aiogram.exceptions")

        class TelegramBadRequest(Exception):
            pass

        exc_mod.TelegramBadRequest = TelegramBadRequest
        sys.modules["aiogram.exceptions"] = exc_mod

    # paramiko stub
    if "paramiko" not in sys.modules:
        p_mod = types.ModuleType("paramiko")

        class AuthenticationException(Exception):
            pass

        class AutoAddPolicy:
            pass

        class DummySSHClient:
            def set_missing_host_key_policy(self, policy):
                pass

            def connect(self, **kwargs):
                pass

            def exec_command(self, cmd, timeout=None):
                raise RuntimeError("mock ssh")

            def close(self):
                pass

        p_mod.SSHClient = DummySSHClient
        p_mod.AutoAddPolicy = AutoAddPolicy
        p_mod.AuthenticationException = AuthenticationException
        sys.modules["paramiko"] = p_mod

    # requests stub
    if "requests" not in sys.modules:
        req_mod = types.ModuleType("requests")

        class FakeSession:
            def __init__(self):
                self.headers = {}
                self.verify = True
                self.closed = False

            def close(self):
                self.closed = True

            def get(self, *a, **k):
                raise RuntimeError("mock http")

            def post(self, *a, **k):
                raise RuntimeError("mock http")

            def request(self, *a, **k):
                raise RuntimeError("mock http")

        req_mod.Session = FakeSession
        req_mod.Response = object
        sys.modules["requests"] = req_mod


class FrozenCallbackQuery:
    """Simulates Aiogram 3.x Pydantic v2 frozen CallbackQuery + single-answer guard."""

    def __init__(self, data, message, user_id=999888777):
        object.__setattr__(self, "data", data)
        object.__setattr__(self, "message", message)
        object.__setattr__(self, "from_user", types.SimpleNamespace(id=user_id))
        object.__setattr__(self, "answered", [])

    def __setattr__(self, name, value):
        raise TypeError(f"CallbackQuery is frozen; cannot assign {name}")

    async def answer(self, text="", show_alert=False):
        if len(self.answered) >= 1:
            raise RuntimeError("TelegramBadRequest: callback query already answered")
        self.answered.append((text, show_alert))


class FakeMessage:
    def __init__(self):
        self.edits = []
        self.answers = []

    async def edit_text(self, text, reply_markup=None, parse_mode=None, **kwargs):
        self.edits.append((text, reply_markup, parse_mode))
        return self

    async def answer(self, text, reply_markup=None, parse_mode=None, **kwargs):
        self.answers.append((text, reply_markup, parse_mode))
        return self


class FakeFSM:
    async def clear(self):
        pass


class TestBatch3CoreFixes(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "batch3_test.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "GlobalRoot#2026"
        os.environ["XUI_DEFAULT_USERNAME"] = "paneladmin"
        os.environ["XUI_DEFAULT_PASSWORD"] = "StrongPanel#2026"
        os.environ["XUI_DEFAULT_PORT"] = "54321"
        os.environ["XUI_DEFAULT_BASE_PATH"] = "/"
        _install_stubs()

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        self.db.init_db()

        for mod in (
            "handlers",
            "handlers.node",
            "handlers.node_actions",
            "handlers.node_actions.bbr_action",
            "handlers.node_actions.panel_action",
            "handlers.swas_action",
        ):
            sys.modules.pop(mod, None)

        self.node_mod = importlib.import_module("handlers.node")
        self.bbr_mod = importlib.import_module("handlers.node_actions.bbr_action")
        self.panel_mod = importlib.import_module("handlers.node_actions.panel_action")
        self.swas_mod = importlib.import_module("handlers.swas_action")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_node_show_script_options_no_nameerror_and_valid_callback_len(self):
        with self.db.db_session() as conn:
            conn.execute(
                "INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip) VALUES (?, ?, ?, ?, ?)",
                ("i-bp1234567890abcdef", 1, "hk-node", "cn-hongkong", "1.2.3.4"),
            )
        msg = FakeMessage()
        cb = FrozenCallbackQuery("srv_sel:i-bp1234567890abcdef", msg)
        with patch.object(self.node_mod, "check_all_scripts_status", return_value={"bbr": True, "xui": False}):
            asyncio.run(self.node_mod.show_script_options(cb))

        self.assertEqual(len(msg.edits), 1)
        kb = msg.edits[0][1]
        all_cbs = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertIn("run_sh:bbr:i-bp1234567890abcdef", all_cbs)
        self.assertIn("run_sh:xui:i-bp1234567890abcdef", all_cbs)
        for cdata in all_cbs:
            self.assertLessEqual(len(cdata.encode("utf-8")), 64)

    def test_swas_node_callback_under_64_bytes_and_preserves_legacy_panel_credentials(self):
        swas_id = "a" * 32
        # Pre-seed an existing legacy 3x-ui node with custom old credentials
        self.panel_mod.save_panel_record(
            swas_id, "8.8.8.8", username="legacy_user", password="legacy_password_123", port=2053, base_path="/old", scheme="https"
        )

        msg = FakeMessage()
        cb = FrozenCallbackQuery(f"swas_setup:10:{swas_id}:255.255.255.255", msg)
        with patch.object(self.node_mod, "check_all_scripts_status", return_value={"bbr": False, "xui": True}):
            asyncio.run(self.node_mod.show_swas_script_options(cb))

        kb = msg.edits[0][1]
        for row in kb.inline_keyboard:
            for btn in row:
                self.assertLessEqual(len(btn.callback_data.encode("utf-8")), 64, btn.callback_data)

        # Verify legacy panel credentials were NOT overwritten while parent_route & IP were updated
        rec = self.panel_mod.get_panel_record(swas_id)
        self.assertEqual(rec["username"], "legacy_user")
        self.assertEqual(rec["password"], "legacy_password_123")
        self.assertEqual(rec["port"], 2053)
        self.assertEqual(rec["base_path"], "/old")
        self.assertEqual(rec["scheme"], "https")
        self.assertEqual(rec["parent_route"], "node_expand_swas:10")
        self.assertEqual(rec["ip"], "255.255.255.255")

    def test_bbr_handles_3_and_4_part_callbacks_and_closes_ssh_on_error(self):
        self.bbr_mod.BBR_CACHE.clear()
        for cb_data in ("run_sh:bbr:i-abc123", "run_sh:bbr:i-abc123:9.9.9.9"):
            msg = FakeMessage()
            cb = FrozenCallbackQuery(cb_data, msg)
            with patch.object(self.bbr_mod, "get_bbr_status_cached", return_value="fq"):
                asyncio.run(self.bbr_mod.show_bbr_center(cb))
            self.assertEqual(len(cb.answered), 1)
            self.assertNotEqual(cb.answered[0][0], "数据异常！")

        # Verify paramiko client.close() is called even when exec_command raises
        closed_flags = []

        class FailingSSH:
            def set_missing_host_key_policy(self, p):
                pass

            def connect(self, **kw):
                pass

            def exec_command(self, cmd, timeout=None):
                raise RuntimeError("boom")

            def close(self):
                closed_flags.append(True)

        with patch.object(sys.modules["paramiko"], "SSHClient", FailingSSH):
            res = self.bbr_mod.sync_check_bbr_status("i-abc", "9.9.9.9")
            self.assertEqual(res, "unknown")
            ok, _ = self.bbr_mod.sync_apply_bbr_script("i-abc", "9.9.9.9", "fq")
            self.assertFalse(ok)
        self.assertEqual(len(closed_flags), 2)

    def test_panel_db_connections_always_closed_and_custom_ssh_password_resolved(self):
        opened = []
        closed = []
        orig_get_conn = self.db.get_connection

        class TrackedConn:
            def __init__(self, inner):
                self._inner = inner
                opened.append(self)

            def __getattr__(self, name):
                return getattr(self._inner, name)

            def close(self):
                closed.append(self)
                return self._inner.close()

        self.db.add_custom_server("ssh_9_8_7_6", "9.8.7.6", "CustomSecret#777")

        with patch.object(self.db, "get_connection", side_effect=lambda: TrackedConn(orig_get_conn())):
            self.panel_mod._ensure_panel_table()
            self.panel_mod.save_panel_record("ssh_9_8_7_6", "9.8.7.6", "u", "p", 54321, "/")
            self.panel_mod.remember_node_context("ssh_9_8_7_6", "9.8.7.6", "srv_sel:ssh_9_8_7_6")
            rec = self.panel_mod.get_panel_record("ssh_9_8_7_6")
            self.assertIsNotNone(rec)
            # Even with ip_hint passed, resolve_ssh_target MUST return custom_servers.root_password
            target = self.panel_mod.resolve_ssh_target("ssh_9_8_7_6", ip_hint="9.8.7.6")
            self.assertEqual(target.host, "9.8.7.6")
            self.assertEqual(target.password, "CustomSecret#777")

        self.assertGreater(len(opened), 0)
        self.assertEqual(len(opened), len(closed), "Detected leaked SQLite connections in panel_action!")

    def test_panel_requests_session_closed_and_single_answer(self):
        created_sessions = []

        class TrackingXUIClient(self.panel_mod.XUIClient):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                created_sessions.append(self.session)

            async def request_json(self, method, path, **kwargs):
                if path == "/panel/api/inbounds/list":
                    return {"obj": []}
                return {"success": True}

        async def fake_ensure(instance_id):
            return TrackingXUIClient("1.2.3.4", "u", "p", 54321, "/")

        msg = FakeMessage()
        cb = FrozenCallbackQuery("pn:rst:i-123:1:0", msg)
        with patch.object(self.panel_mod, "ensure_client", side_effect=fake_ensure):
            asyncio.run(self.panel_mod.cb_reset_node(cb, FakeFSM()))

        self.assertEqual(len(cb.answered), 1)
        self.assertGreaterEqual(len(created_sessions), 1)
        self.assertTrue(all(s.closed for s in created_sessions))

    def test_swas_power_and_resetpw_no_frozen_mutation_and_single_answer(self):
        fake_meta = {
            "id": "swas-123",
            "ip": "5.6.7.8",
            "status": "Stopped",
            "region": "cn-hongkong",
            "account_id": 1,
            "creation_time": "2026-08-01",
        }
        msg1 = FakeMessage()
        cb_stop = FrozenCallbackQuery("swas_action_stop_swas-123", msg1)
        with patch.object(self.swas_mod, "get_single_swas_sync", return_value=fake_meta), \
             patch.object(self.swas_mod, "_get_swas_status_sync", return_value="Running"), \
             patch.object(self.swas_mod, "_execute_swas_action_sync", return_value={"success": True}), \
             patch.object(self.swas_mod, "wait_swas_status", return_value="Stopped"):
            asyncio.run(self.swas_mod.process_swas_power_action(cb_stop))
        self.assertEqual(len(cb_stop.answered), 1)
        self.assertEqual(len(msg1.edits), 1)
        self.assertIn("服务器已确认关机", msg1.edits[0][0])

        msg2 = FakeMessage()
        cb_pw = FrozenCallbackQuery("swas_action_resetpw_swas-123", msg2)
        with patch.object(self.swas_mod, "get_single_swas_sync", return_value=fake_meta), \
             patch.object(self.swas_mod, "_execute_swas_action_sync", return_value={"success": True}), \
             patch.object(self.swas_mod, "wait_swas_status", return_value="Running"):
            asyncio.run(self.swas_mod.process_swas_reset_password(cb_pw))
        self.assertEqual(len(cb_pw.answered), 1)
        self.assertEqual(len(msg2.edits), 1)
        self.assertIn("密码修改成功", msg2.edits[0][0])


if __name__ == "__main__":
    unittest.main()
