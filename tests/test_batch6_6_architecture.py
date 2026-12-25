import ast
import importlib
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBatch66ArchitectureAndScripts(unittest.TestCase):
    def _prod_files(self) -> list[Path]:
        return sorted(
            p for p in PROJECT_ROOT.rglob("*.py")
            if "tests" not in p.parts and ".git" not in p.parts and "__pycache__" not in p.parts
        )

    def _module_name(self, py_path: Path) -> str:
        rel = py_path.relative_to(PROJECT_ROOT).with_suffix("")
        parts = list(rel.parts)
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)

    def test_zero_circular_dependencies_across_entire_project(self):
        """DFS cycle detection across every production module's internal import graph."""
        files = self._prod_files()
        internal_modules = {self._module_name(p): p for p in files if self._module_name(p)}
        internal_roots = {m.split(".")[0] for m in internal_modules}

        graph: dict[str, set[str]] = {m: set() for m in internal_modules}

        for mod_name, py_path in internal_modules.items():
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        target = alias.name
                        if target in internal_modules:
                            graph[mod_name].add(target)
                        elif target.split(".")[0] in internal_roots and target.split(".")[0] in internal_modules:
                            graph[mod_name].add(target.split(".")[0])
                elif isinstance(node, ast.ImportFrom) and node.module:
                    base = node.module
                    if base in internal_modules:
                        graph[mod_name].add(base)
                    for alias in node.names:
                        cand = f"{base}.{alias.name}"
                        if cand in internal_modules:
                            graph[mod_name].add(cand)

        WHITE, GRAY, BLACK = 0, 1, 2
        color = {m: WHITE for m in graph}
        stack: list[str] = []
        cycles: list[list[str]] = []

        def dfs(u: str):
            color[u] = GRAY
            stack.append(u)
            for v in sorted(graph.get(u, ())):
                if v == u:
                    continue
                if color[v] == GRAY:
                    idx = stack.index(v)
                    cycles.append(stack[idx:] + [v])
                elif color[v] == WHITE:
                    dfs(v)
            stack.pop()
            color[u] = BLACK

        for m in sorted(graph):
            if color[m] == WHITE:
                dfs(m)

        self.assertEqual(cycles, [], f"Circular dependencies detected: {cycles}")

    def test_strict_unidirectional_layer_boundaries(self):
        """Verify core <- db <- integrations <- services <- (bot, scripts) <- main."""
        layer_rank = {
            "core": 0,
            "db": 1,
            "integrations": 2,
            "services": 3,
            "bot": 4,
            "scripts": 4,
            "main": 5,
        }
        violations = []
        for py in self._prod_files():
            mod = self._module_name(py)
            top = mod.split(".")[0]
            if top not in layer_rank:
                continue
            my_rank = layer_rank[top]
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                targets = []
                if isinstance(node, ast.Import):
                    targets = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    targets = [node.module.split(".")[0]]
                for t in targets:
                    if t in layer_rank and layer_rank[t] > my_rank:
                        violations.append((mod, t))
        self.assertEqual(violations, [], f"Upward layer violations: {violations}")

    def test_no_empty_jobs_directory_reintroduced(self):
        self.assertFalse((PROJECT_ROOT / "jobs").exists(), "Removed scheduled jobs should not be re-created")

    def test_bot_system_handler_runtime_links_resolve(self):
        """Verify every service/repo function called by bot/handlers/system.py actually exists."""
        from db.repositories import template_repo
        from services import account_service, region_iac_service, system_service

        self.assertTrue(callable(system_service.collect_host_metrics))
        self.assertTrue(callable(system_service.create_sqlite_hot_backup))
        self.assertTrue(callable(system_service.mask_password))
        self.assertTrue(callable(system_service.get_global_root_password))
        self.assertTrue(callable(system_service.update_global_root_password))
        self.assertTrue(callable(account_service.sync_all_ecs_assets))
        self.assertTrue(callable(region_iac_service.run_single_region))
        self.assertTrue(callable(region_iac_service.run_all_regions))
        self.assertTrue(callable(template_repo.list_account_template_status))
        self.assertTrue(callable(template_repo.clear_region_templates))

    def test_scripts_cli_modules_import_and_execute_with_mocks(self):
        tmpdir = tempfile.TemporaryDirectory()
        orig_env = os.environ.copy()
        try:
            os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
            os.environ["ADMIN_ID"] = "999888777"
            os.environ["DB_PATH"] = os.path.join(tmpdir.name, "scripts_test.db")
            os.environ["GLOBAL_ROOT_PASSWORD"] = "ScriptsRoot#2026"
            os.environ["XUI_DEFAULT_PASSWORD"] = "ScriptsPanel#2026"

            from tests.test_batch3_core_fixes import _install_stubs
            _install_stubs()

            importlib.reload(importlib.import_module("config"))
            db_mod = importlib.reload(importlib.import_module("db"))
            db_mod.init_db()

            from scripts import clean_business_cli, init_regions_cli, sync_assets_cli

            self.assertTrue(callable(sync_assets_cli.sync_all_accounts))
            self.assertTrue(callable(init_regions_cli.run_all))
            self.assertTrue(callable(clean_business_cli.clean_ghost_instances))

            # Run sync_all_accounts on empty active accounts cleanly
            log = sync_assets_cli.sync_all_accounts(return_log=True, regions=[])
            self.assertIn("全局资产同步完成", log)

            ok, msg = init_regions_cli.run_all()
            self.assertFalse(ok)
            self.assertIn("未找到任何激活的云账号", msg)
        finally:
            os.environ.clear()
            os.environ.update(orig_env)
            tmpdir.cleanup()

    def test_all_system_and_traffic_and_bbr_callbacks_have_handlers(self):
        """Verify every callback produced in bot/keyboards/ has a matching handler in bot/handlers/."""
        produced: set[str] = set()
        for kb_file in (PROJECT_ROOT / "bot/keyboards").glob("*.py"):
            txt = kb_file.read_text(encoding="utf-8")
            for m in re.finditer(r'callback_data\s*=\s*"([^"]+)"', txt):
                produced.add(m.group(1))

        handlers_txt = "\n".join(
            p.read_text(encoding="utf-8") for p in (PROJECT_ROOT / "bot/handlers").glob("*.py")
        )
        missing = []
        for cb in sorted(produced):
            # Exact match or startswith prefix match in handler decorators
            exact_hit = f'"{cb}"' in handlers_txt
            prefix_hit = any(
                cb.startswith(m.group(1))
                for m in re.finditer(r'startswith\("([^"]+)"\)', handlers_txt)
            )
            if not (exact_hit or prefix_hit):
                missing.append(cb)
        self.assertEqual(missing, [], f"Unhandled keyboard callbacks: {missing}")


if __name__ == "__main__":
    unittest.main()
