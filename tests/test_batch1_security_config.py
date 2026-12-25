import asyncio
import importlib
import logging
import os
import re
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _install_aiogram_and_deps_stubs():
    """Lightweight stdlib stubs so tests run offline without third-party SDKs."""
    if "dotenv" not in sys.modules:
        dotenv_mod = types.ModuleType("dotenv")
        dotenv_mod.load_dotenv = lambda *args, **kwargs: True
        sys.modules["dotenv"] = dotenv_mod

    if "aiogram" not in sys.modules:
        aiogram_mod = types.ModuleType("aiogram")

        class BaseMiddleware:
            pass

        class _HookRegistry:
            def __init__(self):
                self.middlewares = []
                self.filters = []

            def outer_middleware(self, mw):
                self.middlewares.append(mw)
                return mw

            def filter(self, flt):
                self.filters.append(flt)

            def __call__(self, *args, **kwargs):
                def decorator(fn):
                    return fn
                return decorator

        class Router:
            def __init__(self):
                self.message = _HookRegistry()
                self.callback_query = _HookRegistry()

        class Dispatcher(Router):
            def __init__(self):
                super().__init__()
                self.routers = []
                self.error_handlers = []

            def include_router(self, router):
                self.routers.append(router)

            def error(self):
                def decorator(fn):
                    self.error_handlers.append(fn)
                    return fn
                return decorator

            async def start_polling(self, bot):
                return None

        class Bot:
            def __init__(self, token):
                self.token = token

        class _FExpr:
            def __getattr__(self, item):
                return self

            def __eq__(self, other):
                return self

            def __or__(self, other):
                return self

            def startswith(self, prefix):
                return self

            def contains(self, sub):
                return self

        aiogram_mod.BaseMiddleware = BaseMiddleware
        aiogram_mod.Bot = Bot
        aiogram_mod.Dispatcher = Dispatcher
        aiogram_mod.Router = Router
        aiogram_mod.F = _FExpr()
        aiogram_mod.types = types.ModuleType("aiogram.types")
        sys.modules["aiogram"] = aiogram_mod

        class CallbackQuery:
            def __init__(self, user_id, data=""):
                self.from_user = types.SimpleNamespace(id=user_id)
                self.data = data
                self.answered = []

            async def answer(self, text="", show_alert=False):
                self.answered.append((text, show_alert))

        class Message:
            def __init__(self, user_id, text=""):
                self.from_user = types.SimpleNamespace(id=user_id)
                self.text = text

        aiogram_mod.types.CallbackQuery = CallbackQuery
        aiogram_mod.types.Message = Message
        aiogram_mod.types.TelegramObject = object
        aiogram_mod.types.InlineKeyboardMarkup = object
        aiogram_mod.types.InlineKeyboardButton = object
        aiogram_mod.types.ReplyKeyboardMarkup = object
        aiogram_mod.types.KeyboardButton = object
        aiogram_mod.types.FSInputFile = object
        sys.modules["aiogram.types"] = aiogram_mod.types


class TestBatch1SecurityAndConfig(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_file = os.path.join(self._tmpdir.name, "test_bot.db")
        self._orig_env = os.environ.copy()
        os.environ["BOT_TOKEN"] = "123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST"
        os.environ["ADMIN_ID"] = "999888777"
        os.environ["DB_PATH"] = self.db_file
        os.environ["GLOBAL_ROOT_PASSWORD"] = "TestFixedRoot#2026"
        os.environ["XUI_DEFAULT_PASSWORD"] = "TestFixedPanel#2026"
        os.environ["ALIYUN_ACCESS_KEY_ID"] = "LTAI5tTestValidKey1234"
        os.environ["ALIYUN_ACCESS_KEY_SECRET"] = "SecretValidValue12345678"
        _install_aiogram_and_deps_stubs()

        if "config" in sys.modules:
            self.config = importlib.reload(sys.modules["config"])
        else:
            self.config = importlib.import_module("config")

        if "db" in sys.modules:
            self.db = importlib.reload(sys.modules["db"])
        else:
            self.db = importlib.import_module("db")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)
        self._tmpdir.cleanup()

    def test_init_db_never_overwrites_existing_account_one(self):
        self.db.init_db()
        conn = sqlite3.connect(self.db_file)
        conn.execute(
            "UPDATE cloud_accounts SET alias = '生产自定义账号', access_key = 'LTAI5tProdKeyCustom99', access_secret = 'ProdSecretCustom99' WHERE id = 1"
        )
        conn.commit()
        conn.close()

        # Simulate restart with different env values
        os.environ["ALIYUN_ACCESS_KEY_ID"] = "LTAI5tAnotherKey99999"
        os.environ["ALIYUN_ACCESS_KEY_SECRET"] = "AnotherSecret9999999"
        self.db.init_db()

        conn = sqlite3.connect(self.db_file)
        row = conn.execute("SELECT alias, access_key, access_secret FROM cloud_accounts WHERE id = 1").fetchone()
        conn.close()
        self.assertEqual(row, ("生产自定义账号", "LTAI5tProdKeyCustom99", "ProdSecretCustom99"))

    def test_init_db_ignores_placeholder_credentials_on_empty_db(self):
        os.environ["ALIYUN_ACCESS_KEY_ID"] = "LTAI5txxxxxxxxxxxxxx"
        os.environ["ALIYUN_ACCESS_KEY_SECRET"] = "x82Abcxxxxxxxxxxxxxxxxxxxxxx"
        self.db.init_db()

        conn = sqlite3.connect(self.db_file)
        count = conn.execute("SELECT COUNT(*) FROM cloud_accounts").fetchone()[0]
        conn.close()
        self.assertEqual(count, 0)

    def test_guard_refuses_silent_empty_db_when_legacy_exists(self):
        legacy_file = os.path.join(self._tmpdir.name, "legacy.db")
        Path(legacy_file).write_text("legacy", encoding="utf-8")
        new_path = os.path.join(self._tmpdir.name, "new_empty.db")

        self.config.DB_PATH = new_path
        self.config.DB_PATH_EXPLICIT = False
        self.config.LEGACY_DB_CANDIDATES = (legacy_file,)
        with self.assertRaises(RuntimeError):
            self.db.init_db()
        self.assertFalse(os.path.exists(new_path))

    def test_global_root_password_persistence(self):
        self.db.init_db()
        self.assertEqual(self.db.get_global_root_password(), "TestFixedRoot#2026")
        self.db.set_global_root_password("UpdatedRoot#9999")
        self.assertEqual(self.db.get_global_root_password(), "UpdatedRoot#9999")

    def test_sanitize_text_redacts_secrets(self):
        raw = (
            "Failed bot 123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST "
            "ak=LTAI5tTestValidKey1234 "
            "proxy=socks5://alice:supersecret@1.2.3.4:1080 "
            "pwd=TestFixedRoot#2026 panel=TestFixedPanel#2026"
        )
        redacted = self.config.sanitize_text(raw)
        self.assertNotIn("TEST_TOKEN_ABCDEFGHIJKLMNOPQRST", redacted)
        self.assertNotIn("LTAI5tTestValidKey1234", redacted)
        self.assertNotIn("supersecret", redacted)
        self.assertNotIn("TestFixedRoot#2026", redacted)
        self.assertNotIn("TestFixedPanel#2026", redacted)
        self.assertIn("socks5://alice:****@1.2.3.4:1080", redacted)

    def test_sensitive_data_log_filter(self):
        filt = self.config.SensitiveDataFilter()
        rec = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Error with token %s and secret %s",
            args=("123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRST", "TestFixedRoot#2026"),
            exc_info=None,
        )
        filt.filter(rec)
        formatted = rec.getMessage()
        self.assertNotIn("TEST_TOKEN_ABCDEFGHIJKLMNOPQRST", formatted)
        self.assertNotIn("TestFixedRoot#2026", formatted)

    def test_admin_auth_middleware(self):
        # Load AdminAuthMiddleware class directly from main.py AST/exec without requiring apscheduler
        from aiogram.types import CallbackQuery, Message

        main_src = (PROJECT_ROOT / "main.py").read_text(encoding="utf-8")
        # Stub apscheduler + handlers for clean import
        ap_mod = types.ModuleType("apscheduler.schedulers.asyncio")
        ap_mod.AsyncIOScheduler = object
        sys.modules["apscheduler"] = types.ModuleType("apscheduler")
        sys.modules["apscheduler.schedulers"] = types.ModuleType("apscheduler.schedulers")
        sys.modules["apscheduler.schedulers.asyncio"] = ap_mod
        sys.modules["tasks"] = types.ModuleType("tasks")

        handlers_pkg = types.ModuleType("handlers")
        for mod_name in ("common", "server", "traffic", "node", "system"):
            m = types.ModuleType(f"handlers.{mod_name}")
            m.router = sys.modules["aiogram"].Router()
            setattr(handlers_pkg, mod_name, m)
            sys.modules[f"handlers.{mod_name}"] = m
        swas_m = types.ModuleType("handlers.swas_action")
        swas_m.swas_router = sys.modules["aiogram"].Router()
        handlers_pkg.swas_action = swas_m
        sys.modules["handlers.swas_action"] = swas_m
        sys.modules["handlers"] = handlers_pkg

        na_pkg = types.ModuleType("handlers.node_actions")
        sys.modules["handlers.node_actions"] = na_pkg
        for mod_name in ("bbr_action", "panel_action"):
            m = types.ModuleType(f"handlers.node_actions.{mod_name}")
            m.router = sys.modules["aiogram"].Router()
            sys.modules[f"handlers.node_actions.{mod_name}"] = m

        if "main" in sys.modules:
            main_mod = importlib.reload(sys.modules["main"])
        else:
            main_mod = importlib.import_module("main")

        mw = main_mod.AdminAuthMiddleware(admin_id=999888777)
        called = []

        async def ok_handler(event, data):
            called.append(event)
            return "ALLOWED"

        # 1. Unauthorized message blocked
        res1 = asyncio.run(mw(ok_handler, Message(user_id=111111, text="⚙️ 节点配置"), {}))
        self.assertIsNone(res1)
        self.assertEqual(len(called), 0)

        # 2. Unauthorized callback blocked and answered
        cb_bad = CallbackQuery(user_id=222222, data="bbr_set:fq:i-123")
        res2 = asyncio.run(mw(ok_handler, cb_bad, {}))
        self.assertIsNone(res2)
        self.assertEqual(len(cb_bad.answered), 1)
        self.assertEqual(len(called), 0)

        # 3. Authorized admin passes through
        res3 = asyncio.run(mw(ok_handler, Message(user_id=999888777, text="/start"), {}))
        self.assertEqual(res3, "ALLOWED")
        self.assertEqual(len(called), 1)

        # 4. ADMIN_ID=0 rejects everyone
        mw_zero = main_mod.AdminAuthMiddleware(admin_id=0)
        res4 = asyncio.run(mw_zero(ok_handler, Message(user_id=999888777, text="/start"), {}))
        self.assertIsNone(res4)

    def test_no_hardcoded_legacy_root_password_in_source(self):
        legacy_pattern = re.compile(r"@QS" + r"00008")
        for py_file in PROJECT_ROOT.rglob("*.py"):
            if py_file.resolve() == Path(__file__).resolve():
                continue
            content = py_file.read_text(encoding="utf-8")
            self.assertIsNone(
                legacy_pattern.search(content),
                f"Found hardcoded legacy password in {py_file}",
            )


if __name__ == "__main__":
    unittest.main()
