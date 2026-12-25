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


class TestBatch60SwasReinstallFixes(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "swas_reinstall.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "GlobalRoot#2026"

        from tests.test_batch3_core_fixes import _install_stubs
        _install_stubs()

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        self.db.init_db()
        sys.modules.pop("handlers.swas_action", None)
        self.swas_mod = importlib.import_module("handlers.swas_action")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_retryable_error_excludes_requestid_and_includes_conflict(self):
        # Permanent errors containing RequestId must NOT retry!
        self.assertFalse(
            self.swas_mod._is_retryable_reinstall_error(
                "Error: InvalidParameter.Password RequestId: ABCD-1234-5678"
            )
        )
        self.assertFalse(
            self.swas_mod._is_retryable_reinstall_error(
                "Error: Forbidden.RAM RequestId: 9999-8888"
            )
        )
        # Transient conflict errors MUST retry
        self.assertTrue(
            self.swas_mod._is_retryable_reinstall_error(
                "Error: InvalidOperation.Conflict - ECS task is conflicted"
            )
        )
        self.assertTrue(
            self.swas_mod._is_retryable_reinstall_error("实例正在处理其他任务")
        )

    def test_execute_action_uses_explicit_account_and_region_without_full_scan(self):
        sys.modules["alibabacloud_swas_open20200601.models"].RebootInstanceRequest = (
            lambda **kw: types.SimpleNamespace(**kw)
        )
        fake_client = types.SimpleNamespace(reboot_instance=lambda req: {"ok": True})

        with patch.object(self.swas_mod, "get_single_swas_sync", side_effect=AssertionError("Should not scan!")), \
             patch.object(self.swas_mod, "get_swas_client", return_value=fake_client) as mock_client:
            res = self.swas_mod._execute_swas_action_sync(
                "swas-001", "reboot", account_id=3, region_id="ap-southeast-1"
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["account_id"], 3)
        self.assertEqual(res["region"], "ap-southeast-1")
        mock_client.assert_called_once_with(3, "ap-southeast-1")

    def test_execute_with_retry_retries_conflict_then_succeeds(self):
        attempts = []

        def fake_exec(instance_id, action, password=None, image_id=None, account_id=None, region_id=None):
            attempts.append((account_id, region_id))
            if len(attempts) == 1:
                return {"success": False, "error": "InvalidOperation.Conflict"}
            return {"success": True, "account_id": account_id, "region": region_id}

        async def fast_sleep(_):
            return None

        with patch.object(self.swas_mod, "_execute_swas_action_sync", side_effect=fake_exec), \
             patch.object(self.swas_mod.asyncio, "sleep", side_effect=fast_sleep):
            res = asyncio.run(
                self.swas_mod.execute_with_retry(
                    "swas-001", "resetpw", password="pwd", account_id=2, region_id="cn-hongkong"
                )
            )
        self.assertTrue(res["success"])
        self.assertEqual(attempts, [(2, "cn-hongkong"), (2, "cn-hongkong")])

    def test_wait_swas_reboot_complete_requires_minimum_wait_and_3_running_checks(self):
        # Use a local fake time module on swas_mod so asyncio's own time.monotonic() stays untouched
        clock = [0.0]
        statuses = ["Running", "Starting", "Running", "Running", "Running"]
        idx = [0]

        def fake_status(*a):
            val = statuses[min(idx[0], len(statuses) - 1)]
            idx[0] += 1
            return val

        async def fast_sleep(sec):
            clock[0] += sec

        fake_time = types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda s: None)

        with patch.object(self.swas_mod, "time", fake_time), \
             patch.object(self.swas_mod, "_get_swas_status_sync", side_effect=fake_status), \
             patch.object(self.swas_mod.asyncio, "sleep", side_effect=fast_sleep):
            final = asyncio.run(
                self.swas_mod.wait_swas_reboot_complete(1, "cn-hongkong", "swas-001", timeout=60)
            )
        self.assertEqual(final, "Running")
        self.assertGreaterEqual(clock[0], 15.0)
        self.assertGreaterEqual(idx[0], 5)


if __name__ == "__main__":
    unittest.main()
