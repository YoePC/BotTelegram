import asyncio
import copy
import os
import unittest
from contextlib import asynccontextmanager

from bot.appwrite_database import AppwriteDatabase


class MemoryStore:
    def __init__(self):
        self.transaction_count = 0
        self.tables = {name: {} for name in (
            "users", "matches", "streams", "results", "audit_logs", "competitions",
            "robots", "competition_robots", "wallets", "bets",
            "wallet_transactions", "bet_commissions", "payment_methods", "deposit_requests", "payout_destinations", "cash_accounts", "cash_ledger", "payout_requests",
        )}

    @asynccontextmanager
    async def transaction(self):
        self.transaction_count += 1
        before = copy.deepcopy(self.tables)
        try:
            yield "tx"
        except BaseException:
            self.tables = before
            raise

    async def list_rows(self, table_id, **kwargs):
        return list(self.tables[table_id].values())

    async def get_row(self, table_id, row_id, **kwargs):
        return self.tables[table_id].get(row_id)

    async def create_row(self, table_id, row_id, data, **kwargs):
        if row_id in self.tables[table_id]:
            raise RuntimeError("duplicate row")
        self.tables[table_id][row_id] = dict(data)
        return dict(data)

    async def update_row(self, table_id, row_id, data, **kwargs):
        if row_id not in self.tables[table_id]:
            raise RuntimeError("missing row")
        existing = self.tables[table_id][row_id]
        if isinstance(existing, dict) and isinstance(existing.get("data"), dict):
            updated = dict(existing)
            updated["data"] = dict(data)
            self.tables[table_id][row_id] = updated
            return updated
        self.tables[table_id][row_id] = dict(data)
        return dict(data)


class AppwriteDatabaseTests(unittest.TestCase):
    def setUp(self):
        os.environ["PAYMENT_DATA_ENCRYPTION_KEY"] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        self.store = MemoryStore()
        self.db = AppwriteDatabase(self.store)


    def test_payment_method_details_are_encrypted_in_appwrite_and_decrypted_for_display(self):
        async def run():
            method_id = await self.db.create_payment_method(
                "Tarjeta BPA", "tarjeta", "CUP",
                "Realiza la transferencia", "Titular", "9238129974278972", 9001,
            )
            stored = self.store.tables["payment_methods"][str(method_id)]
            self.assertNotIn("9238129974278972", stored["recipient_details"])
            methods = await self.db.list_payment_methods(active_only=True)
            method = next(row for row in methods if row["id"] == method_id)
            self.assertEqual(method["recipient_details"], "9238129974278972")

        asyncio.run(run())


    def test_personal_payout_destination_is_encrypted_and_owner_scoped(self):
        async def run():
            await self.db.register_user(501, "owner", "Owner")
            ident = await self.db.create_payout_destination(
                501, "bank_account", "DOP", "Titular Prueba",
                bank_name="Banco", account_number="1234567890",
            )
            stored = self.store.tables["payout_destinations"][str(ident)]
            self.assertNotIn("1234567890", stored["details"])
            mine = await self.db.list_user_payout_destinations(501)
            other = await self.db.list_user_payout_destinations(502)
            self.assertEqual(mine[0]["masked_details"], "Banco ····7890")
            self.assertEqual(other, [])
            admin = await self.db.get_payout_destination_for_admin(ident)
            self.assertEqual(admin["details"]["account_number"], "1234567890")
            self.assertFalse(await self.db.deactivate_payout_destination(502, ident))
            self.assertTrue(await self.db.deactivate_payout_destination(501, ident))
            await self.db.audit_payout_destination_access(9001, ident)
            self.assertEqual(self.store.tables["audit_logs"]["1"]["action"], "view_payout_destination")
        asyncio.run(run())

    def test_match_participants_and_winner_are_persisted_by_robot_id(self):
        async def run():
            await self.db.register_user(501, "owner_a", "Owner A")
            await self.db.register_user(502, "owner_b", "Owner B")
            robot_a = int(await self.db.create_robot("Robot A", "", 501))
            robot_b = int(await self.db.create_robot("Robot B", "", 502))
            match_id = await self.db.create_match(
                "Robot A vs Robot B", "Cuba", "2030-01-01 18:00", 9001,
                robot_a_id=robot_a, robot_b_id=robot_b,
            )
            stored_match = self.store.tables["matches"][str(match_id)]
            self.assertEqual(stored_match["robot_a_id"], robot_a)
            self.assertEqual(stored_match["robot_b_id"], robot_b)
            lookup = await self.db.get_match_for_betting(match_id)
            self.assertEqual(lookup["robot_a_id"], robot_a)
            self.assertEqual(
                await self.db.publish_result(match_id, "Robot B", "", 9001),
                "winner_robot_required",
            )
            outcome = await self.db.publish_result(
                match_id, "Robot B", "", 9001, winner_robot_id=robot_b,
            )
            self.assertEqual(outcome, "ok")
            stored_result = next(iter(self.store.tables["results"].values()))
            self.assertEqual(stored_result["winner_robot_id"], robot_b)

        asyncio.run(run())

    def test_zelle_requires_usd(self):
        async def run():
            with self.assertRaises(ValueError):
                await self.db.create_payment_method(
                    "Zelle", "zelle", "DOP",
                    "Envía al correo indicado", "Titular", "pagos@example.com", 9001,
                )

        asyncio.run(run())


    def test_deposit_requests_are_reviewed_without_crediting_wallet(self):
        async def run():
            await self.db.register_user(303, "deposit_user", "Deposit User")
            method_id = await self.db.create_payment_method(
                "Transferencia", "transferencia", "DOP",
                "Instrucciones", "Titular", "Cuenta", 9001,
            )
            before = await self.db.get_wallet(303)
            request_id = await self.db.create_deposit_request(
                303, method_id, "DOP", 125050, "REF-DOP-1"
            )
            pending = await self.db.list_deposit_requests("pending_review")
            after = await self.db.get_wallet(303)

            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["id"], request_id)
            self.assertEqual(pending[0]["amount_minor"], 125050)
            self.assertEqual(pending[0]["method_name"], "Transferencia")
            self.assertEqual(after["balance"], before["balance"])

            self.assertTrue(await self.db.review_deposit_request(
                request_id, "verified", 9001, "Revisado"
            ))
            self.assertFalse(await self.db.review_deposit_request(
                request_id, "rejected", 9001, "Intento duplicado"
            ))
            verified = await self.db.list_deposit_requests("verified")
            self.assertEqual(len(verified), 1)
            self.assertEqual(verified[0]["reviewed_by"], 9001)

        asyncio.run(run())

    def test_register_users_and_wallets(self):
        async def run():
            await self.db.register_user(101, "alpha", "Alpha")
            await self.db.register_user(202, "beta", "Beta")
            self.assertEqual(self.store.transaction_count, 0)
            self.assertEqual((await self.db.get_wallet(101))["balance"], 1000)
            await self.db.register_user(101, "alpha2", "Alpha Updated")
            self.assertEqual((await self.db.get_user(101))["first_name"], "Alpha Updated")
            self.assertEqual(len(self.store.tables["wallets"]), 2)
        asyncio.run(run())

    def test_admin_can_list_ban_and_unban_users(self):
        async def run():
            await self.db.register_user(101, "alpha", "Alpha")
            await self.db.register_user(202, "beta", "Beta")
            self.assertEqual(await self.db.count_users(), 2)
            self.assertEqual(await self.db.count_users(banned_only=True), 0)
            found = await self.db.search_users("alpha")
            self.assertEqual([user["telegram_id"] for user in found], [101])

            self.assertTrue(await self.db.set_user_banned(202, True))
            banned = await self.db.list_users(banned_only=True)
            self.assertEqual([user["telegram_id"] for user in banned], [202])
            self.assertTrue((await self.db.get_user(202))["is_banned"])

            self.assertTrue(await self.db.set_user_banned(202, False))
            self.assertEqual(await self.db.count_users(banned_only=True), 0)
            self.assertFalse(await self.db.set_user_banned(999, True))
        asyncio.run(run())

    def test_register_existing_appwrite_row_shape(self):
        async def run():
            self.store.tables["users"]["101"] = {
                "$id": "101",
                "id": "101",
                "$tableId": "users",
                "data": {
                    "telegram_id": 101,
                    "username": "old_name",
                    "first_name": "Old Name",
                    "created_at": "2026-01-01T00:00:00+00:00",
                },
            }
            self.store.tables["wallets"]["101"] = {
                "$id": "101",
                "$tableId": "wallets",
                "data": {
                    "telegram_id": 101,
                    "balance": 725,
                    "depleted_at": None,
                    "created_at": "2026-01-01T00:00:00+00:00",
                },
            }

            await self.db.register_user(101, "new_name", "Updated Name")

            user = self.store.tables["users"]["101"]
            wallet = self.store.tables["wallets"]["101"]
            user_data = user.get("data", user)
            wallet_data = wallet.get("data", wallet)
            self.assertEqual(user_data["username"], "new_name")
            self.assertEqual(user_data["first_name"], "Updated Name")
            self.assertEqual(wallet_data["balance"], 725)
            self.assertEqual(self.store.transaction_count, 0)

        asyncio.run(run())

    def test_register_user_ignores_system_id_in_flat_row(self):
        async def run():
            self.store.tables["users"]["101"] = {
                "id": "1730699183",
                "telegram_id": 101,
                "username": "old_name",
                "first_name": "Old Name",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
            self.store.tables["wallets"]["101"] = {
                "telegram_id": 101,
                "balance": 725,
                "depleted_at": None,
                "created_at": "2026-01-01T00:00:00+00:00",
            }

            await self.db.register_user(101, "new_name", "Updated Name")

            user = self.store.tables["users"]["101"]
            self.assertNotIn("id", user)
            self.assertEqual(user["username"], "new_name")
            self.assertEqual(user["first_name"], "Updated Name")
            self.assertEqual(self.store.tables["wallets"]["101"]["balance"], 725)

        asyncio.run(run())

    def test_register_user_ignores_appwrite_sequence_metadata(self):
        async def run():
            self.store.tables["users"]["101"] = {
                "id": "1730699183",
                "sequence": 42,
                "telegram_id": 101,
                "username": "old_name",
                "first_name": "Old Name",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
            self.store.tables["wallets"]["101"] = {
                "telegram_id": 101,
                "balance": 725,
                "depleted_at": None,
                "created_at": "2026-01-01T00:00:00+00:00",
            }

            await self.db.register_user(101, "new_name", "Updated Name")

            user = self.store.tables["users"]["101"]
            self.assertNotIn("sequence", user)
            self.assertNotIn("id", user)
            self.assertEqual(user["username"], "new_name")
            self.assertEqual(user["first_name"], "Updated Name")
            self.assertEqual(self.store.tables["wallets"]["101"]["balance"], 725)

        asyncio.run(run())

    def test_filtered_queries_are_sent_to_appwrite(self):
        async def run():
            self.store.tables["robots"]["1"] = {
                "id": 1, "name": "Gallo Uno", "description": "",
                "owner_telegram_id": 101, "created_at": "2026-01-01",
            }
            captured = []
            original_list = self.store.list_rows

            async def capture(table_id, **kwargs):
                captured.append((table_id, kwargs.get("queries")))
                return await original_list(table_id, **kwargs)

            self.store.list_rows = capture
            rows = await self.db.list_user_robots(101)
            self.assertEqual([row["id"] for row in rows], [1])
            self.assertEqual(len(captured), 1)
            self.assertEqual(captured[0][0], "robots")
            self.assertTrue(captured[0][1])
            self.assertIn("owner_telegram_id", captured[0][1][0])

        asyncio.run(run())

    def test_get_by_primary_key_uses_direct_row_lookup(self):
        async def run():
            self.store.tables["users"]["101"] = {
                "telegram_id": 101,
                "username": "alpha",
                "first_name": "Alpha",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
            original_list_rows = self.store.list_rows

            async def fail_list_rows(*args, **kwargs):
                raise AssertionError("No debe descargar toda la tabla")

            self.store.list_rows = fail_list_rows
            user = await self.db.get_user(101)
            self.assertEqual(user["username"], "alpha")
            self.store.list_rows = original_list_rows

        asyncio.run(run())

    def test_register_user_does_not_update_unchanged_profile(self):
        async def run():
            self.store.tables["users"]["101"] = {
                "telegram_id": 101,
                "username": "alpha",
                "first_name": "Alpha",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
            self.store.tables["wallets"]["101"] = {
                "telegram_id": 101,
                "balance": 725,
                "depleted_at": None,
                "created_at": "2026-01-01T00:00:00+00:00",
            }
            updates = 0
            original_update = self.store.update_row

            async def count_update(*args, **kwargs):
                nonlocal updates
                updates += 1
                return await original_update(*args, **kwargs)

            self.store.update_row = count_update
            await self.db.register_user(101, "alpha", "Alpha")
            self.assertEqual(updates, 0)
            self.assertEqual(self.store.tables["wallets"]["101"]["balance"], 725)

        asyncio.run(run())

    def test_fifo_matching_and_atomic_settlement(self):
        async def run():
            await self.db.register_user(101, "alpha", "Alpha")
            await self.db.register_user(202, "beta", "Beta")
            await self.db.register_user(303, "gamma", "Gamma")
            match_id = await self.db.create_match("Gallo A vs Gallo B", "Cuba", "2030-01-01 19:00", 999)
            first = await self.db.place_bet(match_id, 101, "A", 100)
            second = await self.db.place_bet(match_id, 202, "B", 100)
            self.assertEqual(first["status"], "waiting")
            self.assertEqual(second["status"], "waiting")
            self.assertIsNone(second["opponent_user_id"])
            offers = await self.db.list_open_bets(match_id)
            self.assertEqual(len(offers), 2)
            accepted = await self.db.accept_bet(first["bet_id"], 303)
            self.assertEqual(accepted["status"], "matched")
            self.assertEqual(accepted["opponent_user_id"], 101)
            self.assertEqual(await self.db.publish_result(match_id, "Gallo A", "Resultado", 999), "ok")
            self.assertEqual((await self.db.get_wallet(101))["balance"], 1090)
            self.assertEqual((await self.db.get_wallet(202))["balance"], 1000)
            self.assertEqual((await self.db.get_wallet(303))["balance"], 900)
            self.assertEqual(await self.db.get_admin_commissions(), {"total": 10, "pairs": 1})
            self.assertEqual(await self.db.publish_result(match_id, "Gallo A", "Duplicado", 999), "already_finished")
            self.assertEqual((await self.db.get_wallet(101))["balance"], 1090)
        asyncio.run(run())

    def test_raise_waiting_bet_charges_only_difference(self):
        async def run():
            await self.db.register_user(101, "alpha", "Alpha")
            match_id = await self.db.create_match("Gallo A vs Gallo B", "Cuba", "2030-01-01 19:00", 999)
            placed = await self.db.place_bet(match_id, 101, "A", 100)
            result = await self.db.raise_bet(placed["bet_id"], 101, 150)
            self.assertEqual(result["status"], "waiting")
            self.assertEqual(result["difference"], 50)
            self.assertEqual((await self.db.get_wallet(101))["balance"], 850)
            self.assertEqual((await self.db.list_user_bets(101))[0]["amount"], 150)
            tx = [r for r in self.store.tables["wallet_transactions"].values() if r.get("kind") == "bet_raise"]
            self.assertEqual(tx[0]["amount"], -50)
        asyncio.run(run())

    def test_raise_bet_matches_opponent_at_new_amount(self):
        async def run():
            await self.db.register_user(101, "alpha", "Alpha")
            await self.db.register_user(202, "beta", "Beta")
            await self.db.register_user(303, "gamma", "Gamma")
            match_id = await self.db.create_match("Gallo A vs Gallo B", "Cuba", "2030-01-01 19:00", 999)
            first = await self.db.place_bet(match_id, 101, "A", 100)
            second = await self.db.place_bet(match_id, 202, "B", 150)
            result = await self.db.raise_bet(first["bet_id"], 101, 150)
            self.assertEqual(result["status"], "waiting")
            self.assertEqual((await self.db.list_user_bets(101))[0]["amount"], 150)
            accepted = await self.db.accept_bet(first["bet_id"], 303)
            self.assertEqual(accepted["status"], "matched")
            bets = {row["user_id"]: row for row in self.store.tables["bets"].values()}
            self.assertEqual(bets[101]["status"], "matched")
            self.assertEqual(bets[303]["status"], "matched")
            self.assertEqual(bets[101]["opponent_bet_id"], accepted["accepted_bet_id"])
            self.assertEqual(bets[202]["status"], "waiting")
            self.assertEqual((await self.db.get_wallet(101))["balance"], 850)
        asyncio.run(run())

    def test_raise_bet_rejects_insufficient_balance_and_matched_bet(self):
        async def run():
            await self.db.register_user(101, "alpha", "Alpha")
            await self.db.register_user(202, "beta", "Beta")
            match_id = await self.db.create_match("Gallo A vs Gallo B", "Cuba", "2030-01-01 19:00", 999)
            first = await self.db.place_bet(match_id, 101, "A", 990)
            insufficient = await self.db.raise_bet(first["bet_id"], 101, 1010)
            self.assertEqual(insufficient["status"], "insufficient_balance")
            await self.db.accept_bet(first["bet_id"], 202)
            matched = await self.db.raise_bet(first["bet_id"], 101, 1000)
            self.assertEqual(matched["status"], "not_waiting")
        asyncio.run(run())

    def test_betting_is_rejected_after_scheduled_time(self):
        async def run():
            await self.db.register_user(303, "gamma", "Gamma")
            match_id = await self.db.create_match(
                "Gallo C vs Gallo D", "Cuba", "2020-01-01 19:00", 999
            )
            result = await self.db.place_bet(match_id, 303, "A", 100)
            self.assertEqual(result["status"], "betting_closed")
            self.assertEqual((await self.db.get_wallet(303))["balance"], 1000)
        asyncio.run(run())

    def test_unmatched_bet_is_refunded_on_start(self):
        async def run():
            await self.db.register_user(101, "alpha", "Alpha")
            match_id = await self.db.create_match("Gallo A vs Gallo B", "Cuba", "2030-01-01", 999)
            await self.db.place_bet(match_id, 101, "A", 100)
            status, refunded = await self.db.set_match_live(match_id, 999)
            self.assertEqual((status, refunded), ("ok", 1))
            self.assertEqual((await self.db.get_wallet(101))["balance"], 1000)
            bets = await self.db.list_user_bets(101)
            self.assertEqual(bets[0]["status"], "refunded")
        asyncio.run(run())


    def test_payout_cannot_be_approved_without_reserved_funds(self):
        async def run():
            await self.db.register_user(708, "cash2", "Cash User")
            method = await self.db.create_payment_method(
                "Transfer", "transferencia", "USD", "Pay", "Owner", "account", 9001
            )
            deposit = await self.db.create_deposit_request(
                708, method, "USD", 20000, "CASH-REF-2"
            )
            self.assertTrue(await self.db.review_deposit_request(deposit, "verified", 9001))
            dest = await self.db.create_payout_destination(
                708, "zelle", "USD", "Cash User", zelle_contact="cash2@example.com"
            )
            payout = await self.db.create_payout_request(708, dest, 10000)

            account = self.store.tables["cash_accounts"]["1"]
            account["reserved_minor"] = 0

            self.assertFalse(await self.db.review_payout_request(payout, 9001, "approved"))
            request = self.store.tables["payout_requests"][str(payout)]
            self.assertEqual(request["status"], "pending_review")
            self.assertEqual((await self.db.get_cash_balance(708, "USD"))["reserved_minor"], 0)

        asyncio.run(run())

    def test_appwrite_deposit_credit_rolls_back_when_balance_exceeds_safe_integer(self):
        async def run():
            await self.db.register_user(810, "unsafe_cash", "Unsafe Cash")
            method = await self.db.create_payment_method(
                "Transfer", "transferencia", "USD", "Pay", "Owner", "account", 9001
            )
            request_id = await self.db.create_deposit_request(810, method, "USD", 1000, "UNSAFE-BALANCE")
            self.store.tables["cash_accounts"]["1"] = {
                "id": 1, "user_id": 810, "currency": "USD",
                "balance_minor": 9_007_199_254_740_000, "reserved_minor": 0,
            }
            with self.assertRaisesRegex(RuntimeError, "saldo reservado inconsistente"):
                await self.db.review_deposit_request(request_id, "verified", 9001)
            self.assertEqual(
                self.store.tables["deposit_requests"][str(request_id)]["status"],
                "pending_review",
            )
            self.assertEqual(self.store.tables["cash_accounts"]["1"]["balance_minor"], 9_007_199_254_740_000)
            self.assertEqual(self.store.tables["cash_ledger"], {})

        asyncio.run(run())

    def test_appwrite_cash_ledger_credits_verified_deposit_and_reserves_payout(self):
        async def run():
            await self.db.register_user(707, "cash", "Cash User")
            method = await self.db.create_payment_method("Transfer", "transferencia", "USD", "Pay", "Owner", "account", 9001)
            deposit = await self.db.create_deposit_request(707, method, "USD", 25000, "CASH-REF-1")
            self.assertTrue(await self.db.review_deposit_request(deposit, "verified", 9001))
            self.assertFalse(await self.db.review_deposit_request(deposit, "verified", 9001))
            self.assertEqual(await self.db.get_cash_balance(707, "USD"), {"balance_minor":25000,"reserved_minor":0,"available_minor":25000})
            dest = await self.db.create_payout_destination(707, "zelle", "USD", "Cash User", zelle_contact="cash@example.com")
            payout = await self.db.create_payout_request(707, dest, 10000)
            admin_view = await self.db.get_payout_request_for_admin(payout, 9001)
            self.assertEqual(admin_view["destination_snapshot"]["details"]["zelle_contact"], "cash@example.com")
            audit = [row for row in self.store.tables["audit_logs"].values() if row.get("action") == "view_payout_request_destination"]
            self.assertEqual(len(audit), 1)
            self.assertEqual(audit[0]["target_id"], payout)
            self.assertEqual(await self.db.get_cash_balance(707, "USD"), {"balance_minor":25000,"reserved_minor":10000,"available_minor":15000})
            self.assertTrue(await self.db.review_payout_request(payout, 9001, "approved"))
            self.assertTrue(await self.db.review_payout_request(payout, 9001, "paid", payment_reference="EXT-REF-1"))
            self.assertFalse(await self.db.review_payout_request(payout, 9001, "paid", payment_reference="EXT-REF-1"))
            self.assertEqual(await self.db.get_cash_balance(707, "USD"), {"balance_minor":15000,"reserved_minor":0,"available_minor":15000})
        asyncio.run(run())



    def test_appwrite_financial_history_filters_and_searches(self):
        async def run():
            await self.db.register_user(909, "history", "History User")
            method = await self.db.create_payment_method("Transfer", "transferencia", "USD", "Pay", "Owner", "account", 9001)
            first = await self.db.create_deposit_request(909, method, "USD", 1200, "HIST-A")
            second = await self.db.create_deposit_request(909, method, "USD", 2400, "HIST-B")
            await self.db.review_deposit_request(first, "verified", 9001)
            page = await self.db.list_financial_history(909, limit=1)
            self.assertEqual(len(page), 2)
            verified = await self.db.list_financial_history(909, status="verified", currency="USD")
            self.assertEqual([row["id"] for row in verified], [first])
            self.assertIsNone(await self.db.get_financial_history_item(910, "deposit", second))
            self.assertEqual((await self.db.get_financial_history_item(909, "deposit", second))["reference"], "HIST-B")
            self.assertEqual((await self.db.search_financial_history(f"D{first}"))[0]["id"], first)
            self.assertEqual(len(await self.db.search_financial_history("909")), 2)
        asyncio.run(run())


    def test_appwrite_concurrent_payouts_cannot_overreserve_and_rejection_is_safe(self):
        async def run():
            await self.db.register_user(808, "cash_concurrent", "Cash Concurrent")
            method = await self.db.create_payment_method(
                "Transfer", "transferencia", "USD", "Pay", "Owner", "account", 9001
            )
            deposit = await self.db.create_deposit_request(808, method, "USD", 10000, "APPWRITE-CONCURRENT")
            self.assertTrue(await self.db.review_deposit_request(deposit, "verified", 9001))
            destination = await self.db.create_payout_destination(
                808, "zelle", "USD", "Cash Concurrent", zelle_contact="concurrent@example.com"
            )

            async def request():
                try:
                    return await self.db.create_payout_request(808, destination, 7000)
                except ValueError:
                    return None

            results = await asyncio.gather(request(), request())
            self.assertEqual(sum(value is not None for value in results), 1)
            self.assertEqual(await self.db.get_cash_balance(808, "USD"), {
                "balance_minor": 10000, "reserved_minor": 7000, "available_minor": 3000,
            })

            payout_id = next(value for value in results if value is not None)
            account = self.store.tables["cash_accounts"]["1"]
            account["reserved_minor"] = 0
            self.assertFalse(await self.db.review_payout_request(payout_id, 9001, "rejected"))
            payout = await self.db._one("payout_requests", "id", payout_id)
            self.assertEqual(payout["status"], "pending_review")
            releases = [
                row for row in self.store.tables["cash_ledger"].values()
                if row.get("idempotency_key") == f"payout_release:{payout_id}"
            ]
            self.assertEqual(releases, [])

        asyncio.run(run())

    def test_appwrite_concurrent_deposit_review_credits_once(self):
        async def run():
            await self.db.register_user(809, "cash_deposit_race", "Cash Deposit Race")
            method = await self.db.create_payment_method(
                "Transfer", "transferencia", "USD", "Pay", "Owner", "account", 9001
            )
            deposit = await self.db.create_deposit_request(809, method, "USD", 12500, "APPWRITE-DEPOSIT-RACE")
            results = await asyncio.gather(
                self.db.review_deposit_request(deposit, "verified", 9001),
                self.db.review_deposit_request(deposit, "verified", 9002),
            )
            self.assertEqual(sorted(results), [False, True])
            self.assertEqual(await self.db.get_cash_balance(809, "USD"), {
                "balance_minor": 12500, "reserved_minor": 0, "available_minor": 12500,
            })
            credits = [
                row for row in self.store.tables["cash_ledger"].values()
                if row.get("idempotency_key") == f"deposit:{deposit}"
            ]
            self.assertEqual(len(credits), 1)


class BettingTimeTests(unittest.TestCase):
    def test_only_future_scheduled_times_accept_bets(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from bot.betting_time import is_betting_time_open

        cuba = ZoneInfo("America/Havana")
        now = datetime(2026, 12, 19, 12, 0, tzinfo=cuba)
        self.assertTrue(is_betting_time_open("2026-12-19 12:01", now))
        self.assertFalse(is_betting_time_open("2026-12-19 12:00", now))
        self.assertFalse(is_betting_time_open("2026-12-19 11:59", now))
        self.assertFalse(is_betting_time_open("fecha inválida", now))


if __name__ == "__main__":
    unittest.main()
