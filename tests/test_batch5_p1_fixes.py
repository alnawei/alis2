import asyncio
import importlib
import io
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


class TestBatch5P1Fixes(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "batch5_test.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "GlobalRoot#2026"
        os.environ["XUI_DEFAULT_PASSWORD"] = "StrongPanel#2026"

        from tests.test_batch3_core_fixes import _install_stubs
        _install_stubs()

        if "psutil" not in sys.modules:
            ps_mod = types.ModuleType("psutil")
            ps_mod.cpu_percent = lambda *a, **k: 12.5
            ps_mod.virtual_memory = lambda: types.SimpleNamespace(percent=40.0, used=1024**3, total=2 * 1024**3)
            sys.modules["psutil"] = ps_mod

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        self.db.init_db()

        for mod in ("sync_assets", "init_regions", "clean", "handlers.system", "handlers.server", "handlers.swas_action", "handlers.node_actions.panel_action"):
            sys.modules.pop(mod, None)

        self.sync_mod = importlib.import_module("sync_assets")
        self.clean_mod = importlib.import_module("clean")
        self.system_mod = importlib.import_module("handlers.system")
        self.server_mod = importlib.import_module("handlers.server")
        self.swas_mod = importlib.import_module("handlers.swas_action")
        self.panel_mod = importlib.import_module("handlers.node_actions.panel_action")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_sync_assets_paginates_150_ecs_and_preserves_swas_and_ssh(self):
        with self.db.db_session() as conn:
            conn.execute(
                "INSERT INTO cloud_accounts (id, alias, access_key, access_secret, is_active) VALUES (1, '主账号', 'LTAI5tValidKey123456', 'ValidSecret123456789', 1)"
            )
            # Pre-existing ghost ECS, SWAS record, and custom SSH record in cn-hongkong
            conn.execute(
                "INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip, instance_type) VALUES ('i-ghost-old', 1, 'old', 'cn-hongkong', '1.1.1.1', 'ecs')"
            )
            conn.execute(
                "INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip, instance_type) VALUES ('swas-keep-01', 1, 'swas', 'cn-hongkong', '2.2.2.2', 'swas')"
            )
            conn.execute(
                "INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip, instance_type) VALUES ('ssh_3_3_3_3', 1, 'ssh', 'cn-hongkong', '3.3.3.3', 'ssh')"
            )

        def _make_inst(idx):
            return types.SimpleNamespace(
                instance_id=f"i-live-{idx:03d}",
                instance_name=f"node-{idx}",
                status="Running",
                public_ip_address=types.SimpleNamespace(ip_address=[f"10.0.0.{idx % 250 + 1}"]),
                eip_address=None,
                creation_time="2026-08-15T02:00:00Z",
            )

        page1 = [_make_inst(i) for i in range(100)]
        page2 = [_make_inst(i) for i in range(100, 150)]

        class FakeClient:
            def __init__(self, region):
                self.region = region

            def describe_instances(self, req):
                if self.region != "cn-hongkong":
                    return types.SimpleNamespace(body=types.SimpleNamespace(instances=types.SimpleNamespace(instance=[]), next_token=None))
                if getattr(req, "next_token", None) == "tok_page_2":
                    return types.SimpleNamespace(body=types.SimpleNamespace(instances=types.SimpleNamespace(instance=page2), next_token=None))
                return types.SimpleNamespace(body=types.SimpleNamespace(instances=types.SimpleNamespace(instance=page1), next_token="tok_page_2"))

        sys.modules["alibabacloud_ecs20140526.models"].DescribeInstancesRequest = lambda **kw: types.SimpleNamespace(**kw)

        orig_stdout = sys.stdout
        with patch.object(self.sync_mod, "TARGET_REGIONS", ["cn-hongkong"]), \
             patch.object(self.sync_mod, "create_client", side_effect=lambda r, ak, sk: FakeClient(r)):
            log_text = self.sync_mod.sync_all_accounts(return_log=True)

        self.assertIs(sys.stdout, orig_stdout)
        self.assertIn("清理已释放的幽灵 ECS: i-ghost-old", log_text)
        self.assertIn("运行中: 150 台", log_text)

        conn = sqlite3.connect(self.db_file)
        ids = {r[0] for r in conn.execute("SELECT instance_id FROM ecs_business").fetchall()}
        conn.close()
        self.assertNotIn("i-ghost-old", ids)
        self.assertIn("swas-keep-01", ids)
        self.assertIn("ssh_3_3_3_3", ids)
        self.assertIn("i-live-000", ids)
        self.assertIn("i-live-149", ids)
        self.assertEqual(len(ids), 152)  # 150 ECS + 1 SWAS + 1 SSH

    def test_clean_py_commits_before_vacuum_without_transaction_error(self):
        with self.db.db_session() as conn:
            conn.execute("INSERT INTO ecs_business (instance_id, name) VALUES ('i-to-clean', 'x')")

        with patch("builtins.input", return_value="YES"):
            self.clean_mod.clean_ghost_instances()

        conn = sqlite3.connect(self.db_file)
        cnt = conn.execute("SELECT COUNT(*) FROM ecs_business").fetchone()[0]
        conn.close()
        self.assertEqual(cnt, 0)

    def test_system_menu_back_button_fixed_from_sys_main_to_back_to_sys(self):
        kb = self.system_mod.get_sys_region_main_menu()
        cbs = [b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertNotIn("sys_main", cbs)
        self.assertIn("back_to_sys", cbs)

    def test_server_get_single_instance_hits_db_hint_first_o1(self):
        with self.db.db_session() as conn:
            conn.execute(
                "INSERT INTO cloud_accounts (id, alias, access_key, access_secret, is_active) VALUES (2, '日本号', 'LTAI5tValidKey222222', 'ValidSecret222222222', 1)"
            )
            conn.execute(
                "INSERT INTO ecs_business (instance_id, account_id, region_id, ip) VALUES ('i-jp-999', 2, 'ap-northeast-1', '5.5.5.5')"
            )

        queried_pairs = []

        class FakeEcsClient:
            def __init__(self, acc, reg):
                self.acc = acc
                self.reg = reg

            def describe_instances(self, req):
                queried_pairs.append((self.acc, self.reg))
                inst = types.SimpleNamespace(
                    instance_id="i-jp-999",
                    status="Running",
                    public_ip_address=types.SimpleNamespace(ip_address=["5.5.5.5"]),
                    creation_time="2026-08-01T00:00:00Z",
                )
                return types.SimpleNamespace(body=types.SimpleNamespace(instances=types.SimpleNamespace(instance=[inst])))

        sys.modules["alibabacloud_ecs20140526.models"].DescribeInstancesRequest = lambda **kw: types.SimpleNamespace(**kw)
        with patch.object(self.server_mod, "get_dynamic_ecs_client", side_effect=lambda a, r: FakeEcsClient(a, r)):
            res = self.server_mod.get_single_instance_sync("i-jp-999")

        self.assertIsNotNone(res)
        self.assertEqual(queried_pairs, [(2, "ap-northeast-1")])  # O(1) exact hit!

    def test_swas_navigate_menus_returns_to_region_from_waiting_for_plan(self):
        class FakeMsg:
            def __init__(self):
                self.markups = []

            async def edit_reply_markup(self, reply_markup=None):
                self.markups.append(reply_markup)

        class FakeCB:
            def __init__(self, data):
                self.data = data
                self.message = FakeMsg()
                self.answered = 0

            async def answer(self):
                self.answered += 1

        class FakeState:
            def __init__(self):
                self.state = self.swas_mod.SwasFSM.waiting_for_plan if hasattr(self, "swas_mod") else None

            async def set_state(self, st):
                self.state = st

        st = FakeState()
        st.state = self.swas_mod.SwasFSM.waiting_for_plan
        cb = FakeCB("swas_menu_main")
        asyncio.run(self.swas_mod.swas_navigate_menus(cb, st))
        self.assertEqual(st.state, self.swas_mod.SwasFSM.waiting_for_region)
        self.assertEqual(cb.answered, 1)
        self.assertEqual(len(cb.message.markups), 1)

    def test_panel_choose_free_port_avoids_occupied_ports(self):
        class FakeClient:
            async def request_json(self, method, path):
                return {"obj": [{"port": 25000}, {"port": 30000}]}

        with patch.object(self.panel_mod.secrets, "randbelow", side_effect=[15000, 20000, 25555]):
            # 15000+10000=25000 (occupied), 20000+10000=30000 (occupied), 25555+10000=35555 (free)
            port = asyncio.run(self.panel_mod.choose_free_port(FakeClient()))
        self.assertEqual(port, 35555)


if __name__ == "__main__":
    unittest.main()
