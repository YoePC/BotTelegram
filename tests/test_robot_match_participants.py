import asyncio
import tempfile
import unittest
from pathlib import Path

from bot.database import Database


class SQLiteRobotMatchParticipantTests(unittest.TestCase):
    def test_match_and_result_persist_explicit_robot_ids(self):
        async def run():
            with tempfile.TemporaryDirectory() as directory:
                db = Database(Path(directory) / "gallofight.db")
                await db.initialize()
                await db.register_user(501, "owner_a", "Owner A")
                await db.register_user(502, "owner_b", "Owner B")
                robot_a = int(await db.create_robot("Robot A", "", 501))
                robot_b = int(await db.create_robot("Robot B", "", 502))

                match_id = await db.create_match(
                    "Robot A vs Robot B", "Cuba", "2030-01-01 18:00", 9001,
                    robot_a_id=robot_a, robot_b_id=robot_b,
                )
                match = await db.get_match_for_betting(match_id)
                self.assertEqual(match["robot_a_id"], robot_a)
                self.assertEqual(match["robot_b_id"], robot_b)

                self.assertEqual(
                    await db.publish_result(match_id, "Robot B", "", 9001),
                    "winner_robot_required",
                )
                result = await db.publish_result(
                    match_id, "Robot B", "", 9001, winner_robot_id=robot_b,
                )
                self.assertEqual(result, "ok")
                async with db.connect() as connection:
                    cursor = await connection.execute(
                        "SELECT winner_robot_id FROM results WHERE match_id = ?",
                        (match_id,),
                    )
                    row = await cursor.fetchone()
                    self.assertEqual(row["winner_robot_id"], robot_b)

        asyncio.run(run())

    def test_match_rejects_duplicate_robot_participants(self):
        async def run():
            with tempfile.TemporaryDirectory() as directory:
                db = Database(Path(directory) / "gallofight.db")
                await db.initialize()
                await db.register_user(501, "owner_a", "Owner A")
                robot = int(await db.create_robot("Robot A", "", 501))
                result = await db.create_match(
                    "Robot A vs Robot A", "Cuba", "2030-01-01 18:00", 9001,
                    robot_a_id=robot, robot_b_id=robot,
                )
                self.assertEqual(result, "invalid_participants")

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
