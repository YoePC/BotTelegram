"""Adaptador Convex para la interfaz consumida por los handlers del bot.

No se selecciona automáticamente: main.py conserva SQLite/Appwrite hasta que
la validación funcional y la migración de datos estén aprobadas.
"""
from __future__ import annotations

import os

from bot.convex_client import ConvexAPIError, ConvexHTTPClient


class ConvexDatabase(ConvexHTTPClient):
    """Implementa la interfaz pública de Database/AppwriteDatabase sobre Convex."""

    def __init__(self, site_url: str, api_secret: str, timeout: float = 15.0,
                 admin_id: int | None = None):
        super().__init__(site_url, api_secret, timeout)
        self.admin_id = admin_id

    @classmethod
    def from_env(cls) -> "ConvexDatabase":
        client = super().from_env()
        return cls(client.site_url, client.api_secret, client.timeout)

    async def initialize(self) -> None:
        """Convex administra su esquema; no se ejecuta una migración local aquí."""
        return None

    def _admin(self, admin_id: int | None = None) -> int:
        value = admin_id or self.admin_id
        if value is None:
            raw = os.getenv("BOT_ADMIN_IDS", "").split(",", 1)[0].strip()
            value = int(raw) if raw.isdecimal() else None
        if not isinstance(value, int) or value <= 0:
            raise RuntimeError("Se requiere un administrador configurado para esta operación.")
        return value

    async def get_user(self, telegram_id: int):
        try:
            return await super().get_user(telegram_id)
        except ConvexAPIError as error:
            if error.status == 404:
                return None
            raise

    async def set_user_display_name(self, telegram_id: int, display_name: str):
        try:
            result = await super().set_display_name(telegram_id, display_name)
            return bool(result.get("updated"))
        except ConvexAPIError as error:
            if error.status == 404:
                return False
            raise

    async def set_user_banned(self, telegram_id: int, banned: bool):
        try:
            result = await self.request("POST", "/bot/admin/users/ban", payload={
                "telegram_id": telegram_id, "banned": banned, "admin_id": self._admin(),
            })
            return bool(result.get("updated"))
        except ConvexAPIError as error:
            if error.status == 404:
                return False
            raise

    async def list_users(self, limit: int = 10, offset: int = 0,
                         banned_only: bool | None = None):
        return await super().list_users(self._admin(), limit, offset, banned_only)

    async def search_users(self, term: str, limit: int = 10):
        return await super().search_users(self._admin(), term, limit)

    async def count_users(self, banned_only: bool | None = None):
        return await super().count_users(self._admin(), banned_only)

    async def create_robot(self, name: str, description: str, owner_telegram_id: int):
        result = await super().create_robot(name, description, owner_telegram_id)
        return int(result["robot_id"])

    async def list_robots(self):
        return await self.request("GET", "/bot/admin/robots/list", params={
            "admin_id": self._admin(),
        })

    async def list_user_robots(self, owner_telegram_id: int):
        return await super().list_robots(owner_telegram_id)

    async def get_robot_profile(self, robot_id: int):
        try:
            return await super().get_robot_profile(robot_id)
        except ConvexAPIError as error:
            if error.status == 404:
                return None
            raise

    async def get_global_ranking(self):
        return await super().get_global_ranking()

    async def register_robot_for_competition(self, competition_id: int, robot_id: int,
                                             owner_telegram_id: int):
        return await super().register_competition_robot(competition_id, robot_id, owner_telegram_id)

    async def get_competition_standings(self, competition_id: int):
        try:
            rows = await super().get_competition_robot_leaderboard(competition_id, limit=100)
        except ConvexAPIError as error:
            if error.status == 404:
                return []
            raise
        standings = [{
            "robot_id": row["robot_id"], "name": row["name"],
            "played": int(row.get("played", 0)), "wins": int(row.get("wins", 0)),
            "losses": int(row.get("losses", 0)),
            "points": int(row.get("wins", 0)) * 3,
        } for row in (rows or [])]
        return sorted(standings, key=lambda row: (
            -row["points"], -row["wins"], -row["played"], row["name"].casefold(),
        ))

    async def set_competition_status(self, competition_id: int, status: str, admin_id: int):
        try:
            result = await self.request("POST", "/bot/admin/competitions/status", payload={
                "competition_id": competition_id, "status": status, "admin_id": admin_id,
            })
            return bool(result.get("updated"))
        except ConvexAPIError as error:
            if error.status == 404:
                return False
            raise

    async def get_competition(self, competition_id: int):
        try:
            return await super().get_competition(competition_id)
        except ConvexAPIError as error:
            if error.status == 404:
                return None
            raise

    async def list_competitions(self, include_all: bool = False):
        return await super().list_competitions(include_finished=include_all)

    async def create_competition(self, name: str, description: str, starts_at: str,
                                 ends_at: str, admin_id: int):
        result = await self.request("POST", "/bot/admin/competitions/create", payload={
            "name": name, "description": description, "starts_at": starts_at,
            "ends_at": ends_at, "admin_id": admin_id,
        })
        return int(result["competition_id"])

    async def create_match(self, title: str, game: str, scheduled_at: str, admin_id: int,
                           competition_id: int | None = None, robot_a_id: int | None = None,
                           robot_b_id: int | None = None):
        try:
            result = await super().create_match(title, game, scheduled_at, admin_id,
                                                competition_id, robot_a_id, robot_b_id)
            return int(result["match_id"])
        except ConvexAPIError as error:
            if error.status == 409:
                return error.message
            raise

    async def get_match_for_betting(self, match_id: int):
        try:
            return await super().get_match_for_betting(match_id)
        except ConvexAPIError as error:
            if error.status == 404:
                return None
            raise

    async def add_stream(self, match_id: int, platform: str, url: str, admin_id: int):
        try:
            result = await self.request("POST", "/bot/admin/matches/streams/add", payload={
                "match_id": match_id, "platform": platform, "url": url, "admin_id": admin_id,
            })
            return bool(result.get("added"))
        except ConvexAPIError as error:
            if error.status == 404:
                return False
            raise

    async def publish_result(self, match_id: int, winner: str, details: str, admin_id: int,
                             winner_robot_id: int | None = None):
        try:
            result = await super().publish_match_result(
                match_id, winner, details, admin_id, winner_robot_id,
            )
            return result.get("status", "invalid_response")
        except ConvexAPIError as error:
            if error.status in (404, 409):
                return error.message
            raise

    async def set_match_live(self, match_id: int, admin_id: int):
        try:
            result = await self.request("POST", "/bot/admin/matches/start", payload={
                "match_id": match_id, "admin_id": admin_id,
            })
            return result.get("status", "ok"), int(result.get("refunded", 0))
        except ConvexAPIError as error:
            if error.status in (404, 409):
                return error.message, 0
            raise

    async def register_user(self, telegram_id: int, username: str | None, first_name: str):
        return await super().register_user(telegram_id, username, first_name)

    async def list_competition_robots(self, competition_id: int):
        return await super().list_competition_robots(competition_id)

    async def list_matches(self, limit: int = 10, include_all: bool = False):
        return await super().list_matches(limit=limit, include_all=include_all)

    async def list_competition_matches(self, competition_id: int):
        return await super().list_competition_matches(competition_id)

    async def list_streams(self, limit: int = 10):
        return await super().list_streams(limit=limit)

    async def get_wallet(self, telegram_id: int):
        return await super().get_wallet(telegram_id)

    async def place_bet(self, match_id: int, user_id: int, side: str, amount: int):
        return await super().place_bet(match_id, user_id, side, amount)

    async def raise_bet(self, bet_id: int, user_id: int, new_amount: int):
        return await super().raise_bet(bet_id, user_id, new_amount)

    async def list_open_bets(self, match_id: int):
        return await super().list_open_bets(match_id)

    async def accept_bet(self, bet_id: int, user_id: int):
        return await super().accept_bet(bet_id, user_id)

    async def get_bet_market(self, match_id: int):
        return await super().get_bet_market(match_id)

    async def list_user_bets(self, user_id: int, limit: int = 20):
        return await super().list_user_bets(user_id, limit=limit)

    async def list_results(self, limit: int = 10):
        return await super().list_results(limit=limit)

    async def list_payment_methods(self, active_only: bool = False):
        return await super().list_payment_methods(active_only=active_only)

    async def claim_recharge(self, telegram_id: int):
        result = await super().claim_recharge(telegram_id)
        if isinstance(result, list) and len(result) == 2:
            return str(result[0]), int(result[1])
        return "invalid_response", 0

    async def get_admin_commissions(self):
        return await self.request("GET", "/bot/admin/bets/commissions", params={
            "admin_id": self._admin(),
        })

    async def create_payment_method(self, name: str, kind: str, currency: str,
                                    instructions: str, recipient_label: str,
                                    recipient_details: str, admin_id: int):
        result = await super().create_payment_method(
            name=name, kind=kind, currency=currency, instructions=instructions,
            recipient_label=recipient_label, recipient_details=recipient_details,
            admin_id=admin_id,
        )
        return int(result["method_id"])

    async def set_payment_method_active(self, method_id: int, active: bool, admin_id: int):
        try:
            result = await super().set_payment_method_active(method_id, active, admin_id)
            return bool(result.get("updated"))
        except ConvexAPIError as error:
            if error.status == 404:
                return False
            raise

    async def create_deposit_request(self, user_id: int, payment_method_id: int,
                                     currency: str, amount_minor: int, reference: str):
        result = await super().create_deposit_request(
            user_id, payment_method_id, currency, amount_minor, reference,
        )
        return int(result["request_id"])

    async def list_deposit_requests(self, status: str | None = None, limit: int = 30):
        return await super().list_deposit_requests(status, limit, admin_id=self._admin())

    async def review_deposit_request(self, request_id: int, status: str, admin_id: int,
                                     note: str = ""):
        try:
            result = await super().review_deposit_request(request_id, status, admin_id, note)
            return bool(result.get("reviewed"))
        except ConvexAPIError as error:
            if error.status == 409:
                return False
            raise

    async def create_payout_destination(self, user_id: int, kind: str, currency: str,
                                        holder_name: str, bank_name: str = "",
                                        account_number: str = "", zelle_contact: str = ""):
        result = await super().create_payout_destination(
            user_id, kind, currency, holder_name, bank_name=bank_name,
            account_number=account_number, zelle_contact=zelle_contact,
        )
        return int(result["destination_id"])

    async def list_user_payout_destinations(self, user_id: int):
        return await super().list_user_payout_destinations(user_id)

    async def deactivate_payout_destination(self, user_id: int, destination_id: int):
        try:
            result = await super().deactivate_payout_destination(user_id, destination_id)
            return bool(result.get("deactivated"))
        except ConvexAPIError as error:
            if error.status == 409:
                return False
            raise

    async def create_payout_request(self, user_id: int, destination_id: int, amount_minor: int):
        result = await super().create_payout_request_from_destination(
            user_id, destination_id, amount_minor,
        )
        return int(result["request_id"])

    async def get_cash_balance(self, user_id: int, currency: str):
        return await super().get_cash_balance(user_id, currency)

    async def list_financial_history(self, user_id: int, kind: str = "all",
                                     status: str = "all", currency: str = "all",
                                     limit: int = 8, offset: int = 0):
        return await super().list_financial_history(user_id, kind, status, currency, limit, offset)

    async def get_financial_history_item(self, user_id: int, kind: str, request_id: int):
        try:
            return await super().get_financial_history_item(user_id, kind, request_id)
        except ConvexAPIError as error:
            if error.status == 404:
                return None
            raise

    async def search_financial_history(self, query: str, limit: int = 10):
        return await super().search_financial_history(query, limit, admin_id=self._admin())

    async def list_payout_destinations_for_admin(self, limit: int = 50):
        return await super().list_payout_destinations_for_admin(limit, admin_id=self._admin())

    async def get_payout_destination_for_admin(self, destination_id: int):
        try:
            row = await super().get_payout_destination_for_admin(
                destination_id, admin_id=self._admin(),
            )
        except ConvexAPIError as error:
            if error.status == 404:
                return None
            raise
        return row if isinstance(row, dict) else None

    async def audit_payout_destination_access(self, admin_id: int, destination_id: int):
        return await super().audit_payout_destination_access(admin_id, destination_id)

    async def list_payout_requests(self, status: str | None = None, limit: int = 50):
        return await super().list_payout_requests(status, limit, admin_id=self._admin())

    async def get_payout_request_for_admin(self, request_id: int, admin_id: int):
        try:
            return await super().get_payout_request_for_admin(request_id, admin_id)
        except ConvexAPIError as error:
            if error.status == 404:
                return None
            raise

    async def review_payout_request(self, request_id: int, admin_id: int, action: str,
                                    note: str = "", payment_reference: str = ""):
        try:
            result = await super().review_payout_request(
                request_id, admin_id, action, note, payment_reference,
            )
            return bool(result.get("reviewed"))
        except ConvexAPIError as error:
            if error.status == 409:
                return False
            raise
