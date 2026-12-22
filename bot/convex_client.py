"""Cliente HTTP asíncrono para las rutas privadas de Convex.

Esta capa no selecciona ni reemplaza el backend actual. Solo ofrece transporte
para las rutas que ya están implementadas y validadas en convex/http.ts.
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class ConvexAPIError(RuntimeError):
    """Error devuelto por una HTTP Action de Convex."""

    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(f"Convex HTTP {status}: {message}")


class ConvexHTTPClient:
    def __init__(self, site_url: str, api_secret: str, timeout: float = 15.0):
        self.site_url = site_url.strip().rstrip("/")
        self.api_secret = api_secret.strip()
        self.timeout = timeout
        if not self.site_url.startswith("https://"):
            raise ValueError("CONVEX_SITE_URL debe ser una URL HTTPS.")
        if not self.api_secret:
            raise ValueError("BOT_API_SECRET no puede estar vacío.")

    @classmethod
    def from_env(cls) -> "ConvexHTTPClient":
        site_url = os.getenv("CONVEX_SITE_URL", "").strip()
        api_secret = os.getenv("BOT_API_SECRET", "").strip()
        if not site_url or not api_secret:
            raise RuntimeError(
                "Para usar el cliente Convex configura CONVEX_SITE_URL y "
                "BOT_API_SECRET en el entorno privado del bot."
            )
        return cls(site_url, api_secret)

    def _request_sync(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.site_url}{path}"
        if params:
            encoded = urlencode({
                key: str(value).lower() if isinstance(value, bool) else str(value)
                for key, value in params.items() if value is not None
            })
            if encoded:
                url = f"{url}?{encoded}"
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(
            url,
            data=body,
            method=method.upper(),
            headers={
                "Authorization": f"Bearer {self.api_secret}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                return json.loads(raw.decode("utf-8")) if raw else None
        except HTTPError as error:
            raw = error.read()
            try:
                data = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                data = {}
            message = data.get("error", f"HTTP {error.code}") if isinstance(data, dict) else f"HTTP {error.code}"
            raise ConvexAPIError(error.code, str(message)) from error
        except URLError as error:
            raise ConnectionError("No se pudo conectar con Convex.") from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ConvexAPIError(502, "Convex devolvió una respuesta JSON no válida.") from error

    async def request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        if not path.startswith("/bot/") or ".." in path:
            raise ValueError("Ruta privada Convex no permitida.")
        return await asyncio.to_thread(
            self._request_sync, method, path, payload=payload, params=params
        )

    async def register_user(self, telegram_id: int, username: str | None, first_name: str):
        return await self.request("POST", "/bot/users/register", payload={
            "telegram_id": telegram_id, "username": username, "first_name": first_name,
        })

    async def get_user(self, telegram_id: int):
        return await self.request("GET", "/bot/users/get", params={"telegram_id": telegram_id})

    async def set_display_name(self, telegram_id: int, display_name: str):
        return await self.request("POST", "/bot/users/display-name", payload={
            "telegram_id": telegram_id, "display_name": display_name,
        })

    async def create_robot(self, name: str, description: str, owner_telegram_id: int):
        return await self.request("POST", "/bot/robots/create", payload={
            "name": name, "description": description, "owner_telegram_id": owner_telegram_id,
        })

    async def list_robots(self, owner_telegram_id: int):
        return await self.request("GET", "/bot/robots/list", params={
            "owner_telegram_id": owner_telegram_id,
        })

    async def get_robot(self, robot_id: int):
        return await self.request("GET", "/bot/robots/get", params={"robot_id": robot_id})

    async def list_competitions(self, include_finished: bool = False):
        return await self.request("GET", "/bot/competitions/list", params={
            "include_finished": include_finished,
        })

    async def get_competition(self, competition_id: int):
        return await self.request("GET", "/bot/competitions/get", params={
            "competition_id": competition_id,
        })

    async def register_competition_robot(self, competition_id: int, robot_id: int, telegram_id: int):
        return await self.request("POST", "/bot/competitions/register-robot", payload={
            "competition_id": competition_id, "robot_id": robot_id, "telegram_id": telegram_id,
        })

    async def list_competition_robots(self, competition_id: int):
        return await self.request("GET", "/bot/competitions/robots", params={
            "competition_id": competition_id,
        })

    async def create_match(self, title: str, game: str, scheduled_at: str, admin_id: int,
                          competition_id: int | None = None,
                          robot_a_id: int | None = None, robot_b_id: int | None = None):
        payload = {
            "title": title, "game": game, "scheduled_at": scheduled_at,
            "admin_id": admin_id, "competition_id": competition_id,
            "robot_a_id": robot_a_id, "robot_b_id": robot_b_id,
        }
        return await self.request("POST", "/bot/admin/matches/create", payload=payload)

    async def publish_match_result(self, match_id: int, winner: str, details: str,
                                   admin_id: int, winner_robot_id: int | None = None):
        return await self.request("POST", "/bot/admin/matches/result", payload={
            "match_id": match_id, "winner": winner, "details": details,
            "admin_id": admin_id, "winner_robot_id": winner_robot_id,
        })

    async def list_matches(self, limit: int = 10, include_all: bool = False):
        return await self.request("GET", "/bot/matches/list", params={
            "limit": limit, "include_all": include_all,
        })

    async def get_match_for_betting(self, match_id: int):
        return await self.request("GET", "/bot/matches/get-for-betting", params={
            "match_id": match_id,
        })

    async def list_competition_matches(self, competition_id: int):
        return await self.request("GET", "/bot/competitions/matches", params={
            "competition_id": competition_id,
        })

    async def list_streams(self, limit: int = 10):
        return await self.request("GET", "/bot/matches/streams", params={"limit": limit})

    async def get_wallet(self, telegram_id: int):
        return await self.request("GET", "/bot/wallet/get", params={"telegram_id": telegram_id})

    async def claim_recharge(self, telegram_id: int):
        return await self.request("POST", "/bot/wallet/recharge", payload={
            "telegram_id": telegram_id,
        })

    async def place_bet(self, match_id: int, user_id: int, side: str, amount: int):
        return await self.request("POST", "/bot/bets/place", payload={
            "match_id": match_id, "user_id": user_id, "side": side, "amount": amount,
        })

    async def raise_bet(self, bet_id: int, user_id: int, new_amount: int):
        return await self.request("POST", "/bot/bets/raise", payload={
            "bet_id": bet_id, "user_id": user_id, "new_amount": new_amount,
        })

    async def list_open_bets(self, match_id: int):
        return await self.request("GET", "/bot/bets/open", params={"match_id": match_id})

    async def accept_bet(self, bet_id: int, user_id: int):
        return await self.request("POST", "/bot/bets/accept", payload={
            "bet_id": bet_id, "user_id": user_id,
        })

    async def get_bet_market(self, match_id: int):
        return await self.request("GET", "/bot/bets/market", params={"match_id": match_id})

    async def get_user_bet_stats(self, user_id: int):
        return await self.request("GET", "/bot/bets/user/stats", params={"user_id": user_id})

    async def get_robot_leaderboard(self, limit: int = 10):
        return await self.request("GET", "/bot/leaderboards/robots", params={"limit": limit})

    async def get_competition_robot_leaderboard(self, competition_id: int, limit: int = 10):
        return await self.request("GET", "/bot/competitions/leaderboard", params={
            "competition_id": competition_id, "limit": limit,
        })

    async def get_user_leaderboard(self, limit: int = 10):
        return await self.request("GET", "/bot/leaderboards/users", params={"limit": limit})

    async def get_competition_stats(self, competition_id: int):
        return await self.request("GET", "/bot/competitions/stats", params={
            "competition_id": competition_id,
        })

    async def list_results(self, limit: int = 10):
        return await self.request("GET", "/bot/results/list", params={"limit": limit})

    async def list_user_bets(self, user_id: int, limit: int = 20):
        return await self.request("GET", "/bot/bets/user", params={
            "user_id": user_id, "limit": limit,
        })

    
    async def list_payment_methods(self, active_only: bool = False):
        return await self.request("GET", "/bot/payment-methods/list", params={"active_only": active_only})

    async def get_payment_method(self, method_id: int):
        """Obtiene un método activo y descifra sus datos solo dentro del servicio Python."""
        row = await self.request("GET", "/bot/payment-methods/get", params={"method_id": method_id})
        if not isinstance(row, dict):
            raise RuntimeError("Convex devolvió un método de pago no válido.")
        from bot.payment_security import decrypt_payment_details
        protected = row.get("recipient_details")
        row["recipient_details"] = decrypt_payment_details(protected if isinstance(protected, str) else "")
        return row

    async def create_payment_method(self, *, name: str, kind: str, currency: str,
                                    instructions: str, recipient_label: str,
                                    recipient_details: str, admin_id: int):
        """Cifra localmente los datos del receptor antes de enviarlos a Convex."""
        import re
        if re.search(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", instructions):
            raise ValueError("No incluyas números completos de tarjetas en las instrucciones.")
        from bot.payment_security import encrypt_payment_details
        protected = encrypt_payment_details(recipient_details)
        return await self.request("POST", "/bot/admin/payment-methods/create", payload={
            "name": name, "kind": kind, "currency": currency, "instructions": instructions,
            "recipient_label": recipient_label,
            "recipient_details_encrypted": protected, "admin_id": admin_id,
        })

    async def set_payment_method_active(self, method_id: int, active: bool, admin_id: int):
        return await self.request("POST", "/bot/admin/payment-methods/toggle", payload={
            "method_id": method_id, "active": active, "admin_id": admin_id,
        })

    async def create_deposit_request(self, user_id: int, payment_method_id: int,
                                     currency: str, amount_minor: int, reference: str):
        return await self.request("POST", "/bot/deposits/create", payload={
            "user_id": user_id, "payment_method_id": payment_method_id,
            "currency": currency, "amount_minor": amount_minor, "reference": reference,
        })

    async def list_deposit_requests(self, status: str | None = None, limit: int = 30,
                                    admin_id: int | None = None):
        return await self.request("GET", "/bot/admin/deposits/list", params={
            "status": status, "limit": limit, "admin_id": admin_id,
        })

    async def review_deposit_request(self, request_id: int, status: str, admin_id: int,
                                     note: str = ""):
        return await self.request("POST", "/bot/admin/deposits/review", payload={
            "request_id": request_id, "status": status, "admin_id": admin_id, "note": note,
        })

    async def create_payout_destination(
        self, user_id: int, kind: str, currency: str, holder_name: str, *,
        bank_name: str = "", account_number: str = "", zelle_contact: str = "",
    ):
        """Valida, enmascara y cifra localmente un destino bancario o Zelle."""
        import re
        kind, currency, holder_name = kind.strip().lower(), currency.strip().upper(), holder_name.strip()
        if kind not in {"bank_account", "zelle"} or currency not in {"USD", "DOP", "CUP"}:
            raise ValueError("Tipo o moneda no válidos.")
        if not 2 <= len(holder_name) <= 100:
            raise ValueError("El nombre del titular debe tener entre 2 y 100 caracteres.")
        if kind == "zelle":
            if currency != "USD":
                raise ValueError("Zelle solo admite USD.")
            contact = zelle_contact.strip()
            if not (re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact) or re.fullmatch(r"\+?[0-9() .-]{7,20}", contact)):
                raise ValueError("Escribe un correo o teléfono Zelle válido.")
            details = {"zelle_contact": contact}
            if "@" in contact:
                local, domain = contact.split("@", 1)
                masked = (local[:1] + "***@" + domain) if local else "***@" + domain
            else:
                masked = "***" + re.sub(r"\D", "", contact)[-4:]
        else:
            account = re.sub(r"[\s-]", "", account_number)
            if not bank_name.strip() or not re.fullmatch(r"[A-Za-z0-9]{5,34}", account):
                raise ValueError("Banco o número de cuenta no válido.")
            details = {"bank_name": bank_name.strip()[:100], "account_number": account}
            masked = f"{details['bank_name']} ····{account[-4:]}"
        from bot.payment_security import encrypt_payment_details
        protected = encrypt_payment_details(json.dumps(details, ensure_ascii=False))
        return await self.request("POST", "/bot/payout-destinations/create", payload={
            "user_id": user_id, "kind": kind, "currency": currency, "holder_name": holder_name,
            "encrypted_details": protected, "masked_details": masked,
        })

    async def list_financial_history(self, user_id: int, kind: str = "all",
                                     status: str = "all", currency: str = "all",
                                     limit: int = 8, offset: int = 0):
        return await self.request("GET", "/bot/financial-history/list", params={
            "user_id": user_id, "kind": kind, "status": status, "currency": currency,
            "limit": limit, "offset": offset,
        })

    async def get_financial_history_item(self, user_id: int, kind: str, request_id: int):
        return await self.request("GET", "/bot/financial-history/get", params={
            "user_id": user_id, "kind": kind, "request_id": request_id,
        })

    async def search_financial_history(self, query: str, limit: int = 10, admin_id: int | None = None):
        return await self.request("GET", "/bot/admin/financial-history/search", params={
            "query": query, "limit": limit, "admin_id": admin_id,
        })

    async def list_user_payout_destinations(self, user_id: int):
        return await self.request("GET", "/bot/payout-destinations/list", params={"user_id": user_id})

    async def get_user_payout_destination(self, user_id: int, destination_id: int):
        """Obtiene y descifra el destino propio solo dentro del servicio privado."""
        row = await self.request("GET", "/bot/payout-destinations/get", params={
            "user_id": user_id, "destination_id": destination_id,
        })
        if not isinstance(row, dict):
            raise RuntimeError("Convex devolvió un destino de retiro no válido.")
        protected = row.pop("encrypted_details", None)
        if not isinstance(protected, str) or not protected:
            raise RuntimeError("El destino de retiro no contiene datos cifrados.")
        from bot.payment_security import decrypt_payment_details
        try:
            row["details"] = json.loads(decrypt_payment_details(protected))
        except (json.JSONDecodeError, TypeError) as error:
            raise RuntimeError("Los datos del destino de retiro no tienen un formato válido.") from error
        return row

    async def create_payout_request_from_destination(
        self, user_id: int, destination_id: int, amount_minor: int,
    ):
        """Construye el snapshot desde un destino propio verificado y lo cifra localmente."""
        destination = await self.get_user_payout_destination(user_id, destination_id)
        snapshot = {
            "destination_id": destination["id"],
            "kind": destination["kind"],
            "currency": destination["currency"],
            "holder_name": destination["holder_name"],
            "details": destination["details"],
        }
        from bot.payment_security import encrypt_payment_details
        protected_snapshot = encrypt_payment_details(
            json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
        )
        return await self.request("POST", "/bot/payouts/create", payload={
            "user_id": user_id, "destination_id": destination_id,
            "amount_minor": amount_minor, "encrypted_snapshot": protected_snapshot,
        })

    async def deactivate_payout_destination(self, user_id: int, destination_id: int):
        return await self.request("POST", "/bot/payout-destinations/deactivate", payload={
            "user_id": user_id, "destination_id": destination_id,
        })

    async def get_cash_balance(self, user_id: int, currency: str):
        return await self.request("GET", "/bot/cash/balance", params={
            "user_id": user_id, "currency": currency,
        })

    async def create_payout_request(self, user_id: int, destination_id: int,
                                    amount_minor: int, encrypted_snapshot: str):
        return await self.request("POST", "/bot/payouts/create", payload={
            "user_id": user_id, "destination_id": destination_id,
            "amount_minor": amount_minor, "encrypted_snapshot": encrypted_snapshot,
        })

    async def list_payout_requests(self, status: str | None = None, limit: int = 50,
                                   admin_id: int | None = None):
        return await self.request("GET", "/bot/admin/payouts/list", params={
            "status": status, "limit": limit, "admin_id": admin_id,
        })

    async def get_payout_request_for_admin(self, request_id: int, admin_id: int):
        """Obtiene el detalle auditado y descifra el snapshot solo en el servicio Python."""
        row = await self.request("GET", "/bot/admin/payouts/get", params={
            "request_id": request_id, "admin_id": admin_id,
        })
        if not isinstance(row, dict):
            return row
        protected = row.get("destination_snapshot")
        if isinstance(protected, str) and protected:
            from bot.payment_security import decrypt_payment_details
            decoded = decrypt_payment_details(protected)
            try:
                snapshot = json.loads(decoded)
            except json.JSONDecodeError as error:
                raise RuntimeError("El snapshot del destino de retiro no tiene un formato válido.") from error
            if isinstance(snapshot, dict) and isinstance(snapshot.get("details"), str):
                try:
                    snapshot["details"] = json.loads(snapshot["details"])
                except json.JSONDecodeError:
                    pass
            row["destination_snapshot"] = snapshot
        return row

    async def review_payout_request(self, request_id: int, admin_id: int, action: str,
                                    note: str = "", payment_reference: str = ""):
        return await self.request("POST", "/bot/admin/payouts/review", payload={
            "request_id": request_id, "admin_id": admin_id, "action": action,
            "note": note, "payment_reference": payment_reference,
        })

    async def list_users(self, admin_id: int, limit: int = 10, offset: int = 0,
                         banned_only: bool | None = None):
        return await self.request("GET", "/bot/admin/users/list", params={
            "admin_id": admin_id, "limit": limit, "offset": offset,
            "banned_only": banned_only,
        })

    async def search_users(self, admin_id: int, term: str, limit: int = 10):
        return await self.request("GET", "/bot/admin/users/search", params={
            "admin_id": admin_id, "term": term, "limit": limit,
        })

    async def count_users(self, admin_id: int, banned_only: bool | None = None):
        result = await self.request("GET", "/bot/admin/users/count", params={
            "admin_id": admin_id, "banned_only": banned_only,
        })
        return int(result["count"])


    # Compatibilidad con la interfaz pública de Database/AppwriteDatabase.
    async def create_competition(self, name: str, description: str, starts_at: str, ends_at: str, admin_id: int):
        return int((await self.request("POST", "/bot/admin/competitions/create", payload={
            "name": name, "description": description, "starts_at": starts_at,
            "ends_at": ends_at, "admin_id": admin_id,
        }))["competition_id"])

    async def list_user_robots(self, owner_telegram_id: int):
        return await self.list_robots(owner_telegram_id)

    async def get_robot_profile(self, robot_id: int):
        return await self.request("GET", "/bot/robots/profile", params={"robot_id": robot_id})

    async def get_global_ranking(self):
        return await self.request("GET", "/bot/leaderboards/global")

    async def register_robot_for_competition(self, competition_id: int, robot_id: int, owner_telegram_id: int):
        return await self.register_competition_robot(competition_id, robot_id, owner_telegram_id)

    async def get_competition_standings(self, competition_id: int):
        rows = await self.get_competition_robot_leaderboard(competition_id, limit=100)
        return [{**row, "points": int(row.get("wins", 0)) * 3} for row in rows]

    async def set_competition_status(self, competition_id: int, status: str, admin_id: int):
        result = await self.request("POST", "/bot/admin/competitions/status", payload={
            "competition_id": competition_id, "status": status, "admin_id": admin_id,
        })
        return bool(result.get("updated"))

    async def set_user_display_name(self, telegram_id: int, display_name: str):
        return await self.set_display_name(telegram_id, display_name)

    async def set_user_banned(self, telegram_id: int, banned: bool, admin_id: int | None = None):
        admin_id = admin_id or self._default_admin_id()
        result = await self.request("POST", "/bot/admin/users/ban", payload={
            "telegram_id": telegram_id, "banned": banned, "admin_id": admin_id,
        })
        return bool(result.get("updated"))

    async def add_stream(self, match_id: int, platform: str, url: str, admin_id: int):
        result = await self.request("POST", "/bot/admin/matches/streams/add", payload={
            "match_id": match_id, "platform": platform, "url": url, "admin_id": admin_id,
        })
        return bool(result.get("added"))

    async def publish_result(self, match_id: int, winner: str, details: str, admin_id: int,
                             winner_robot_id: int | None = None):
        result = await self.publish_match_result(
            match_id, winner, details, admin_id, winner_robot_id=winner_robot_id,
        )
        return result.get("status") or result.get("error", "invalid_response")

    async def set_match_live(self, match_id: int, admin_id: int):
        result = await self.request("POST", "/bot/admin/matches/start", payload={
            "match_id": match_id, "admin_id": admin_id,
        })
        return result.get("status", "ok"), int(result.get("refunded", 0))

    async def get_admin_commissions(self, admin_id: int | None = None):
        admin_id = admin_id or self._default_admin_id()
        return await self.request("GET", "/bot/admin/bets/commissions", params={"admin_id": admin_id})

    def _default_admin_id(self) -> int:
        raw = os.getenv("BOT_ADMIN_IDS", "").split(",", 1)[0].strip()
        if not raw.isdecimal() or int(raw) <= 0:
            raise RuntimeError("Configura BOT_ADMIN_IDS para las operaciones administrativas de Convex.")
        return int(raw)

    async def list_payout_destinations_for_admin(self, limit: int = 50, admin_id: int | None = None):
        admin_id = admin_id or self._default_admin_id()
        rows = await self.request("GET", "/bot/admin/payout-destinations/list", params={
            "limit": limit, "admin_id": admin_id,
        })
        from bot.payment_security import decrypt_payment_details
        output = []
        for row in rows:
            item = dict(row)
            protected = item.pop("encrypted_details", None)
            if not isinstance(protected, str) or not protected:
                raise RuntimeError("Un destino administrativo no contiene datos cifrados.")
            try:
                item["details"] = json.loads(decrypt_payment_details(protected))
            except (json.JSONDecodeError, TypeError) as error:
                raise RuntimeError("Los datos del destino no tienen un formato válido.") from error
            output.append(item)
        return output

    async def get_payout_destination_for_admin(self, destination_id: int, admin_id: int | None = None):
        admin_id = admin_id or self._default_admin_id()
        row = await self.request("GET", "/bot/admin/payout-destinations/get", params={
            "destination_id": destination_id, "admin_id": admin_id,
        })
        if not isinstance(row, dict):
            return None
        protected = row.pop("encrypted_details", None)
        if not isinstance(protected, str) or not protected:
            raise RuntimeError("El destino administrativo no contiene datos cifrados.")
        from bot.payment_security import decrypt_payment_details
        try:
            row["details"] = json.loads(decrypt_payment_details(protected))
        except (json.JSONDecodeError, TypeError) as error:
            raise RuntimeError("Los datos del destino no tienen un formato válido.") from error
        return row

    async def audit_payout_destination_access(self, admin_id: int, destination_id: int):
        result = await self.request("POST", "/bot/admin/payout-destinations/audit", payload={
            "admin_id": admin_id, "destination_id": destination_id,
        })
        return bool(result.get("audited"))

