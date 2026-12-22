import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.preflight_convex_migration import (
    TABLES, compare_snapshots, normalize_appwrite_rows, read_appwrite_store, read_sqlite, validate_data,
)


class ConvexPreflightTests(unittest.TestCase):
    def empty_data(self):
        return {table: [] for table in TABLES}

    def test_clean_empty_snapshot_passes_without_sensitive_output(self):
        report = validate_data(self.empty_data())
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["total_rows"], 0)
        self.assertTrue(report["read_only"])
        self.assertNotIn("details", str(report))
        self.assertNotIn("secret", str(report).lower())

    def test_detects_orphan_robot_owner(self):
        data = self.empty_data()
        data["robots"] = [{
            "id": 1, "name": "Robot", "owner_telegram_id": 404,
        }]
        report = validate_data(data)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("orphan_reference", {issue["code"] for issue in report["issues"]})

    def test_detects_duplicate_cash_account_and_ledger_mismatch(self):
        data = self.empty_data()
        data["users"] = [{"telegram_id": 10}]
        data["cash_accounts"] = [
            {"id": 1, "user_id": 10, "currency": "USD", "balance_minor": 1000, "reserved_minor": 0},
            {"id": 2, "user_id": 10, "currency": "USD", "balance_minor": 1000, "reserved_minor": 0},
        ]
        report = validate_data(data)
        codes = {issue["code"] for issue in report["issues"]}
        self.assertIn("duplicate_unique_key", codes)
        self.assertIn("cash_ledger_mismatch", codes)

    def test_detects_verified_deposit_without_exactly_one_credit(self):
        data = self.empty_data()
        data["users"] = [{"telegram_id": 10}]
        data["payment_methods"] = [{"id": 2}]
        data["deposit_requests"] = [{
            "id": 3, "user_id": 10, "payment_method_id": 2,
            "currency": "USD", "amount_minor": 500, "status": "verified",
        }]
        report = validate_data(data)
        self.assertIn("deposit_credit_count_mismatch", {i["code"] for i in report["issues"]})

    def test_normalizes_appwrite_numeric_ids_and_technical_row_ids(self):
        users = normalize_appwrite_rows("users", [{"_row_id": "1001", "username": "u"}])
        matches = normalize_appwrite_rows("matches", [{"_row_id": "42", "id": "42", "created_by": "1001"}])
        links = normalize_appwrite_rows("competition_robots", [
            {"_row_id": "7_9", "registered_at": "now"}
        ])
        self.assertEqual(users[0]["telegram_id"], 1001)
        self.assertEqual(matches[0]["id"], 42)
        self.assertEqual(matches[0]["created_by"], 1001)
        self.assertEqual(links[0]["competition_id"], 7)
        self.assertEqual(links[0]["robot_id"], 9)
        self.assertEqual(validate_data({
            **self.empty_data(),
            "users": users,
            "matches": matches,
            "competitions": [{"id": 7}],
            "robots": [{"id": 9, "owner_telegram_id": 1001}],
            "competition_robots": links,
        })["status"], "PASS")


    def test_compares_sources_without_exposing_business_values(self):
        sqlite_data = self.empty_data()
        appwrite_data = self.empty_data()
        sqlite_data["users"] = [{"telegram_id": 123456, "username": "private-user"}]
        appwrite_data["users"] = [{"telegram_id": 654321, "username": "other-private-user"}]
        sqlite_data["matches"] = [{"id": 7, "title": "Private title", "status": "scheduled"}]
        appwrite_data["matches"] = [{"id": 7, "title": "Different private title", "status": "scheduled"}]

        report = compare_snapshots(sqlite_data, appwrite_data)
        self.assertEqual(report["status"], "FAIL")
        self.assertTrue(report["read_only"])
        self.assertFalse(report["sensitive_values_included"])
        self.assertEqual(report["tables"]["users"]["missing_in_appwrite"], 1)
        self.assertEqual(report["tables"]["users"]["missing_in_sqlite"], 1)
        self.assertEqual(report["tables"]["matches"]["changed_records"], 1)
        self.assertEqual(report["tables"]["matches"]["changed_fields"], {"title": 1})
        serialized = str(report)
        self.assertNotIn("private-user", serialized)
        self.assertNotIn("Private title", serialized)
        self.assertNotIn("123456", serialized)
        self.assertEqual(len(report["tables"]["users"]["samples"]["missing_in_appwrite"][0]), 12)

    def test_identical_snapshots_pass_and_ignore_appwrite_row_metadata(self):
        sqlite_data = self.empty_data()
        appwrite_data = self.empty_data()
        sqlite_data["users"] = [{"telegram_id": 42, "is_banned": 0, "username": None}]
        appwrite_data["users"] = [{"id": "technical-row-id", "telegram_id": 42, "is_banned": False, "_row_id": "42", "sequence": 99, "databaseId": "db", "tableId": "users", "permissions": ["read"], "createdAt": "system-time", "updatedAt": "system-time"}]
        report = compare_snapshots(sqlite_data, appwrite_data)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["tables"]["users"]["changed_records"], 0)

    def test_appwrite_preflight_uses_only_read_operations(self):
        class ReadOnlyStore:
            def __init__(self):
                self.read_tables = []

            async def list_rows(self, table_id, **kwargs):
                self.read_tables.append(table_id)
                return []

            async def create_row(self, *args, **kwargs):
                raise AssertionError("El preflight no debe crear filas")

            async def update_row(self, *args, **kwargs):
                raise AssertionError("El preflight no debe actualizar filas")

            async def delete_row(self, *args, **kwargs):
                raise AssertionError("El preflight no debe borrar filas")

        import asyncio
        store = ReadOnlyStore()
        data = asyncio.run(read_appwrite_store(store))
        self.assertEqual(set(data), set(TABLES))
        self.assertEqual(store.read_tables, list(TABLES))

    def test_sqlite_reader_opens_database_query_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.db"
            connection = sqlite3.connect(path)
            for table in TABLES:
                connection.execute(f'CREATE TABLE "{table}" (id INTEGER)')
            connection.commit()
            connection.close()

            source, data = read_sqlite(path)
            try:
                self.assertEqual(sum(map(len, data.values())), 0)
                with self.assertRaises(sqlite3.OperationalError):
                    source.execute('CREATE TABLE should_not_exist (id INTEGER)')
            finally:
                source.close()

            check = sqlite3.connect(path)
            try:
                exists = check.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='should_not_exist'"
                ).fetchone()[0]
                self.assertEqual(exists, 0)
            finally:
                check.close()


if __name__ == "__main__":
    unittest.main()
