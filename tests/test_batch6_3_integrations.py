import ast
import importlib
import json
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


class TestBatch63IntegrationsModule(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "integrations_test.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "IntegRoot#2026"

        from tests.test_batch3_core_fixes import _install_stubs
        _install_stubs()

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        self.db.init_db()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_client_factory_cleans_keys_and_fetches_account(self):
        from integrations.aliyun.client_factory import clean_key, get_account_ecs_client

        self.assertEqual(clean_key(" LTAI5tAbc\n中文123 "), "LTAI5tAbc123")
        acc_id = self.db.add_cloud_account("测试号", "LTAI5tKey12345678", "SecretVal12345678")

        created = []
        with patch.object(sys.modules["alibabacloud_ecs20140526.client"], "Client", side_effect=lambda cfg: created.append(cfg) or cfg):
            res = get_account_ecs_client(acc_id, "ap-northeast-1")
        self.assertEqual(res.endpoint, "ecs.ap-northeast-1.aliyuncs.com")
        self.assertEqual(res.access_key_id, "LTAI5tKey12345678")

    def test_cms_gateway_paginates_next_token(self):
        from integrations.aliyun import cms_gateway

        acc_id = self.db.add_cloud_account("CMS号", "LTAI5tCmsKey12345", "CmsSecret12345678")
        with self.db.db_session() as conn:
            conn.execute(
                "INSERT INTO ecs_business (instance_id, account_id, region_id, ip) VALUES ('i-cms-1', ?, 'cn-hongkong', '1.1.1.1')",
                (acc_id,),
            )

        sys.modules["alibabacloud_cms20190101.models"].DescribeMetricListRequest = lambda **kw: types.SimpleNamespace(**kw)
        gib = 1024 ** 3

        class FakeCms:
            def describe_metric_list(self, req):
                if getattr(req, "next_token", None) == "p2":
                    return types.SimpleNamespace(body=types.SimpleNamespace(datapoints=json.dumps([{"Sum": 2 * gib}]), next_token=None))
                return types.SimpleNamespace(body=types.SimpleNamespace(datapoints=json.dumps([{"Sum": 1 * gib}]), next_token="p2"))

        with patch.object(cms_gateway, "create_cms_client", return_value=FakeCms()):
            gb = cms_gateway.fetch_ecs_traffic_gb("i-cms-1", "2026-12-01 00:00:00")
        self.assertEqual(gb, 3.0)

    def test_xui_client_context_manager_closes_session(self):
        from integrations.xui.xui_client import XUIClient

        with XUIClient("1.2.3.4", "u", "p", 54321, "/base") as cli:
            self.assertEqual(cli.base_url, "http://1.2.3.4:54321/base")
            self.assertFalse(cli.session.closed)
        self.assertTrue(cli.session.closed)

    def test_integrations_has_zero_upward_imports(self):
        forbidden = ("services", "bot", "handlers", "main", "scripts")
        for py in (PROJECT_ROOT / "integrations").rglob("*.py"):
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], forbidden, f"Upward import in {py}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotIn(node.module.split(".")[0], forbidden, f"Upward import in {py}")


if __name__ == "__main__":
    unittest.main()
