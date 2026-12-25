import ast
import importlib
import os
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBatch61CoreModule(unittest.TestCase):
    def setUp(self):
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["GLOBAL_ROOT_PASSWORD"] = "CoreRoot#2026"
        os.environ["XUI_DEFAULT_PASSWORD"] = "CorePanel#2026"
        from tests.test_batch1_security_config import _install_aiogram_and_deps_stubs
        _install_aiogram_and_deps_stubs()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)

    def test_core_modules_and_config_facade_parity(self):
        import core.constants as constants
        import core.exceptions as exceptions
        import core.logging_setup as logging_setup
        import core.security as security
        import config as legacy_config

        legacy_config = importlib.reload(legacy_config)
        self.assertEqual(legacy_config.ADMIN_ID, 999888777)
        self.assertEqual(legacy_config.GLOBAL_ROOT_PASSWORD, "CoreRoot#2026")
        self.assertEqual(legacy_config.XUI_DEFAULT_PASSWORD, "CorePanel#2026")
        self.assertIn("cn-hongkong", constants.ECS_REGION_MAP)
        self.assertIn("cn-hongkong", constants.SWAS_REGIONS)
        self.assertTrue(issubclass(exceptions.XUIError, exceptions.AppError))
        self.assertIsNotNone(logging_setup.get_logger("MG_Bot.CoreTest"))
        self.assertEqual(security.mask_secret("1234567890"), "1234...7890")

    def test_core_has_zero_upward_imports(self):
        forbidden_prefixes = ("db", "integrations", "services", "bot", "handlers", "main", "scripts")
        for py in (PROJECT_ROOT / "core").glob("*.py"):
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotIn(top, forbidden_prefixes, f"Upward import {alias.name} in {py}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertNotIn(top, forbidden_prefixes, f"Upward import {node.module} in {py}")


if __name__ == "__main__":
    unittest.main()
