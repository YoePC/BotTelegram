import tempfile
import unittest
from pathlib import Path

from bot.database import Database


class SQLInjectionProtectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db = Database(Path(self.temp_dir.name) / "security.sqlite3")
        await self.db.initialize()

    async def test_competition_text_is_stored_as_data(self):
        payload = "Torneo'); DROP TABLE users; --"

        competition_id = await self.db.create_competition(
            payload, "Descripción de prueba", "", "", 12345
        )

        competition = await self.db.get_competition(competition_id)
        user = await self.db.get_user(12345)

        self.assertEqual(competition["name"], payload)
        self.assertIsNone(user)

        # La tabla users debe seguir existiendo y aceptar registros.
        await self.db.register_user(12345, payload, "Usuario de prueba")
        user = await self.db.get_user(12345)
        self.assertEqual(user["username"], payload)

    async def test_match_text_is_stored_as_data(self):
        await self.db.register_user(12345, "usuario", "Usuario")
        payload = "Gallo A'); DROP TABLE matches; --"

        match_id = await self.db.create_match(
            payload, "País de prueba", "2026-12-20 12:00", 12345
        )

        matches = await self.db.list_matches()
        saved = next((item for item in matches if item["id"] == match_id), None)

        self.assertIsNotNone(saved)
        self.assertEqual(saved["title"], payload)

        # La tabla matches debe seguir disponible tras recibir el texto malicioso.
        self.assertIsNotNone(await self.db.get_match_for_betting(match_id))


if __name__ == "__main__":
    unittest.main()
