import asyncio
import base64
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


class _FakeMsg:
    def __init__(self):
        self.edits = []
        self.answers = []

    async def edit_text(self, text, reply_markup=None, parse_mode=None):
        self.edits.append((text, reply_markup))
        return self

    async def answer(self, text, reply_markup=None, parse_mode=None):
        self.answers.append((text, reply_markup))
        return self


class _FakeCB:
    def __init__(self, data: str):
        self.data = data
        self.from_user = types.SimpleNamespace(id=999888777)
        self.message = _FakeMsg()
        self.answered = []

    async def answer(self, text=None, show_alert=False):
        self.answered.append((text, show_alert))


class _FakeFSM:
    def __init__(self, data=None):
        self._data = dict(data or {})
        self.cleared = False

    async def get_data(self):
        return dict(self._data)

    async def clear(self):
        self.cleared = True


class TestPlan1DirectEcsBlueprint(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "nested_dir", "plan1_test.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:PLAN1_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "Plan1Root#2026"
        os.environ["XUI_DEFAULT_PASSWORD"] = "Plan1Panel#2026"
        os.environ["ECS_INSTANCE_TYPE"] = "ecs.e-c1m1.large"
        os.environ["ECS_IMAGE_FAMILY"] = "acs:debian_12"
        os.environ["ECS_BANDWIDTH_OUT"] = "200"
        os.environ["ECS_SYSTEM_DISK_SIZE"] = "20"

        from tests.test_batch3_core_fixes import _install_stubs
        _install_stubs()

        ecs_models = sys.modules["alibabacloud_ecs20140526.models"]
        for cls_name in (
            "DescribeZonesRequest",
            "DescribeVpcsRequest",
            "CreateVpcRequest",
            "DescribeVSwitchesRequest",
            "CreateVSwitchRequest",
            "DescribeSecurityGroupsRequest",
            "CreateSecurityGroupRequest",
            "AuthorizeSecurityGroupRequest",
            "DescribeImagesRequest",
            "RunInstancesRequest",
            "RunInstancesRequestSystemDisk",
            "DescribeInstancesRequest",
        ):
            setattr(ecs_models, cls_name, lambda **kw: types.SimpleNamespace(**kw))

        self.config = importlib.reload(importlib.import_module("config"))
        self.db = importlib.reload(importlib.import_module("db"))
        # Auto-creates nested_dir parent cleanly!
        self.db.init_db()
        self.db.add_cloud_account("测试主账号", "LTAI5tPlan1Key123456", "Plan1Secret123456789")

        sys.modules.pop("handlers.server", None)
        self.server_mod = importlib.import_module("handlers.server")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_trigger_add_server_opens_region_menu_without_launch_templates(self):
        self.assertEqual(self.db.get_all_templates(), [])
        cb = _FakeCB("add_server")

        class _StatefulFSM(_FakeFSM):
            def __init__(self, data=None):
                super().__init__(data)
                self.state = None

            async def set_state(self, st):
                self.state = st

        fsm = _StatefulFSM({"current_account_id": 1})
        asyncio.run(self.server_mod.trigger_add_server(cb, fsm))
        self.assertEqual(fsm.state, self.server_mod.ServerManagement.waiting_for_region)
        self.assertEqual(len(cb.message.answers), 1)
        self.assertIn("ecs.e-c1m1.large", cb.message.answers[0][0])
        self.assertNotIn("没有任何配置好的云端启动模板", cb.message.answers[0][0])

    def test_ecs_create_confirm_works_without_any_launch_template(self):
        # launch_templates table is completely empty!
        self.assertEqual(self.db.get_all_templates(), [])

        cb = _FakeCB("region_ap-northeast-1")
        fsm = _FakeFSM({"current_account_id": 1})
        asyncio.run(self.server_mod.execute_run_instances(cb, fsm))

        self.assertTrue(fsm.cleared)
        self.assertEqual(len(cb.message.edits), 1)
        confirm_text, kb = cb.message.edits[0]
        self.assertIn("ecs.e-c1m1.large", confirm_text)
        self.assertIn("acs:debian_12", confirm_text)
        self.assertIn("200 Mbps", confirm_text)
        self.assertIn("首次开服自动创建", confirm_text)
        self.assertTrue(kb.inline_keyboard[0][0].callback_data.startswith("pay_cf:"))

    def test_lazy_network_infra_creates_once_then_uses_cache_without_launch_template(self):
        from services import region_iac_service

        api_calls = []

        class FakeNetClient:
            def describe_zones(self, req):
                api_calls.append("describe_zones")
                return types.SimpleNamespace(body=types.SimpleNamespace(zones=types.SimpleNamespace(zone=[types.SimpleNamespace(zone_id="ap-northeast-1a")])))

            def describe_vpcs(self, req):
                api_calls.append("describe_vpcs")
                return types.SimpleNamespace(body=types.SimpleNamespace(vpcs=types.SimpleNamespace(vpc=[])))

            def create_vpc(self, req):
                api_calls.append("create_vpc")
                return types.SimpleNamespace(body=types.SimpleNamespace(vpc_id="vpc-jp-001"))

            def describe_vswitches(self, req):
                api_calls.append("describe_vswitches")
                return types.SimpleNamespace(body=types.SimpleNamespace(v_switches=types.SimpleNamespace(v_switch=[])))

            def create_vswitch(self, req):
                api_calls.append("create_vswitch")
                return types.SimpleNamespace(body=types.SimpleNamespace(v_switch_id="vsw-jp-001"))

            def describe_security_groups(self, req):
                api_calls.append("describe_security_groups")
                return types.SimpleNamespace(body=types.SimpleNamespace(security_groups=types.SimpleNamespace(security_group=[])))

            def create_security_group(self, req):
                api_calls.append("create_security_group")
                return types.SimpleNamespace(body=types.SimpleNamespace(security_group_id="sg-jp-001"))

            def authorize_security_group(self, req):
                api_calls.append(("auth_sg", req.ip_protocol, req.port_range))
                return types.SimpleNamespace(body=types.SimpleNamespace())

        with patch("services.region_iac_service.create_ecs_client", return_value=FakeNetClient()), \
             patch("services.region_iac_service.time.sleep", return_value=None):
            net1 = region_iac_service.ensure_region_network(1, "ap-northeast-1")
            self.assertEqual(net1["vpc_id"], "vpc-jp-001")
            self.assertEqual(net1["vswitch_id"], "vsw-jp-001")
            self.assertEqual(net1["security_group_id"], "sg-jp-001")
            self.assertIn(("auth_sg", "all", "-1/-1"), api_calls)

            # Second call hits SQLite cache with ZERO cloud API calls!
            calls_before = len(api_calls)
            net2 = region_iac_service.ensure_region_network(1, "ap-northeast-1")
            self.assertEqual(len(api_calls), calls_before)
            self.assertEqual(net2["vswitch_id"], "vsw-jp-001")

        # Zero cloud launch templates needed
        self.assertEqual(self.db.get_all_templates(), [])

    def test_direct_ecs_creation_uses_latest_image_current_root_pwd_and_recovers_stale_network(self):
        from services import ecs_service

        # Pre-seed a stale cached network ID to verify self-healing
        self.db.upsert_region_network(1, "cn-hongkong", "中国香港", "cn-hongkong-b", "vpc-stale", "vsw-stale", "sg-stale")
        # Update global root password dynamically — must immediately take effect!
        self.db.set_global_root_password("UpdatedGlobalRoot#999")

        run_requests = []
        fresh_net = {
            "account_id": 1,
            "region_id": "cn-hongkong",
            "region_name": "中国香港",
            "zone_id": "cn-hongkong-b",
            "vpc_id": "vpc-fresh-1",
            "vswitch_id": "vsw-fresh-1",
            "security_group_id": "sg-fresh-1",
        }

        class FakeEcsClient:
            def describe_images(self, req):
                return types.SimpleNamespace(
                    body=types.SimpleNamespace(
                        images=types.SimpleNamespace(
                            image=[
                                types.SimpleNamespace(image_id="debian_12_old.vhd", creation_time="2025-01-01T00:00:00Z"),
                                types.SimpleNamespace(image_id="debian_12_latest.vhd", creation_time="2026-12-01T00:00:00Z"),
                            ]
                        )
                    )
                )

            def run_instances(self, req):
                run_requests.append(req)
                if req.v_switch_id == "vsw-stale":
                    raise RuntimeError("InvalidVSwitchId.NotFound: vsw-stale does not exist")
                return types.SimpleNamespace(
                    body=types.SimpleNamespace(
                        request_id="REQ-DIRECT-001",
                        order_id="ORD-DIRECT-001",
                        instance_id_sets=types.SimpleNamespace(instance_id_set=["i-direct-001"]),
                    )
                )

        inst_running = types.SimpleNamespace(
            instance_id="i-direct-001",
            status="Running",
            public_ip_address=types.SimpleNamespace(ip_address=["47.88.1.2"]),
            creation_time="2026-12-25T10:00:00Z",
        )

        with patch("services.ecs_service.get_account_ecs_client", return_value=FakeEcsClient()), \
             patch("services.ecs_service.ecs_gateway.describe_single_instance", return_value=inst_running), \
             patch("services.ecs_service.region_iac_service.ensure_region_network", side_effect=[
                 self.db.get_region_network(1, "cn-hongkong"),
                 fresh_net,
             ]), \
             patch("services.ecs_service.time.sleep", return_value=None):
            res = ecs_service.create_ecs_instance_direct(1, "cn-hongkong", client_token="tok-direct-1")

        self.assertTrue(res["success"])
        self.assertEqual(res["instance_id"], "i-direct-001")
        self.assertEqual(res["ip"], "47.88.1.2")
        self.assertEqual(res["image_id"], "debian_12_latest.vhd")
        self.assertEqual(len(run_requests), 2)  # 1st stale -> invalidated & retried -> 2nd succeeded!

        final_req = run_requests[-1]
        self.assertFalse(hasattr(final_req, "launch_template_id"))
        self.assertEqual(final_req.v_switch_id, "vsw-fresh-1")
        self.assertEqual(final_req.security_group_id, "sg-fresh-1")
        self.assertEqual(final_req.image_id, "debian_12_latest.vhd")
        self.assertEqual(final_req.instance_type, "ecs.e-c1m1.large")
        self.assertEqual(final_req.internet_max_bandwidth_out, 200)
        self.assertEqual(final_req.password, "UpdatedGlobalRoot#999")
        self.assertEqual(final_req.client_token, "tok-direct-1")
        decoded_ud = base64.b64decode(final_req.user_data).decode("utf-8")
        self.assertIn("UpdatedGlobalRoot#999", decoded_ud)


if __name__ == "__main__":
    unittest.main()
