import asyncio
import importlib
import json
import os
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class _FakeMsg:
    def __init__(self, fail_on_edit_calls: set[int] | None = None):
        self.edits: list[tuple[str, object]] = []
        self.answers: list[tuple[str, object]] = []
        self.edit_count = 0
        self.fail_on_edit_calls = fail_on_edit_calls or set()
        self.chat = types.SimpleNamespace(id=999888777)

    async def edit_text(self, text, reply_markup=None, parse_mode=None):
        self.edit_count += 1
        if self.edit_count in self.fail_on_edit_calls:
            raise ConnectionError("Telegram client disconnected mid-edit")
        self.edits.append((text, reply_markup))
        return self

    async def answer(self, text, reply_markup=None, parse_mode=None):
        self.answers.append((text, reply_markup))
        return self

    async def delete(self):
        return True


class _FakeCB:
    def __init__(self, data: str, user_id: int = 999888777, msg: _FakeMsg | None = None):
        self.data = data
        self.from_user = types.SimpleNamespace(id=user_id)
        self.message = msg or _FakeMsg()
        self.answered: list[tuple[object, bool]] = []

    async def answer(self, text=None, show_alert=False):
        self.answered.append((text, show_alert))


class TestBatch7QASuite(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "qa_batch7.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:QA_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "QaFixedRoot#2026"
        os.environ["XUI_DEFAULT_PASSWORD"] = "QaFixedPanel#2026"
        os.environ["XUI_PORT"] = "54321"
        os.environ["XUI_BASE_PATH"] = "/qa"

        from tests.test_batch3_core_fixes import _install_stubs
        _install_stubs()

        if "psutil" not in sys.modules:
            ps_mod = types.ModuleType("psutil")
            ps_mod.cpu_percent = lambda *a, **k: 15.0
            ps_mod.virtual_memory = lambda: types.SimpleNamespace(percent=45.0, used=1024**3, total=4 * 1024**3)
            sys.modules["psutil"] = ps_mod

        ecs_models = sys.modules["alibabacloud_ecs20140526.models"]
        for cls_name in (
            "DescribeInstancesRequest",
            "RunInstancesRequest",
            "RenewInstanceRequest",
            "StopInstanceRequest",
            "StartInstanceRequest",
            "ReplaceSystemDiskRequest",
            "ModifyInstanceNetworkSpecRequest",
            "ModifyInstanceChargeTypeRequest",
            "DeleteInstanceRequest",
        ):
            setattr(ecs_models, cls_name, lambda **kw: types.SimpleNamespace(**kw))

        swas_models = sys.modules["alibabacloud_swas_open20200601.models"]
        for cls_name in (
            "ListInstancesRequest",
            "ListPlansRequest",
            "ListImagesRequest",
            "CreateInstancesRequest",
            "CreateFirewallRuleRequest",
            "ResetSystemRequest",
            "StartInstanceRequest",
            "StopInstanceRequest",
            "RebootInstanceRequest",
            "UpdateInstanceAttributeRequest",
        ):
            setattr(swas_models, cls_name, lambda **kw: types.SimpleNamespace(**kw))

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        self.db.init_db()

        for mod in (
            "handlers.server",
            "handlers.swas_action",
            "handlers.node",
            "handlers.node_actions.panel_action",
            "bot.handlers.system",
            "bot.handlers.traffic",
            "bot.handlers.bbr",
        ):
            sys.modules.pop(mod, None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    # =========================================================================
    # STEP 4: DATABASE DURABILITY, INDEXES, LEAKS, RESTARTS, BACKUP/RESTORE
    # =========================================================================
    def test_step4_db_schema_indexes_crud_transactions_restarts_and_backup(self):
        from db.repositories import (
            account_repo,
            config_repo,
            custom_server_repo,
            instance_repo,
            order_repo,
            panel_repo,
            template_repo,
        )
        from services import system_service

        # 1. Verify all 8 tables & key indexes exist
        conn = sqlite3.connect(self.db_file)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        conn.close()
        for t in (
            "cloud_accounts",
            "ecs_business",
            "custom_servers",
            "launch_templates",
            "account_assets",
            "xui_panels",
            "sys_config",
            "billing_orders",
        ):
            self.assertIn(t, tables)
        self.assertIn("idx_ecs_business_acc_region", indexes)
        self.assertIn("idx_billing_orders_dedup_status", indexes)

        # 2. Populate all 7 core tables via repositories
        acc_id = account_repo.add_cloud_account("QA主号", "LTAI5tQaKey1234567", "QaSecret1234567890")
        self.assertIsNotNone(acc_id)
        with self.db.db_session() as c:
            c.execute(
                "INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip, reset_day, expire_time, instance_type) "
                "VALUES ('i-qa-01', ?, 'qa-hk', 'cn-hongkong', '1.2.3.4', 15, '2027-01-15', 'ecs')",
                (acc_id,),
            )
        custom_server_repo.add_custom_server("ssh_5_6_7_8", "5.6.7.8", "CustomSsh#99")
        self.assertEqual(custom_server_repo.get_custom_server_password("ssh_5_6_7_8"), "CustomSsh#99")
        template_repo.add_template(acc_id, "cn-hongkong", "中国香港", "lt-qa12345")
        panel_repo.save_panel_record(
            "i-qa-01", "1.2.3.4", username="old_u", password="old_password_999", port=2053, base_path="/legacy", scheme="https"
        )
        config_repo.set_global_root_password("PersistedRoot#2026")
        ord_rec = order_repo.create_billing_order("ecs_create", "ecs_create:1:cn-hongkong", account_id=acc_id, region_id="cn-hongkong")

        # 3. Verify transaction rollback atomicity
        with self.assertRaises(RuntimeError):
            with self.db.db_session() as c:
                c.execute("INSERT INTO sys_config (key, value) VALUES ('rollback_test', 'should_not_exist')")
                raise RuntimeError("force rollback")
        self.assertEqual(config_repo.get_sys_config("rollback_test"), "")

        # 4. Verify connection close hygiene (opened == closed across repository operations)
        opened, closed = [], []
        orig_conn = self.db.get_connection

        class TrackedConn:
            def __init__(self, inner):
                self._inner = inner
                opened.append(self)

            def __getattr__(self, item):
                return getattr(self._inner, item)

            def close(self):
                closed.append(self)
                return self._inner.close()

        with patch("db.connection.get_connection", side_effect=lambda: TrackedConn(orig_conn())), \
             patch.object(self.db, "get_connection", side_effect=lambda: TrackedConn(orig_conn())):
            account_repo.list_active_accounts()
            instance_repo.get_active_servers()
            template_repo.get_all_templates()
            panel_repo.get_panel_record("i-qa-01")
            config_repo.get_global_root_password()
            order_repo.get_billing_order(ord_rec["order_id"])
        self.assertEqual(len(opened), len(closed))

        # 5. Consecutive restarts (5x reload + init_db) must lose ZERO rows across all 7 tables
        for _ in range(5):
            self.db = importlib.reload(self.db)
            self.db.init_db()

        self.assertEqual(len(account_repo.list_active_accounts()), 1)
        self.assertIsNotNone(instance_repo.get_business_data("i-qa-01"))
        self.assertEqual(custom_server_repo.get_custom_server_password("ssh_5_6_7_8"), "CustomSsh#99")
        self.assertEqual(template_repo.get_template_id(acc_id, "cn-hongkong"), "lt-qa12345")
        rec = panel_repo.get_panel_record("i-qa-01")
        self.assertEqual(rec["username"], "old_u")
        self.assertEqual(rec["password"], "old_password_999")
        self.assertEqual(config_repo.get_global_root_password(), "PersistedRoot#2026")
        self.assertIsNotNone(order_repo.get_billing_order(ord_rec["order_id"]))

        # 6. Hot backup & restore check
        backup_path = os.path.join(self._tmpdir.name, "qa_backup.db")
        self.assertTrue(system_service.create_sqlite_hot_backup(backup_path))
        bconn = sqlite3.connect(backup_path)
        for tbl in (
            "cloud_accounts",
            "ecs_business",
            "custom_servers",
            "launch_templates",
            "xui_panels",
            "sys_config",
            "billing_orders",
        ):
            cnt = bconn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            self.assertGreaterEqual(cnt, 1, f"Backup missing data in {tbl}")
        bconn.close()

    # =========================================================================
    # STEP 5: PAID SAFETY — 10 CONCURRENT THREADS, DISCONNECT, RESTART
    # =========================================================================
    def test_step5_10_concurrent_threads_confirm_same_order_exactly_once(self):
        ord_rec = self.db.create_billing_order(
            "ecs_create", "ecs_create:1:cn-hongkong", account_id=1, region_id="cn-hongkong"
        )
        barrier = threading.Barrier(10)
        results: list[bool] = []
        lock = threading.Lock()

        def _worker():
            barrier.wait()
            ok, _, _ = self.db.claim_billing_order_for_submit(ord_rec["order_id"])
            with lock:
                results.append(ok)

        threads = [threading.Thread(target=_worker) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(results), 10)
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 9)

    def test_step5_paid_order_client_disconnect_after_cloud_success_keeps_success_and_blocks_restart_replay(self):
        server_mod = importlib.import_module("handlers.server")
        with self.db.db_session() as conn:
            conn.execute(
                "INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip, reset_day, expire_time) "
                "VALUES ('i-renew-qa', 1, 'qa', 'cn-hongkong', '1.2.3.4', 10, '2026-12-10')"
            )

        # Step 1: Request renew confirm
        cb_ask = _FakeCB("action_renew_ali_i-renew-qa")
        asyncio.run(server_mod.execute_renew_ali(cb_ask))
        order_id = cb_ask.message.edits[0][1].inline_keyboard[0][0].callback_data.split(":", 1)[1]

        # Step 2: Confirm renew where cloud API SUCCEEDS, but 2nd edit_text throws ConnectionError (client disconnected!)
        cloud_calls = []

        def fake_renew(inst_id, client_token=None):
            cloud_calls.append((inst_id, client_token))
            return {"request_id": "REQ-SUCCESS-999", "cloud_order_id": "ORD-ALI-999"}

        disconnect_msg = _FakeMsg(fail_on_edit_calls={2})
        cb_cf = _FakeCB(f"pay_cf:{order_id}", msg=disconnect_msg)
        with patch.object(server_mod, "_renew_aliyun_instance", side_effect=fake_renew):
            try:
                asyncio.run(server_mod.process_confirm_billing_order(cb_cf))
            except ConnectionError:
                pass

        self.assertEqual(len(cloud_calls), 1)
        # CRITICAL ASSERTION: Order MUST stay SUCCESS in DB — MUST NOT be overwritten to FAILED/UNKNOWN!
        saved = self.db.get_billing_order(order_id)
        self.assertEqual(saved["status"], "SUCCESS")
        self.assertEqual(saved["cloud_request_id"], "REQ-SUCCESS-999")

        # Step 3: Simulate Bot Restart (reload db + server_mod) and replay old confirm callback
        self.db = importlib.reload(self.db)
        server_mod = importlib.reload(server_mod)
        cb_replay = _FakeCB(f"pay_cf:{order_id}")
        with patch.object(server_mod, "_renew_aliyun_instance", side_effect=fake_renew):
            asyncio.run(server_mod.process_confirm_billing_order(cb_replay))

        # Still strictly 1 cloud call total!
        self.assertEqual(len(cloud_calls), 1)
        self.assertTrue(any("SUCCESS" in str(a[0]) for a in cb_replay.answered))

    def test_step5_explicit_failure_allows_safe_retry_but_unknown_blocks_new_order(self):
        # Explicit failure -> FAILED -> new order allowed
        o1 = self.db.create_billing_order("ecs_renew_ali", "ecs_renew:i-fail-1", instance_id="i-fail-1")
        ok, _, _ = self.db.claim_billing_order_for_submit(o1["order_id"])
        self.assertTrue(ok)
        self.db.finalize_billing_order(o1["order_id"], "FAILED", error_msg="InsufficientBalance")
        self.assertIsNone(self.db.find_blocking_order("ecs_renew:i-fail-1"))

        # Timeout -> UNKNOWN -> new order BLOCKED
        o2 = self.db.create_billing_order("ecs_renew_ali", "ecs_renew:i-fail-1", instance_id="i-fail-1")
        ok2, _, _ = self.db.claim_billing_order_for_submit(o2["order_id"])
        self.assertTrue(ok2)
        self.db.finalize_billing_order(o2["order_id"], "UNKNOWN", error_msg="ReadTimeout")
        blk = self.db.find_blocking_order("ecs_renew:i-fail-1")
        self.assertIsNotNone(blk)
        self.assertEqual(blk["order_id"], o2["order_id"])

        # Attempting to claim a 3rd order with same dedup_key is atomically rejected
        o3 = self.db.create_billing_order("ecs_renew_ali", "ecs_renew:i-fail-1", instance_id="i-fail-1")
        ok3, _, reason = self.db.claim_billing_order_for_submit(o3["order_id"])
        self.assertFalse(ok3)
        self.assertIn("UNKNOWN", reason)

    # =========================================================================
    # STEP 6: TELEGRAM CALLBACKS, <=64B SWAS SETUP, ANSWER HYGIENE
    # =========================================================================
    def test_step6_swas_node_setup_callback_stays_under_64_bytes_for_long_ids(self):
        node_mod = importlib.import_module("handlers.node")
        with self.db.db_session() as conn:
            conn.execute(
                "INSERT INTO cloud_accounts (id, alias, access_key, access_secret, is_active) "
                "VALUES (12345, '大号', 'LTAI5tKey1234567890', 'Secret123456789012', 1)"
            )
        long_swas_id = "a1b2c3d4e5f60718293a4b5c6d7e8f90"  # 32 chars
        cb = _FakeCB("node_expand_swas:12345")
        with patch.object(
            node_mod,
            "fetch_all_swas_concurrently",
            return_value=[{"id": long_swas_id, "ip": "255.255.255.255", "status": "Running", "region": "cn-hongkong"}],
        ):
            asyncio.run(node_mod.expand_swas_nodes(cb))

        kb = cb.message.edits[0][1]
        for row in kb.inline_keyboard:
            for btn in row:
                self.assertLessEqual(
                    len(btn.callback_data.encode("utf-8")),
                    64,
                    f"Callback exceeds 64B: {btn.callback_data}",
                )

    def test_step6_ecs_action_callbacks_always_answer_promptly(self):
        server_mod = importlib.import_module("handlers.server")
        fake_inst = {"id": "i-act-1", "account_id": 1, "region": "cn-hongkong", "status": "Running", "ip": "1.2.3.4"}

        class FakeClient:
            def stop_instance(self, req): return None
            def start_instance(self, req): return None
            def modify_instance_network_spec(self, req): return None

        with patch.object(server_mod, "get_single_instance_sync", return_value=fake_inst), \
             patch.object(server_mod, "get_dynamic_ecs_client", return_value=FakeClient()):
            cb_stop = _FakeCB("power_stop_i-act-1")
            asyncio.run(server_mod.execute_power_stop(cb_stop))
            self.assertGreaterEqual(len(cb_stop.answered), 1, "execute_power_stop must call callback.answer()")

            cb_start = _FakeCB("power_start_i-act-1")
            asyncio.run(server_mod.execute_power_start(cb_start))
            self.assertGreaterEqual(len(cb_start.answered), 1, "execute_power_start must call callback.answer()")

            cb_bw = _FakeCB("action_bw_i-act-1_100")
            asyncio.run(server_mod.execute_set_bandwidth_fixed(cb_bw))
            self.assertGreaterEqual(len(cb_bw.answered), 1, "execute_set_bandwidth_fixed must call callback.answer()")

        with self.db.db_session() as conn:
            conn.execute(
                "INSERT INTO ecs_business (instance_id, account_id, name, region_id, ip, reset_day) "
                "VALUES ('i-act-1', 1, 'qa', 'cn-hongkong', '1.2.3.4', 15)"
            )
        cb_client = _FakeCB("action_renew_client_i-act-1")
        asyncio.run(server_mod.execute_renew_client(cb_client))
        self.assertGreaterEqual(len(cb_client.answered), 1, "execute_renew_client must call callback.answer()")

    # =========================================================================
    # STEP 7: THIRD-PARTY MOCK QA — ECS, SWAS, SSH, 3X-UI
    # =========================================================================
    def test_step7_ecs_service_full_lifecycle_mocked(self):
        from services import ecs_service

        calls = []

        def fake_run(acc, reg, tpl, pwd, client_token=None):
            calls.append(("run", client_token, pwd))
            return types.SimpleNamespace(
                body=types.SimpleNamespace(
                    request_id="REQ-ECS-1",
                    order_id="ORD-ECS-1",
                    instance_id_sets=types.SimpleNamespace(instance_id_set=["i-new-100"]),
                )
            )

        inst_running = types.SimpleNamespace(
            instance_id="i-new-100",
            status="Running",
            public_ip_address=types.SimpleNamespace(ip_address=["9.9.9.9"]),
            creation_time="2026-12-25T00:00:00Z",
            image_id="debian_12",
        )
        inst_stopped = types.SimpleNamespace(
            instance_id="i-new-100",
            status="Stopped",
            public_ip_address=types.SimpleNamespace(ip_address=["9.9.9.9"]),
            creation_time="2026-12-25T00:00:00Z",
            image_id="debian_12",
        )

        with patch("services.ecs_service.time.sleep", return_value=None), \
             patch("services.ecs_service.ecs_gateway.run_instance", side_effect=fake_run), \
             patch("services.ecs_service.ecs_gateway.describe_single_instance", return_value=inst_running), \
             patch("services.ecs_service.ecs_gateway.renew_instance", return_value=types.SimpleNamespace(body=types.SimpleNamespace(request_id="REQ-R1", order_id="ORD-R1"))), \
             patch("services.ecs_service.ecs_gateway.stop_instance", side_effect=lambda *a, **k: calls.append(("stop", a))), \
             patch("services.ecs_service.ecs_gateway.start_instance", side_effect=lambda *a, **k: calls.append(("start", a))), \
             patch("services.ecs_service.ecs_gateway.replace_system_disk", side_effect=lambda *a, **k: calls.append(("reinstall", a))), \
             patch("services.ecs_service.ecs_gateway.convert_to_postpaid", side_effect=lambda *a, **k: calls.append(("postpaid", a))), \
             patch("services.ecs_service.ecs_gateway.delete_instance", side_effect=lambda *a, **k: calls.append(("delete", a))):
            created = ecs_service.create_ecs_instance(1, "cn-hongkong", "lt-1", "tok-abc")
            self.assertTrue(created["success"])
            self.assertEqual(created["instance_id"], "i-new-100")

            renewed = ecs_service.renew_ecs_aliyun("i-new-100", "tok-renew")
            self.assertEqual(renewed["request_id"], "REQ-R1")

            ecs_service.stop_ecs("i-new-100")
            ecs_service.start_ecs("i-new-100")

            with patch("services.ecs_service.ecs_gateway.describe_single_instance", side_effect=[inst_running, inst_stopped]):
                ecs_service.reinstall_ecs("i-new-100", timeout=20)

            ecs_service.release_ecs("i-new-100")

        op_names = [c[0] for c in calls]
        for expected in ("run", "stop", "start", "reinstall", "postpaid", "delete"):
            self.assertIn(expected, op_names)

    def test_step7_ssh_client_normal_auth_fallback_failure_timeout_and_close(self):
        from integrations.ssh import ssh_client

        class FakeAuthExc(Exception):
            pass

        sys.modules["paramiko"].AuthenticationException = FakeAuthExc
        closed_count = 0
        tried_pwds = []

        class MockSSH:
            def __init__(self):
                self._closed = False

            def set_missing_host_key_policy(self, p):
                pass

            def connect(self, hostname, port, username, password, **kw):
                tried_pwds.append(password)
                if password == "WrongCustomPwd":
                    raise FakeAuthExc("bad password")
                if hostname == "10.0.0.2":
                    raise TimeoutError("connect timed out")

            def exec_command(self, cmd, timeout=None):
                if cmd == "fail_cmd":
                    out_s = types.SimpleNamespace(read=lambda: b"", channel=types.SimpleNamespace(recv_exit_status=lambda: 127))
                    err_s = types.SimpleNamespace(read=lambda: b"not found")
                    return None, out_s, err_s
                if cmd == "timeout_cmd":
                    raise TimeoutError("exec timeout")
                out_s = types.SimpleNamespace(read=lambda: b"ok-output", channel=types.SimpleNamespace(recv_exit_status=lambda: 0))
                err_s = types.SimpleNamespace(read=lambda: b"")
                return None, out_s, err_s

            def close(self):
                nonlocal closed_count
                if not self._closed:
                    self._closed = True
                    closed_count += 1

        with patch.object(ssh_client.paramiko, "SSHClient", MockSSH):
            # 1. Custom password fails -> falls back to global fixed Root password -> succeeds & closes both clients
            target = ssh_client.SSHTarget("ssh_1_2_3_4", "1.2.3.4", "root", "WrongCustomPwd")
            code, out, err = ssh_client.ssh_exec_sync(target, "echo hi")
            self.assertEqual(code, 0)
            self.assertEqual(out, "ok-output")
            self.assertEqual(tried_pwds, ["WrongCustomPwd", "QaFixedRoot#2026"])

            # 2. Non-zero exit command
            code2, _, err2 = ssh_client.ssh_exec_sync(target, "fail_cmd")
            self.assertEqual(code2, 127)
            self.assertEqual(err2, "not found")

            # 3. Exec timeout still closes client
            with self.assertRaises(TimeoutError):
                ssh_client.ssh_exec_sync(target, "timeout_cmd")

            # 4. Connect failure still closes client
            bad_target = ssh_client.SSHTarget("i-down", "10.0.0.2", "root", "QaFixedRoot#2026")
            with self.assertRaises(RuntimeError):
                ssh_client.ssh_exec_sync(bad_target, "echo hi")

        # Every single opened SSHClient instance MUST have been closed!
        self.assertGreaterEqual(closed_count, 5)

    def test_step7_xui_client_login_reality_mtproto_tag_outbound_reset_delete_and_legacy_compat(self):
        from integrations.xui.xui_client import XUIClient
        from db.repositories import panel_repo

        sent_requests = []
        session_closed = []

        class FakeResp:
            def __init__(self, payload, status_code=200, cookies=None):
                self._payload = payload
                self.status_code = status_code
                self.text = json.dumps(payload)
                self.cookies = cookies or {}

            def json(self):
                return self._payload

        class FakeSession:
            def __init__(self):
                self.cookies = {"3x-ui": "sess_cookie_123"}
                self.headers = {"X-Requested-With": "XMLHttpRequest"}

            def get(self, url, timeout=None, verify=False, headers=None):
                sent_requests.append(("GET", url, headers, None))
                if url.endswith("/csrf-token"):
                    return FakeResp({"success": True, "obj": "csrf_tok_abc"})
                return FakeResp({"success": True})

            def post(self, url, data=None, json=None, timeout=None, verify=False, headers=None):
                sent_requests.append(("POST", url, headers, json))
                if url.endswith("/login"):
                    return FakeResp({"success": True, "msg": "ok"})
                return FakeResp({"success": True, "obj": {"id": 7}})

            def request(self, method, url, json=None, data=None, timeout=None, verify=False, headers=None):
                sent_requests.append((method, url, headers, json))
                if "/inbounds/list" in url:
                    return FakeResp({"success": True, "obj": [{"id": 7, "port": 23456, "remark": "Reality-Old", "protocol": "vless"}]})
                return FakeResp({"success": True, "obj": {"id": 7}})

            def close(self):
                session_closed.append(True)

        with patch("integrations.xui.xui_client.requests.Session", FakeSession):
            with XUIClient("1.2.3.4", "admin", "QaFixedPanel#2026", port=54321, base_path="/qa") as cli:
                self.assertTrue(asyncio.run(cli.login()))
                # Create Reality
                r1 = asyncio.run(cli.request_json("POST", "/panel/api/inbounds/add", json={"protocol": "vless", "port": 23456}))
                self.assertTrue(r1["success"])
                # Create MTProto
                r2 = asyncio.run(cli.request_json("POST", "/panel/api/inbounds/add", json={"protocol": "mtproto", "port": 34567}))
                self.assertTrue(r2["success"])
                # Update Tag / Remark
                r3 = asyncio.run(cli.request_json("POST", "/panel/api/inbounds/update/7", json={"remark": "NewTag"}))
                self.assertTrue(r3["success"])
                # Outbound Proxy update
                r4 = asyncio.run(cli.request_json("POST", "/panel/xray/update", json={"outbounds": [{"protocol": "socks"}]}))
                self.assertTrue(r4["success"])
                # Traffic Reset
                r5 = asyncio.run(cli.request_json("POST", "/panel/api/inbounds/resetAllClientTraffics/7"))
                self.assertTrue(r5["success"])
                # Delete Inbound
                r6 = asyncio.run(cli.request_json("POST", "/panel/api/inbounds/del/7"))
                self.assertTrue(r6["success"])

        self.assertEqual(len(session_closed), 1)
        called_urls = [u for _, u, _, _ in sent_requests]
        self.assertTrue(any(u.endswith("/qa/csrf-token") for u in called_urls))
        self.assertTrue(any(u.endswith("/qa/login") for u in called_urls))
        self.assertTrue(any("/panel/api/inbounds/add" in u for u in called_urls))
        self.assertTrue(any("/panel/api/inbounds/update/7" in u for u in called_urls))
        self.assertTrue(any("/panel/xray/update" in u for u in called_urls))
        self.assertTrue(any("/panel/api/inbounds/resetAllClientTraffics/7" in u for u in called_urls))
        self.assertTrue(any("/panel/api/inbounds/del/7" in u for u in called_urls))

        # Legacy node credentials preservation check
        panel_repo.save_panel_record("i-legacy-9", "8.8.4.4", username="legacy_adm", password="legacy_pwd_keep", port=2053, base_path="/old", scheme="https")
        panel_repo.remember_node_context("i-legacy-9", ip="8.8.4.4", parent_route="srv_sel:i-legacy-9")
        kept = panel_repo.get_panel_record("i-legacy-9")
        self.assertEqual(kept["username"], "legacy_adm")
        self.assertEqual(kept["password"], "legacy_pwd_keep")
        self.assertEqual(kept["port"], 2053)


if __name__ == "__main__":
    unittest.main()
