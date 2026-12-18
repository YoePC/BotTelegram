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
                """
            )
            await db.commit()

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
        self, title: str, game: str, scheduled_at: str, admin_id: int
    ) -> int:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                INSERT INTO matches (title, game, scheduled_at, created_by)
                VALUES (?, ?, ?, ?)
                """,
                (title, game, scheduled_at, admin_id),
            )
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "create_match", cursor.lastrowid, title),
            )
            await db.commit()
            return int(cursor.lastrowid)

    async def list_matches(self, limit: int = 10) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT * FROM matches
                WHERE status IN ('scheduled', 'live')
                ORDER BY scheduled_at ASC, id ASC LIMIT ?
                """,
                (limit,),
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
