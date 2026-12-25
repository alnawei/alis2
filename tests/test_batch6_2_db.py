import ast
import importlib
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBatch62DbModule(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "legacy_upgrade.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "DbTestRoot#2026"
        from tests.test_batch1_security_config import _install_aiogram_and_deps_stubs
        _install_aiogram_and_deps_stubs()

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_incremental_migration_preserves_all_legacy_tables_and_rows(self):
        # Create an old-version database BEFORE running init_db()
        conn = sqlite3.connect(self.db_file)
        conn.execute("CREATE TABLE cloud_accounts (id INTEGER PRIMARY KEY AUTOINCREMENT, alias TEXT NOT NULL, access_key TEXT NOT NULL, access_secret TEXT NOT NULL, is_active INTEGER DEFAULT 1)")
        conn.execute("INSERT INTO cloud_accounts (id, alias, access_key, access_secret, is_active) VALUES (1, '旧生产主号', 'LTAI5tLegacyKey12345', 'LegacySecret12345678', 1)")
        conn.execute("CREATE TABLE ecs_business (instance_id TEXT PRIMARY KEY, account_id INTEGER DEFAULT 1, name TEXT, region_id TEXT, ip TEXT, reset_day INTEGER DEFAULT 1, traffic_limit_gb INTEGER DEFAULT 500, expire_time TEXT DEFAULT '', traffic_start_time TEXT DEFAULT '')")
        conn.execute("INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip, expire_time) VALUES ('i-legacy-1', 1, '老客户1', 'cn-hongkong', '1.1.1.1', '2027-01-15')")
        conn.execute("INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip) VALUES ('ssh_2_2_2_2', 1, '老SSH', 'cn-hongkong', '2.2.2.2')")
        conn.execute("CREATE TABLE xui_panels (instance_id TEXT PRIMARY KEY, ip TEXT NOT NULL, username TEXT NOT NULL, password TEXT NOT NULL, port INTEGER NOT NULL, base_path TEXT NOT NULL, scheme TEXT NOT NULL, installed INTEGER NOT NULL, version TEXT NOT NULL, xray_version TEXT NOT NULL)")
        conn.execute("INSERT INTO xui_panels VALUES ('i-legacy-1', '1.1.1.1', 'oldadmin', 'oldpass', 54321, '/', 'http', 1, 'v3.5.0', '26.6.27')")
        conn.commit()
        conn.close()

        # Run incremental migration
        self.db.init_db()

        # Verify all legacy rows survived intact and new columns/tables exist
        accounts = self.db.list_active_accounts()
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0]["alias"], "旧生产主号")

        servers = self.db.get_active_servers()
        by_id = {s["instance_id"]: s for s in servers}
        self.assertEqual(by_id["i-legacy-1"]["expire_time"], "2027-01-15")
        self.assertIn("ssh_2_2_2_2", by_id)

        panel = self.db.get_panel_record("i-legacy-1")
        self.assertEqual(panel["username"], "oldadmin")
        self.assertEqual(panel["password"], "oldpass")
        self.assertEqual(panel["panel_commit"], "")

        # Verify billing_orders works on upgraded DB
        order = self.db.create_billing_order("ecs_create", "ecs_create:1:cn-hongkong", account_id=1, region_id="cn-hongkong")
        self.assertEqual(order["status"], "PENDING_CONFIRM")

    def test_repositories_crud_and_zero_upward_imports(self):
        self.db.init_db()
        acc_id = self.db.add_cloud_account("测试账号", "LTAI5tTestKey999999", "TestSecret99999999")
        self.assertEqual(self.db.get_account_credentials(acc_id), ("LTAI5tTestKey999999", "TestSecret99999999"))

        self.db.add_template(acc_id, "cn-hongkong", "中国香港", "lt-hk-001")
        self.assertEqual(self.db.get_template_id(acc_id, "cn-hongkong"), "lt-hk-001")

        self.db.add_custom_server("ssh_4_4_4_4", "4.4.4.4", "CustomPwd#888")
        self.assertEqual(self.db.get_custom_server_password("ssh_4_4_4_4"), "CustomPwd#888")

        # Verify db/ has zero upward imports to integrations/services/bot/handlers/main
        forbidden = ("integrations", "services", "bot", "handlers", "main", "scripts")
        for py in (PROJECT_ROOT / "db").rglob("*.py"):
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], forbidden, f"Upward import in {py}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotIn(node.module.split(".")[0], forbidden, f"Upward import in {py}")


if __name__ == "__main__":
    unittest.main()
