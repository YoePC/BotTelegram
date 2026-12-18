from pathlib import Path
from typing import Any
from contextlib import asynccontextmanager

import aiosqlite


class Database:
    def __init__(self, path: Path):
        self.path = path

    @asynccontextmanager
    async def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = await aiosqlite.connect(self.path)
        try:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys = ON")
            yield db
        finally:
            await db.close()

    async def initialize(self) -> None:
        async with self.connect() as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    telegram_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS matches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    game TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'scheduled'
                        CHECK(status IN ('scheduled', 'live', 'finished', 'suspended', 'under_review')),
                    created_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS streams (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
                    platform TEXT NOT NULL,
                    url TEXT NOT NULL,
                    created_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id INTEGER NOT NULL UNIQUE REFERENCES matches(id) ON DELETE CASCADE,
                    winner TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    published_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    target_id INTEGER,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS competitions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    starts_at TEXT NOT NULL DEFAULT '',
                    ends_at TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'registration'
                        CHECK(status IN ('registration', 'active', 'finished', 'cancelled')),
                    created_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS robots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    owner_telegram_id INTEGER NOT NULL REFERENCES users(telegram_id),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(owner_telegram_id, name)
                );

                CREATE TABLE IF NOT EXISTS competition_robots (
                    competition_id INTEGER NOT NULL REFERENCES competitions(id) ON DELETE CASCADE,
                    robot_id INTEGER NOT NULL REFERENCES robots(id) ON DELETE CASCADE,
                    registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (competition_id, robot_id)
                );
                """
            )
            columns = await db.execute("PRAGMA table_info(matches)")
            column_names = {row["name"] for row in await columns.fetchall()}
            if "competition_id" not in column_names:
                await db.execute(
                    "ALTER TABLE matches ADD COLUMN competition_id INTEGER REFERENCES competitions(id)"
                )
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_matches_competition ON matches(competition_id)"
            )
            await db.commit()

    async def create_competition(self, name: str, description: str, starts_at: str, ends_at: str, admin_id: int) -> int:
        async with self.connect() as db:
            cursor = await db.execute(
                "INSERT INTO competitions (name, description, starts_at, ends_at, created_by) VALUES (?, ?, ?, ?, ?)",
                (name, description, starts_at, ends_at, admin_id),
            )
            competition_id = int(cursor.lastrowid)
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "create_competition", competition_id, name),
            )
            await db.commit()
            return competition_id

    async def list_competitions(self, include_all: bool = False) -> list[Any]:
        async with self.connect() as db:
            query = "SELECT * FROM competitions"
            if not include_all:
                query += " WHERE status IN ('registration', 'active')"
            cursor = await db.execute(query + " ORDER BY id DESC LIMIT 20")
            return await cursor.fetchall()

    async def get_competition(self, competition_id: int) -> Any:
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM competitions WHERE id = ?", (competition_id,))
            return await cursor.fetchone()

    async def create_robot(self, name: str, description: str, owner_telegram_id: int) -> str:
        async with self.connect() as db:
            try:
                cursor = await db.execute(
                    "INSERT INTO robots (name, description, owner_telegram_id) VALUES (?, ?, ?)",
                    (name, description, owner_telegram_id),
                )
                await db.commit()
                return str(cursor.lastrowid)
            except aiosqlite.IntegrityError:
                return "duplicate"

    async def list_user_robots(self, owner_telegram_id: int) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM robots WHERE owner_telegram_id = ? ORDER BY id DESC",
                (owner_telegram_id,),
            )
            return await cursor.fetchall()

    async def get_robot_profile(self, robot_id: int) -> dict[str, Any] | None:
        """Devuelve estadísticas e historial del robot a partir de resultados válidos."""
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT robots.*, users.first_name, users.username
                FROM robots
                JOIN users ON users.telegram_id = robots.owner_telegram_id
                WHERE robots.id = ?
                """,
                (robot_id,),
            )
            robot = await cursor.fetchone()
            if not robot:
                return None

            cursor = await db.execute(
                """
                SELECT matches.id, matches.title, matches.game, matches.scheduled_at,
                       results.winner, results.details,
                       competitions.name AS competition_name
                FROM matches
                JOIN results ON results.match_id = matches.id
                LEFT JOIN competitions ON competitions.id = matches.competition_id
                WHERE matches.status = 'finished'
                ORDER BY matches.scheduled_at DESC, matches.id DESC
                """
            )
            completed_matches = await cursor.fetchall()

        import re
        history = []
        robot_name = robot["name"].strip().casefold()
        wins = 0
        losses = 0
        for match in completed_matches:
            participants = re.split(
                r"\s+vs\.?\s+", match["title"], maxsplit=1, flags=re.IGNORECASE
            )
            if len(participants) != 2:
                continue
            left, right = (name.strip().casefold() for name in participants)
            winner = match["winner"].strip().casefold()
            if robot_name not in (left, right) or winner not in (left, right):
                continue
            won = winner == robot_name
            if won:
                wins += 1
            else:
                losses += 1
            history.append({
                "match_id": match["id"],
                "title": match["title"],
                "game": match["game"],
                "scheduled_at": match["scheduled_at"],
                "winner": match["winner"],
                "details": match["details"],
                "competition_name": match["competition_name"],
                "won": won,
            })

        played = wins + losses
        return {
            "robot": robot,
            "played": played,
            "wins": wins,
            "losses": losses,
            "win_rate": (wins / played * 100) if played else 0,
            "history": history[:10],
        }

    async def get_global_ranking(self) -> list[dict[str, Any]]:
        """Calcula estadísticas globales de todos los robots registrados."""
        import re

        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT id, name FROM robots ORDER BY name COLLATE NOCASE, id"
            )
            robots = await cursor.fetchall()
            cursor = await db.execute(
                """
                SELECT matches.title, results.winner
                FROM matches
                JOIN results ON results.match_id = matches.id
                WHERE matches.status = 'finished'
                ORDER BY matches.id
                """
            )
            completed_matches = await cursor.fetchall()

        ranking = {
            row["id"]: {
                "robot_id": row["id"], "name": row["name"],
                "played": 0, "wins": 0, "losses": 0, "points": 0,
            }
            for row in robots
        }
        by_name: dict[str, list[dict[str, Any]]] = {}
        for item in ranking.values():
            by_name.setdefault(item["name"].strip().casefold(), []).append(item)

        for match in completed_matches:
            participants = re.split(
                r"\s+vs\.?\s+", match["title"], maxsplit=1, flags=re.IGNORECASE
            )
            if len(participants) != 2:
                continue
            left, right = (name.strip().casefold() for name in participants)
            winner = match["winner"].strip().casefold()
            if left == right or winner not in (left, right):
                continue
            left_robots = by_name.get(left, [])
            right_robots = by_name.get(right, [])
            if not left_robots or not right_robots:
                continue
            for item in left_robots:
                item["played"] += 1
                if winner == left:
                    item["wins"] += 1
                    item["points"] += 3
                else:
                    item["losses"] += 1
            for item in right_robots:
                item["played"] += 1
                if winner == right:
                    item["wins"] += 1
                    item["points"] += 3
                else:
                    item["losses"] += 1

        for item in ranking.values():
            played = item["played"]
            item["win_rate"] = (item["wins"] / played * 100) if played else 0

        return sorted(
            ranking.values(),
            key=lambda item: (
                -item["points"], -item["wins"], -item["win_rate"],
                -item["played"], item["name"].casefold(), item["robot_id"],
            ),
        )

    async def register_robot_for_competition(self, competition_id: int, robot_id: int, owner_telegram_id: int) -> str:
        async with self.connect() as db:
            cursor = await db.execute("SELECT status FROM competitions WHERE id = ?", (competition_id,))
            competition = await cursor.fetchone()
            if not competition:
                return "competition_not_found"
            if competition["status"] != "registration":
                return "registration_closed"
            cursor = await db.execute(
                "SELECT id FROM robots WHERE id = ? AND owner_telegram_id = ?",
                (robot_id, owner_telegram_id),
            )
            if not await cursor.fetchone():
                return "robot_not_found"
            try:
                await db.execute(
                    "INSERT INTO competition_robots (competition_id, robot_id) VALUES (?, ?)",
                    (competition_id, robot_id),
                )
                await db.commit()
                return "ok"
            except aiosqlite.IntegrityError:
                return "already_registered"

    async def list_competition_robots(self, competition_id: int) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT robots.id, robots.name, robots.description, users.first_name, users.username
                FROM competition_robots
                JOIN robots ON robots.id = competition_robots.robot_id
                JOIN users ON users.telegram_id = robots.owner_telegram_id
                WHERE competition_robots.competition_id = ?
                ORDER BY robots.id
                """,
                (competition_id,),
            )
            return await cursor.fetchall()

    async def get_competition_standings(self, competition_id: int) -> list[dict[str, Any]]:
        """Calcula la tabla usando solo resultados válidos de combates finalizados."""
        import re

        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT robots.id, robots.name
                FROM competition_robots
                JOIN robots ON robots.id = competition_robots.robot_id
                WHERE competition_robots.competition_id = ?
                ORDER BY robots.name COLLATE NOCASE
                """,
                (competition_id,),
            )
            robots = await cursor.fetchall()
            standings = {
                row["name"].casefold(): {
                    "robot_id": row["id"], "name": row["name"],
                    "played": 0, "wins": 0, "losses": 0, "points": 0,
                }
                for row in robots
            }
            cursor = await db.execute(
                """
                SELECT matches.title, results.winner
                FROM matches
                JOIN results ON results.match_id = matches.id
                WHERE matches.competition_id = ? AND matches.status = 'finished'
                """,
                (competition_id,),
            )
            results = await cursor.fetchall()

        for result in results:
            participants = re.split(r"\s+vs\.?\s+", result["title"], maxsplit=1, flags=re.IGNORECASE)
            if len(participants) != 2:
                continue
            left, right = (name.strip().casefold() for name in participants)
            winner = result["winner"].strip().casefold()
            if left not in standings or right not in standings or winner not in (left, right):
                continue
            standings[left]["played"] += 1
            standings[right]["played"] += 1
            winner_row = standings[winner]
            loser_row = standings[right if winner == left else left]
            winner_row["wins"] += 1
            winner_row["points"] += 3
            loser_row["losses"] += 1

        return sorted(
            standings.values(),
            key=lambda item: (-item["points"], -item["wins"], -item["played"], item["name"].casefold()),
        )

    async def set_competition_status(self, competition_id: int, status: str, admin_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute("UPDATE competitions SET status = ? WHERE id = ?", (status, competition_id))
            if cursor.rowcount == 0:
                return False
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "update_competition_status", competition_id, status),
            )
            await db.commit()
            return True

    async def register_user(
        self, telegram_id: int, username: str | None, first_name: str
    ) -> None:
        async with self.connect() as db:
            await db.execute(
                """
                INSERT INTO users (telegram_id, username, first_name)
                VALUES (?, ?, ?)
                ON CONFLICT(telegram_id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name
                """,
                (telegram_id, username, first_name),
            )
            await db.commit()

    async def get_user(self, telegram_id: int) -> Any:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
            )
            return await cursor.fetchone()

    async def create_match(
        self, title: str, game: str, scheduled_at: str, admin_id: int,
        competition_id: int | None = None,
    ) -> int | str:
        async with self.connect() as db:
            if competition_id is not None:
                cursor = await db.execute(
                    "SELECT status FROM competitions WHERE id = ?", (competition_id,)
                )
                competition = await cursor.fetchone()
                if not competition:
                    return "competition_not_found"
                if competition["status"] not in ("registration", "active"):
                    return "competition_inactive"
            cursor = await db.execute(
                """
                INSERT INTO matches (title, game, scheduled_at, created_by, competition_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (title, game, scheduled_at, admin_id, competition_id),
            )
            match_id = int(cursor.lastrowid)
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "create_match", match_id, title),
            )
            await db.commit()
            return match_id

    async def list_matches(self, limit: int = 10) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT matches.*, competitions.name AS competition_name
                FROM matches
                LEFT JOIN competitions ON competitions.id = matches.competition_id
                WHERE matches.status IN ('scheduled', 'live')
                ORDER BY matches.scheduled_at ASC, matches.id ASC LIMIT ?
                """,
                (limit,),
            )
            return await cursor.fetchall()

    async def list_competition_matches(self, competition_id: int) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT matches.*, results.winner, results.details AS result_details
                FROM matches
                LEFT JOIN results ON results.match_id = matches.id
                WHERE matches.competition_id = ?
                ORDER BY matches.scheduled_at ASC, matches.id ASC
                """,
                (competition_id,),
            )
            return await cursor.fetchall()

    async def add_stream(
        self, match_id: int, platform: str, url: str, admin_id: int
    ) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT id FROM matches WHERE id = ?", (match_id,)
            )
            if not await cursor.fetchone():
                return False
            await db.execute(
                """
                INSERT INTO streams (match_id, platform, url, created_by)
                VALUES (?, ?, ?, ?)
                """,
                (match_id, platform, url, admin_id),
            )
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "add_stream", match_id, platform),
            )
            await db.commit()
            return True

    async def list_streams(self, limit: int = 10) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT streams.*, matches.title
                FROM streams JOIN matches ON matches.id = streams.match_id
                ORDER BY streams.id DESC LIMIT ?
                """,
                (limit,),
            )
            return await cursor.fetchall()

    async def publish_result(
        self, match_id: int, winner: str, details: str, admin_id: int
    ) -> str:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT status FROM matches WHERE id = ?", (match_id,)
            )
            match = await cursor.fetchone()
            if not match:
                return "not_found"
            if match["status"] == "finished":
                return "already_finished"
            await db.execute(
                """
                INSERT INTO results (match_id, winner, details, published_by)
                VALUES (?, ?, ?, ?)
                """,
                (match_id, winner, details, admin_id),
            )
            await db.execute(
                "UPDATE matches SET status = 'finished' WHERE id = ?", (match_id,)
            )
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "publish_result", match_id, winner),
            )
            await db.commit()
            return "ok"

    async def list_results(self, limit: int = 10) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT results.*, matches.title, matches.game
                FROM results JOIN matches ON matches.id = results.match_id
                ORDER BY results.id DESC LIMIT ?
                """,
                (limit,),
            )
            return await cursor.fetchall()
