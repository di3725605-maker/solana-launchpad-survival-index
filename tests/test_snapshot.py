"""Synthetic, in-memory checks. No test data is saved to the dashboard."""

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import snapshot


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)

    def test_exact_age_boundaries_and_invalid_timestamps(self):
        for days, bucket in ((0, "<1d"), (0.999, "<1d"), (1, "1-7d"), (7, "7-30d"), (30, "30-90d"), (90, "90d+")):
            with self.subTest(days=days):
                self.assertEqual(snapshot.age_bucket(snapshot.iso(self.now - timedelta(days=days)), self.now), bucket)
        for value in (None, "invalid", "2026-12-12T12:00:00", snapshot.iso(self.now + timedelta(seconds=1))):
            self.assertIsNone(snapshot.age_bucket(value, self.now))

    def test_inclusive_thresholds_and_missing_denominators(self):
        rows = [{"reserve": value, "volume24h": None} for value in (0, 999, 1000, 10000, None)]
        stats = snapshot.metrics(rows)
        self.assertEqual(stats["pool_count"], 5)
        self.assertEqual(stats["reserve_known_count"], 4)
        self.assertEqual(stats["share_ge_1000"], .5)
        self.assertEqual(stats["share_ge_10000"], .25)
        self.assertEqual(stats["median_reserve"], 999.5)
        self.assertIsNone(stats["total_volume24h"])
        self.assertIsNone(snapshot.metrics([])["share_ge_1000"])
        self.assertIsNone(snapshot.metrics([])["median_reserve"])
        self.assertEqual(snapshot.metrics([{"reserve": None, "volume24h": 0}])["total_volume24h"], 0)

    def test_numeric_normalization(self):
        for value in (None, "", "NaN", "Infinity", -1, "not money"):
            self.assertIsNone(snapshot.number(value))
        self.assertEqual(snapshot.number("0"), 0)
        self.assertEqual(snapshot.number("10000.50"), 10000.5)
        self.assertEqual(snapshot.number(-2, nonnegative=False), -2)

    def test_pool_normalization_and_relationship(self):
        row = snapshot.normalize_pool({"id": "solana_test_address", "attributes": {"name": "Test <pool>", "reserve_in_usd": "1000", "volume_usd": {"h24": "NaN"}}, "relationships": {"dex": {"data": {"id": "pumpswap"}}}}, "raydium")
        self.assertEqual(row["dex"], "pumpswap")
        self.assertEqual(row["address"], "test_address")
        self.assertEqual(row["reserve"], 1000)
        self.assertIsNone(row["volume24h"])
        self.assertIsNone(snapshot.normalize_pool({"attributes": {}}))

    @patch("snapshot.time.sleep")
    @patch("snapshot.urllib.request.urlopen")
    def test_http_error_retries_once_and_honors_retry_after(self, urlopen, sleep):
        urlopen.side_effect = [urllib.error.HTTPError("https://example.invalid", 429, "rate limited", {"Retry-After": "17"}, None), io.BytesIO(b'{"data": []}')]
        client = snapshot.Client()
        with patch("sys.stdout", new=io.StringIO()):
            result = client.fetch("https://example.invalid", "test", "data")
        self.assertEqual(result, [])
        self.assertEqual(client.requests, 2)
        self.assertEqual(len(client.errors), 1)
        self.assertEqual(len(client.log), 1)
        sleep.assert_any_call(17)

    @patch("snapshot.time.sleep")
    @patch("snapshot.urllib.request.urlopen", side_effect=urllib.error.URLError("offline"))
    def test_total_budget_and_three_shared_retries(self, urlopen, sleep):
        client = snapshot.Client()
        with patch("sys.stdout", new=io.StringIO()):
            for index in range(26):
                self.assertIsNone(client.fetch("https://example.invalid", str(index)))
        self.assertEqual(client.requests, 29)
        self.assertEqual(urlopen.call_count, 29)
        self.assertEqual(client.retry_budget, 0)
        with patch("sys.stdout", new=io.StringIO()):
            self.assertIsNone(client.fetch("https://example.invalid", "extra"))
        self.assertEqual(urlopen.call_count, 29)

    def test_build_deduplicates_and_separates_new_pools(self):
        class FakeClient:
            log = []
            errors = []
            requests = 23
            max_requests = 29
            interval = 13

            def fetch(self, url, label, list_key=None):
                self.log.append({"source": label})
                if "/pools/multi/" in url:
                    return [{"attributes": {"address": "pump-fun-address", "reserve_in_usd": "1000", "launchpad_details": {"graduation_percentage": 87.5, "completed": False}}, "relationships": {"dex": {"data": {"id": "pump-fun"}}}}]
                if "categories?" in url:
                    return [{"id": "other", "name": "Other"}, {"id": "solana-ecosystem", "name": "Solana Ecosystem", "market_cap_change_24h": -2}]
                dex = url.split("/dexes/")[1].split("/")[0] if "/dexes/" in url else "new-pool-venue"
                return [{"attributes": {"address": dex + "-address", "reserve_in_usd": "1000", "pool_created_at": "2026-12-12T00:00:00Z", "volume_usd": {"h24": "12"}}, "relationships": {"dex": {"data": {"id": dex}}}}]

        data = snapshot.build_snapshot(FakeClient())
        self.assertEqual(data["overall"]["pool_count"], 4)
        self.assertEqual(data["new_pools"]["summary"]["pool_count"], 1)
        self.assertEqual(data["overall"]["share_ge_1000"], 1)
        self.assertEqual(data["overall"]["share_ge_10000"], 0)
        self.assertEqual(data["categories"]["selection"], "solana-related")
        self.assertEqual(len(data["categories"]["items"]), 1)
        self.assertEqual(data["categories"]["items"][0]["market_cap_change24h"], -2)
        self.assertTrue(data["collection"]["complete"])
        self.assertEqual(data["collection"]["request_count"], 23)
        self.assertEqual(data["collection"]["planned_requests"], 23)
        pump = [row for row in data["pools"] if row["dex"] == "pump-fun"][0]
        self.assertEqual(pump["graduation_percentage"], 87.5)
        self.assertIs(pump["graduation_completed"], False)
        for dex in snapshot.DEXES:
            self.assertEqual(data["by_dex"][dex]["pool_count"], 1)
            self.assertEqual(len(data["by_dex"][dex]["buckets"]), 5)
        json.dumps(data, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
