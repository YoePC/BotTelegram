import ast
import unittest
from pathlib import Path
from unittest.mock import patch

from bot.convex_database import ConvexDatabase


class FakeConvexDatabase(ConvexDatabase):
    def __init__(self):
        super().__init__("https://example.convex.site", "test-secret", admin_id=9001)
        self.calls = []

    def _request_sync(self, method, path, *, payload=None, params=None):
        self.calls.append((method, path, payload, params))
        if path == "/bot/payouts/create":
            return {"request_id": 77}
        if path.endswith("/create"):
            return {"competition_id": 31}
        if path.endswith("/status"):
            return {"updated": True}
        if path.endswith("/start"):
            return {"status": "ok", "refunded": 2}
        if path.endswith("/result"):
            return {"status": "ok"}
        if path.endswith("/streams/add"):
            return {"added": True}
        if path.endswith("/ban"):
            return {"updated": True}
        if path.endswith("/commissions"):
            return {"total": 75, "pairs": 4}
        if path.endswith("/profile"):
            return {"robot": {"id": 8}, "played": 2}
        if path == "/bot/payout-destinations/get":
            return {
                "id": 9, "user_id": 123, "kind": "zelle", "currency": "USD",
                "encrypted_details": "destination-cipher", "holder_name": "Titular",
            }
        if path == "/bot/admin/payout-destinations/list":
            return [{
                "id": 12, "user_id": 123, "kind": "zelle", "currency": "USD",
                "encrypted_details": "ciphertext", "holder_name": "Titular",
            }]
        if path.endswith("/get"):
            return {
                "id": 12, "user_id": 123, "kind": "zelle", "currency": "USD",
                "encrypted_details": "ciphertext", "holder_name": "Titular",
            }
        return []


class ConvexDatabaseCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_and_competition_methods_match_database_contract(self):
        db = FakeConvexDatabase()
        self.assertEqual(await db.create_competition("Copa", "", "2026-12-23T10:00:00Z",
                                                     "2026-12-24T10:00:00Z", 9001), 31)
        self.assertTrue(await db.set_competition_status(31, "active", 9001))
        self.assertTrue(await db.set_user_banned(123, True))
        self.assertEqual(await db.get_admin_commissions(), {"total": 75, "pairs": 4})
        self.assertEqual([call[1] for call in db.calls], [
            "/bot/admin/competitions/create", "/bot/admin/competitions/status",
            "/bot/admin/users/ban", "/bot/admin/bets/commissions",
        ])

    async def test_match_lifecycle_uses_compatible_return_values(self):
        db = FakeConvexDatabase()
        self.assertEqual(await db.set_match_live(44, 9001), ("ok", 2))
        self.assertEqual(await db.publish_result(44, "Gallo A", "Final", 9001, 8), "ok")
        self.assertTrue(await db.add_stream(44, "YouTube", "https://example.com/live", 9001))
        self.assertEqual(db.calls[0][1], "/bot/admin/matches/start")
        self.assertEqual(db.calls[1][1], "/bot/admin/matches/result")
        self.assertEqual(db.calls[2][1], "/bot/admin/matches/streams/add")

    async def test_admin_robot_list_uses_configured_admin_and_no_owner_filter(self):
        db = FakeConvexDatabase()
        self.assertEqual(await db.list_robots(), [])
        self.assertEqual(db.calls[0][1], "/bot/admin/robots/list")
        self.assertEqual(db.calls[0][3], {"admin_id": 9001})

    async def test_robot_profile_and_global_ranking_routes(self):
        db = FakeConvexDatabase()
        self.assertEqual((await db.get_robot_profile(8))["robot"]["id"], 8)
        self.assertEqual(await db.get_global_ranking(), [])
        self.assertEqual(db.calls[0][1], "/bot/robots/profile")
        self.assertEqual(db.calls[1][1], "/bot/leaderboards/global")

    async def test_admin_destination_decrypts_only_in_private_adapter(self):
        db = FakeConvexDatabase()
        with patch("bot.payment_security.decrypt_payment_details", return_value='{"zelle_contact":"x@example.com"}') as decrypt:
            row = await db.get_payout_destination_for_admin(12)
        decrypt.assert_called_once_with("ciphertext")
        self.assertEqual(row["details"], {"zelle_contact": "x@example.com"})
        self.assertNotIn("encrypted_details", row)
        self.assertEqual(db.calls[0][1], "/bot/admin/payout-destinations/get")

    async def test_admin_destination_list_decrypts_and_uses_configured_admin(self):
        db = FakeConvexDatabase()
        with patch("bot.payment_security.decrypt_payment_details", return_value='{"zelle_contact":"x@example.com"}'):
            rows = await db.list_payout_destinations_for_admin(20)
        self.assertEqual(rows[0]["details"], {"zelle_contact": "x@example.com"})
        self.assertEqual(db.calls[0][3], {"limit": 20, "admin_id": 9001})

    async def test_payout_creation_fetches_owned_destination_and_encrypts_snapshot(self):
        db = FakeConvexDatabase()
        clear = '{"zelle_contact":"x@example.com"}'
        with patch("bot.payment_security.decrypt_payment_details", return_value=clear), patch("bot.payment_security.encrypt_payment_details", return_value="snapshot-cipher"):
            request_id = await db.create_payout_request(123, 9, 2500)
        self.assertEqual(request_id, 77)
        self.assertEqual(db.calls[0][1], "/bot/payout-destinations/get")
        self.assertEqual(db.calls[1][1], "/bot/payouts/create")
        self.assertEqual(db.calls[1][2]["encrypted_snapshot"], "snapshot-cipher")

    async def test_bot_handler_methods_are_exposed_by_compatibility_adapter(self):
        db = FakeConvexDatabase()
        await db.register_user(123, "gallo", "Gallo")
        await db.list_competition_robots(31)
        await db.list_matches(limit=12, include_all=True)
        await db.list_competition_matches(31)
        await db.list_streams(limit=9)
        await db.get_wallet(123)
        await db.place_bet(44, 123, "A", 100)
        await db.raise_bet(8, 123, 200)
        await db.list_open_bets(44)
        await db.accept_bet(8, 123)
        await db.get_bet_market(44)
        await db.list_user_bets(123, limit=7)
        await db.list_results(limit=6)
        await db.list_payment_methods(active_only=True)
        self.assertEqual([call[1] for call in db.calls], [
            "/bot/users/register", "/bot/competitions/robots", "/bot/matches/list",
            "/bot/competitions/matches", "/bot/matches/streams", "/bot/wallet/get",
            "/bot/bets/place", "/bot/bets/raise", "/bot/bets/open", "/bot/bets/accept",
            "/bot/bets/market", "/bot/bets/user", "/bot/results/list",
            "/bot/payment-methods/list",
        ])

    def test_adapter_covers_every_database_method_used_by_bot_handlers(self):
        root = Path(__file__).resolve().parents[1]
        handler_files = (root / "bot" / "main.py", root / "bot" / "admin.py")
        called_methods = set()

        class DatabaseCallVisitor(ast.NodeVisitor):
            def visit_Call(self, node):
                if (
                    isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "db"
                ):
                    called_methods.add(node.func.attr)
                self.generic_visit(node)

        for path in handler_files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            DatabaseCallVisitor().visit(tree)

        missing = sorted(
            name for name in called_methods
            if not hasattr(ConvexDatabase, name)
        )
        self.assertEqual(missing, [])

    def test_main_exposes_convex_as_explicit_backend_and_keeps_sqlite_default(self):
        root = Path(__file__).resolve().parents[1]
        main_source = (root / "bot" / "main.py").read_text(encoding="utf-8")
        config_source = (root / "bot" / "config.py").read_text(encoding="utf-8")
        self.assertIn("from bot.convex_database import ConvexDatabase", main_source)
        self.assertIn('if settings.storage_backend == "convex":', main_source)
        self.assertIn('storage_backend = os.getenv("STORAGE_BACKEND", "sqlite").strip().lower()', config_source)
        self.assertIn("STORAGE_BACKEND debe ser 'sqlite', 'appwrite' o 'convex'", main_source)

    async def test_initialize_is_noop_and_does_not_select_backend(self):
        db = FakeConvexDatabase()
        self.assertIsNone(await db.initialize())
        self.assertEqual(db.calls, [])


if __name__ == "__main__":
    unittest.main()
