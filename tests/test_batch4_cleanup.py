import ast
import os
import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestBatch4DeprecatedCleanup(unittest.TestCase):
    def _all_prod_py_files(self):
        return [
            p for p in PROJECT_ROOT.rglob("*.py")
            if "tests" not in p.parts and ".git" not in p.parts
        ]

    def test_tasks_py_removed(self):
        self.assertFalse((PROJECT_ROOT / "tasks.py").exists())

    def test_no_deprecated_imports_remain(self):
        forbidden = {"tasks", "apscheduler", "resend", "mgui_action", "utils.aliyun"}
        for py in self._all_prod_py_files():
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        for bad in forbidden:
                            self.assertFalse(
                                alias.name == bad or alias.name.startswith(bad + "."),
                                f"Forbidden import {alias.name} in {py}",
                            )
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    for bad in forbidden:
                        self.assertFalse(
                            bad in mod,
                            f"Forbidden from-import {mod} in {py}",
                        )

    def test_removed_callbacks_and_symbols_are_gone(self):
        removed_tokens = [
            "sys_set_warn_line",
            "sys_set_stop_line",
            "traffic:view_all_nodes",
            "mg_cmd:",
            "set_traffic_",
            "action_tfsize_",
            "input_tflimit_",
            "action_cleartf_",
            "swas_action_release_",
            "send_email_async",
            "waiting_for_code",
            "RESEND_API_KEY",
            "traffic_monitor_job",
            "daily_billing_check_job",
        ]
        for py in self._all_prod_py_files():
            txt = py.read_text(encoding="utf-8")
            for tok in removed_tokens:
                self.assertNotIn(tok, txt, f"Removed token {tok!r} still found in {py}")

    def test_preserved_features_still_intact(self):
        server_txt = (PROJECT_ROOT / "handlers/server.py").read_text(encoding="utf-8")
        for keep in ("action_renew_all_", "action_renew_ali_", "action_renew_client_", "set_resetday_", "input_resetday_", "get_real_traffic_gb"):
            self.assertIn(keep, server_txt)

        panel_txt = (PROJECT_ROOT / "handlers/node_actions/panel_action.py").read_text(encoding="utf-8")
        self.assertIn("pn:rst:", panel_txt)
        self.assertIn("resetTraffic", panel_txt)

        traffic_txt = (PROJECT_ROOT / "handlers/traffic.py").read_text(encoding="utf-8")
        for keep in ("show_traffic_report", "generate_traffic_summary", "refresh_traffic_report"):
            self.assertIn(keep, traffic_txt)

    def test_all_prod_files_parse_cleanly(self):
        for py in self._all_prod_py_files():
            ast.parse(py.read_text(encoding="utf-8"), filename=str(py))


if __name__ == "__main__":
    unittest.main()
