import ast
import importlib
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBatch64ServicesModule(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "services_test.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "SvcRoot#2026"
        os.environ["XUI_DEFAULT_PASSWORD"] = "SvcPanel#2026"

        from tests.test_batch3_core_fixes import _install_stubs
        _install_stubs()
        import types
        if "psutil" not in sys.modules:
            ps_mod = types.ModuleType("psutil")
            ps_mod.cpu_percent = lambda *a, **k: 10.0
            ps_mod.virtual_memory = lambda: types.SimpleNamespace(percent=50.0, used=1024**3, total=2 * 1024**3)
            sys.modules["psutil"] = ps_mod

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        self.db.init_db()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_services_have_zero_telegram_or_upward_imports(self):
        forbidden = ("aiogram", "bot", "handlers", "main", "scripts")
        for py in (PROJECT_ROOT / "services").glob("*.py"):
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], forbidden, f"Forbidden import {alias.name} in {py}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotIn(node.module.split(".")[0], forbidden, f"Forbidden import {node.module} in {py}")

    def test_billing_service_cycle_and_paid_order_guard(self):
        from services import billing_service

        nxt = billing_service.compute_next_cycle_expire_date(15, now=datetime(2026, 12, 20))
        self.assertEqual(nxt, "2027-01-15")

        ord1, blk = billing_service.create_paid_order("ecs_create", "ecs_create:1:cn-hongkong", account_id=1, region_id="cn-hongkong")
        self.assertIsNotNone(ord1)
        self.assertIsNone(blk)

        ok, _, _ = billing_service.claim_order(ord1["order_id"])
        self.assertTrue(ok)
        billing_service.finalize_order(ord1["order_id"], "UNKNOWN", error_msg="Timeout")

        ord2, blk2 = billing_service.create_paid_order("ecs_create", "ecs_create:1:cn-hongkong", account_id=1, region_id="cn-hongkong")
        self.assertIsNone(ord2)
        self.assertEqual(blk2["order_id"], ord1["order_id"])

    def test_system_service_hot_backup_and_password(self):
        from services import system_service

        system_service.update_global_root_password("NewFixedRoot#2026")
        self.assertEqual(system_service.get_global_root_password(), "NewFixedRoot#2026")

        dst = os.path.join(self._tmpdir.name, "hot_backup.db")
        self.assertTrue(system_service.create_sqlite_hot_backup(dst))
        self.assertTrue(os.path.exists(dst))

    def test_panel_service_fixed_credentials_and_install_cmd(self):
        from services import panel_service

        cmd = panel_service.build_install_command()
        self.assertIn("SvcPanel#2026", cmd)
        self.assertIn("v3.5.0", cmd)

    def test_swas_and_bbr_and_traffic_services_mocked(self):
        import types
        from services import bbr_service, swas_service, traffic_service

        self.assertFalse(swas_service.is_retryable_reinstall_error("AuthFailure RequestId: 123"))
        self.assertTrue(swas_service.is_retryable_reinstall_error("InvalidOperation.Conflict"))

        self.assertEqual(traffic_service.format_traffic_unit(0.5), "512.00 MB")
        self.assertEqual(traffic_service.format_traffic_unit(12.34), "12.34 GB")

        with patch("services.bbr_service.resolve_ssh_target", return_value=types.SimpleNamespace(ip="1.2.3.4")), \
             patch("services.bbr_service.ssh_exec_sync", return_value=(0, "net.ipv4.tcp_congestion_control = bbr\nnet.core.default_qdisc = cake\n", "")):
            self.assertEqual(bbr_service.check_bbr_status_sync("i-test", "1.2.3.4"), "cake")


if __name__ == "__main__":
    unittest.main()
