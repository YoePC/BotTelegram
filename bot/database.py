from pathlib import Path
import re
from typing import Any
from contextlib import asynccontextmanager

import aiosqlite

from bot.betting_time import is_betting_time_open
from bot.payment_security import encrypt_payment_details, decrypt_payment_details


MAX_SAFE_MONEY = 9_007_199_254_740_991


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
                    display_name TEXT,
                    is_banned INTEGER NOT NULL DEFAULT 0,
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

                CREATE TABLE IF NOT EXISTS wallets (
                    telegram_id INTEGER PRIMARY KEY REFERENCES users(telegram_id) ON DELETE CASCADE,
                    balance INTEGER NOT NULL DEFAULT 1000 CHECK(balance >= 0),
                    depleted_at TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS bets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
                    robot_side TEXT NOT NULL CHECK(robot_side IN ('A', 'B')),
                    amount INTEGER NOT NULL CHECK(amount >= 10 AND amount % 10 = 0),
                    status TEXT NOT NULL DEFAULT 'waiting'
                        CHECK(status IN ('waiting', 'matched', 'won', 'lost', 'refunded')),
                    opponent_bet_id INTEGER REFERENCES bets(id),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    settled_at TEXT,
                    UNIQUE(match_id, user_id)
                );

                CREATE INDEX IF NOT EXISTS idx_bets_queue
                    ON bets(match_id, robot_side, amount, status, id);

                CREATE TABLE IF NOT EXISTS wallet_transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(telegram_id),
                    amount INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS bet_commissions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id INTEGER NOT NULL REFERENCES matches(id),
                    bet_id INTEGER NOT NULL REFERENCES bets(id),
                    amount INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS payment_methods (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    currency TEXT NOT NULL CHECK(currency IN ('USD', 'DOP', 'CUP')),
                    instructions TEXT NOT NULL,
                    recipient_label TEXT NOT NULL DEFAULT '',
                    recipient_details TEXT NOT NULL DEFAULT '',
                    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
                    created_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS payout_destinations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
                    kind TEXT NOT NULL CHECK(kind IN ('bank_account', 'zelle')),
                    currency TEXT NOT NULL CHECK(currency IN ('USD', 'DOP', 'CUP')),
                    holder_name TEXT NOT NULL,
                    details TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_payout_destinations_user
                    ON payout_destinations(user_id, is_active, id);


                CREATE TABLE IF NOT EXISTS cash_accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(telegram_id),
                    currency TEXT NOT NULL CHECK(currency IN ('USD', 'DOP', 'CUP')),
                    balance_minor INTEGER NOT NULL DEFAULT 0 CHECK(balance_minor >= 0),
                    reserved_minor INTEGER NOT NULL DEFAULT 0 CHECK(reserved_minor >= 0 AND reserved_minor <= balance_minor),
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, currency)
                );
                CREATE TABLE IF NOT EXISTS cash_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(telegram_id),
                    currency TEXT NOT NULL CHECK(currency IN ('USD', 'DOP', 'CUP')),
                    amount_minor INTEGER NOT NULL CHECK(amount_minor != 0),
                    kind TEXT NOT NULL,
                    reference_type TEXT NOT NULL,
                    reference_id INTEGER NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_cash_ledger_user ON cash_ledger(user_id, currency, id);
                CREATE TABLE IF NOT EXISTS payout_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(telegram_id),
                    destination_id INTEGER NOT NULL REFERENCES payout_destinations(id),
                    currency TEXT NOT NULL CHECK(currency IN ('USD', 'DOP', 'CUP')),
                    amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
                    destination_snapshot TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending_review' CHECK(status IN ('pending_review', 'approved', 'paid', 'rejected', 'cancelled')),
                    requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    reviewed_by INTEGER,
                    reviewed_at TEXT,
                    review_note TEXT NOT NULL DEFAULT '',
                    paid_by INTEGER,
                    paid_at TEXT,
                    payment_reference TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_payout_requests_status ON payout_requests(status, id);

                CREATE TABLE IF NOT EXISTS deposit_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(telegram_id),
                    payment_method_id INTEGER NOT NULL REFERENCES payment_methods(id),
                    currency TEXT NOT NULL CHECK(currency IN ('USD', 'DOP', 'CUP')),
                    amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
                    reference TEXT NOT NULL DEFAULT '',
                    proof_file_id TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending_review'
                        CHECK(status IN ('pending_review', 'verified', 'rejected')),
                    reviewed_by INTEGER,
                    review_note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    reviewed_at TEXT
                );
                """
            )
            user_columns = await db.execute("PRAGMA table_info(users)")
            user_column_names = {row["name"] for row in await user_columns.fetchall()}
            if "display_name" not in user_column_names:
                await db.execute("ALTER TABLE users ADD COLUMN display_name TEXT")
            if "is_banned" not in user_column_names:
                await db.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER NOT NULL DEFAULT 0")

            columns = await db.execute("PRAGMA table_info(matches)")
            column_names = {row["name"] for row in await columns.fetchall()}
            if "competition_id" not in column_names:
                await db.execute(
                    "ALTER TABLE matches ADD COLUMN competition_id INTEGER REFERENCES competitions(id)"
                )
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_matches_competition ON matches(competition_id)"
            )

            match_columns = await db.execute("PRAGMA table_info(matches)")
            match_column_names = {row["name"] for row in await match_columns.fetchall()}
            for column in ("robot_a_id", "robot_b_id"):
                if column not in match_column_names:
                    await db.execute(f"ALTER TABLE matches ADD COLUMN {column} INTEGER REFERENCES robots(id)")
            result_columns = await db.execute("PRAGMA table_info(results)")
            result_column_names = {row["name"] for row in await result_columns.fetchall()}
            if "winner_robot_id" not in result_column_names:
                await db.execute("ALTER TABLE results ADD COLUMN winner_robot_id INTEGER REFERENCES robots(id)")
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

    async def list_robots(self) -> list[Any]:
        """Lista todos los robots con datos básicos del propietario."""
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT robots.*, users.first_name, users.display_name, users.username
                FROM robots JOIN users ON users.telegram_id = robots.owner_telegram_id
                ORDER BY robots.name COLLATE NOCASE, robots.id
                """
            )
            return await cursor.fetchall()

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
                SELECT robots.*, users.first_name, users.display_name, users.username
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
                SELECT robots.id, robots.name, robots.description, users.first_name, users.display_name, users.username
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
            await db.execute(
                "INSERT OR IGNORE INTO wallets (telegram_id, balance) VALUES (?, 1000)",
                (telegram_id,),
            )
            await db.commit()

    async def get_user(self, telegram_id: int) -> Any:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
            )
            return await cursor.fetchone()

    async def set_user_display_name(self, telegram_id: int, display_name: str) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "UPDATE users SET display_name = ? WHERE telegram_id = ?",
                (display_name, telegram_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def list_users(self, limit: int = 10, offset: int = 0, banned_only: bool | None = None) -> list[Any]:
        query = "SELECT * FROM users"
        params: list[Any] = []
        if banned_only is not None:
            query += " WHERE is_banned = ?"
            params.append(1 if banned_only else 0)
        query += " ORDER BY created_at DESC, telegram_id DESC LIMIT ? OFFSET ?"
        params.extend([max(1, min(limit, 50)), max(0, offset)])
        async with self.connect() as db:
            cursor = await db.execute(query, params)
            return await cursor.fetchall()

    async def search_users(self, term: str, limit: int = 10) -> list[Any]:
        value = term.strip()
        if not value:
            return []
        pattern = f"%{value}%"
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT * FROM users
                WHERE CAST(telegram_id AS TEXT) LIKE ?
                   OR COALESCE(display_name, '') LIKE ?
                   OR COALESCE(first_name, '') LIKE ?
                   OR COALESCE(username, '') LIKE ?
                ORDER BY created_at DESC, telegram_id DESC
                LIMIT ?
                """,
                (pattern, pattern, pattern, pattern, max(1, min(limit, 25))),
            )
            return await cursor.fetchall()

    async def count_users(self, banned_only: bool | None = None) -> int:
        query = "SELECT COUNT(*) FROM users"
        params: tuple[Any, ...] = ()
        if banned_only is not None:
            query += " WHERE is_banned = ?"
            params = (1 if banned_only else 0,)
        async with self.connect() as db:
            cursor = await db.execute(query, params)
            row = await cursor.fetchone()
            return int(row[0])

    async def set_user_banned(self, telegram_id: int, banned: bool) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "UPDATE users SET is_banned = ? WHERE telegram_id = ?",
                (1 if banned else 0, telegram_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def create_match(
        self, title: str, game: str, scheduled_at: str, admin_id: int,
        competition_id: int | None = None, robot_a_id: int | None = None,
        robot_b_id: int | None = None,
    ) -> int | str:
        if (robot_a_id is None) != (robot_b_id is None) or (robot_a_id is not None and robot_a_id == robot_b_id):
            return "invalid_participants"
        async with self.connect() as db:
            if robot_a_id is not None:
                cursor = await db.execute("SELECT id FROM robots WHERE id IN (?, ?)", (robot_a_id, robot_b_id))
                if len(await cursor.fetchall()) != 2:
                    return "robot_not_found"
            if competition_id is not None:
                cursor = await db.execute(
                    "SELECT status FROM competitions WHERE id = ?", (competition_id,)
                )
                competition = await cursor.fetchone()
                if not competition:
                    return "competition_not_found"
                if competition["status"] not in ("registration", "active"):
                    return "competition_inactive"
                if robot_a_id is not None:
                    cursor = await db.execute(
                        "SELECT robot_id FROM competition_robots WHERE competition_id = ? AND robot_id IN (?, ?)",
                        (competition_id, robot_a_id, robot_b_id),
                    )
                    if len(await cursor.fetchall()) != 2:
                        return "robots_not_registered"
            cursor = await db.execute(
                """
                INSERT INTO matches (title, game, scheduled_at, created_by, competition_id, robot_a_id, robot_b_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (title, game, scheduled_at, admin_id, competition_id, robot_a_id, robot_b_id),
            )
            match_id = int(cursor.lastrowid)
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "create_match", match_id, title),
            )
            await db.commit()
            return match_id

    async def list_matches(self, limit: int = 10, include_all: bool = False) -> list[Any]:
        async with self.connect() as db:
            query = """
                SELECT matches.*, competitions.name AS competition_name
                FROM matches
                LEFT JOIN competitions ON competitions.id = matches.competition_id
            """
            if not include_all:
                query += " WHERE matches.status IN ('scheduled', 'live')"
            query += " ORDER BY matches.scheduled_at ASC, matches.id ASC LIMIT ?"
            cursor = await db.execute(query, (limit,))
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
        self, match_id: int, winner: str, details: str, admin_id: int,
        winner_robot_id: int | None = None,
    ) -> str:
        import re

        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT * FROM matches WHERE id = ?", (match_id,)
            )
            match = await cursor.fetchone()
            if not match:
                await db.rollback()
                return "not_found"
            if match["status"] == "finished":
                await db.rollback()
                return "already_finished"

            participants = re.split(
                r"\s+vs\.?\s+", match["title"], maxsplit=1, flags=re.IGNORECASE
            )
            if len(participants) != 2:
                await db.rollback()
                return "invalid_match_title"
            left, right = (part.strip().casefold() for part in participants)
            normalized_winner = winner.strip().casefold()
            is_draw = normalized_winner in ("empate", "cancelado", "cancelada")
            if match["robot_a_id"] is not None and not is_draw and winner_robot_id is None:
                await db.rollback()
                return "winner_robot_required"
            if winner_robot_id is not None:
                if is_draw or winner_robot_id not in (match["robot_a_id"], match["robot_b_id"]):
                    await db.rollback()
                    return "invalid_winner"
                cursor = await db.execute("SELECT name FROM robots WHERE id = ?", (winner_robot_id,))
                winner_row = await cursor.fetchone()
                if not winner_row or winner_row["name"].strip().casefold() != normalized_winner:
                    await db.rollback()
                    return "invalid_winner"
            elif not is_draw and normalized_winner not in (left, right):
                await db.rollback()
                return "invalid_winner"

            cursor = await db.execute(
                "SELECT * FROM bets WHERE match_id = ? AND status IN ('waiting', 'matched') ORDER BY id",
                (match_id,),
            )
            active_bets = await cursor.fetchall()
            if is_draw:
                for bet in active_bets:
                    await db.execute(
                        "UPDATE wallets SET balance = balance + ? WHERE telegram_id = ?",
                        (bet["amount"], bet["user_id"]),
                    )
                    await db.execute(
                        "INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (?, ?, 'refund', ?)",
                        (bet["user_id"], bet["amount"], f"Reembolso por empate/cancelación del combate #{match_id}"),
                    )
                    await db.execute(
                        "UPDATE bets SET status = 'refunded', settled_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (bet["id"],),
                    )
            else:
                # Reembolsar primero las apuestas que nunca encontraron contrincante.
                for bet in active_bets:
                    if bet["status"] == "waiting":
                        await db.execute(
                            "UPDATE wallets SET balance = balance + ? WHERE telegram_id = ?",
                            (bet["amount"], bet["user_id"]),
                        )
                        await db.execute(
                            "INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (?, ?, 'refund', ?)",
                            (bet["user_id"], bet["amount"], f"Apuesta sin rival; reembolso del combate #{match_id}"),
                        )
                        await db.execute(
                            "UPDATE bets SET status = 'refunded', settled_at = CURRENT_TIMESTAMP WHERE id = ?",
                            (bet["id"],),
                        )

                cursor = await db.execute(
                    """
                    SELECT b.*, m.user_id AS opponent_user_id, m.robot_side AS opponent_side
                    FROM bets b
                    JOIN bets m ON m.id = b.opponent_bet_id
                    WHERE b.match_id = ? AND b.status = 'matched' AND b.id < m.id
                    ORDER BY b.id
                    """,
                    (match_id,),
                )
                pairs = await cursor.fetchall()
                for bet in pairs:
                    winning_side = ("A" if winner_robot_id == match["robot_a_id"] else "B") if winner_robot_id is not None else ("A" if normalized_winner == left else "B")
                    winner_bet = bet if bet["robot_side"] == winning_side else None
                    winner_user = bet["user_id"] if winner_bet else bet["opponent_user_id"]
                    winner_bet_id = bet["id"] if winner_bet else bet["opponent_bet_id"]
                    payout = (bet["amount"] * 19) // 10
                    commission = bet["amount"] * 2 - payout
                    await db.execute(
                        "UPDATE wallets SET balance = balance + ? WHERE telegram_id = ?",
                        (payout, winner_user),
                    )
                    await db.execute(
                        "INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (?, ?, 'bet_prize', ?)",
                        (winner_user, payout, f"Premio por apuesta ganadora en combate #{match_id}"),
                    )
                    await db.execute(
                        "INSERT INTO bet_commissions (match_id, bet_id, amount) VALUES (?, ?, ?)",
                        (match_id, winner_bet_id, commission),
                    )
                    await db.execute(
                        "INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (NULL, ?, 'admin_commission', ?)",
                        (commission, f"Comisión del combate #{match_id}"),
                    )
                    await db.execute(
                        "UPDATE bets SET status = CASE WHEN id IN (?, ?) THEN CASE WHEN user_id = ? THEN 'won' ELSE 'lost' END ELSE status END, settled_at = CURRENT_TIMESTAMP WHERE id IN (?, ?)",
                        (bet["id"], bet["opponent_bet_id"], winner_user, bet["id"], bet["opponent_bet_id"]),
                    )

            await db.execute(
                """
                UPDATE wallets SET depleted_at = CURRENT_TIMESTAMP
                WHERE balance = 0 AND depleted_at IS NULL
                  AND telegram_id NOT IN (
                    SELECT user_id FROM bets WHERE status IN ('waiting', 'matched')
                  )
                """
            )
            await db.execute(
                "INSERT INTO results (match_id, winner, details, published_by, winner_robot_id) VALUES (?, ?, ?, ?, ?)",
                (match_id, winner, details, admin_id, winner_robot_id),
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

    async def set_match_live(self, match_id: int, admin_id: int) -> tuple[str, int]:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT status FROM matches WHERE id = ?", (match_id,)
            )
            match = await cursor.fetchone()
            if not match:
                await db.rollback()
                return "not_found", 0
            if match["status"] != "scheduled":
                await db.rollback()
                return "invalid_status", 0

            cursor = await db.execute(
                "SELECT * FROM bets WHERE match_id = ? AND status = 'waiting'",
                (match_id,),
            )
            waiting = await cursor.fetchall()
            for bet in waiting:
                await db.execute(
                    "UPDATE wallets SET balance = balance + ? WHERE telegram_id = ?",
                    (bet["amount"], bet["user_id"]),
                )
                await db.execute(
                    "INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (?, ?, 'refund', ?)",
                    (bet["user_id"], bet["amount"], f"Reembolso: el combate #{match_id} comenzó sin rival"),
                )
                await db.execute(
                    "UPDATE bets SET status = 'refunded', settled_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (bet["id"],),
                )
            await db.execute(
                "UPDATE matches SET status = 'live' WHERE id = ?", (match_id,)
            )
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "start_match", match_id, "Apuestas cerradas"),
            )
            await db.commit()
            return "ok", len(waiting)

    async def get_wallet(self, telegram_id: int) -> Any:
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT balance, depleted_at FROM wallets WHERE telegram_id = ?",
                (telegram_id,),
            )
            return await cursor.fetchone()

    async def claim_recharge(self, telegram_id: int) -> tuple[str, int]:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                "SELECT balance, depleted_at FROM wallets WHERE telegram_id = ?",
                (telegram_id,),
            )
            wallet = await cursor.fetchone()
            if not wallet:
                await db.rollback()
                return "wallet_not_found", 0
            if wallet["balance"] > 0:
                await db.rollback()
                return "not_empty", wallet["balance"]

            cursor = await db.execute(
                "SELECT COUNT(*) AS total FROM bets WHERE user_id = ? AND status IN ('waiting', 'matched')",
                (telegram_id,),
            )
            if (await cursor.fetchone())["total"]:
                await db.rollback()
                return "active_bets", 0

            if not wallet["depleted_at"]:
                await db.execute(
                    "UPDATE wallets SET depleted_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
                    (telegram_id,),
                )
                await db.commit()
                return "waiting", 20

            cursor = await db.execute(
                "SELECT CAST((julianday('now') - julianday(depleted_at)) * 86400 AS INTEGER) AS elapsed FROM wallets WHERE telegram_id = ?",
                (telegram_id,),
            )
            elapsed = (await cursor.fetchone())["elapsed"] or 0
            if elapsed < 1200:
                await db.rollback()
                return "waiting", max(1, 1200 - elapsed)

            await db.execute(
                "UPDATE wallets SET balance = 500, depleted_at = NULL WHERE telegram_id = ?",
                (telegram_id,),
            )
            await db.execute(
                "INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (?, 500, 'recharge', 'Recarga gratuita de prueba')",
                (telegram_id,),
            )
            await db.commit()
            return "ok", 500

    async def place_bet(
        self, match_id: int, user_id: int, side: str, amount: int
    ) -> dict[str, Any]:
        import re
        side = side.upper()
        if amount < 10 or amount % 10: return {"status": "invalid_amount"}
        if side not in ("A", "B"): return {"status": "invalid_side"}
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT m.title, m.status, m.scheduled_at, c.status AS competition_status
                   FROM matches m LEFT JOIN competitions c ON c.id = m.competition_id
                   WHERE m.id = ?""", (match_id,))
            match = await cursor.fetchone()
            if not match:
                await db.rollback()
                return {"status": "match_not_found"}
            if match["status"] != "scheduled" or not is_betting_time_open(match["scheduled_at"]) or match["competition_status"] not in (None, "registration"):
                await db.rollback()
                return {"status": "betting_closed"}
            if len(re.split(r"\s+vs\.?\s+", match["title"], maxsplit=1, flags=re.I)) != 2:
                await db.rollback()
                return {"status": "invalid_match_title"}
            cursor = await db.execute("SELECT id FROM bets WHERE match_id = ? AND user_id = ?", (match_id, user_id))
            if await cursor.fetchone():
                await db.rollback()
                return {"status": "already_bet"}
            cursor = await db.execute("SELECT balance FROM wallets WHERE telegram_id = ?", (user_id,))
            wallet = await cursor.fetchone()
            if not wallet or wallet["balance"] < amount:
                await db.rollback()
                return {"status": "insufficient_balance"}
            await db.execute(
                """UPDATE wallets SET balance = balance - ?,
                   depleted_at = CASE WHEN balance - ? = 0 THEN CURRENT_TIMESTAMP ELSE depleted_at END
                   WHERE telegram_id = ?""", (amount, amount, user_id))
            await db.execute(
                "INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (?, ?, 'bet_lock', ?)",
                (user_id, -amount, f"Apuesta en Tope #{match_id}"))
            cursor = await db.execute(
                "INSERT INTO bets (match_id, user_id, robot_side, amount) VALUES (?, ?, ?, ?)",
                (match_id, user_id, side, amount))
            bet_id = int(cursor.lastrowid)
            await db.commit()
            return {"status": "waiting", "bet_id": bet_id, "opponent_user_id": None, "amount": amount, "side": side}

    async def raise_bet(self, bet_id: int, user_id: int, new_amount: int) -> dict[str, Any]:
        """Aumenta una apuesta pendiente sin emparejarla automáticamente."""
        if new_amount < 10 or new_amount % 10:
            return {"status": "invalid_amount"}
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT b.*, m.status AS match_status, m.scheduled_at,
                          c.status AS competition_status
                   FROM bets b JOIN matches m ON m.id = b.match_id
                   LEFT JOIN competitions c ON c.id = m.competition_id
                   WHERE b.id = ? AND b.user_id = ?""", (bet_id, user_id))
            bet = await cursor.fetchone()
            if not bet:
                await db.rollback()
                return {"status": "bet_not_found"}
            if bet["status"] != "waiting":
                await db.rollback()
                return {"status": "not_waiting"}
            if bet["match_status"] != "scheduled" or not is_betting_time_open(bet["scheduled_at"]) or bet["competition_status"] not in (None, "registration"):
                await db.rollback()
                return {"status": "betting_closed"}
            old = int(bet["amount"])
            if new_amount <= old:
                await db.rollback()
                return {"status": "not_increased"}
            difference = new_amount - old
            cursor = await db.execute("SELECT balance FROM wallets WHERE telegram_id = ?", (user_id,))
            wallet = await cursor.fetchone()
            if not wallet or int(wallet["balance"]) < difference:
                await db.rollback()
                return {"status": "insufficient_balance"}
            balance = int(wallet["balance"]) - difference
            await db.execute("UPDATE wallets SET balance = ?, depleted_at = CASE WHEN ? = 0 THEN CURRENT_TIMESTAMP ELSE depleted_at END WHERE telegram_id = ?", (balance, balance, user_id))
            await db.execute("INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (?, ?, 'bet_raise', ?)", (user_id, -difference, f"Aumento de apuesta #{bet_id} en Tope #{bet['match_id']}"))
            await db.execute("UPDATE bets SET amount = ? WHERE id = ?", (new_amount, bet_id))
            await db.commit()
            return {"status": "waiting", "bet_id": bet_id, "opponent_user_id": None, "old_amount": old, "amount": new_amount, "difference": difference, "side": bet["robot_side"]}

    async def list_open_bets(self, match_id: int) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT b.id, b.match_id, b.user_id, b.robot_side, b.amount,
                          u.first_name, u.display_name, u.username
                   FROM bets b JOIN users u ON u.telegram_id = b.user_id
                   WHERE b.match_id = ? AND b.status = 'waiting'
                   ORDER BY b.id ASC""", (match_id,))
            return await cursor.fetchall()

    async def accept_bet(self, bet_id: int, user_id: int) -> dict[str, Any]:
        """Acepta una apuesta concreta por el mismo importe y el lado opuesto."""
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cursor = await db.execute(
                """SELECT b.*, m.status AS match_status, m.scheduled_at,
                          c.status AS competition_status
                   FROM bets b JOIN matches m ON m.id = b.match_id
                   LEFT JOIN competitions c ON c.id = m.competition_id
                   WHERE b.id = ?""", (bet_id,))
            bet = await cursor.fetchone()
            if not bet:
                await db.rollback()
                return {"status": "bet_not_found"}
            if bet["status"] != "waiting":
                await db.rollback()
                return {"status": "not_available"}
            if int(bet["user_id"]) == user_id:
                await db.rollback()
                return {"status": "own_bet"}
            if bet["match_status"] != "scheduled" or not is_betting_time_open(bet["scheduled_at"]) or bet["competition_status"] not in (None, "registration"):
                await db.rollback()
                return {"status": "betting_closed"}
            cursor = await db.execute("SELECT id FROM bets WHERE match_id = ? AND user_id = ?", (bet["match_id"], user_id))
            if await cursor.fetchone():
                await db.rollback()
                return {"status": "already_bet"}
            amount = int(bet["amount"])
            cursor = await db.execute("SELECT balance FROM wallets WHERE telegram_id = ?", (user_id,))
            wallet = await cursor.fetchone()
            if not wallet or int(wallet["balance"]) < amount:
                await db.rollback()
                return {"status": "insufficient_balance"}
            balance = int(wallet["balance"]) - amount
            await db.execute("UPDATE wallets SET balance = ?, depleted_at = CASE WHEN ? = 0 THEN CURRENT_TIMESTAMP ELSE depleted_at END WHERE telegram_id = ?", (balance, balance, user_id))
            await db.execute("INSERT INTO wallet_transactions (user_id, amount, kind, details) VALUES (?, ?, 'bet_lock', ?)", (user_id, -amount, f"Aceptación de apuesta #{bet_id} en Tope #{bet['match_id']}"))
            opposite = "B" if bet["robot_side"] == "A" else "A"
            cursor = await db.execute("INSERT INTO bets (match_id, user_id, robot_side, amount, status, opponent_bet_id) VALUES (?, ?, ?, ?, 'matched', ?)", (bet["match_id"], user_id, opposite, amount, bet_id))
            accepted_id = int(cursor.lastrowid)
            await db.execute("UPDATE bets SET status = 'matched', opponent_bet_id = ? WHERE id = ?", (accepted_id, bet_id))
            await db.commit()
            return {"status": "matched", "bet_id": bet_id, "accepted_bet_id": accepted_id, "match_id": bet["match_id"], "amount": amount, "opponent_user_id": bet["user_id"], "side": opposite}

    async def get_match_for_betting(self, match_id: int) -> Any:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT m.id, m.title, m.game, m.status, m.scheduled_at, m.robot_a_id, m.robot_b_id, c.status AS competition_status
                FROM matches AS m
                LEFT JOIN competitions AS c ON c.id = m.competition_id
                WHERE m.id = ?
                """,
                (match_id,),
            )
            return await cursor.fetchone()

    async def get_bet_market(self, match_id: int) -> list[dict[str, Any]]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT robot_side, amount, COUNT(*) AS total
                FROM bets
                WHERE match_id = ? AND status = 'waiting'
                GROUP BY robot_side, amount
                ORDER BY amount DESC, robot_side
                """,
                (match_id,),
            )
            return [dict(row) for row in await cursor.fetchall()]

    async def get_admin_commissions(self) -> dict[str, Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT COALESCE(SUM(amount), 0) AS total,
                       COUNT(*) AS pairs
                FROM bet_commissions
                """
            )
            row = await cursor.fetchone()
            return dict(row)

    async def list_user_bets(self, user_id: int, limit: int = 20) -> list[Any]:
        async with self.connect() as db:
            cursor = await db.execute(
                """
                SELECT b.*, m.title, m.status AS match_status
                FROM bets b JOIN matches m ON m.id = b.match_id
                WHERE b.user_id = ?
                  AND b.status NOT IN ('cancelled', 'canceled')
                ORDER BY b.id DESC LIMIT ?
                """,
                (user_id, limit),
            )
            return await cursor.fetchall()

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

    async def create_payment_method(self, name: str, kind: str, currency: str, instructions: str, recipient_label: str, recipient_details: str, admin_id: int) -> int:
        currency = currency.upper()
        if currency not in {"USD", "DOP", "CUP"}: raise ValueError("Moneda no permitida.")
        if kind not in {"transferencia", "tarjeta", "billetera", "zelle", "otro"}: raise ValueError("Tipo de método no permitido.")
        if kind == "zelle" and currency != "USD":
            raise ValueError("Zelle solo admite métodos configurados en USD.")
        if re.search(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", instructions):
            raise ValueError("No incluyas números completos de tarjetas en las instrucciones.")
        protected_details = encrypt_payment_details(recipient_details)
        async with self.connect() as db:
            cursor = await db.execute("INSERT INTO payment_methods (name, kind, currency, instructions, recipient_label, recipient_details, created_by) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (name.strip(), kind, currency, instructions.strip(), recipient_label.strip(), protected_details, admin_id))
            ident = int(cursor.lastrowid)
            await db.execute("INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)", (admin_id, "create_payment_method", ident, f"{name.strip()} [{currency}]"))
            await db.commit()
            return ident

    async def list_payment_methods(self, active_only: bool = False) -> list[Any]:
        async with self.connect() as db:
            query = "SELECT * FROM payment_methods" + (" WHERE is_active = 1" if active_only else "")
            cursor = await db.execute(query + " ORDER BY id DESC")
            rows = await cursor.fetchall()
            return [dict(row) | {"recipient_details": decrypt_payment_details(row["recipient_details"])} for row in rows]

    async def set_payment_method_active(self, method_id: int, active: bool, admin_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute("UPDATE payment_methods SET is_active = ? WHERE id = ?", (int(active), method_id))
            if cursor.rowcount != 1: return False
            await db.execute("INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)", (admin_id, "toggle_payment_method", method_id, "active" if active else "inactive"))
            await db.commit()
            return True



    async def create_payout_destination(
        self, user_id: int, kind: str, currency: str, holder_name: str,
        bank_name: str = "", account_number: str = "", zelle_contact: str = "",
    ) -> int:
        """Guarda un destino de cobro cifrado, asociado exclusivamente al usuario."""
        import json
        kind = kind.strip().lower()
        currency = currency.strip().upper()
        holder_name = holder_name.strip()
        if kind not in {"bank_account", "zelle"} or currency not in {"USD", "DOP", "CUP"}:
            raise ValueError("Tipo o moneda no válidos.")
        if kind == "zelle":
            if currency != "USD":
                raise ValueError("Zelle solo admite USD.")
            contact = zelle_contact.strip()
            if not (re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact) or re.fullmatch(r"\+?[0-9() .-]{7,20}", contact)):
                raise ValueError("Escribe un correo o teléfono Zelle válido.")
            payload = {"zelle_contact": contact}
        else:
            account = re.sub(r"[\s-]", "", account_number)
            if not bank_name.strip() or not re.fullmatch(r"[A-Za-z0-9]{5,34}", account):
                raise ValueError("Banco o número de cuenta no válido (5 a 34 caracteres alfanuméricos).")
            payload = {"bank_name": bank_name.strip()[:100], "account_number": account}
        if not 2 <= len(holder_name) <= 100:
            raise ValueError("El nombre del titular debe tener entre 2 y 100 caracteres.")
        encrypted = encrypt_payment_details(json.dumps(payload, ensure_ascii=False))
        async with self.connect() as db:
            cursor = await db.execute(
                "INSERT INTO payout_destinations (user_id, kind, currency, holder_name, details) VALUES (?, ?, ?, ?, ?)",
                (user_id, kind, currency, holder_name, encrypted),
            )
            await db.commit()
            return int(cursor.lastrowid)

    async def list_user_payout_destinations(self, user_id: int) -> list[dict[str, Any]]:
        """Devuelve solo destinos propios y enmascarados; nunca entrega secretos."""
        import json
        async with self.connect() as db:
            cursor = await db.execute(
                "SELECT id, kind, currency, holder_name, details, is_active, created_at FROM payout_destinations WHERE user_id = ? ORDER BY id DESC",
                (user_id,),
            )
            rows = await cursor.fetchall()
        output = []
        for row in rows:
            item = dict(row)
            payload = json.loads(decrypt_payment_details(item.pop("details")))
            if item["kind"] == "zelle":
                contact = payload["zelle_contact"]
                if "@" in contact:
                    left, domain = contact.split("@", 1)
                    masked = (left[:1] + "***@" + domain) if left else "***@" + domain
                else:
                    digits = re.sub(r"\D", "", contact)
                    masked = "***" + digits[-4:]
            else:
                account = payload["account_number"]
                masked = f"{payload['bank_name']} ····{account[-4:]}"
            item["masked_details"] = masked
            output.append(item)
        return output



    async def audit_payout_destination_access(self, admin_id: int, destination_id: int) -> None:
        async with self.connect() as db:
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "view_payout_destination", destination_id, "Consulta administrativa de destino de cobro"),
            )
            await db.commit()

    async def list_payout_destinations_for_admin(self, limit: int = 50) -> list[dict[str, Any]]:
        import json
        async with self.connect() as db:
            cursor = await db.execute(
                """SELECT d.*, u.username, u.first_name, u.display_name
                   FROM payout_destinations d LEFT JOIN users u
                   ON u.telegram_id = d.user_id
                   ORDER BY d.id DESC LIMIT ?""",
                (max(1, min(int(limit), 100)),),
            )
            rows = await cursor.fetchall()
        output = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(decrypt_payment_details(item["details"]))
            output.append(item)
        return output

    async def get_payout_destination_for_admin(self, destination_id: int) -> dict[str, Any] | None:
        """Solo debe llamarse desde handlers administrativos autorizados."""
        import json
        async with self.connect() as db:
            cursor = await db.execute("SELECT * FROM payout_destinations WHERE id = ? AND is_active = 1", (destination_id,))
            row = await cursor.fetchone()
        if not row:
            return None
        item = dict(row)
        item["details"] = json.loads(decrypt_payment_details(item["details"]))
        return item

    async def deactivate_payout_destination(self, user_id: int, destination_id: int) -> bool:
        async with self.connect() as db:
            cursor = await db.execute(
                "UPDATE payout_destinations SET is_active = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ? AND is_active = 1",
                (destination_id, user_id),
            )
            await db.commit()
            return cursor.rowcount == 1

    async def create_deposit_request(
        self, user_id: int, payment_method_id: int, currency: str,
        amount_minor: int, reference: str,
    ) -> int:
        currency = currency.upper()
        if currency not in {"USD", "DOP", "CUP"} or isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or not 0 < amount_minor <= MAX_SAFE_MONEY:
            raise ValueError("Moneda o importe no válido.")
        reference = reference.strip()
        if not reference or len(reference) > 160:
            raise ValueError("La referencia es obligatoria y debe tener 160 caracteres o menos.")
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            duplicate = await (await db.execute(
                """SELECT id FROM deposit_requests
                   WHERE payment_method_id = ? AND currency = ? AND reference = ?""",
                (payment_method_id, currency, reference),
            )).fetchone()
            if duplicate:
                raise ValueError("Esa referencia ya fue utilizada para este método.")
            method = await (await db.execute(
                "SELECT id FROM payment_methods WHERE id = ? AND currency = ? AND is_active = 1",
                (payment_method_id, currency),
            )).fetchone()
            if not method:
                raise ValueError("El método ya no está disponible para esa moneda.")
            cursor = await db.execute(
                """INSERT INTO deposit_requests
                (user_id, payment_method_id, currency, amount_minor, reference, status)
                VALUES (?, ?, ?, ?, ?, 'pending_review')""",
                (user_id, payment_method_id, currency, amount_minor, reference),
            )
            await db.commit()
            return int(cursor.lastrowid)

    async def list_deposit_requests(self, status: str | None = None, limit: int = 30) -> list[Any]:
        allowed = {"pending_review", "verified", "rejected"}
        if status is not None and status not in allowed:
            raise ValueError("Estado de solicitud no válido.")
        async with self.connect() as db:
            query = """SELECT d.*, u.username, u.first_name, u.display_name,
                       p.name AS method_name
                       FROM deposit_requests d
                       LEFT JOIN users u ON u.telegram_id = d.user_id
                       LEFT JOIN payment_methods p ON p.id = d.payment_method_id"""
            params: list[Any] = []
            if status:
                query += " WHERE d.status = ?"
                params.append(status)
            query += " ORDER BY d.id DESC LIMIT ?"
            params.append(max(1, min(int(limit), 100)))
            return await (await db.execute(query, params)).fetchall()

    async def review_deposit_request(
        self, request_id: int, status: str, admin_id: int, note: str = "",
    ) -> bool:
        if status not in {"verified", "rejected"}:
            raise ValueError("La revisión debe ser verified o rejected.")
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            request = await (await db.execute("SELECT * FROM deposit_requests WHERE id = ?", (request_id,))).fetchone()
            if not request or request["status"] != "pending_review":
                await db.rollback()
                return False
            if status == "verified":
                key = f"deposit:{request_id}"
                existing = await (await db.execute("SELECT id FROM cash_ledger WHERE idempotency_key = ?", (key,))).fetchone()
                if not existing:
                    account = await (await db.execute("SELECT * FROM cash_accounts WHERE user_id = ? AND currency = ?", (request["user_id"], request["currency"]))).fetchone()
                    if account:
                        balance = int(account["balance_minor"])
                        reserved = int(account["reserved_minor"])
                        next_balance = balance + int(request["amount_minor"])
                        if not 0 <= balance <= MAX_SAFE_MONEY or not 0 <= reserved <= balance or next_balance > MAX_SAFE_MONEY:
                            await db.rollback()
                            raise ValueError("Saldo monetario inconsistente.")
                        await db.execute("UPDATE cash_accounts SET balance_minor = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (next_balance, account["id"]))
                    else:
                        if not 0 < int(request["amount_minor"]) <= MAX_SAFE_MONEY:
                            await db.rollback()
                            raise ValueError("Importe monetario fuera de rango.")
                        await db.execute("INSERT INTO cash_accounts (user_id, currency, balance_minor) VALUES (?, ?, ?)", (request["user_id"], request["currency"], request["amount_minor"]))
                    await db.execute("INSERT INTO cash_ledger (user_id,currency,amount_minor,kind,reference_type,reference_id,idempotency_key) VALUES (?,?,?,?,?,?,?)", (request["user_id"],request["currency"],request["amount_minor"],"deposit_credit","deposit",request_id,key))
            await db.execute(
                """UPDATE deposit_requests SET status = ?, reviewed_by = ?, review_note = ?, reviewed_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND status = 'pending_review'""",
                (status, admin_id, note.strip()[:1000], request_id),
            )
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "review_deposit_request", request_id, status),
            )
            await db.commit()
            return True


    async def list_financial_history(self, user_id: int, kind: str = "all", status: str = "all", currency: str = "all", limit: int = 8, offset: int = 0) -> list[dict[str, Any]]:
        if kind not in {"all", "deposit", "payout"}: raise ValueError("Tipo no válido.")
        if status not in {"all", "pending_review", "verified", "rejected", "approved", "paid", "cancelled"}: raise ValueError("Estado no válido.")
        if currency not in {"all", "USD", "DOP", "CUP"}: raise ValueError("Moneda no válida.")
        limit, offset = max(1, min(int(limit), 20)), max(0, int(offset))
        async with self.connect() as db:
            items: list[dict[str, Any]] = []
            if kind in {"all", "deposit"}:
                q = "SELECT * FROM deposit_requests WHERE user_id=?"; p: list[Any] = [user_id]
                if status != "all": q += " AND status=?"; p.append(status)
                if currency != "all": q += " AND currency=?"; p.append(currency)
                rows = await (await db.execute(q, p)).fetchall()
                items += [{**dict(r), "kind": "deposit", "event_at": r["created_at"]} for r in rows]
            if kind in {"all", "payout"}:
                q = "SELECT * FROM payout_requests WHERE user_id=?"; p = [user_id]
                if status != "all": q += " AND status=?"; p.append(status)
                if currency != "all": q += " AND currency=?"; p.append(currency)
                rows = await (await db.execute(q, p)).fetchall()
                items += [{**dict(r), "kind": "payout", "event_at": r["requested_at"]} for r in rows]
            items.sort(key=lambda x: (str(x.get("event_at") or ""), int(x["id"]), x["kind"]), reverse=True)
            return items[offset:offset + limit + 1]

    async def get_financial_history_item(self, user_id: int, kind: str, request_id: int) -> dict[str, Any] | None:
        if kind not in {"deposit", "payout"}: raise ValueError("Tipo no válido.")
        table = "deposit_requests" if kind == "deposit" else "payout_requests"
        async with self.connect() as db:
            row = await (await db.execute(f"SELECT * FROM {table} WHERE id=? AND user_id=?", (request_id, user_id))).fetchone()
            return ({**dict(row), "kind": kind} if row else None)

    async def search_financial_history(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        value = query.strip()
        if not value or len(value) > 32: return []
        async with self.connect() as db:
            if value[:1].upper() in {"D", "R"} and value[1:].isascii() and value[1:].isdecimal():
                kind = "deposit" if value[0].upper() == "D" else "payout"
                table = "deposit_requests" if kind == "deposit" else "payout_requests"
                rows = await (await db.execute(f"SELECT * FROM {table} WHERE id=? LIMIT 1", (int(value[1:]),))).fetchall()
                return [{**dict(r), "kind": kind} for r in rows]
            if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 9_223_372_036_854_775_807: return []
            user_id, limit = int(value), max(1, min(int(limit), 20))
            deposits = await (await db.execute("SELECT * FROM deposit_requests WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit))).fetchall()
            payouts = await (await db.execute("SELECT * FROM payout_requests WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit))).fetchall()
            items = [{**dict(r), "kind": "deposit"} for r in deposits] + [{**dict(r), "kind": "payout"} for r in payouts]
            items.sort(key=lambda x: (str(x.get("created_at") or x.get("requested_at") or ""), int(x["id"])), reverse=True)
            return items[:limit]

    async def get_cash_balance(self, user_id: int, currency: str) -> dict[str, int]:
        if currency not in {"USD", "DOP", "CUP"}:
            raise ValueError("Moneda no válida.")
        async with self.connect() as db:
            row = await (await db.execute("SELECT balance_minor, reserved_minor FROM cash_accounts WHERE user_id=? AND currency=?", (user_id, currency))).fetchone()
            balance = int(row["balance_minor"]) if row else 0
            reserved = int(row["reserved_minor"]) if row else 0
            if not 0 <= balance <= MAX_SAFE_MONEY or not 0 <= reserved <= balance:
                raise ValueError("Saldo monetario inconsistente.")
            return {"balance_minor": balance, "reserved_minor": reserved, "available_minor": balance-reserved}

    async def create_payout_request(self, user_id: int, destination_id: int, amount_minor: int) -> int:
        if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or not 0 < amount_minor <= MAX_SAFE_MONEY:
            raise ValueError("El importe debe ser un entero positivo dentro del rango seguro.")
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            dest = await (await db.execute("SELECT * FROM payout_destinations WHERE id=? AND user_id=? AND is_active=1", (destination_id,user_id))).fetchone()
            if not dest:
                await db.rollback(); raise ValueError("Destino no disponible.")
            account = await (await db.execute("SELECT * FROM cash_accounts WHERE user_id=? AND currency=?", (user_id,dest["currency"]))).fetchone()
            if not account:
                await db.rollback(); raise ValueError("Saldo disponible insuficiente.")
            balance, reserved = int(account["balance_minor"]), int(account["reserved_minor"])
            next_reserved = reserved + amount_minor
            if not 0 <= balance <= MAX_SAFE_MONEY or not 0 <= reserved <= balance or next_reserved > MAX_SAFE_MONEY:
                await db.rollback(); raise ValueError("Saldo monetario inconsistente.")
            if balance-reserved < amount_minor:
                await db.rollback(); raise ValueError("Saldo disponible insuficiente.")
            snapshot = {"kind":dest["kind"],"currency":dest["currency"],"holder_name":dest["holder_name"],"details":decrypt_payment_details(dest["details"])}
            cursor = await db.execute("INSERT INTO payout_requests (user_id,destination_id,currency,amount_minor,destination_snapshot) VALUES (?,?,?,?,?)", (user_id,destination_id,dest["currency"],amount_minor,encrypt_payment_details(__import__("json").dumps(snapshot, ensure_ascii=False))))
            ident=int(cursor.lastrowid)
            await db.execute("UPDATE cash_accounts SET reserved_minor=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (next_reserved,account["id"]))
            await db.execute("INSERT INTO cash_ledger (user_id,currency,amount_minor,kind,reference_type,reference_id,idempotency_key) VALUES (?,?,?,?,?,?,?)", (user_id,dest["currency"],-amount_minor,"payout_reserve","payout",ident,f"payout_reserve:{ident}"))
            await db.commit()
            return ident

    async def list_payout_requests(self, status: str | None = None, limit: int = 50) -> list[Any]:
        allowed={"pending_review","approved","paid","rejected","cancelled"}
        if status is not None and status not in allowed: raise ValueError("Estado no válido.")
        async with self.connect() as db:
            query="SELECT * FROM payout_requests"; params=[]
            if status: query+=" WHERE status=?"; params.append(status)
            query+=" ORDER BY id DESC LIMIT ?"; params.append(max(1,min(int(limit),100)))
            return await (await db.execute(query,params)).fetchall()

    async def get_payout_request_for_admin(self, request_id: int, admin_id: int) -> dict[str, Any] | None:
        """Registra el acceso y devuelve el destino snapshot descifrado solo para admins."""
        import json
        async with self.connect() as db:
            row = await (await db.execute(
                "SELECT * FROM payout_requests WHERE id = ?", (request_id,)
            )).fetchone()
            if not row:
                return None
            await db.execute(
                "INSERT INTO audit_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                (admin_id, "view_payout_request_destination", request_id, "Consulta del destino asociado a una solicitud de retiro"),
            )
            await db.commit()
        item = dict(row)
        snapshot = json.loads(decrypt_payment_details(item["destination_snapshot"]))
        if isinstance(snapshot.get("details"), str):
            snapshot["details"] = json.loads(snapshot["details"])
        item["destination_snapshot"] = snapshot
        return item

    async def review_payout_request(self, request_id: int, admin_id: int, action: str, note: str = "", payment_reference: str = "") -> bool:
        if action not in {"approved","rejected","paid"}: raise ValueError("Acción no válida.")
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            req=await (await db.execute("SELECT * FROM payout_requests WHERE id=?",(request_id,))).fetchone()
            if not req: await db.rollback(); return False
            account = await (await db.execute(
                "SELECT balance_minor, reserved_minor FROM cash_accounts WHERE user_id=? AND currency=?",
                (req["user_id"], req["currency"]),
            )).fetchone()
            if not account or not 0 <= int(account["balance_minor"]) <= MAX_SAFE_MONEY or not 0 <= int(account["reserved_minor"]) <= int(account["balance_minor"]):
                await db.rollback()
                return False
            if action=="approved":
                if req["status"]!="pending_review": await db.rollback(); return False
                await db.execute("UPDATE payout_requests SET status='approved',reviewed_by=?,reviewed_at=CURRENT_TIMESTAMP,review_note=? WHERE id=?", (admin_id,note.strip()[:1000],request_id))
            elif action=="rejected":
                if req["status"] not in {"pending_review","approved"}: await db.rollback(); return False
                released = await db.execute(
                    "UPDATE cash_accounts SET reserved_minor=reserved_minor-?, updated_at=CURRENT_TIMESTAMP "
                    "WHERE user_id=? AND currency=? AND reserved_minor>=?",
                    (req["amount_minor"], req["user_id"], req["currency"], req["amount_minor"]),
                )
                if released.rowcount != 1:
                    await db.rollback()
                    return False
                changed = await db.execute(
                    "UPDATE payout_requests SET status='rejected',reviewed_by=?,reviewed_at=CURRENT_TIMESTAMP,review_note=? "
                    "WHERE id=? AND status IN ('pending_review','approved')",
                    (admin_id, note.strip()[:1000], request_id),
                )
                if changed.rowcount != 1:
                    await db.rollback()
                    return False
                await db.execute("INSERT INTO cash_ledger (user_id,currency,amount_minor,kind,reference_type,reference_id,idempotency_key) VALUES (?,?,?,?,?,?,?)",(req["user_id"],req["currency"],req["amount_minor"],"payout_release","payout",request_id,f"payout_release:{request_id}"))
            else:
                if req["status"]!="approved" or not payment_reference.strip(): await db.rollback(); return False
                changed = await db.execute(
                    "UPDATE cash_accounts SET balance_minor=balance_minor-?, reserved_minor=reserved_minor-?, "
                    "updated_at=CURRENT_TIMESTAMP WHERE user_id=? AND currency=? AND balance_minor>=? AND reserved_minor>=?",
                    (req["amount_minor"], req["amount_minor"], req["user_id"], req["currency"],
                     req["amount_minor"], req["amount_minor"]),
                )
                if changed.rowcount != 1:
                    await db.rollback()
                    return False
                await db.execute("UPDATE payout_requests SET status='paid',paid_by=?,paid_at=CURRENT_TIMESTAMP,payment_reference=? WHERE id=?",(admin_id,payment_reference.strip()[:200],request_id))
                await db.execute("INSERT INTO cash_ledger (user_id,currency,amount_minor,kind,reference_type,reference_id,idempotency_key) VALUES (?,?,?,?,?,?,?)",(req["user_id"],req["currency"],-req["amount_minor"],"payout_paid","payout",request_id,f"payout_paid:{request_id}"))
            await db.execute("INSERT INTO audit_logs (admin_id,action,target_id,details) VALUES (?,?,?,?)",(admin_id,"review_payout_request",request_id,action))
            await db.commit(); return True

