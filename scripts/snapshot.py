#!/usr/bin/env python3
"""Collect a keyless, rate-limited Solana liquidity snapshot (stdlib only)."""

import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import json
import math
from pathlib import Path
import statistics
import time
import urllib.error
import urllib.request

DEXES = ("pump-fun", "pumpswap", "raydium", "meteora")
BUCKETS = ("<1d", "1-7d", "7-30d", "30-90d", "90d+")
METHODOLOGY = (
    "Sample = observable active pools from top-pool endpoints per DEX, ranked by "
    "24-hour transaction count. Fully drained pools drop out of active indexes, "
    "so survival share is an UPPER BOUND, not a closed birth-cohort census. "
    "These shares do not estimate the survival of all launched tokens."
)
ROOT = Path(__file__).resolve().parents[1]


def utcnow():
    return datetime.now(timezone.utc)


def iso(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def number(value, nonnegative=True):
    try:
        result = float(value)
        if not math.isfinite(result) or (nonnegative and result < 0):
            return None
        return result
    except (TypeError, ValueError, OverflowError):
        return None


def timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (AttributeError, TypeError, ValueError):
        return None


def age_bucket(created_at, as_of):
    created = timestamp(created_at)
    if created is None or created > as_of:
        return None
    days = (as_of - created).total_seconds() / 86400
    for limit, label in zip((1, 7, 30, 90), BUCKETS):
        if days < limit:
            return label
    return BUCKETS[-1]


def metrics(rows):
    reserves = [row["reserve"] for row in rows if row["reserve"] is not None]
    volumes = [row["volume24h"] for row in rows if row["volume24h"] is not None]
    return {
        "pool_count": len(rows),
        "reserve_known_count": len(reserves),
        "volume_known_count": len(volumes),
        "count_ge_1000": sum(value >= 1000 for value in reserves),
        "count_ge_10000": sum(value >= 10000 for value in reserves),
        "share_ge_1000": sum(value >= 1000 for value in reserves) / len(reserves) if reserves else None,
        "share_ge_10000": sum(value >= 10000 for value in reserves) / len(reserves) if reserves else None,
        "median_reserve": statistics.median(reserves) if reserves else None,
        "total_volume24h": sum(volumes) if volumes else None,
    }


class Client:
    def __init__(self, interval=13, max_requests=29):
        self.interval = interval
        self.max_requests = max_requests
        self.requests = 0
        self.last_started = None
        self.log = []
        self.errors = []
        self.retry_budget = 3

    def fetch(self, url, label, list_key=None):
        for attempt in (1, 2):
            if self.requests >= self.max_requests:
                self.errors.append({"source": label, "error": "Request budget exhausted"})
                return None
            wait = 0 if self.last_started is None else self.interval - (time.monotonic() - self.last_started)
            if wait > 0:
                time.sleep(wait)
            self.requests += 1
            self.last_started = time.monotonic()
            print(f"[{self.requests:02d}/{self.max_requests}] {label} (attempt {attempt})", flush=True)
            request = urllib.request.Request(url, headers={
                "Accept": "application/json",
                "User-Agent": "SolanaLaunchpadSurvivalIndex/1.0 (keyless research snapshot)",
            })
            retry_after = self.interval
            try:
                with urllib.request.urlopen(request, timeout=35) as response:
                    payload = json.load(response)
                rows = payload.get(list_key) if list_key and isinstance(payload, dict) else payload
                if not isinstance(rows, list):
                    raise ValueError("Expected a JSON list")
                self.log.append({"source": label, "url": url, "fetched_at": iso(utcnow()), "rows": len(rows), "attempt": attempt})
                print(f"  received {len(rows)} rows", flush=True)
                return rows
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.HTTPException) as exc:
                if isinstance(exc, urllib.error.HTTPError):
                    detail = f"HTTP {exc.code}"
                    header = exc.headers.get("Retry-After")
                    if header:
                        try:
                            retry_after = max(self.interval, float(header))
                        except ValueError:
                            try:
                                retry_after = max(self.interval, (parsedate_to_datetime(header) - utcnow()).total_seconds())
                            except (ValueError, TypeError, OverflowError):
                                pass
                else:
                    detail = f"{type(exc).__name__}: {exc}"
                print(f"  {detail}", flush=True)
                self.errors.append({"source": label, "attempt": attempt, "error": detail})
                if attempt == 1 and self.retry_budget > 0:
                    self.retry_budget -= 1
                    print(f"  retrying after {retry_after:.0f}s", flush=True)
                    time.sleep(retry_after)
                else:
                    return None
        return None


def normalize_pool(item, fallback_dex=None):
    if not isinstance(item, dict) or not isinstance(item.get("attributes"), dict):
        return None
    attrs = item["attributes"]
    address = attrs.get("address")
    if not address and isinstance(item.get("id"), str):
        address = item["id"].removeprefix("solana_")
    if not address or not isinstance(address, str):
        return None
    relationships = item.get("relationships") or {}
    dex = ((relationships.get("dex") or {}).get("data") or {}).get("id") or fallback_dex
    volume = attrs.get("volume_usd") or {}
    launchpad = attrs.get("launchpad_details") or {}
    graduation = number(launchpad.get("graduation_percentage"))
    if graduation is not None and graduation > 100:
        graduation = None
    return {
        "name": str(attrs.get("name") or address),
        "dex": dex,
        "created_at": attrs.get("pool_created_at"),
        "reserve": number(attrs.get("reserve_in_usd")),
        "volume24h": number(volume.get("h24")),
        "address": address,
        "graduation_percentage": graduation,
        "graduation_completed": launchpad.get("completed") if isinstance(launchpad.get("completed"), bool) else None,
    }


def build_snapshot(client):
    started = utcnow()
    raw_pools = {}
    coverage = {}
    for dex in DEXES:
        successful_pages = []
        rejected = 0
        for page in range(1, 6):
            url = f"https://api.geckoterminal.com/api/v2/networks/solana/dexes/{dex}/pools?page={page}&sort=h24_tx_count_desc"
            rows = client.fetch(url, f"{dex} page {page}", "data")
            if rows is None:
                continue
            successful_pages.append(page)
            for item in rows:
                row = normalize_pool(item, dex)
                if row and row["dex"] == dex:
                    raw_pools.setdefault(row["address"], row)
                else:
                    rejected += 1
        coverage[dex] = {"requested_pages": list(range(1, 6)), "successful_pages": successful_pages, "rejected_rows": rejected}

    pump_addresses = [row["address"] for row in raw_pools.values() if row["dex"] == "pump-fun"]
    graduation_chunks = [pump_addresses[i:i + 30] for i in range(0, len(pump_addresses), 30)]
    for index, chunk in enumerate(graduation_chunks, 1):
        url = "https://api.geckoterminal.com/api/v2/networks/solana/pools/multi/" + ",".join(chunk)
        rows = client.fetch(url, f"pump.fun graduation {index}/{len(graduation_chunks)}", "data")
        for item in rows or []:
            enriched = normalize_pool(item, "pump-fun")
            if enriched and enriched["address"] in raw_pools:
                raw_pools[enriched["address"]]["graduation_percentage"] = enriched["graduation_percentage"]
                raw_pools[enriched["address"]]["graduation_completed"] = enriched["graduation_completed"]
    planned_requests = 20 + len(graduation_chunks) + 2
    new_rows = client.fetch("https://api.coingecko.com/api/v3/onchain/networks/solana/new_pools?page=1", "CoinGecko new pools", "data")
    new_pools = {}
    for item in new_rows or []:
        row = normalize_pool(item)
        if row:
            new_pools.setdefault(row["address"], row)
    category_rows = client.fetch("https://api.coingecko.com/api/v3/coins/categories?order=market_cap_desc", "CoinGecko categories")
    category_rows = [row for row in category_rows or [] if isinstance(row, dict)]
    solana_categories = [row for row in category_rows if "solana" in (str(row.get("id", "")) + " " + str(row.get("name", ""))).lower()]
    selected = solana_categories[:5] if solana_categories else category_rows[:5]
    categories = [{
        "id": row.get("id"), "name": row.get("name"),
        "market_cap": number(row.get("market_cap")),
        "volume24h": number(row.get("volume_24h")),
        "market_cap_change24h": number(row.get("market_cap_change_24h"), nonnegative=False),
        "updated_at": row.get("updated_at"),
    } for row in selected]
    as_of = utcnow().replace(microsecond=0)
    pools = list(raw_pools.values())
    by_dex = {}
    for dex in DEXES:
        rows = [row for row in pools if row["dex"] == dex]
        by_dex[dex] = {
            **metrics(rows),
            "unbucketed_count": sum(age_bucket(row["created_at"], as_of) is None for row in rows),
            "buckets": [{"age_bucket": bucket, **metrics([row for row in rows if age_bucket(row["created_at"], as_of) == bucket])} for bucket in BUCKETS],
        }
        coverage[dex]["pool_count"] = len(rows)
    return {
        "schema_version": 1, "network": "solana",
        "collection_started_at": iso(started), "generated_at": iso(as_of),
        "methodology": METHODOLOGY,
        "measurement_notes": {
            "denominator": "Shares use pools with a finite, nonnegative reserve; missing reserves are excluded, never treated as zero. Empty groups have null shares.",
            "age": "UTC pool age at generated_at; left-inclusive, right-exclusive boundaries at 1, 7, 30, and 90 days. Invalid or future timestamps remain in overall totals but are unbucketed.",
            "birth_liquidity": "Median observed reserve of CoinGecko new_pools page 1. This is a birth-liquidity proxy at collection time, not a measurement at creation. This separate sample is excluded from survival denominators.",
            "coverage": "Five transaction-ranked pages per DEX; address deduplication, retaining the first observation. Moving pagination can overlap or skip pools. DEX labels describe pool venues, not token launch origin or graduation.",
            "volume": "24-hour volume sums known nonnegative values only. Unknown volume stays null when no values are available.",
            "graduation": "pump.fun pools are enriched via the GeckoTerminal multi-pool endpoint, which returns launchpad_details (graduation_percentage, completed); the DEX list endpoint does not. Other venues carry null. Venue labels still do not prove a token's launch origin: PumpSwap also hosts direct launches, so PumpSwap stages are labelled by venue and age, not as confirmed graduates.",
        },
        "thresholds_usd": [1000, 10000], "age_buckets": list(BUCKETS),
        "overall": metrics(pools), "by_dex": by_dex, "pools": pools,
        "new_pools": {"available": new_rows is not None, "summary": metrics(list(new_pools.values())), "pools": list(new_pools.values())},
        "categories": {"available": bool(category_rows), "selection": "solana-related" if solana_categories else "top-5-by-market-cap", "items": categories},
        "collection": {"complete": len(client.log) == planned_requests, "planned_requests": planned_requests, "request_count": client.requests, "request_limit": client.max_requests, "interval_seconds": client.interval, "coverage": coverage, "sources": client.log, "errors": client.errors},
        "attribution": ["CoinGecko", "GeckoTerminal"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "snapshot.json")
    args = parser.parse_args()
    snapshot = build_snapshot(Client())
    if not snapshot["pools"]:
        print("No DEX pools collected. Existing snapshot preserved; check connectivity or API availability.", flush=True)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    print(f"Saved {args.output} ({snapshot['generated_at']})", flush=True)
    for dex, summary in snapshot["by_dex"].items():
        print(f"  {dex}: {summary['pool_count']} pools; >=$1k {summary['share_ge_1000']}; >=$10k {summary['share_ge_10000']}", flush=True)
    print(f"Overall: {snapshot['overall']}", flush=True)
    print(f"Coverage: {'complete' if snapshot['collection']['complete'] else 'partial'}; requests: {snapshot['collection']['request_count']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
