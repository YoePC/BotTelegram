import os
import tempfile
import unittest
from pathlib import Path

from bot.database import Database


class DepositRequestTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        os.environ["PAYMENT_DATA_ENCRYPTION_KEY"] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db = Database(Path(self.temp_dir.name) / "payments.sqlite3")
        await self.db.initialize()
        await self.db.register_user(10101, "cliente", "Cliente")
        self.method_id = await self.db.create_payment_method(
            "Transferencia de prueba", "transferencia", "USD",
            "Instrucciones de prueba", "Titular", "Cuenta de prueba", 9001,
        )

    async def test_payment_method_encrypts_and_returns_recipient_card_details(self):
        method_id = await self.db.create_payment_method(
            "Tarjeta", "tarjeta", "USD", "Paga aquí",
            "Titular", "4111 1111 1111 1111", 9001,
        )
        async with self.db.connect() as conn:
            row = await (await conn.execute("SELECT recipient_details FROM payment_methods WHERE id = ?", (method_id,))).fetchone()
        self.assertNotIn("4111 1111 1111 1111", row["recipient_details"])
        methods = await self.db.list_payment_methods()
        saved = next(item for item in methods if item["id"] == method_id)
        self.assertEqual(saved["recipient_details"], "4111 1111 1111 1111")



    async def test_payout_destination_is_encrypted_and_only_owner_sees_masked_value(self):
        destination_id = await self.db.create_payout_destination(
            10101, "bank_account", "USD", "Cliente Test",
            bank_name="Banco de Prueba", account_number="1234567890123456",
        )
        async with self.db.connect() as conn:
            stored = await (await conn.execute(
                "SELECT details FROM payout_destinations WHERE id = ?", (destination_id,)
            )).fetchone()
        self.assertNotIn("1234567890123456", stored["details"])
        own = await self.db.list_user_payout_destinations(10101)
        other = await self.db.list_user_payout_destinations(20202)
        self.assertEqual(len(own), 1)
        self.assertEqual(own[0]["masked_details"], "Banco de Prueba ····3456")
        self.assertNotIn("details", own[0])
        self.assertEqual(other, [])
        admin_view = await self.db.get_payout_destination_for_admin(destination_id)
        self.assertEqual(admin_view["details"]["account_number"], "1234567890123456")

    async def test_zelle_payout_destination_is_usd_and_masked(self):
        destination_id = await self.db.create_payout_destination(
            10101, "zelle", "USD", "Cliente Test",
            zelle_contact="cliente@example.com",
        )
        own = await self.db.list_user_payout_destinations(10101)
        self.assertEqual(own[0]["masked_details"], "c***@example.com")
        with self.assertRaises(ValueError):
            await self.db.create_payout_destination(
                10101, "zelle", "DOP", "Cliente Test",
                zelle_contact="cliente@example.com",
            )

    async def test_user_can_only_deactivate_own_destination(self):
        destination_id = await self.db.create_payout_destination(
            10101, "zelle", "USD", "Cliente Test",
            zelle_contact="cliente@example.com",
        )
        self.assertFalse(await self.db.deactivate_payout_destination(20202, destination_id))
        self.assertTrue(await self.db.deactivate_payout_destination(10101, destination_id))
        self.assertFalse(await self.db.deactivate_payout_destination(10101, destination_id))


    async def test_admin_access_to_payout_details_is_audited(self):
        destination_id = await self.db.create_payout_destination(
            10101, "zelle", "USD", "Cliente Test",
            zelle_contact="cliente@example.com",
        )
        details = await self.db.get_payout_destination_for_admin(destination_id)
        self.assertEqual(details["details"]["zelle_contact"], "cliente@example.com")
        await self.db.audit_payout_destination_access(9001, destination_id)
        async with self.db.connect() as conn:
            row = await (await conn.execute(
                "SELECT admin_id, action, target_id FROM audit_logs WHERE action = 'view_payout_destination'"
            )).fetchone()
        self.assertEqual(row["admin_id"], 9001)
        self.assertEqual(row["target_id"], destination_id)

    async def test_zelle_requires_usd(self):
        with self.assertRaises(ValueError):
            await self.db.create_payment_method(
                "Zelle", "zelle", "DOP",
                "Envía al correo indicado", "Titular", "pagos@example.com", 9001,
            )

    async def test_deposit_request_is_pending_and_does_not_credit_wallet(self):
        wallet_before = await self.db.get_wallet(10101)
        request_id = await self.db.create_deposit_request(
            10101, self.method_id, "USD", 2599, "REF-12345"
        )
        pending = await self.db.list_deposit_requests("pending_review")
        wallet_after = await self.db.get_wallet(10101)

        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["id"], request_id)
        self.assertEqual(pending[0]["amount_minor"], 2599)
        self.assertEqual(pending[0]["currency"], "USD")
        self.assertEqual(pending[0]["status"], "pending_review")
        self.assertEqual(wallet_after["balance"], wallet_before["balance"])

    async def test_inactive_or_wrong_currency_method_is_rejected(self):
        await self.db.set_payment_method_active(self.method_id, False, 9001)
        with self.assertRaises(ValueError):
            await self.db.create_deposit_request(
                10101, self.method_id, "USD", 1000, "REF-INACTIVE"
            )

    async def test_duplicate_reference_is_rejected(self):
        await self.db.create_deposit_request(
            10101, self.method_id, "USD", 1000, "REF-DUPLICATE"
        )
        with self.assertRaises(ValueError):
            await self.db.create_deposit_request(
                10101, self.method_id, "USD", 2500, "REF-DUPLICATE"
            )

    async def test_review_can_only_be_applied_once(self):
        request_id = await self.db.create_deposit_request(
            10101, self.method_id, "USD", 1000, "REF-REVIEW"
        )
        self.assertTrue(await self.db.review_deposit_request(
            request_id, "verified", 9001, "Pago comprobado"
        ))
        self.assertFalse(await self.db.review_deposit_request(
            request_id, "rejected", 9001, "Segundo intento"
        ))
        verified = await self.db.list_deposit_requests("verified")
        self.assertEqual(len(verified), 1)
        self.assertEqual(verified[0]["reviewed_by"], 9001)


    async def test_verified_deposit_credits_cash_ledger_once_not_virtual_wallet(self):
        request_id = await self.db.create_deposit_request(10101, self.method_id, "USD", 12550, "REF-CASH-1")
        wallet_before = (await self.db.get_wallet(10101))["balance"]
        self.assertTrue(await self.db.review_deposit_request(request_id, "verified", 9001, "Confirmado"))
        self.assertFalse(await self.db.review_deposit_request(request_id, "verified", 9001, "Duplicado"))
        cash = await self.db.get_cash_balance(10101, "USD")
        self.assertEqual(cash, {"balance_minor": 12550, "reserved_minor": 0, "available_minor": 12550})
        self.assertEqual((await self.db.get_wallet(10101))["balance"], wallet_before)
        async with self.db.connect() as conn:
            count = await (await conn.execute("SELECT COUNT(*) AS n FROM cash_ledger WHERE idempotency_key=?", (f"deposit:{request_id}",))).fetchone()
        self.assertEqual(count["n"], 1)


    async def test_financial_history_filters_paginates_and_scopes_details(self):
        first = await self.db.create_deposit_request(10101, self.method_id, "USD", 1000, "HIST-1")
        second = await self.db.create_deposit_request(10101, self.method_id, "USD", 2500, "HIST-2")
        await self.db.review_deposit_request(first, "verified", 9001)
        page = await self.db.list_financial_history(10101, limit=1, offset=0)
        self.assertEqual(len(page), 2)  # Un elemento extra indica que existe otra página.
        verified = await self.db.list_financial_history(10101, status="verified", currency="USD")
        self.assertEqual([row["id"] for row in verified], [first])
        own = await self.db.get_financial_history_item(10101, "deposit", second)
        other = await self.db.get_financial_history_item(20202, "deposit", second)
        self.assertEqual(own["reference"], "HIST-2")
        self.assertIsNone(other)
        self.assertEqual((await self.db.search_financial_history(f"D{first}"))[0]["id"], first)
        self.assertEqual(len(await self.db.search_financial_history("10101")), 2)
        with self.assertRaises(ValueError):
            await self.db.list_financial_history(10101, kind="unknown")

    async def test_deposit_credit_rejects_balance_over_safe_integer_without_partial_commit(self):
        request_id = await self.db.create_deposit_request(
            10101, self.method_id, "USD", 1000, "REF-UNSAFE-BALANCE"
        )
        async with self.db.connect() as conn:
            await conn.execute(
                "INSERT INTO cash_accounts (user_id, currency, balance_minor, reserved_minor) VALUES (?, 'USD', ?, 0)",
                (10101, 9_007_199_254_740_000),
            )
            await conn.commit()
        with self.assertRaisesRegex(ValueError, "Saldo monetario inconsistente"):
            await self.db.review_deposit_request(request_id, "verified", 9001)
        async with self.db.connect() as conn:
            request = await (await conn.execute(
                "SELECT status FROM deposit_requests WHERE id=?", (request_id,)
            )).fetchone()
            ledger = await (await conn.execute(
                "SELECT COUNT(*) AS n FROM cash_ledger WHERE user_id=?", (10101,)
            )).fetchone()
        self.assertEqual(request["status"], "pending_review")
        self.assertEqual(ledger["n"], 0)

    async def test_cash_balance_rejects_unsafe_balance(self):
        async with self.db.connect() as conn:
            await conn.execute(
                "INSERT INTO cash_accounts (user_id, currency, balance_minor, reserved_minor) VALUES (?, 'USD', ?, 0)",
                (10101, 9_007_199_254_740_992),
            )
            await conn.commit()
        with self.assertRaisesRegex(ValueError, "Saldo monetario inconsistente"):
            await self.db.get_cash_balance(10101, "USD")

    async def test_payout_reservation_rejection_and_payment_are_atomic(self):
        request_id = await self.db.create_deposit_request(10101, self.method_id, "USD", 50000, "REF-CASH-2")
        await self.db.review_deposit_request(request_id, "verified", 9001)
        destination = await self.db.create_payout_destination(10101, "zelle", "USD", "Cliente", zelle_contact="cliente@example.com")
        payout_id = await self.db.create_payout_request(10101, destination, 20000)
        admin_view = await self.db.get_payout_request_for_admin(payout_id, 9001)
        self.assertEqual(admin_view["destination_snapshot"]["details"]["zelle_contact"], "cliente@example.com")
        async with self.db.connect() as conn:
            audit = await (await conn.execute(
                "SELECT admin_id, action, target_id FROM audit_logs WHERE action = 'view_payout_request_destination'"
            )).fetchone()
        self.assertEqual(audit["admin_id"], 9001)
        self.assertEqual(audit["target_id"], payout_id)
        self.assertEqual(await self.db.get_cash_balance(10101, "USD"), {"balance_minor":50000,"reserved_minor":20000,"available_minor":30000})
        self.assertTrue(await self.db.review_payout_request(payout_id, 9001, "approved"))
        self.assertFalse(await self.db.review_payout_request(payout_id, 9001, "approved"))
        self.assertTrue(await self.db.review_payout_request(payout_id, 9001, "paid", payment_reference="BANK-REF-77"))
        self.assertFalse(await self.db.review_payout_request(payout_id, 9001, "paid", payment_reference="BANK-REF-77"))
        self.assertEqual(await self.db.get_cash_balance(10101, "USD"), {"balance_minor":30000,"reserved_minor":0,"available_minor":30000})

    async def test_payout_rejection_releases_reservation(self):
        request_id = await self.db.create_deposit_request(10101, self.method_id, "USD", 9000, "REF-CASH-3")
        await self.db.review_deposit_request(request_id, "verified", 9001)
        destination = await self.db.create_payout_destination(10101, "zelle", "USD", "Cliente", zelle_contact="cliente@example.com")
        payout_id = await self.db.create_payout_request(10101, destination, 4000)
        self.assertTrue(await self.db.review_payout_request(payout_id, 9001, "rejected", "No aprobado"))
        self.assertFalse(await self.db.review_payout_request(payout_id, 9001, "rejected"))
        self.assertEqual(await self.db.get_cash_balance(10101, "USD"), {"balance_minor":9000,"reserved_minor":0,"available_minor":9000})

    async def test_concurrent_payout_requests_cannot_overreserve_balance(self):
        import asyncio

        deposit = await self.db.create_deposit_request(10101, self.method_id, "USD", 10000, "REF-CONCURRENT")
        await self.db.review_deposit_request(deposit, "verified", 9001)
        destination = await self.db.create_payout_destination(
            10101, "zelle", "USD", "Cliente", zelle_contact="cliente@example.com",
        )

        async def request():
            try:
                return await self.db.create_payout_request(10101, destination, 7000)
            except ValueError:
                return None

        results = await asyncio.gather(request(), request())
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(
            await self.db.get_cash_balance(10101, "USD"),
            {"balance_minor": 10000, "reserved_minor": 7000, "available_minor": 3000},
        )

    async def test_rejection_does_not_change_status_when_reservation_is_missing(self):
        deposit = await self.db.create_deposit_request(10101, self.method_id, "USD", 9000, "REF-BROKEN-RESERVE")
        await self.db.review_deposit_request(deposit, "verified", 9001)
        destination = await self.db.create_payout_destination(
            10101, "zelle", "USD", "Cliente", zelle_contact="cliente@example.com",
        )
        payout_id = await self.db.create_payout_request(10101, destination, 4000)
        async with self.db.connect() as conn:
            await conn.execute(
                "UPDATE cash_accounts SET reserved_minor=0 WHERE user_id=? AND currency='USD'",
                (10101,),
            )
            await conn.commit()

        self.assertFalse(await self.db.review_payout_request(payout_id, 9001, "rejected"))
        rows = await self.db.list_payout_requests()
        payout = next(row for row in rows if row["id"] == payout_id)
        self.assertEqual(payout["status"], "pending_review")
        self.assertEqual(await self.db.get_cash_balance(10101, "USD"), {
            "balance_minor": 9000, "reserved_minor": 0, "available_minor": 9000,
        })


if __name__ == "__main__":
    unittest.main()
