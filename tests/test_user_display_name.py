import sqlite3
import tempfile
import unittest
from pathlib import Path

from bot.database import Database


class PublicDisplayNameTests(unittest.IsolatedAsyncioTestCase):
    async def test_user_can_save_and_change_public_name(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "gallofight.db")
            await db.initialize()
            await db.register_user(12345, "telegram_user", "Telegram Name")

            self.assertTrue(await db.set_user_display_name(12345, "El Tigre"))
            user = await db.get_user(12345)
            self.assertEqual(user["display_name"], "El Tigre")

            self.assertTrue(await db.set_user_display_name(12345, "Gallo Azul"))
            user = await db.get_user(12345)
            self.assertEqual(user["display_name"], "Gallo Azul")
            self.assertEqual(user["first_name"], "Telegram Name")

    async def test_admin_can_list_ban_and_unban_users(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "gallofight.db")
            await db.initialize()
            await db.register_user(1001, "alpha", "Alpha")
            await db.register_user(1002, "beta", "Beta")

            self.assertEqual(await db.count_users(), 2)
            self.assertEqual(await db.count_users(banned_only=True), 0)
            found = await db.search_users("alpha")
            self.assertEqual([user["telegram_id"] for user in found], [1001])
            self.assertTrue(await db.set_user_banned(1002, True))

            banned = await db.list_users(limit=10, banned_only=True)
            self.assertEqual([user["telegram_id"] for user in banned], [1002])
            user = await db.get_user(1002)
            self.assertEqual(user["is_banned"], 1)

            self.assertTrue(await db.set_user_banned(1002, False))
            self.assertEqual(await db.count_users(banned_only=True), 0)
            self.assertFalse(await db.set_user_banned(9999, True))

    async def test_initialize_migrates_existing_users_table(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.db"
            connection = sqlite3.connect(path)
            connection.execute(
                "CREATE TABLE users (telegram_id INTEGER PRIMARY KEY, username TEXT, "
                "first_name TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            connection.execute(
                "INSERT INTO users (telegram_id, username, first_name) VALUES (?, ?, ?)",
                (54321, "old_user", "Old Telegram Name"),
            )
            connection.commit()
            connection.close()

            db = Database(path)
            await db.initialize()
            user = await db.get_user(54321)
            self.assertIsNone(user["display_name"])
            self.assertEqual(user["first_name"], "Old Telegram Name")


if __name__ == "__main__":
    unittest.main()
