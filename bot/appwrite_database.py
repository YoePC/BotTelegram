"""Backend de dominio para Appwrite TablesDB.

Replica la interfaz pública de Database. Las escrituras compuestas usan
transacciones Appwrite; los IDs numéricos se asignan bajo un bloqueo local.
Ejecutar una sola instancia del bot por proyecto para conservar la secuencia
de IDs y el orden FIFO.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import re
from datetime import datetime, timezone
from typing import Any

from appwrite.exception import AppwriteException
from appwrite.query import Query

from bot.appwrite_store import AppwriteStore
from bot.betting_time import is_betting_time_open
from bot.payment_security import encrypt_payment_details, decrypt_payment_details


MAX_SAFE_MONEY = 9_007_199_254_740_991


TABLES = (
    "users", "matches", "streams", "results", "audit_logs", "competitions",
    "robots", "competition_robots", "wallets", "bets",
    "wallet_transactions", "bet_commissions", "payment_methods", "deposit_requests",
    "payout_destinations", "cash_accounts", "cash_ledger", "payout_requests",
)

# Columnas de negocio válidas. Appwrite también devuelve metadatos de fila
# (por ejemplo, "id" y "sequence") que nunca deben reenviarse como columnas.
TABLE_COLUMNS = {
    "users": {"telegram_id", "username", "first_name", "display_name", "is_banned", "created_at"},
    "matches": {"id", "title", "game", "scheduled_at", "status", "created_by", "created_at", "competition_id"},
    "streams": {"id", "match_id", "platform", "url", "created_by", "created_at"},
    "results": {"id", "match_id", "winner", "details", "published_by", "created_at"},
    "audit_logs": {"id", "admin_id", "action", "target_id", "details", "created_at"},
    "competitions": {"id", "name", "description", "starts_at", "ends_at", "status", "created_by", "created_at"},
    "robots": {"id", "name", "description", "owner_telegram_id", "created_at"},
    "competition_robots": {"competition_id", "robot_id", "registered_at"},
    "wallets": {"telegram_id", "balance", "depleted_at", "created_at"},
    "bets": {"id", "match_id", "user_id", "robot_side", "amount", "status", "opponent_bet_id", "created_at", "settled_at"},
    "wallet_transactions": {"id", "user_id", "amount", "kind", "details", "created_at"},
    "bet_commissions": {"id", "match_id", "bet_id", "amount", "created_at"},
    "payment_methods": {"id", "name", "kind", "currency", "instructions", "recipient_label", "recipient_details", "is_active", "created_by", "created_at"},
    "deposit_requests": {"id", "user_id", "payment_method_id", "currency", "amount_minor", "reference", "proof_file_id", "status", "reviewed_by", "review_note", "created_at", "reviewed_at"},
    "payout_destinations": {"id", "user_id", "kind", "currency", "holder_name", "details", "is_active", "created_at", "updated_at"},
    "cash_accounts": {"id", "user_id", "currency", "balance_minor", "reserved_minor", "updated_at"},
    "cash_ledger": {"id", "user_id", "currency", "amount_minor", "kind", "reference_type", "reference_id", "idempotency_key", "created_at"},
    "payout_requests": {"id", "user_id", "destination_id", "currency", "amount_minor", "destination_snapshot", "status", "requested_at", "reviewed_by", "reviewed_at", "review_note", "paid_by", "paid_at", "payment_reference"},
}


def _dict(row: Any) -> dict[str, Any]:
    """Normaliza una fila TablesDB, conservando su ID técnico.

    Según la versión del SDK, las columnas pueden venir en la raíz o dentro
    de "data". El ID real de Appwrite se conserva para poder actualizar filas
    aunque la columna telegram_id no venga en la respuesta.
    """
    if row is None:
        return {}
    if isinstance(row, dict):
        raw = dict(row)
    else:
        try:
            raw = dict(row)
        except (TypeError, ValueError):
            raw = {
                k: getattr(row, k)
                for k in dir(row)
                if not k.startswith("_") and not k.startswith("$")
            }

    nested = raw.get("data")
    if isinstance(nested, dict):
        # En la respuesta TablesDB, "id" en la raíz puede ser el identificador
        # técnico de la fila, no una columna de la tabla. Cuando existe "data",
        # las columnas válidas están dentro de ese objeto.
        values = dict(nested)
    else:
        values = {
            k: v for k, v in raw.items()
            if not k.startswith("$") and k != "data"
        }
    row_id = raw.get("$id") or raw.get("id")
    if row_id is not None:
        values["_row_id"] = str(row_id)
    return values


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AppwriteDatabase:
    """Implementación de Database sobre las tablas existentes de Appwrite."""

    def __init__(self, store: AppwriteStore):
        self.store = store
        self._id_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()

    @asynccontextmanager
    async def _transaction(self):
        # Una sola instancia del bot debe escribir en esta base.
        async with self._write_lock:
            async with self.store.transaction() as tx:
                yield tx

    async def initialize(self) -> None:
        # Comprueba todas las tablas en paralelo: una llamada lenta no bloquea
        # innecesariamente las comprobaciones de las demás.
        await asyncio.gather(*(
            self.store.list_rows(table, limit=1) for table in TABLES
        ))

    async def _rows(self, table: str, tx: str | None = None) -> list[dict[str, Any]]:
        return [_dict(r) for r in await self.store.list_rows(table, transaction_id=tx)]

    async def _query_rows(
        self, table: str, filters: dict[str, Any], tx: str | None = None
    ) -> list[dict[str, Any]]:
        """Lee solo filas que coinciden con filtros respaldados por índices."""
        queries = [
            Query.equal(field, [value])
            for field, value in filters.items()
        ]
        rows = await self.store.list_rows(
            table, queries=queries, transaction_id=tx
        )
        return [_dict(row) for row in rows]

    async def _one(self, table: str, field: str, value: Any, tx: str | None = None):
        # Las filas usan IDs deterministas: telegram_id para users/wallets e
        # id para las demás tablas. Evita descargar la tabla completa.
        if field == "telegram_id" and table in ("users", "wallets"):
            row = _dict(await self.store.get_row(table, str(value), transaction_id=tx))
            return row or None
        if field == "id" and table in TABLES and table not in ("users", "wallets", "competition_robots"):
            row = _dict(await self.store.get_row(table, str(value), transaction_id=tx))
            return row or None
        for row in await self._rows(table, tx):
            if row.get(field) == value:
                return row
        return None

    async def _insert(self, table: str, data: dict[str, Any], tx: str | None = None):
        data = dict(data)
        if table in ("users", "wallets"):
            row_id = str(data["telegram_id"])
        elif table == "competition_robots":
            row_id = f'{data["competition_id"]}_{data["robot_id"]}'
        else:
            row_id = str(data["id"])
        return await self.store.create_row(table, row_id, data, transaction_id=tx)

    async def _update(self, table: str, row: dict[str, Any], changes: dict[str, Any], tx: str | None = None):
        # "id" puede ser el identificador técnico devuelto por el SDK.
        # users y wallets no tienen una columna de negocio llamada "id".
        allowed = TABLE_COLUMNS[table]
        data = {k: v for k, v in row.items() if k in allowed}
        unknown_changes = set(changes) - allowed
        if unknown_changes:
            raise ValueError(
                f"Columnas no definidas para {table}: {sorted(unknown_changes)}"
            )
        data.update(changes)
        if table in ("users", "wallets"):
            # Estas tablas usan telegram_id como ID determinista de fila.
            # No usar _row_id: en algunas respuestas del SDK, "id" es
            # metadato técnico y no coincide con la clave usada al crearla.
            row_id = str(row.get("telegram_id"))
        elif table == "competition_robots":
            row_id = str(row.get("_row_id") or f'{row["competition_id"]}_{row["robot_id"]}')
        else:
            row_id = str(row.get("_row_id") or row["id"])
        await self.store.update_row(table, row_id, data, transaction_id=tx)
        row.update(changes)
        return row

    async def _next_id(self, table: str, tx: str | None = None) -> int:
        # Una sola instancia del proceso administra IDs secuenciales.
        async with self._id_lock:
            rows = await self._rows(table, tx)
            return max((int(r.get("id", 0)) for r in rows), default=0) + 1

    async def _audit(self, admin_id: int, action: str, target_id: int | None, details: str, tx: str):
        ident = await self._next_id("audit_logs", tx)
        await self._insert("audit_logs", {
            "id": ident, "admin_id": admin_id, "action": action,
            "target_id": target_id, "details": details, "created_at": _now(),
        }, tx)

    async def create_competition(self, name: str, description: str, starts_at: str, ends_at: str, admin_id: int) -> int:
        async with self._transaction() as tx:
            ident = await self._next_id("competitions", tx)
            await self._insert("competitions", {
                "id": ident, "name": name, "description": description,
                "starts_at": starts_at, "ends_at": ends_at, "status": "registration",
                "created_by": admin_id, "created_at": _now(),
            }, tx)
            await self._audit(admin_id, "create_competition", ident, name, tx)
        return ident

    async def list_competitions(self, include_all: bool = False) -> list[Any]:
        rows = await self._rows("competitions")
        if not include_all:
            rows = [r for r in rows if r.get("status") in ("registration", "active")]
        return sorted(rows, key=lambda r: int(r["id"]), reverse=True)[:20]

    async def get_competition(self, competition_id: int) -> Any:
        return await self._one("competitions", "id", competition_id)

    async def create_robot(self, name: str, description: str, owner_telegram_id: int) -> str:
        async with self._transaction() as tx:
            owned_robots = await self._query_rows("robots", {"owner_telegram_id": owner_telegram_id}, tx)
            if any(r.get("name", "").casefold() == name.casefold() for r in owned_robots):
                return "duplicate"
            if not await self._one("users", "telegram_id", owner_telegram_id, tx):
                return "duplicate"
            ident = await self._next_id("robots", tx)
            await self._insert("robots", {
                "id": ident, "name": name, "description": description,
                "owner_telegram_id": owner_telegram_id, "created_at": _now(),
            }, tx)
        return str(ident)

    async def list_robots(self) -> list[Any]:
        rows = await self._rows("robots")
        users = {u["telegram_id"]: u for u in await self._rows("users")}
        enriched = []
        for robot in rows:
            owner = users.get(robot.get("owner_telegram_id"), {})
            enriched.append({**robot, "first_name": owner.get("first_name"),
                             "display_name": owner.get("display_name"), "username": owner.get("username")})
        return sorted(enriched, key=lambda r: (str(r.get("name", "")).casefold(), int(r["id"])))

    async def list_user_robots(self, owner_telegram_id: int) -> list[Any]:
        rows = await self._query_rows("robots", {"owner_telegram_id": owner_telegram_id})
        return sorted(rows, key=lambda r: int(r["id"]), reverse=True)

    async def get_robot_profile(self, robot_id: int) -> dict[str, Any] | None:
        robot = await self._one("robots", "id", robot_id)
        if not robot:
            return None
        owner = await self._one("users", "telegram_id", robot["owner_telegram_id"]) or {}
        robot = {**robot, "first_name": owner.get("first_name"), "display_name": owner.get("display_name"), "username": owner.get("username")}
        comps = {r["id"]: r.get("name") for r in await self._rows("competitions")}
        results = {r["match_id"]: r for r in await self._rows("results")}
        matches = [m for m in await self._rows("matches") if m.get("status") == "finished" and m.get("id") in results]
        history, wins, losses = [], 0, 0
        for m in sorted(matches, key=lambda x: (x.get("scheduled_at", ""), int(x["id"])), reverse=True):
            parts = re.split(r"\s+vs\.?\s+", m.get("title", ""), maxsplit=1, flags=re.I)
            if len(parts) != 2:
                continue
            left, right = (x.strip().casefold() for x in parts)
            winner = results[m["id"]].get("winner", "").strip().casefold()
            name = robot["name"].strip().casefold()
            if name not in (left, right) or winner not in (left, right):
                continue
            won = winner == name
            wins += int(won)
            losses += int(not won)
            result = results[m["id"]]
            history.append({
                "match_id": m["id"], "title": m["title"], "game": m["game"],
                "scheduled_at": m["scheduled_at"], "winner": result["winner"],
                "details": result.get("details", ""),
                "competition_name": comps.get(m.get("competition_id")), "won": won,
            })
        played = wins + losses
        return {"robot": robot, "played": played, "wins": wins, "losses": losses,
                "win_rate": wins / played * 100 if played else 0, "history": history[:10]}

    async def get_global_ranking(self) -> list[dict[str, Any]]:
        robots = await self._rows("robots")
        matches = await self._rows("matches")
        results = {r["match_id"]: r for r in await self._rows("results")}
        ranking = {r["id"]: {"robot_id": r["id"], "name": r["name"], "played": 0,
                    "wins": 0, "losses": 0, "points": 0} for r in robots}
        by_name: dict[str, list[dict[str, Any]]] = {}
        for item in ranking.values():
            by_name.setdefault(item["name"].strip().casefold(), []).append(item)
        for match in matches:
            result = results.get(match["id"])
            if match.get("status") != "finished" or not result:
                continue
            parts = re.split(r"\s+vs\.?\s+", match.get("title", ""), maxsplit=1, flags=re.I)
            if len(parts) != 2:
                continue
            left, right = (x.strip().casefold() for x in parts)
            winner = result.get("winner", "").strip().casefold()
            if left == right or winner not in (left, right):
                continue
            for item in by_name.get(left, []):
                item["played"] += 1
                if winner == left: item["wins"] += 1; item["points"] += 3
                else: item["losses"] += 1
            for item in by_name.get(right, []):
                item["played"] += 1
                if winner == right: item["wins"] += 1; item["points"] += 3
                else: item["losses"] += 1
        for item in ranking.values():
            item["win_rate"] = item["wins"] / item["played"] * 100 if item["played"] else 0
        return sorted(ranking.values(), key=lambda x: (-x["points"], -x["wins"], -x["win_rate"], -x["played"], x["name"].casefold(), x["robot_id"]))

    async def register_robot_for_competition(self, competition_id: int, robot_id: int, owner_telegram_id: int) -> str:
        async with self._transaction() as tx:
            comp = await self._one("competitions", "id", competition_id, tx)
            if not comp: return "competition_not_found"
            if comp.get("status") != "registration": return "registration_closed"
            robot = await self._one("robots", "id", robot_id, tx)
            if not robot or robot.get("owner_telegram_id") != owner_telegram_id: return "robot_not_found"
            if await self.store.get_row("competition_robots", f"{competition_id}_{robot_id}", transaction_id=tx):
                return "already_registered"
            await self._insert("competition_robots", {"competition_id": competition_id, "robot_id": robot_id, "registered_at": _now()}, tx)
        return "ok"

    async def list_competition_robots(self, competition_id: int) -> list[Any]:
        links = await self._query_rows("competition_robots", {"competition_id": competition_id})
        robots = {r["id"]: r for r in await self._rows("robots")}
        users = {r["telegram_id"]: r for r in await self._rows("users")}
        out = []
        for link in links:
            robot = robots.get(link["robot_id"])
            if robot:
                user = users.get(robot["owner_telegram_id"], {})
                out.append({k: robot.get(k) for k in ("id", "name", "description")} | {"first_name": user.get("first_name"), "display_name": user.get("display_name"), "username": user.get("username")})
        return sorted(out, key=lambda r: r["id"])

    async def get_competition_standings(self, competition_id: int) -> list[dict[str, Any]]:
        robots = await self.list_competition_robots(competition_id)
        standings = {r["name"].casefold(): {"robot_id": r["id"], "name": r["name"], "played": 0, "wins": 0, "losses": 0, "points": 0} for r in robots}
        results = {r["match_id"]: r for r in await self._rows("results")}
        for match in await self._rows("matches"):
            if match.get("competition_id") != competition_id or match.get("status") != "finished" or match["id"] not in results: continue
            parts = re.split(r"\s+vs\.?\s+", match.get("title", ""), maxsplit=1, flags=re.I)
            if len(parts) != 2: continue
            left, right = (x.strip().casefold() for x in parts)
            winner = results[match["id"]].get("winner", "").strip().casefold()
            if left not in standings or right not in standings or winner not in (left, right): continue
            standings[left]["played"] += 1; standings[right]["played"] += 1
            standings[winner]["wins"] += 1; standings[winner]["points"] += 3
            standings[right if winner == left else left]["losses"] += 1
        return sorted(standings.values(), key=lambda x: (-x["points"], -x["wins"], -x["played"], x["name"].casefold()))

    async def set_competition_status(self, competition_id: int, status: str, admin_id: int) -> bool:
        async with self._transaction() as tx:
            comp = await self._one("competitions", "id", competition_id, tx)
            if not comp: return False
            await self._update("competitions", comp, {"status": status}, tx)
            await self._audit(admin_id, "update_competition_status", competition_id, status, tx)
        return True

    async def register_user(self, telegram_id: int, username: str | None, first_name: str) -> None:
        # El registro es idempotente y no necesita una transacción distribuida.
        # Evitamos abrir/confirmar una transacción Appwrite en cada /start,
        # consulta de saldo o perfil; si falla la creación de la billetera,
        # la siguiente llamada vuelve a completar este paso sin tocar su saldo.
        # Las dos lecturas son independientes; hacerlas en paralelo reduce
        # la latencia de cada comando sin alterar el saldo existente.
        async with self._write_lock:
            raw_user, raw_wallet = await asyncio.gather(
                self.store.get_row("users", str(telegram_id)),
                self.store.get_row("wallets", str(telegram_id)),
            )
            user = _dict(raw_user)
            if user:
                changes = {}
                if user.get("username") != username:
                    changes["username"] = username
                if user.get("first_name") != first_name:
                    changes["first_name"] = first_name
                if changes:
                    await self._update("users", user, changes)
            else:
                await self._insert("users", {
                    "telegram_id": telegram_id,
                    "username": username,
                    "first_name": first_name,
                    "is_banned": False,
                    "created_at": _now(),
                })

            if raw_wallet is None:
                await self._insert("wallets", {
                    "telegram_id": telegram_id,
                    "balance": 1000,
                    "depleted_at": None,
                    "created_at": _now(),
                })

    async def get_user(self, telegram_id: int) -> Any:
        return await self._one("users", "telegram_id", telegram_id)

    async def set_user_display_name(self, telegram_id: int, display_name: str) -> bool:
        async with self._write_lock:
            user = await self._one("users", "telegram_id", telegram_id)
            if not user:
                return False
            await self._update("users", user, {"display_name": display_name})
            return True

    async def list_users(self, limit: int = 10, offset: int = 0, banned_only: bool | None = None) -> list[dict[str, Any]]:
        users = await self._rows("users")
        if banned_only is not None:
            users = [user for user in users if bool(user.get("is_banned", False)) is banned_only]
        users.sort(key=lambda user: (user.get("created_at") or "", int(user["telegram_id"])), reverse=True)
        return users[max(0, offset):max(0, offset) + max(1, min(limit, 50))]

    async def search_users(self, term: str, limit: int = 10) -> list[dict[str, Any]]:
        needle = term.strip().casefold()
        if not needle:
            return []
        users = await self._rows("users")
        matches = [
            user for user in users
            if needle in str(user.get("telegram_id", "")).casefold()
            or needle in str(user.get("display_name") or "").casefold()
            or needle in str(user.get("first_name") or "").casefold()
            or needle in str(user.get("username") or "").casefold()
        ]
        matches.sort(key=lambda user: (user.get("created_at") or "", int(user["telegram_id"])), reverse=True)
        return matches[:max(1, min(limit, 25))]

    async def count_users(self, banned_only: bool | None = None) -> int:
        users = await self._rows("users")
        if banned_only is not None:
            users = [user for user in users if bool(user.get("is_banned", False)) is banned_only]
        return len(users)

    async def set_user_banned(self, telegram_id: int, banned: bool) -> bool:
        async with self._write_lock:
            user = await self._one("users", "telegram_id", telegram_id)
            if not user:
                return False
            await self._update("users", user, {"is_banned": banned})
            return True

    async def create_match(self, title: str, game: str, scheduled_at: str, admin_id: int, competition_id: int | None = None, robot_a_id: int | None = None, robot_b_id: int | None = None) -> int | str:
        if (robot_a_id is None) != (robot_b_id is None) or (robot_a_id is not None and robot_a_id == robot_b_id):
            return "invalid_participants"
        async with self._transaction() as tx:
            if competition_id is not None:
                comp = await self._one("competitions", "id", competition_id, tx)
                if not comp: return "competition_not_found"
                if comp.get("status") not in ("registration", "active"): return "competition_inactive"
            if robot_a_id is not None:
                robot_a = await self._one("robots", "id", robot_a_id, tx)
                robot_b = await self._one("robots", "id", robot_b_id, tx)
                if not robot_a or not robot_b:
                    return "robot_not_found"
                if competition_id is not None:
                    registrations = await self._rows("competition_robots", tx)
                    registered = {int(r["robot_id"]) for r in registrations if int(r["competition_id"]) == competition_id}
                    if robot_a_id not in registered or robot_b_id not in registered:
                        return "robots_not_registered"
            ident = await self._next_id("matches", tx)
            match_row = {
                "id": ident, "title": title, "game": game, "scheduled_at": scheduled_at,
                "status": "scheduled", "created_by": admin_id, "created_at": _now(),
                "competition_id": competition_id,
            }
            if robot_a_id is not None:
                match_row.update({"robot_a_id": robot_a_id, "robot_b_id": robot_b_id})
            await self._insert("matches", match_row, tx)
            await self._audit(admin_id, "create_match", ident, title, tx)
        return ident

    async def list_matches(self, limit: int = 10, include_all: bool = False) -> list[Any]:
        comps = {r["id"]: r.get("name") for r in await self._rows("competitions")}
        rows = await self._rows("matches")
        if not include_all:
            rows = [r for r in rows if r.get("status") in ("scheduled", "live")]
        rows.sort(key=lambda r: (r.get("scheduled_at", ""), int(r["id"])))
        return [{**r, "competition_name": comps.get(r.get("competition_id"))} for r in rows[:limit]]

    async def list_competition_matches(self, competition_id: int) -> list[Any]:
        results = {r["match_id"]: r for r in await self._rows("results")}
        rows = [r for r in await self._rows("matches") if r.get("competition_id") == competition_id]
        rows.sort(key=lambda r: (r.get("scheduled_at", ""), int(r["id"])))
        return [{**r, "winner": (results.get(r["id"]) or {}).get("winner"), "result_details": (results.get(r["id"]) or {}).get("details")} for r in rows]

    async def add_stream(self, match_id: int, platform: str, url: str, admin_id: int) -> bool:
        async with self._transaction() as tx:
            if not await self._one("matches", "id", match_id, tx): return False
            ident = await self._next_id("streams", tx)
            await self._insert("streams", {"id": ident, "match_id": match_id, "platform": platform, "url": url, "created_by": admin_id, "created_at": _now()}, tx)
            await self._audit(admin_id, "add_stream", match_id, platform, tx)
        return True

    async def list_streams(self, limit: int = 10) -> list[Any]:
        matches = {r["id"]: r for r in await self._rows("matches")}
        rows = []
        for stream in await self._rows("streams"):
            match = matches.get(stream["match_id"])
            if match: rows.append({**stream, "title": match["title"]})
        return sorted(rows, key=lambda r: int(r["id"]), reverse=True)[:limit]

    async def publish_result(self, match_id: int, winner: str, details: str, admin_id: int, winner_robot_id: int | None = None) -> str:
        async with self._transaction() as tx:
            match = await self._one("matches", "id", match_id, tx)
            if not match: return "not_found"
            if match.get("status") == "finished": return "already_finished"
            parts = re.split(r"\s+vs\.?\s+", match.get("title", ""), maxsplit=1, flags=re.I)
            if len(parts) != 2: return "invalid_match_title"
            left, right = (p.strip().casefold() for p in parts)
            normalized = winner.strip().casefold()
            draw = normalized in ("empate", "cancelado", "cancelada")
            if match.get("robot_a_id") is not None and not draw and winner_robot_id is None:
                return "winner_robot_required"
            if winner_robot_id is not None:
                if draw or winner_robot_id not in (match.get("robot_a_id"), match.get("robot_b_id")):
                    return "invalid_winner"
                winner_robot = await self._one("robots", "id", winner_robot_id, tx)
                if not winner_robot or winner_robot.get("name", "").strip().casefold() != normalized:
                    return "invalid_winner"
            elif not draw and normalized not in (left, right): return "invalid_winner"
            bets = [b for b in await self._query_rows("bets", {"match_id": match_id}, tx) if b.get("status") in ("waiting", "matched")]
            wallets = {w["telegram_id"]: w for w in await self._rows("wallets", tx)}
            async def refund(bet, reason):
                wallet = wallets.get(bet["user_id"])
                if wallet: await self._update("wallets", wallet, {"balance": int(wallet["balance"]) + int(bet["amount"])}, tx)
                ident = await self._next_id("wallet_transactions", tx)
                await self._insert("wallet_transactions", {"id": ident, "user_id": bet["user_id"], "amount": bet["amount"], "kind": "refund", "details": reason, "created_at": _now()}, tx)
                await self._update("bets", bet, {"status": "refunded", "settled_at": _now()}, tx)
            if draw:
                for bet in bets: await refund(bet, f"Reembolso por empate/cancelación del Tope #{match_id}")
            else:
                for bet in bets:
                    if bet["status"] == "waiting": await refund(bet, f"Apuesta sin rival; reembolso del Tope #{match_id}")
                all_bets = {b["id"]: b for b in await self._rows("bets", tx)}
                paired = [b for b in bets if b.get("status") == "matched" and b.get("opponent_bet_id") in all_bets and int(b["id"]) < int(b["opponent_bet_id"])]
                for bet in paired:
                    opponent = all_bets[bet["opponent_bet_id"]]
                    winning_side = ("A" if winner_robot_id == match.get("robot_a_id") else "B") if winner_robot_id is not None else ("A" if normalized == left else "B")
                    winner_bet = bet if bet["robot_side"] == winning_side else opponent
                    payout = int(bet["amount"]) * 19 // 10
                    commission = int(bet["amount"]) * 2 - payout
                    wallet = wallets.get(winner_bet["user_id"])
                    if wallet: await self._update("wallets", wallet, {"balance": int(wallet["balance"]) + payout}, tx)
                    ident = await self._next_id("wallet_transactions", tx)
                    await self._insert("wallet_transactions", {"id": ident, "user_id": winner_bet["user_id"], "amount": payout, "kind": "bet_prize", "details": f"Premio por apuesta ganadora en Tope #{match_id}", "created_at": _now()}, tx)
                    cid = await self._next_id("bet_commissions", tx)
                    await self._insert("bet_commissions", {"id": cid, "match_id": match_id, "bet_id": winner_bet["id"], "amount": commission, "created_at": _now()}, tx)
                    tid = await self._next_id("wallet_transactions", tx)
                    await self._insert("wallet_transactions", {"id": tid, "user_id": None, "amount": commission, "kind": "admin_commission", "details": f"Comisión del Tope #{match_id}", "created_at": _now()}, tx)
                    for item in (bet, opponent):
                        await self._update("bets", item, {"status": "won" if item["user_id"] == winner_bet["user_id"] else "lost", "settled_at": _now()}, tx)
            for wallet in wallets.values():
                if int(wallet.get("balance", 0)) == 0 and not wallet.get("depleted_at"):
                    active = any(b.get("user_id") == wallet["telegram_id"] and b.get("status") in ("waiting", "matched") for b in await self._rows("bets", tx))
                    if not active: await self._update("wallets", wallet, {"depleted_at": _now()}, tx)
            rid = await self._next_id("results", tx)
            result_row = {
                "id": rid, "match_id": match_id, "winner": winner, "details": details,
                "published_by": admin_id, "created_at": _now(),
            }
            if winner_robot_id is not None:
                result_row["winner_robot_id"] = winner_robot_id
            await self._insert("results", result_row, tx)
            await self._update("matches", match, {"status": "finished"}, tx)
            await self._audit(admin_id, "publish_result", match_id, winner, tx)
        return "ok"

    async def set_match_live(self, match_id: int, admin_id: int) -> tuple[str, int]:
        async with self._transaction() as tx:
            match = await self._one("matches", "id", match_id, tx)
            if not match: return "not_found", 0
            if match.get("status") != "scheduled": return "invalid_status", 0
            waiting = [b for b in await self._query_rows("bets", {"match_id": match_id}, tx) if b.get("status") == "waiting"]
            wallets = {w["telegram_id"]: w for w in await self._rows("wallets", tx)}
            for bet in waiting:
                wallet = wallets.get(bet["user_id"])
                if wallet: await self._update("wallets", wallet, {"balance": int(wallet["balance"]) + int(bet["amount"])}, tx)
                ident = await self._next_id("wallet_transactions", tx)
                await self._insert("wallet_transactions", {"id": ident, "user_id": bet["user_id"], "amount": bet["amount"], "kind": "refund", "details": f"Reembolso: el Tope #{match_id} comenzó sin rival", "created_at": _now()}, tx)
                await self._update("bets", bet, {"status": "refunded", "settled_at": _now()}, tx)
            await self._update("matches", match, {"status": "live"}, tx)
            await self._audit(admin_id, "start_match", match_id, "Apuestas cerradas", tx)
        return "ok", len(waiting)

    async def get_wallet(self, telegram_id: int) -> Any:
        wallet = await self._one("wallets", "telegram_id", telegram_id)
        return {k: wallet.get(k) for k in ("balance", "depleted_at")} if wallet else None

    async def claim_recharge(self, telegram_id: int) -> tuple[str, int]:
        async with self._transaction() as tx:
            wallet = await self._one("wallets", "telegram_id", telegram_id, tx)
            if not wallet: return "wallet_not_found", 0
            balance = int(wallet.get("balance", 0))
            if balance > 0: return "not_empty", balance
            active = [b for b in await self._query_rows("bets", {"user_id": telegram_id}, tx) if b.get("status") in ("waiting", "matched")]
            if active: return "active_bets", 0
            depleted = wallet.get("depleted_at")
            now = datetime.now(timezone.utc)
            if not depleted:
                await self._update("wallets", wallet, {"depleted_at": _now()}, tx)
                return "waiting", 20
            try:
                then = datetime.fromisoformat(depleted.replace("Z", "+00:00"))
                if then.tzinfo is None: then = then.replace(tzinfo=timezone.utc)
                elapsed = int((now - then).total_seconds())
            except (ValueError, TypeError):
                elapsed = 0
            if elapsed < 1200: return "waiting", max(1, 1200 - elapsed)
            await self._update("wallets", wallet, {"balance": 500, "depleted_at": None}, tx)
            ident = await self._next_id("wallet_transactions", tx)
            await self._insert("wallet_transactions", {"id": ident, "user_id": telegram_id, "amount": 500, "kind": "recharge", "details": "Recarga gratuita de prueba", "created_at": _now()}, tx)
        return "ok", 500

    async def place_bet(self, match_id: int, user_id: int, side: str, amount: int) -> dict[str, Any]:
        side = side.upper()
        if amount < 10 or amount % 10: return {"status": "invalid_amount"}
        if side not in ("A", "B"): return {"status": "invalid_side"}
        async with self._transaction() as tx:
            match = await self._one("matches", "id", match_id, tx)
            if not match: return {"status": "match_not_found"}
            if match.get("status") != "scheduled" or not is_betting_time_open(match.get("scheduled_at")): return {"status": "betting_closed"}
            if match.get("competition_id") is not None:
                competition = await self._one("competitions", "id", match["competition_id"], tx)
                if not competition or competition.get("status") != "registration": return {"status": "betting_closed"}
            if len(re.split(r"\s+vs\.?\s+", match.get("title", ""), maxsplit=1, flags=re.I)) != 2: return {"status": "invalid_match_title"}
            existing = await self._query_rows("bets", {"match_id": match_id}, tx)
            if any(int(b.get("user_id", 0)) == user_id for b in existing): return {"status": "already_bet"}
            wallet = await self._one("wallets", "telegram_id", user_id, tx)
            if not wallet or int(wallet.get("balance", 0)) < amount: return {"status": "insufficient_balance"}
            balance = int(wallet["balance"]) - amount
            await self._update("wallets", wallet, {"balance": balance, "depleted_at": _now() if balance == 0 else wallet.get("depleted_at")}, tx)
            tid = await self._next_id("wallet_transactions", tx)
            await self._insert("wallet_transactions", {"id": tid, "user_id": user_id, "amount": -amount, "kind": "bet_lock", "details": f"Apuesta en Tope #{match_id}", "created_at": _now()}, tx)
            ident = await self._next_id("bets", tx)
            await self._insert("bets", {"id": ident, "match_id": match_id, "user_id": user_id, "robot_side": side, "amount": amount, "status": "waiting", "opponent_bet_id": None, "created_at": _now(), "settled_at": None}, tx)
        return {"status": "waiting", "bet_id": ident, "opponent_user_id": None, "amount": amount, "side": side}

    async def raise_bet(self, bet_id: int, user_id: int, new_amount: int) -> dict[str, Any]:
        """Aumenta una apuesta pendiente sin emparejarla automáticamente."""
        if new_amount < 10 or new_amount % 10:
            return {"status": "invalid_amount"}
        async with self._transaction() as tx:
            bet = await self._one("bets", "id", bet_id, tx)
            if not bet or int(bet.get("user_id", 0)) != user_id: return {"status": "bet_not_found"}
            if bet.get("status") != "waiting": return {"status": "not_waiting"}
            match = await self._one("matches", "id", bet["match_id"], tx)
            if not match or match.get("status") != "scheduled" or not is_betting_time_open(match.get("scheduled_at")): return {"status": "betting_closed"}
            if match.get("competition_id") is not None:
                competition = await self._one("competitions", "id", match["competition_id"], tx)
                if not competition or competition.get("status") != "registration": return {"status": "betting_closed"}
            old = int(bet["amount"])
            if new_amount <= old: return {"status": "not_increased"}
            difference = new_amount - old
            wallet = await self._one("wallets", "telegram_id", user_id, tx)
            if not wallet or int(wallet.get("balance", 0)) < difference: return {"status": "insufficient_balance"}
            balance = int(wallet["balance"]) - difference
            await self._update("wallets", wallet, {"balance": balance, "depleted_at": _now() if balance == 0 else wallet.get("depleted_at")}, tx)
            tid = await self._next_id("wallet_transactions", tx)
            await self._insert("wallet_transactions", {"id": tid, "user_id": user_id, "amount": -difference, "kind": "bet_raise", "details": f"Aumento de apuesta #{bet_id} en Tope #{bet['match_id']}", "created_at": _now()}, tx)
            await self._update("bets", bet, {"amount": new_amount}, tx)
        return {"status": "waiting", "bet_id": bet_id, "opponent_user_id": None, "old_amount": old, "amount": new_amount, "difference": difference, "side": bet["robot_side"]}

    async def list_open_bets(self, match_id: int) -> list[dict[str, Any]]:
        users = {int(row["telegram_id"]): row for row in await self._rows("users")}
        bets = [row for row in await self._query_rows("bets", {"match_id": match_id}) if row.get("status") == "waiting"]
        bets.sort(key=lambda row: int(row["id"]))
        return [{**bet, "first_name": users.get(int(bet["user_id"]), {}).get("first_name", ""), "display_name": users.get(int(bet["user_id"]), {}).get("display_name"), "username": users.get(int(bet["user_id"]), {}).get("username")} for bet in bets]

    async def accept_bet(self, bet_id: int, user_id: int) -> dict[str, Any]:
        """Acepta una apuesta concreta por el mismo importe y el lado opuesto."""
        async with self._transaction() as tx:
            bet = await self._one("bets", "id", bet_id, tx)
            if not bet: return {"status": "bet_not_found"}
            if bet.get("status") != "waiting": return {"status": "not_available"}
            if int(bet.get("user_id", 0)) == user_id: return {"status": "own_bet"}
            match = await self._one("matches", "id", bet["match_id"], tx)
            if not match or match.get("status") != "scheduled" or not is_betting_time_open(match.get("scheduled_at")): return {"status": "betting_closed"}
            if match.get("competition_id") is not None:
                competition = await self._one("competitions", "id", match["competition_id"], tx)
                if not competition or competition.get("status") != "registration": return {"status": "betting_closed"}
            existing = await self._query_rows("bets", {"match_id": bet["match_id"]}, tx)
            if any(int(row.get("user_id", 0)) == user_id for row in existing): return {"status": "already_bet"}
            amount = int(bet["amount"])
            wallet = await self._one("wallets", "telegram_id", user_id, tx)
            if not wallet or int(wallet.get("balance", 0)) < amount: return {"status": "insufficient_balance"}
            balance = int(wallet["balance"]) - amount
            await self._update("wallets", wallet, {"balance": balance, "depleted_at": _now() if balance == 0 else wallet.get("depleted_at")}, tx)
            tid = await self._next_id("wallet_transactions", tx)
            await self._insert("wallet_transactions", {"id": tid, "user_id": user_id, "amount": -amount, "kind": "bet_lock", "details": f"Aceptación de apuesta #{bet_id} en Tope #{bet['match_id']}", "created_at": _now()}, tx)
            opposite = "B" if bet["robot_side"] == "A" else "A"
            accepted_id = await self._next_id("bets", tx)
            await self._insert("bets", {"id": accepted_id, "match_id": bet["match_id"], "user_id": user_id, "robot_side": opposite, "amount": amount, "status": "matched", "opponent_bet_id": bet_id, "created_at": _now(), "settled_at": None}, tx)
            await self._update("bets", bet, {"status": "matched", "opponent_bet_id": accepted_id}, tx)
        return {"status": "matched", "bet_id": bet_id, "accepted_bet_id": accepted_id, "match_id": bet["match_id"], "amount": amount, "opponent_user_id": bet["user_id"], "side": opposite}

    async def get_match_for_betting(self, match_id: int) -> Any:
        match = await self._one("matches", "id", match_id)
        if not match:
            return None
        competition_status = None
        if match.get("competition_id") is not None:
            competition = await self._one("competitions", "id", match["competition_id"])
            competition_status = competition.get("status") if competition else "missing"
        return {
            "id": match.get("id"),
            "title": match.get("title"),
            "game": match.get("game"),
            "status": match.get("status"),
            "scheduled_at": match.get("scheduled_at"),
            "robot_a_id": match.get("robot_a_id"),
            "robot_b_id": match.get("robot_b_id"),
            "competition_status": competition_status,
        }

    async def get_bet_market(self, match_id: int) -> list[dict[str, Any]]:
        groups: dict[tuple[str, int], int] = {}
        for bet in await self._query_rows("bets", {"match_id": match_id}):
            if bet.get("status") == "waiting":
                key = (bet["robot_side"], int(bet["amount"]))
                groups[key] = groups.get(key, 0) + 1
        return [{"robot_side": side, "amount": amount, "total": total} for (side, amount), total in sorted(groups.items(), key=lambda x: (-x[0][1], x[0][0]))]

    async def get_admin_commissions(self) -> dict[str, Any]:
        rows = await self._rows("bet_commissions")
        return {"total": sum(int(r.get("amount", 0)) for r in rows), "pairs": len(rows)}

    async def list_user_bets(self, user_id: int, limit: int = 20) -> list[Any]:
        matches = {r["id"]: r for r in await self._rows("matches")}
        rows = []
        for bet in await self._query_rows("bets", {"user_id": user_id}):
            match = matches.get(bet.get("match_id"))
            if match and bet.get("status") not in ("cancelled", "canceled"):
                rows.append({**bet, "title": match["title"], "match_status": match["status"]})
        return sorted(rows, key=lambda r: int(r["id"]), reverse=True)[:limit]

    async def list_results(self, limit: int = 10) -> list[Any]:
        matches = {r["id"]: r for r in await self._rows("matches")}
        rows = [{**result, "title": matches[result["match_id"]]["title"], "game": matches[result["match_id"]]["game"]}
                for result in await self._rows("results") if result.get("match_id") in matches]
        return sorted(rows, key=lambda r: int(r["id"]), reverse=True)[:limit]

    async def create_payment_method(self, name: str, kind: str, currency: str, instructions: str, recipient_label: str, recipient_details: str, admin_id: int) -> int:
        currency = currency.upper()
        if currency not in {"USD", "DOP", "CUP"}: raise ValueError("Moneda no permitida.")
        if kind not in {"transferencia", "tarjeta", "billetera", "zelle", "otro"}: raise ValueError("Tipo de método no permitido.")
        if kind == "zelle" and currency != "USD":
            raise ValueError("Zelle solo admite métodos configurados en USD.")
        if re.search(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", instructions):
            raise ValueError("No incluyas números completos de tarjetas en las instrucciones.")
        protected_details = encrypt_payment_details(recipient_details)
        async with self._transaction() as tx:
            ident = await self._next_id("payment_methods", tx)
            await self._insert("payment_methods", {"id": ident, "name": name.strip(), "kind": kind, "currency": currency, "instructions": instructions.strip(), "recipient_label": recipient_label.strip(), "recipient_details": protected_details, "is_active": True, "created_by": admin_id, "created_at": _now()}, tx)
            await self._audit(admin_id, "create_payment_method", ident, f"{name.strip()} [{currency}]", tx)
        return ident

    async def list_payment_methods(self, active_only: bool = False) -> list[Any]:
        rows = await self._rows("payment_methods")
        if active_only: rows = [row for row in rows if row.get("is_active")]
        rows = sorted(rows, key=lambda row: int(row["id"]), reverse=True)
        return [{**row, "recipient_details": decrypt_payment_details(row.get("recipient_details", ""))} for row in rows]

    async def set_payment_method_active(self, method_id: int, active: bool, admin_id: int) -> bool:
        async with self._transaction() as tx:
            method = await self._one("payment_methods", "id", method_id, tx)
            if not method: return False
            await self._update("payment_methods", method, {"is_active": bool(active)}, tx)
            await self._audit(admin_id, "toggle_payment_method", method_id, "active" if active else "inactive", tx)
        return True



    async def create_payout_destination(
        self, user_id: int, kind: str, currency: str, holder_name: str,
        bank_name: str = "", account_number: str = "", zelle_contact: str = "",
    ) -> int:
        import json
        kind, currency, holder_name = kind.strip().lower(), currency.strip().upper(), holder_name.strip()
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
                raise ValueError("Banco o número de cuenta no válido.")
            payload = {"bank_name": bank_name.strip()[:100], "account_number": account}
        if not 2 <= len(holder_name) <= 100:
            raise ValueError("El nombre del titular debe tener entre 2 y 100 caracteres.")
        async with self._transaction() as tx:
            ident = await self._next_id("payout_destinations", tx)
            await self._insert("payout_destinations", {
                "id": ident, "user_id": user_id, "kind": kind, "currency": currency,
                "holder_name": holder_name, "details": encrypt_payment_details(json.dumps(payload, ensure_ascii=False)),
                "is_active": True, "created_at": _now(), "updated_at": _now(),
            }, tx)
        return ident

    async def list_user_payout_destinations(self, user_id: int) -> list[dict[str, Any]]:
        import json
        # Defense in depth: enforce ownership in Python as well as in the
        # Appwrite query, so a store/mock that ignores filters cannot leak rows.
        rows = [
            r for r in await self._query_rows("payout_destinations", {"user_id": user_id})
            if int(r.get("user_id", -1)) == int(user_id)
        ]
        output = []
        for row in sorted(rows, key=lambda r: int(r["id"]), reverse=True):
            payload = json.loads(decrypt_payment_details(row["details"]))
            if row["kind"] == "zelle":
                contact = payload["zelle_contact"]
                if "@" in contact:
                    left, domain = contact.split("@", 1)
                    masked = (left[:1] + "***@" + domain) if left else "***@" + domain
                else:
                    masked = "***" + re.sub(r"\D", "", contact)[-4:]
            else:
                masked = f"{payload['bank_name']} ····{payload['account_number'][-4:]}"
            output.append({k: v for k, v in row.items() if k not in {"details", "_row_id"}} | {"masked_details": masked})
        return output



    async def audit_payout_destination_access(self, admin_id: int, destination_id: int) -> None:
        async with self._transaction() as tx:
            await self._audit(admin_id, "view_payout_destination", destination_id, "Consulta administrativa de destino de cobro", tx)

    async def list_payout_destinations_for_admin(self, limit: int = 50) -> list[dict[str, Any]]:
        import json
        users = {int(r["telegram_id"]): r for r in await self._rows("users")}
        rows = sorted(await self._rows("payout_destinations"), key=lambda r: int(r["id"]), reverse=True)
        output = []
        for row in rows[:max(1, min(int(limit), 100))]:
            user = users.get(int(row["user_id"]), {})
            output.append({
                **row, "username": user.get("username"),
                "first_name": user.get("first_name", ""),
                "display_name": user.get("display_name"),
                "details": json.loads(decrypt_payment_details(row["details"])),
            })
        return output

    async def get_payout_destination_for_admin(self, destination_id: int) -> dict[str, Any] | None:
        import json
        row = await self._one("payout_destinations", "id", destination_id)
        if not row or not row.get("is_active"):
            return None
        row["details"] = json.loads(decrypt_payment_details(row["details"]))
        return row

    async def deactivate_payout_destination(self, user_id: int, destination_id: int) -> bool:
        async with self._transaction() as tx:
            row = await self._one("payout_destinations", "id", destination_id, tx)
            if not row or int(row.get("user_id", 0)) != user_id or not row.get("is_active"):
                return False
            await self._update("payout_destinations", row, {"is_active": False, "updated_at": _now()}, tx)
        return True

    async def create_deposit_request(
        self, user_id: int, payment_method_id: int, currency: str,
        amount_minor: int, reference: str,
    ) -> int:
        currency = currency.upper()
        reference = reference.strip()
        if currency not in {"USD", "DOP", "CUP"} or isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or not 0 < amount_minor <= MAX_SAFE_MONEY:
            raise ValueError("Moneda o importe no válido.")
        if not reference or len(reference) > 160:
            raise ValueError("La referencia es obligatoria y debe tener 160 caracteres o menos.")
        async with self._transaction() as tx:
            duplicates = await self._rows("deposit_requests", tx)
            if any(
                int(row.get("payment_method_id", 0)) == payment_method_id
                and row.get("currency") == currency
                and row.get("reference") == reference
                for row in duplicates
            ):
                raise ValueError("Esa referencia ya fue utilizada para este método.")
            method = await self._one("payment_methods", "id", payment_method_id, tx)
            if not method or not method.get("is_active") or method.get("currency") != currency:
                raise ValueError("El método ya no está disponible para esa moneda.")
            ident = await self._next_id("deposit_requests", tx)
            await self._insert("deposit_requests", {
                "id": ident, "user_id": user_id, "payment_method_id": payment_method_id,
                "currency": currency, "amount_minor": amount_minor, "reference": reference,
                "proof_file_id": "", "status": "pending_review", "reviewed_by": None,
                "review_note": "", "created_at": _now(), "reviewed_at": None,
            }, tx)
        return ident

    async def list_deposit_requests(self, status: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        allowed = {"pending_review", "verified", "rejected"}
        if status is not None and status not in allowed:
            raise ValueError("Estado de solicitud no válido.")
        requests = await self._rows("deposit_requests")
        methods = {int(row["id"]): row for row in await self._rows("payment_methods")}
        users = {int(row["telegram_id"]): row for row in await self._rows("users")}
        if status:
            requests = [row for row in requests if row.get("status") == status]
        requests.sort(key=lambda row: int(row["id"]), reverse=True)
        output = []
        for row in requests[:max(1, min(int(limit), 100))]:
            user = users.get(int(row["user_id"]), {})
            method = methods.get(int(row["payment_method_id"]), {})
            output.append({
                **row, "username": user.get("username"), "first_name": user.get("first_name", ""),
                "display_name": user.get("display_name"), "method_name": method.get("name", "Método eliminado"),
            })
        return output

    async def review_deposit_request(
        self, request_id: int, status: str, admin_id: int, note: str = "",
    ) -> bool:
        if status not in {"verified", "rejected"}:
            raise ValueError("La revisión debe ser verified o rejected.")
        async with self._transaction() as tx:
            request = await self._one("deposit_requests", "id", request_id, tx)
            if not request or request.get("status") != "pending_review":
                return False
            if status == "verified":
                key = f"deposit:{request_id}"
                existing = await self._query_rows("cash_ledger", {"idempotency_key": key}, tx)
                if not existing:
                    accounts = await self._query_rows("cash_accounts", {"user_id": int(request["user_id"]), "currency": request["currency"]}, tx)
                    if len(accounts) > 1:
                        raise RuntimeError("Hay cuentas monetarias duplicadas para el usuario y moneda.")
                    if accounts:
                        account = accounts[0]
                        balance = int(account.get("balance_minor", 0))
                        reserved = int(account.get("reserved_minor", 0))
                        next_balance = balance + int(request["amount_minor"])
                        if not 0 <= balance <= MAX_SAFE_MONEY or not 0 <= reserved <= balance or not 0 < int(request["amount_minor"]) <= MAX_SAFE_MONEY or next_balance > MAX_SAFE_MONEY:
                            raise RuntimeError("La cuenta monetaria tiene un saldo reservado inconsistente.")
                        await self._update("cash_accounts", account, {"balance_minor": next_balance, "updated_at": _now()}, tx)
                    else:
                        if not 0 < int(request["amount_minor"]) <= MAX_SAFE_MONEY:
                            raise RuntimeError("Importe monetario fuera de rango.")
                        ident = await self._next_id("cash_accounts", tx)
                        await self._insert("cash_accounts", {"id": ident, "user_id": int(request["user_id"]), "currency": request["currency"], "balance_minor": int(request["amount_minor"]), "reserved_minor": 0, "updated_at": _now()}, tx)
                    ledger_id = await self._next_id("cash_ledger", tx)
                    await self._insert("cash_ledger", {"id": ledger_id, "user_id": int(request["user_id"]), "currency": request["currency"], "amount_minor": int(request["amount_minor"]), "kind": "deposit_credit", "reference_type": "deposit", "reference_id": request_id, "idempotency_key": key, "created_at": _now()}, tx)
            await self._update("deposit_requests", request, {
                "status": status, "reviewed_by": admin_id,
                "review_note": note.strip()[:1000], "reviewed_at": _now(),
            }, tx)
            await self._audit(admin_id, "review_deposit_request", request_id, status, tx)
        return True


    async def list_financial_history(self, user_id: int, kind: str = "all", status: str = "all", currency: str = "all", limit: int = 8, offset: int = 0) -> list[dict[str, Any]]:
        if kind not in {"all", "deposit", "payout"}: raise ValueError("Tipo no válido.")
        if status not in {"all", "pending_review", "verified", "rejected", "approved", "paid", "cancelled"}: raise ValueError("Estado no válido.")
        if currency not in {"all", "USD", "DOP", "CUP"}: raise ValueError("Moneda no válida.")
        deposits = [] if kind == "payout" else [
            row for row in await self._query_rows("deposit_requests", {"user_id": user_id})
            if int(row.get("user_id", -1)) == int(user_id)
        ]
        payouts = [] if kind == "deposit" else [
            row for row in await self._query_rows("payout_requests", {"user_id": user_id})
            if int(row.get("user_id", -1)) == int(user_id)
        ]
        items = [{**r, "kind": "deposit", "event_at": r.get("created_at", "")} for r in deposits] + [{**r, "kind": "payout", "event_at": r.get("requested_at", "")} for r in payouts]
        if status != "all": items = [x for x in items if x.get("status") == status]
        if currency != "all": items = [x for x in items if x.get("currency") == currency]
        items.sort(key=lambda x: (str(x.get("event_at") or ""), int(x["id"]), x["kind"]), reverse=True)
        start = max(0, int(offset))
        return items[start:start + max(1, min(int(limit), 20)) + 1]

    async def get_financial_history_item(self, user_id: int, kind: str, request_id: int) -> dict[str, Any] | None:
        if kind not in {"deposit", "payout"}: raise ValueError("Tipo no válido.")
        table = "deposit_requests" if kind == "deposit" else "payout_requests"
        # Verify ownership after fetching the deterministic request row.
        # This remains safe even if a provider/mock returns rows without applying filters.
        row = await self._one(table, "id", request_id)
        if not row or int(row.get("user_id", -1)) != int(user_id):
            return None
        return {**row, "kind": kind}

    async def search_financial_history(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        value = query.strip()
        if not value or len(value) > 32: return []
        if value[:1].upper() in {"D", "R"} and value[1:].isascii() and value[1:].isdecimal():
            kind = "deposit" if value[0].upper() == "D" else "payout"
            table = "deposit_requests" if kind == "deposit" else "payout_requests"
            row = await self._one(table, "id", int(value[1:]))
            return [{**row, "kind": kind}] if row else []
        if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 9_223_372_036_854_775_807: return []
        user_id = int(value)
        deposits = [
            row for row in await self._query_rows("deposit_requests", {"user_id": user_id})
            if int(row.get("user_id", -1)) == user_id
        ]
        payouts = [
            row for row in await self._query_rows("payout_requests", {"user_id": user_id})
            if int(row.get("user_id", -1)) == user_id
        ]
        items = [{**r, "kind": "deposit"} for r in deposits] + [{**r, "kind": "payout"} for r in payouts]
        items.sort(key=lambda x: (str(x.get("created_at") or x.get("requested_at") or ""), int(x["id"])), reverse=True)
        return items[:max(1, min(int(limit), 20))]

    async def get_cash_balance(self, user_id: int, currency: str) -> dict[str, int]:
        if currency not in {"USD", "DOP", "CUP"}: raise ValueError("Moneda no válida.")
        rows = await self._query_rows("cash_accounts", {"user_id": user_id, "currency": currency})
        row = rows[0] if rows else {}
        if len(rows) > 1:
            raise RuntimeError("Hay cuentas monetarias duplicadas para el usuario y moneda.")
        balance, reserved = int(row.get("balance_minor", 0)), int(row.get("reserved_minor", 0))
        if not 0 <= balance <= MAX_SAFE_MONEY or not 0 <= reserved <= balance:
            raise RuntimeError("La cuenta monetaria tiene un saldo reservado inconsistente.")
        return {"balance_minor": balance, "reserved_minor": reserved, "available_minor": balance-reserved}

    async def create_payout_request(self, user_id: int, destination_id: int, amount_minor: int) -> int:
        if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or not 0 < amount_minor <= MAX_SAFE_MONEY: raise ValueError("El importe debe ser un entero positivo dentro del rango seguro.")
        async with self._transaction() as tx:
            dest = await self._one("payout_destinations", "id", destination_id, tx)
            if not dest or int(dest.get("user_id", -1)) != user_id or not dest.get("is_active"): raise ValueError("Destino no disponible.")
            accounts = await self._query_rows("cash_accounts", {"user_id": user_id, "currency": dest["currency"]}, tx)
            if len(accounts) != 1:
                raise ValueError("No existe una cuenta monetaria única para esta moneda.")
            account = accounts[0]
            balance = int(account.get("balance_minor", 0))
            reserved = int(account.get("reserved_minor", 0))
            next_reserved = reserved + amount_minor
            if not 0 <= balance <= MAX_SAFE_MONEY or not 0 <= reserved <= balance or next_reserved > MAX_SAFE_MONEY:
                raise RuntimeError("La cuenta monetaria tiene un saldo reservado inconsistente.")
            if balance - reserved < amount_minor:
                raise ValueError("Saldo disponible insuficiente.")
            import json
            snapshot={"kind":dest["kind"],"currency":dest["currency"],"holder_name":dest["holder_name"],"details":decrypt_payment_details(dest["details"])}
            ident=await self._next_id("payout_requests",tx)
            await self._insert("payout_requests", {"id":ident,"user_id":user_id,"destination_id":destination_id,"currency":dest["currency"],"amount_minor":amount_minor,"destination_snapshot":encrypt_payment_details(json.dumps(snapshot,ensure_ascii=False)),"status":"pending_review","requested_at":_now(),"reviewed_by":None,"reviewed_at":None,"review_note":"","paid_by":None,"paid_at":None,"payment_reference":""},tx)
            await self._update("cash_accounts",account,{"reserved_minor":next_reserved,"updated_at":_now()},tx)
            lid=await self._next_id("cash_ledger",tx)
            await self._insert("cash_ledger",{"id":lid,"user_id":user_id,"currency":dest["currency"],"amount_minor":-amount_minor,"kind":"payout_reserve","reference_type":"payout","reference_id":ident,"idempotency_key":f"payout_reserve:{ident}","created_at":_now()},tx)
        return ident

    async def list_payout_requests(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        allowed={"pending_review","approved","paid","rejected","cancelled"}
        if status is not None and status not in allowed: raise ValueError("Estado no válido.")
        rows=await self._rows("payout_requests")
        if status: rows=[r for r in rows if r.get("status")==status]
        return sorted(rows,key=lambda r:int(r["id"]),reverse=True)[:max(1,min(int(limit),100))]

    async def get_payout_request_for_admin(self, request_id: int, admin_id: int) -> dict[str, Any] | None:
        """Registra el acceso y devuelve el destino snapshot descifrado solo para admins."""
        import json
        async with self._transaction() as tx:
            row = await self._one("payout_requests", "id", request_id, tx)
            if not row:
                return None
            await self._audit(
                admin_id, "view_payout_request_destination", request_id,
                "Consulta del destino asociado a una solicitud de retiro", tx,
            )
        snapshot = json.loads(decrypt_payment_details(row["destination_snapshot"]))
        if isinstance(snapshot.get("details"), str):
            snapshot["details"] = json.loads(snapshot["details"])
        row["destination_snapshot"] = snapshot
        return row

    async def review_payout_request(self, request_id: int, admin_id: int, action: str, note: str = "", payment_reference: str = "") -> bool:
        if action not in {"approved","rejected","paid"}: raise ValueError("Acción no válida.")
        async with self._transaction() as tx:
            req=await self._one("payout_requests","id",request_id,tx)
            if not req: return False
            accounts = await self._query_rows(
                "cash_accounts",
                {"user_id": int(req["user_id"]), "currency": req["currency"]},
                tx,
            )
            if len(accounts) != 1:
                return False
            account = accounts[0]
            amount = int(req["amount_minor"])
            balance = int(account.get("balance_minor", 0))
            reserved = int(account.get("reserved_minor", 0))
            if amount <= 0 or amount > MAX_SAFE_MONEY or not 0 <= balance <= MAX_SAFE_MONEY or not 0 <= reserved <= balance:
                return False
            if action=="approved":
                if req["status"]!="pending_review" or int(account.get("reserved_minor", 0)) < amount: return False
                await self._update("payout_requests",req,{"status":"approved","reviewed_by":admin_id,"reviewed_at":_now(),"review_note":note.strip()[:1000]},tx)
            elif action == "rejected":
                if req["status"] not in {"pending_review", "approved"} or reserved < amount:
                    return False
                await self._update(
                    "cash_accounts", account,
                    {"reserved_minor": reserved - amount, "updated_at": _now()}, tx,
                )
                await self._update("payout_requests", req, {
                    "status": "rejected", "reviewed_by": admin_id,
                    "reviewed_at": _now(), "review_note": note.strip()[:1000],
                }, tx)
                lid = await self._next_id("cash_ledger", tx)
                await self._insert("cash_ledger", {
                    "id": lid, "user_id": int(req["user_id"]),
                    "currency": req["currency"], "amount_minor": amount,
                    "kind": "payout_release", "reference_type": "payout",
                    "reference_id": request_id,
                    "idempotency_key": f"payout_release:{request_id}",
                    "created_at": _now(),
                }, tx)
            else:
                if req["status"] != "approved" or not payment_reference.strip() or balance < amount or reserved < amount:
                    return False
                await self._update("cash_accounts", account, {
                    "balance_minor": balance - amount,
                    "reserved_minor": reserved - amount,
                    "updated_at": _now(),
                }, tx)
                await self._update("payout_requests",req,{"status":"paid","paid_by":admin_id,"paid_at":_now(),"payment_reference":payment_reference.strip()[:200]},tx)
                lid=await self._next_id("cash_ledger",tx); await self._insert("cash_ledger",{"id":lid,"user_id":int(req["user_id"]),"currency":req["currency"],"amount_minor":-amount,"kind":"payout_paid","reference_type":"payout","reference_id":request_id,"idempotency_key":f"payout_paid:{request_id}","created_at":_now()},tx)
            await self._audit(admin_id,"review_payout_request",request_id,action,tx)
        return True

