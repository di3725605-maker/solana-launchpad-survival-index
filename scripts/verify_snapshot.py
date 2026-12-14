#!/usr/bin/env python3
"""Validate a collected snapshot without contacting any API."""

import json
from pathlib import Path

from snapshot import BUCKETS, DEXES, age_bucket, metrics, timestamp


def main():
    path = Path(__file__).resolve().parents[1] / "data" / "snapshot.json"
    if not path.exists():
        raise SystemExit("No live snapshot exists. Run python3 scripts/snapshot.py with network access.")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    as_of = timestamp(data["generated_at"])
    assert as_of is not None
    assert data["age_buckets"] == list(BUCKETS)
    assert data["thresholds_usd"] == [1000, 10000]
    assert len(data["pools"]) > 0
    assert len({row["address"] for row in data["pools"]}) == len(data["pools"])
    assert data["overall"] == metrics(data["pools"])
    for row in data["pools"] + data["new_pools"]["pools"]:
        assert set(row) == {"name", "dex", "created_at", "reserve", "volume24h", "address", "graduation_percentage", "graduation_completed"}
    for dex in DEXES:
        rows = [row for row in data["pools"] if row["dex"] == dex]
        stats = data["by_dex"][dex]
        for key, value in metrics(rows).items():
            assert stats[key] == value, (dex, key)
        assert stats["unbucketed_count"] == sum(age_bucket(row["created_at"], as_of) is None for row in rows)
        assert len(stats["buckets"]) == len(BUCKETS)
        for bucket, actual in zip(BUCKETS, stats["buckets"]):
            expected = {"age_bucket": bucket, **metrics([row for row in rows if age_bucket(row["created_at"], as_of) == bucket])}
            assert actual == expected, (dex, bucket)
        assert sum(row["pool_count"] for row in stats["buckets"]) + stats["unbucketed_count"] == len(rows)
        print(f"{dex}: {len(rows)} pools; {len(data['collection']['coverage'][dex]['successful_pages'])}/5 pages")
    assert data["new_pools"]["summary"] == metrics(data["new_pools"]["pools"])
    assert data["collection"]["request_count"] <= 29
    assert data["collection"]["complete"] == (len(data["collection"]["sources"]) == data["collection"]["planned_requests"])
    print(f"Overall: {data['overall']['pool_count']} pools")
    for threshold in (1000, 10000):
        value = data["overall"][f"share_ge_{threshold}"]
        print(f"Reserve >= ${threshold:,}: {value:.2%}" if value is not None else f"Reserve >= ${threshold:,}: unavailable")
    pump = [row for row in data["pools"] if row["dex"] == "pump-fun"]
    known = [row["graduation_percentage"] for row in pump if row["graduation_percentage"] is not None]
    assert all(0 <= value <= 100 for value in known)
    print(f"pump.fun graduation known: {len(known)}/{len(pump)}; completed: {sum(row['graduation_completed'] is True for row in pump)}")
    print(f"Generated: {data['generated_at']}; complete: {data['collection']['complete']}")
    print("Snapshot schema and recomputed aggregates verified.")


if __name__ == "__main__":
    main()
