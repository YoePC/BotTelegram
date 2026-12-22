"""Adaptador Convex para la interfaz consumida por los handlers del bot.

No se selecciona automáticamente: main.py conserva SQLite/Appwrite hasta que
la validación funcional y la migración de datos estén aprobadas.
"""
from __future__ import annotations

import os
from typing import Any

from bot.convex_client import ConvexHTTPClient


class ConvexDatabase(ConvexHTTPClient):
    """Implementa la interfaz de Database/AppwriteDatabase sobre HTTP Actions."""

    def __init__(self, site_url: str, api_secret: str, timeout: float = 15.0,
                 admin_id: int | None = None):
        super().__init__(site_url, api_secret, timeout)
        self.admin_id = admin_id

    @classmethod
    def from_env(cls) -> "ConvexDatabase":
        client = super().from_env()
        return cls(client.site_url, client.api_secret, client.timeout)

    async def initialize(self) -> None:
        """Convex administra el esquema en el deployment; no requiere bootstrap local."""
        return None

    def _admin(self, admin_id: int | None = None) -> int:
        value = admin_id or self.admin_id
        if value is None:
            raw = os.getenv("BOT_ADMIN_IDS", "").split(",", 1)[0].strip()
            value = int(raw) if raw.isdecimal() else None
        if not isinstance(value, int) or value <= 0:
            raise RuntimeError("Se requiere un administrador configurado para esta operación.")
        return value

    async def list_competitions(self, include_all: bool = False):
        return await super().list_competitions(include_finished=include_all)

    async def list_user_robots(self, owner_telegram_id: int):
        return await super().list_robots(owner_telegram_id)

    async def get_robot_profile(self, robot_id: int):
        return await super().get_robot_profile(robot_id)

    async def get_global_ranking(self):
        return await super().get_global_ranking()

    async def register_robot_for_competition(self, competition_id: int, robot_id: int,
                                             owner_telegram_id: int):
        return await super().register_competition_robot(competition_id, robot_id, owner_telegram_id)

    async def get_competition_standings(self, competition_id: int):
        return await super().get_competition_standings(competition_id)

    async def set_user_display_name(self, telegram_id: int, display_name: str):
        return await super().set_display_name(telegram_id, display_name)

    async def set_user_banned(self, telegram_id: int, banned: bool, admin_id: int | None = None):
        return await super().set_user_banned(telegram_id, banned, self._admin(admin_id))

    async def add_stream(self, match_id: int, platform: str, url: str, admin_id: int):
        return await super().add_stream(match_id, platform, url, admin_id)

    async def publish_result(self, match_id: int, winner: str, details: str, admin_id: int,
                             winner_robot_id: int | None = None):
        return await super().publish_result(match_id, winner, details, admin_id, winner_robot_id)

    async def set_match_live(self, match_id: int, admin_id: int):
        return await super().set_match_live(match_id, admin_id)

    async def get_admin_commissions(self):
        return await super().get_admin_commissions(self._admin())

    async def list_deposit_requests(self, status: str | None = None, limit: int = 30):
        return await super().list_deposit_requests(status, limit, admin_id=self._admin())

    async def list_payout_destinations_for_admin(self, limit: int = 50):
        return await super().list_payout_destinations_for_admin(limit, admin_id=self._admin())

    async def get_payout_destination_for_admin(self, destination_id: int):
        return await super().get_payout_destination_for_admin(destination_id, admin_id=self._admin())

    async def audit_payout_destination_access(self, admin_id: int, destination_id: int):
        return await super().audit_payout_destination_access(admin_id, destination_id)

    async def create_payout_request(self, user_id: int, destination_id: int, amount_minor: int):
        return await super().create_payout_request_from_destination(user_id, destination_id, amount_minor)

    async def list_payout_requests(self, status: str | None = None, limit: int = 50):
        return await super().list_payout_requests(status, limit, admin_id=self._admin())

    async def get_payout_request_for_admin(self, request_id: int, admin_id: int | None = None):
        return await super().get_payout_request_for_admin(request_id, self._admin(admin_id))
