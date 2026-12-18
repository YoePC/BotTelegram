from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from bot.appwrite_store import AppwriteStore


class AppwriteStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = Mock()
        self.store = AppwriteStore(self.service, "gallofight_db")

    def test_transaction_commits_on_success(self) -> None:
        self.service.create_transaction.return_value = SimpleNamespace(id="tx-1")
        self.service.update_transaction.return_value = SimpleNamespace(status="committed")

        async def scenario() -> None:
            async with self.store.transaction() as transaction_id:
                self.assertEqual(transaction_id, "tx-1")

        asyncio.run(scenario())
        self.service.update_transaction.assert_called_once_with(
            transaction_id="tx-1", commit=True
        )

    def test_transaction_rolls_back_on_error(self) -> None:
        self.service.create_transaction.return_value = SimpleNamespace(id="tx-2")

        async def scenario() -> None:
            with self.assertRaisesRegex(ValueError, "abort"):
                async with self.store.transaction():
                    raise ValueError("abort")

        asyncio.run(scenario())
        self.service.update_transaction.assert_called_once_with(
            transaction_id="tx-2", rollback=True
        )

    def test_list_rows_reads_all_pages(self) -> None:
        self.service.list_rows.side_effect = [
            SimpleNamespace(rows=[{"$id": "a"}, {"$id": "b"}], total=3),
            SimpleNamespace(rows=[{"$id": "c"}], total=3),
        ]

        rows = asyncio.run(self.store.list_rows("users", limit=2))
        self.assertEqual([row["$id"] for row in rows], ["a", "b", "c"])
        self.assertEqual(self.service.list_rows.call_count, 2)

    def test_get_missing_row_returns_none(self) -> None:
        from appwrite.exception import AppwriteException

        self.service.get_row.side_effect = AppwriteException(
            "Not found", code=404, type="document_not_found"
        )
        self.assertIsNone(asyncio.run(self.store.get_row("users", "missing")))

    def test_invalid_limit_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            asyncio.run(self.store.list_rows("users", limit=0))


if __name__ == "__main__":
    unittest.main()
