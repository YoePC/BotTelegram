import unittest
from unittest.mock import patch

from bot.convex_client import ConvexAPIError, ConvexHTTPClient


class FakeConvexClient(ConvexHTTPClient):
    def __init__(self):
        super().__init__("https://example.convex.site", "test-secret")
        self.calls = []

    def _request_sync(self, method, path, *, payload=None, params=None):
        self.calls.append((method, path, payload, params))
        return {"ok": True}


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


if __name__ == "__main__":
    unittest.main()
