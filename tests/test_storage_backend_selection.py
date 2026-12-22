import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bot.config import load_settings
from bot.convex_database import ConvexDatabase
from bot.database import Database
from bot.main import build_database


class StorageBackendConfigTests(unittest.TestCase):
    def _environment(self, **overrides):
        values = {
            "BOT_TOKEN": "telegram-token-placeholder",
            "ADMIN_BOT_TOKEN": "admin-token-placeholder",
            "ADMIN_IDS": "1001",
            "STORAGE_BACKEND": "sqlite",
        }
        values.update(overrides)
        return patch.dict(os.environ, values, clear=True)

    def test_sqlite_remains_the_default_backend(self):
        with self._environment():
            os.environ.pop("STORAGE_BACKEND", None)
            settings = load_settings()
        self.assertEqual(settings.storage_backend, "sqlite")
        self.assertEqual(settings.bot_admin_ids, set())

    def test_convex_requires_site_url_secret_and_admin_allowlist(self):
        with self._environment(STORAGE_BACKEND="convex"):
            with self.assertRaisesRegex(RuntimeError, "CONVEX_SITE_URL"):
                load_settings()
        with self._environment(
            STORAGE_BACKEND="convex",
            CONVEX_SITE_URL="https://example.convex.site",
        ):
            with self.assertRaisesRegex(RuntimeError, "BOT_API_SECRET"):
                load_settings()
        with self._environment(
            STORAGE_BACKEND="convex",
            CONVEX_SITE_URL="https://example.convex.site",
            BOT_API_SECRET="private-placeholder",
        ):
            with self.assertRaisesRegex(RuntimeError, "BOT_ADMIN_IDS"):
                load_settings()

    def test_convex_rejects_non_https_url_and_invalid_admin_ids(self):
        with self._environment(
            STORAGE_BACKEND="convex",
            CONVEX_SITE_URL="http://example.convex.site",
            BOT_API_SECRET="private-placeholder",
            BOT_ADMIN_IDS="1001",
        ):
            with self.assertRaisesRegex(RuntimeError, "HTTPS"):
                load_settings()
        with self._environment(BOT_ADMIN_IDS="-1"):
            with self.assertRaisesRegex(RuntimeError, "positivos"):
                load_settings()

    def test_convex_settings_parse_admin_allowlist(self):
        with self._environment(
            STORAGE_BACKEND="convex",
            CONVEX_SITE_URL="https://example.convex.site",
            BOT_API_SECRET="private-placeholder",
            BOT_ADMIN_IDS="1002, 1001,1002",
        ):
            settings = load_settings()
        self.assertEqual(settings.bot_admin_ids, {1001, 1002})


class StorageBackendFactoryTests(unittest.TestCase):
    def test_build_database_keeps_sqlite_option(self):
        settings = SimpleNamespace(
            storage_backend="sqlite",
            database_path=Path("test.sqlite"),
        )
        with patch("bot.main.Database") as database:
            result = build_database(settings)
        database.assert_called_once_with(settings.database_path)
        self.assertIs(result, database.return_value)

    def test_build_database_keeps_appwrite_option(self):
        settings = SimpleNamespace(storage_backend="appwrite")
        with patch("bot.main.create_appwrite_store", return_value="store") as store, patch(
            "bot.main.AppwriteDatabase", return_value="appwrite-db"
        ) as database:
            result = build_database(settings)
        store.assert_called_once_with(settings)
        database.assert_called_once_with("store")
        self.assertEqual(result, "appwrite-db")

    def test_build_database_selects_convex_only_when_explicit(self):
        settings = SimpleNamespace(
            storage_backend="convex",
            convex_site_url="https://example.convex.site",
            bot_api_secret="private-placeholder",
            bot_admin_ids={1002, 1001},
        )
        result = build_database(settings)
        self.assertIsInstance(result, ConvexDatabase)
        self.assertEqual(result.site_url, settings.convex_site_url)
        self.assertEqual(result.admin_id, 1001)
        self.assertNotEqual(result.api_secret, "")

    def test_unknown_backend_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "sqlite.*appwrite.*convex"):
            build_database(SimpleNamespace(storage_backend="unknown"))


if __name__ == "__main__":
    unittest.main()
