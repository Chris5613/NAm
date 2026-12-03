"""Market GET requests are bounded and coalesced."""
import asyncio
from datetime import datetime, timezone
import time
import unittest
from unittest.mock import patch
from fastapi import HTTPException

from backend.routers import market


class MarketCacheTests(unittest.TestCase):
    def tearDown(self):
        market._cache.clear()
        market._inflight_gets.clear()

    def test_identical_gets_share_one_upstream_request(self):
        calls = 0

        def slow_fetch(url, headers, body=None, timeout=20):
            nonlocal calls
            calls += 1
            time.sleep(0.05)
            return {"ok": True}

        async def run():
            with patch.object(market, "_fetch", side_effect=slow_fetch):
                return await asyncio.gather(
                    market.cached_get("same", "https://example.test/value", {}),
                    market.cached_get("same", "https://example.test/value", {}),
                    market.cached_get("same", "https://example.test/value", {}),
                )

        results = asyncio.run(run())
        self.assertEqual(results, [{"ok": True}] * 3)
        self.assertEqual(calls, 1)
        self.assertIn("same", market._cache)
        self.assertNotIn("same", market._inflight_gets)

    def test_removed_mlb_route_is_not_registered(self):
        self.assertFalse(any(
            getattr(route, "path", "") == "/api/market/mlb/{path:path}"
            for route in market.router.routes
        ))
        self.assertNotIn("mlb", market._provider_config())

    def test_cache_is_bounded(self):
        for i in range(market.CACHE_MAX_ENTRIES + 30):
            market.cache_result(str(i), i)
        self.assertEqual(len(market._cache), market.CACHE_MAX_ENTRIES)

    def test_acurast_uses_a_fresh_kraken_trade_when_coingecko_is_unavailable(self):
        now = time.time()
        kraken = {"error": [], "result": {"ACUUSD": [["0.1092", "10", now - 5]]}}
        with patch.object(market, "cached_get", side_effect=[HTTPException(429), kraken]) as get:
            self.assertEqual(asyncio.run(market.acurast_price_usd()), 0.1092)
            self.assertIn("pair=ACUUSD", get.await_args.args[1])

        kraken["result"]["ACUUSD"][0][2] = now - 901
        with patch.object(market, "cached_get", side_effect=[{}, kraken]):
            self.assertIsNone(asyncio.run(market.acurast_price_usd()))

    def test_neb_price_selects_freshest_quote_and_falls_back(self):
        now = int(time.time())
        gecko = {"neural-engine-byte": {"usd": 0.20, "last_updated_at": now - 60}}
        paprika = {"quotes": {"USD": {"price": 0.19}},
                   "last_updated": datetime.fromtimestamp(now - 5, timezone.utc).isoformat()}
        with patch.object(market, "cached_get", side_effect=[gecko, paprika]) as get:
            quote = asyncio.run(market.neb_price())["quote"]
            self.assertEqual(get.await_count, 2)
        self.assertEqual(quote, {"source": "CoinPaprika", "price": 0.19, "timestamp": now - 5})

        with patch.object(market, "cached_get", side_effect=[gecko, HTTPException(503)]):
            quote = asyncio.run(market.neb_price())["quote"]
        self.assertEqual(quote["source"], "CoinGecko")

    def test_neb_price_rejects_stale_and_wrong_asset_quotes(self):
        gecko = {"neural-engine-byte": {"usd": 0.20, "last_updated_at": int(time.time()) - 901}}
        with patch.object(market, "cached_get", side_effect=[gecko, {}]):
            self.assertIsNone(asyncio.run(market.neb_price())["quote"])


if __name__ == "__main__":
    unittest.main()
