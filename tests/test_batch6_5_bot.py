import ast
import asyncio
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


class TestBatch65BotModule(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "bot_test.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "BotRoot#2026"
        os.environ["XUI_DEFAULT_PASSWORD"] = "BotPanel#2026"

        from tests.test_batch3_core_fixes import _install_stubs
        _install_stubs()
        if "psutil" not in sys.modules:
            ps_mod = types.ModuleType("psutil")
            ps_mod.cpu_percent = lambda *a, **k: 8.0
            ps_mod.virtual_memory = lambda: types.SimpleNamespace(percent=30.0, used=512 * 1024**2, total=2 * 1024**3)
            sys.modules["psutil"] = ps_mod

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        self.db.init_db()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_refactored_bot_handlers_have_no_raw_sql_or_cloud_sdk(self):
        forbidden = ("sqlite3", "paramiko", "alibabacloud_ecs20140526", "alibabacloud_swas_open20200601", "alibabacloud_cms20190101")
        for rel in (
            "bot/handlers/common.py",
            "bot/handlers/traffic.py",
            "bot/handlers/system.py",
            "bot/handlers/bbr.py",
            "bot/app.py",
        ):
            p = PROJECT_ROOT / rel
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], forbidden, f"Forbidden import {alias.name} in {rel}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotIn(node.module.split(".")[0], forbidden, f"Forbidden import {node.module} in {rel}")

    def test_historical_and_paid_callback_prefixes_within_64_bytes(self):
        from bot.callbacks import HISTORICAL_CALLBACK_PREFIXES, PAID_CONFIRM_PREFIXES, ensure_callback_len

        for group, prefixes in HISTORICAL_CALLBACK_PREFIXES.items():
            self.assertTrue(prefixes, f"Empty prefix group: {group}")
            for pfx in prefixes:
                self.assertEqual(ensure_callback_len(pfx), pfx)
        for pfx in PAID_CONFIRM_PREFIXES:
            self.assertEqual(ensure_callback_len(pfx), pfx)
        with self.assertRaises(ValueError):
            ensure_callback_len("x" * 65)

    def test_bot_app_builds_dispatcher_with_all_eight_routers(self):
        from bot.app import build_dispatcher

        dp = build_dispatcher(admin_id=999888777)
        self.assertEqual(len(dp.routers), 8)
        self.assertEqual(len(dp.message.middlewares), 1)
        self.assertEqual(len(dp.callback_query.middlewares), 1)

    def test_bot_traffic_handler_summary_with_mocked_service(self):
        from bot.handlers import traffic as bot_traffic

        with patch.object(bot_traffic, "fetch_server_total_traffic", return_value=12.5):
            report = asyncio.run(
                bot_traffic.generate_traffic_summary(
                    [{"instance_id": "i-1", "ip": "1.2.3.4", "region": "cn-hongkong", "reset_day": 15}]
                )
            )
        self.assertIn("1.2.3.4", report)
        self.assertIn("12.50 GB", report)

    def test_main_py_is_minimal_entrypoint(self):
        main_src = (PROJECT_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("from bot.app import build_dispatcher", main_src)
        self.assertLessEqual(len(main_src.splitlines()), 35)


if __name__ == "__main__":
    unittest.main()
