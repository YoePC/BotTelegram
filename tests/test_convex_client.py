import unittest
from unittest.mock import patch

from bot.convex_client import ConvexAPIError, ConvexHTTPClient


class FakeConvexClient(ConvexHTTPClient):
    def __init__(self):
        super().__init__("https://example.convex.site", "test-secret")
        self.calls = []

    def _request_sync(self, method, path, *, payload=None, params=None):
        self.calls.append((method, path, payload, params))
        return {"count": 7} if path.endswith("/count") else {"ok": True}


class ConvexHTTPClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_uses_bearer_transport_and_encodes_query_arguments(self):
        client = FakeConvexClient()
        result = await client.get_wallet(12345)
        self.assertEqual(result, {"ok": True})
        self.assertEqual(
            client.calls,
            [("GET", "/bot/wallet/get", None, {"telegram_id": 12345})],
        )

    async def test_place_bet_sends_expected_payload(self):
        client = FakeConvexClient()
        await client.place_bet(7, 12345, "A", 100)
        self.assertEqual(
            client.calls[0],
            ("POST", "/bot/bets/place", {
                "match_id": 7, "user_id": 12345, "side": "A", "amount": 100,
            }, None),
        )

    async def test_bet_statistics_and_results_use_private_routes(self):
        client = FakeConvexClient()
        await client.get_user_bet_stats(12345)
        await client.list_results(limit=15)
        self.assertEqual(client.calls, [
            ("GET", "/bot/bets/user/stats", None, {"user_id": 12345}),
            ("GET", "/bot/results/list", None, {"limit": 15}),
        ])

    async def test_leaderboard_and_competition_stats_use_private_routes(self):
        client = FakeConvexClient()
        await client.get_user_leaderboard(limit=25)
        await client.get_competition_stats(8)
        self.assertEqual(client.calls, [
            ("GET", "/bot/leaderboards/users", None, {"limit": 25}),
            ("GET", "/bot/competitions/stats", None, {"competition_id": 8}),
        ])

    async def test_rejects_non_private_paths(self):
        client = FakeConvexClient()
        with self.assertRaises(ValueError):
            await client.request("GET", "/admin/secrets")

    async def test_requires_https_and_secret(self):
        with self.assertRaises(ValueError):
            ConvexHTTPClient("http://example.com", "secret")
        with self.assertRaises(ValueError):
            ConvexHTTPClient("https://example.convex.site", "")

    async def test_exposes_http_error_status(self):
        client = FakeConvexClient()
        error = ConvexAPIError(401, "unauthorized")
        self.assertEqual(error.status, 401)
        self.assertIn("unauthorized", str(error))


    async def test_create_deposit_request_uses_financial_endpoint(self):
        client = FakeConvexClient()
        await client.create_deposit_request(123, 4, "USD", 2500, "REF-22")
        self.assertEqual(client.calls[0], ("POST", "/bot/deposits/create", {
            "user_id": 123, "payment_method_id": 4, "currency": "USD",
            "amount_minor": 2500, "reference": "REF-22",
        }, None))

    async def test_get_payment_method_uses_private_detail_endpoint_and_decrypts(self):
        client = FakeConvexClient()
        encrypted = "enc:v1:opaque-token"
        async def fake_request(method, path, *, payload=None, params=None):
            client.calls.append((method, path, payload, params))
            return {"id": 8, "name": "Zelle", "recipient_details": encrypted}
        client.request = fake_request
        with patch("bot.payment_security.decrypt_payment_details", return_value="correo@example.com") as decrypt:
            row = await client.get_payment_method(8)
        self.assertEqual(client.calls[0], ("GET", "/bot/payment-methods/get", None, {"method_id": 8}))
        decrypt.assert_called_once_with(encrypted)
        self.assertEqual(row["recipient_details"], "correo@example.com")

    async def test_admin_payout_detail_is_decrypted_only_after_private_request(self):
        client = FakeConvexClient()
        async def fake_request(method, path, *, payload=None, params=None):
            client.calls.append((method, path, payload, params))
            return {"id": 12, "destination_snapshot": "enc:v1:opaque-snapshot"}
        client.request = fake_request
        import json
        snapshot = json.dumps({
            "kind": "zelle",
            "details": json.dumps({"email": "a@example.com"}),
        })
        with patch("bot.payment_security.decrypt_payment_details", return_value=snapshot) as decrypt:
            row = await client.get_payout_request_for_admin(12, 9001)
        self.assertEqual(client.calls[0], ("GET", "/bot/admin/payouts/get", None, {
            "request_id": 12, "admin_id": 9001,
        }))
        decrypt.assert_called_once_with("enc:v1:opaque-snapshot")
        self.assertEqual(row["destination_snapshot"]["details"], {"email": "a@example.com"})

    async def test_owner_scoped_destination_is_decrypted_and_snapshot_reencrypted(self):
        client = FakeConvexClient()
        calls = []
        async def fake_request(method, path, *, payload=None, params=None):
            calls.append((method, path, payload, params))
            if path == "/bot/payout-destinations/get":
                return {
                    "id": 9, "user_id": 123, "kind": "zelle", "currency": "USD",
                    "holder_name": "Cliente", "encrypted_details": "enc:v1:destination",
                }
            return {"request_id": 77}
        client.request = fake_request
        import json
        clear_details = json.dumps({"zelle_contact": "cliente@example.com"})
        with patch("bot.payment_security.decrypt_payment_details", return_value=clear_details) as decrypt, \
             patch("bot.payment_security.encrypt_payment_details", return_value="enc:v1:snapshot") as encrypt:
            result = await client.create_payout_request_from_destination(123, 9, 2500)
        self.assertEqual(result, {"request_id": 77})
        self.assertEqual(calls[0], ("GET", "/bot/payout-destinations/get", None, {
            "user_id": 123, "destination_id": 9,
        }))
        decrypt.assert_called_once_with("enc:v1:destination")
        snapshot = json.loads(encrypt.call_args.args[0])
        self.assertEqual(snapshot, {
            "destination_id": 9, "kind": "zelle", "currency": "USD",
            "holder_name": "Cliente", "details": {"zelle_contact": "cliente@example.com"},
        })
        self.assertEqual(calls[1], ("POST", "/bot/payouts/create", {
            "user_id": 123, "destination_id": 9, "amount_minor": 2500,
            "encrypted_snapshot": "enc:v1:snapshot",
        }, None))


    async def test_create_payment_method_encrypts_recipient_details_before_http(self):
        client = FakeConvexClient()
        with patch("bot.payment_security.encrypt_payment_details", return_value="enc:v1:recipient") as encrypt:
            await client.create_payment_method(
                name="Transferencia", kind="transferencia", currency="USD",
                instructions="Usa la referencia indicada.", recipient_label="Cuenta",
                recipient_details="Cuenta destino 123456", admin_id=9001,
            )
        encrypt.assert_called_once_with("Cuenta destino 123456")
        self.assertEqual(client.calls[0][2]["recipient_details_encrypted"], "enc:v1:recipient")
        self.assertNotIn("Cuenta destino 123456", str(client.calls[0]))

    async def test_create_zelle_destination_encrypts_and_masks_details(self):
        client = FakeConvexClient()
        with patch("bot.payment_security.encrypt_payment_details", return_value="enc:v1:zelle") as encrypt:
            await client.create_payout_destination(
                123, "zelle", "USD", "Titular", zelle_contact="cliente@example.com",
            )
        import json
        payload = client.calls[0][2]
        encrypt.assert_called_once_with(json.dumps({"zelle_contact": "cliente@example.com"}, ensure_ascii=False))
        self.assertEqual(payload["encrypted_details"], "enc:v1:zelle")
        self.assertEqual(payload["masked_details"], "c***@example.com")
        self.assertNotIn("cliente@example.com", str(payload))

    async def test_create_bank_destination_rejects_invalid_account_before_network(self):
        client = FakeConvexClient()
        with self.assertRaises(ValueError):
            await client.create_payout_destination(
                123, "bank_account", "DOP", "Titular",
                bank_name="Banco", account_number="12",
            )
        self.assertEqual(client.calls, [])

    async def test_financial_history_methods_use_owner_scoped_routes(self):
        client = FakeConvexClient()
        await client.list_financial_history(123, kind="payout", status="paid", currency="USD", limit=5, offset=10)
        await client.get_financial_history_item(123, "deposit", 77)
        await client.search_financial_history("D77", admin_id=9001)
        self.assertEqual(client.calls[0], ("GET", "/bot/financial-history/list", None, {
            "user_id": 123, "kind": "payout", "status": "paid", "currency": "USD", "limit": 5, "offset": 10,
        }))
        self.assertEqual(client.calls[1], ("GET", "/bot/financial-history/get", None, {
            "user_id": 123, "kind": "deposit", "request_id": 77,
        }))
        self.assertEqual(client.calls[2], ("GET", "/bot/admin/financial-history/search", None, {
            "query": "D77", "limit": 10, "admin_id": 9001,
        }))

    async def test_payout_request_sends_only_encrypted_snapshot(self):
        client = FakeConvexClient()
        await client.create_payout_request(123, 9, 1500, "encrypted-snapshot")
        self.assertEqual(client.calls[0], ("POST", "/bot/payouts/create", {
            "user_id": 123, "destination_id": 9, "amount_minor": 1500,
            "encrypted_snapshot": "encrypted-snapshot",
        }, None))


    async def test_admin_user_management_uses_protected_routes(self):
        client = FakeConvexClient()
        await client.list_users(9001, limit=20, offset=5, banned_only=False)
        await client.search_users(9001, "gallo", limit=7)
        await client.count_users(9001, banned_only=True)
        self.assertEqual(client.calls, [
            ("GET", "/bot/admin/users/list", None, {
                "admin_id": 9001, "limit": 20, "offset": 5, "banned_only": False,
            }),
            ("GET", "/bot/admin/users/search", None, {
                "admin_id": 9001, "term": "gallo", "limit": 7,
            }),
            ("GET", "/bot/admin/users/count", None, {
                "admin_id": 9001, "banned_only": True,
            }),
        ])


    async def test_robot_matches_and_leaderboards_use_explicit_ids(self):
        client = FakeConvexClient()
        await client.create_match(
            "Robo A vs Robo B", "GalloFight", "2026-12-23T18:00:00Z", 9001,
            competition_id=7, robot_a_id=11, robot_b_id=22,
        )
        await client.publish_match_result(
            55, "Robo A", "Victoria", 9001, winner_robot_id=11,
        )
        await client.get_robot_leaderboard(limit=15)
        await client.get_competition_robot_leaderboard(7, limit=8)
        self.assertEqual(client.calls, [
            ("POST", "/bot/admin/matches/create", {
                "title": "Robo A vs Robo B", "game": "GalloFight",
                "scheduled_at": "2026-12-23T18:00:00Z", "admin_id": 9001,
                "competition_id": 7, "robot_a_id": 11, "robot_b_id": 22,
            }, None),
            ("POST", "/bot/admin/matches/result", {
                "match_id": 55, "winner": "Robo A", "details": "Victoria",
                "admin_id": 9001, "winner_robot_id": 11,
            }, None),
            ("GET", "/bot/leaderboards/robots", None, {"limit": 15}),
            ("GET", "/bot/competitions/leaderboard", None, {
                "competition_id": 7, "limit": 8,
            }),
        ])


if __name__ == "__main__":
    unittest.main()
