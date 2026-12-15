# Solana Launchpad Survival Index

**Beyond the launch. Follow the liquidity.** A static analytics MVP for the Superteam × CoinGecko Long Tail hackathon, Analytics track. Built new during the hackathon window (first commit December 13, 2026; polished December 14, 2026) — not an existing project. Live app: https://di3725605-maker.github.io/solana-launchpad-survival-index/ Compare the share of observable active Solana pools holding reserves of **at least $1,000** and **at least $10,000**, by pool age and DEX: `pump-fun`, `pumpswap`, `raydium`, and `meteora`. A stage-aware lifecycle profile (pump.fun bonding curve → new PumpSwap pools → PumpSwap days 1–7 → mature Raydium/Meteora 30d+ benchmarks) sits above the age matrix, with real `launchpad_details` graduation progress for pump.fun pools.

## Run locally

Requires Python 3.9+ and an internet connection for collection. The collector uses only the Python standard library. No installation, wallet, API key, build step, CDN, or external assets are required.

From this project directory:

```bash
python3 scripts/snapshot.py
python3 -m http.server 8000
```

Open `http://localhost:8000`. Serve the directory over HTTP; opening `index.html` with `file://` prevents the browser from fetching the JSON. The server stays running until Ctrl+C. The dashboard fetches only `data/snapshot.json`; it does not poll third-party APIs. Run the collector again to refresh the data.

The normal collection makes **26 requests**: five pages per DEX (20), four GeckoTerminal multi-pool requests enriching the ~100 pump.fun pools with graduation data (30 addresses each), one new-pools request, and one categories request. Requests start at least **13 seconds apart**, so a healthy run takes about six minutes. Each failing endpoint can retry once after a wait, with **three retries shared across the run** to cap the total at **29 requests** while preserving a request for every planned endpoint. `Retry-After` is respected. Progress is printed as requests finish.

The collector writes `data/snapshot.json` atomically. A partial collection includes successful pages, explicit coverage, and errors; the UI labels it partial. If every DEX request fails, it exits nonzero and preserves any existing snapshot. No replacement or demo numbers are generated. Without a snapshot the UI displays collection instructions.

Optional output path:

```bash
python3 scripts/snapshot.py --output data/snapshot.json
```

## What the dashboard shows

- Pools sampled, overall ≥$10k share, median observed reserves, and a new-pool birth-liquidity proxy.
- A stage-aware lifecycle profile with ≥$1k / ≥$10k shares, sample sizes, median reserves, and pump.fun graduation distribution (median, share under 20%, share over 80%).
- Three insight cards computed from the snapshot at runtime (threshold gap, bonding-curve ceiling, mature-pool depth).
- An interactive DEX × age matrix with ≥$1k / ≥$10k threshold switching and visible sample sizes.
- Full bucket metrics: pool count, known-reserve count, both shares, median reserve, and total 24h volume.
- Solana-related CoinGecko category context, or the top five categories by market cap when no Solana-related category is present.
- A searchable pool table, downloadable JSON, UTC collection timestamp, coverage details, and source attribution.

All displayed data values come from the snapshot at runtime. Empty groups and missing metrics display “—”, not zero. Thresholds, age boundaries, and requested page counts are fixed methodology parameters.

## What this means

- **For traders — depth, not presence.** A pool existing in an index is not a pool you can trade size in. Use the ≥$10,000 share and median reserve for the venue and age you are looking at as a first slippage sanity check, then verify the individual pool before sizing.
- **For builders — graduation is the cliff.** On the bonding curve, reserve depth is capped by design, so judge that stage by graduation progress. The real liquidity test starts after migration, where most young AMM pools are still shallow — plan incentives and LP depth for that window, not just launch day.
- **For everyone — this is a ceiling.** Every share here is an upper bound over observable active pools. Drained and inactive pools are already gone from the sample, so the true survival rate of all launches is lower.

## How CoinGecko API is used

The Python collector calls keyless CoinGecko and GeckoTerminal endpoints. The browser reads the cached result rather than making API calls.

| Source | Endpoint | Purpose |
| --- | --- | --- |
| GeckoTerminal | `https://api.geckoterminal.com/api/v2/networks/solana/dexes/{dex}/pools?page={1..5}&sort=h24_tx_count_desc` | Observable pool addresses, names, creation timestamps, reserves, 24h volumes, and DEX relationships. |
| GeckoTerminal | `https://api.geckoterminal.com/api/v2/networks/solana/pools/multi/{addresses}` | `launchpad_details` for pump.fun pools: `graduation_percentage` and `completed`. The DEX list endpoint does not return these fields; the multi-pool endpoint does, keyless. |
| CoinGecko onchain | `https://api.coingecko.com/api/v3/onchain/networks/solana/new_pools?page=1` | Separate recent-pool sample and observed birth-liquidity proxy. |
| CoinGecko categories | `https://api.coingecko.com/api/v3/coins/categories?order=market_cap_desc` | Wider market context: market cap, 24h volume, and market-cap change. |

Category selection matches `solana` in the category ID or name, taking up to five matches in the returned order; otherwise it takes the first five. Category data is market context and is not restricted to the sampled pools.

No premium Megafilter endpoint is used. `.env.example` documents an optional future `COINGECKO_API_KEY`; it is unused. The MVP reads no keys or `.env` files and sends no authentication headers. CoinGecko and GeckoTerminal are attributed throughout the dashboard and in the snapshot.

## How Solana is used

Solana is the network being analyzed. Every DEX and new-pool request is scoped to `/networks/solana/`. The collector reads indexed pool addresses, USD reserves, pool creation timestamps, and trading volume for the four selected venues. Pool addresses are preserved for inspection.

This MVP analyzes indexed Solana pool observations. It does not submit transactions, connect wallets, query a Solana RPC directly, track token migrations, or infer a token's original launchpad from its current pool venue. Multiple pools for one token remain distinct observations.

## Methodology: scope and observation bounds

**Sample = observable active pools from top-pool endpoints per DEX. Fully drained pools drop out of active indexes, so survival share is an UPPER BOUND, not a closed birth-cohort census.** The index does not estimate the share of all launched tokens that survive.

The unit is a **pool**, not a token. Five pages per DEX are ranked by 24-hour transaction count and deduplicated globally by pool address, keeping the first observation. This ranking selects for activity. Pagination can move while a snapshot is collected, causing overlap or omissions. DEX relationships must match the requested venue; malformed or mismatched rows are counted in collection coverage and excluded.

Pool age is measured in UTC at `generated_at`, using `pool_created_at`. Bounds are left-inclusive and right-exclusive:

| Bucket | Pool age |
| --- | --- |
| `<1d` | 0 ≤ age < 1 day |
| `1-7d` | 1 ≤ age < 7 days |
| `7-30d` | 7 ≤ age < 30 days |
| `30-90d` | 30 ≤ age < 90 days |
| `90d+` | age ≥ 90 days |

For each DEX and bucket:

- **Pool count:** all deduplicated pools assigned to that group.
- **Share ≥ threshold:** count of known reserves at or above the threshold, divided by the count of known reserves. Shares are fractions from 0 to 1 in JSON and percentages in the UI.
- **Median reserve:** median of finite, nonnegative USD reserves.
- **Total 24h volume:** sum of finite, nonnegative known 24h volumes.

Invalid, negative, nonfinite, or missing numeric values remain `null`. They are excluded from the relevant numeric denominator or aggregation, never imputed as zero. An empty numeric group has `null` shares, median, and volume. Pool counts and known-value counts expose those denominators. Invalid, absent, or future creation timestamps remain in overall and DEX totals but are excluded from age buckets and reported as `unbucketed_count`.

**Graduation** is measured, not inferred from venue: pump.fun rows carry `graduation_percentage` / `graduation_completed` from GeckoTerminal `launchpad_details`. Venue labels still do not prove launch origin — PumpSwap also hosts direct launches, so PumpSwap stages are labelled by venue and age, never as confirmed graduates. A bonding-curve reserve is bounded by the curve ceiling and is not AMM depth; a low pump.fun ≥$10k share is largely definitional, not a failure rate. The stage profile is **cross-sectional, not cohort**: each stage is an independent transaction-ranked sample at one point in time, no pool is tracked between stages, and older stages are survivor-biased because dead or inactive pools are absent.

**Birth liquidity** is a proxy: the median reserve observed in CoinGecko `new_pools` page 1 during collection. It is not historical liquidity at the instant of creation. This sample can include any Solana DEX and is deduplicated separately; it never enters the survival denominator. Category context is also separate.

Reserves measure observed depth, not executable trade size or future retention. A single snapshot groups pools of different ages; it does not follow the same cohort over time. There is no historical retention time series. `collection_started_at`, `generated_at`, and per-endpoint `fetched_at` document the collection window.

## Snapshot contract

`schema_version: 1` includes:

| Field | Meaning |
| --- | --- |
| `generated_at`, `collection_started_at` | UTC ISO timestamps. |
| `methodology`, `measurement_notes` | Explicit observation bounds and calculation rules. |
| `thresholds_usd`, `age_buckets` | Fixed grouping parameters. |
| `overall` | Summary of deduplicated DEX sample. |
| `by_dex.{dex}` | DEX summary, unbucketed count, and five `buckets` records. |
| `pools[]` | Normalized source rows: `name`, `dex`, `created_at`, `reserve`, `volume24h`, `address`, `graduation_percentage`, `graduation_completed` (graduation fields are pump.fun-only, `null` elsewhere). |
| `new_pools` | Availability, separate summary, and normalized recent-pool rows. |
| `categories` | Availability, selection rule, and category items. |
| `collection` | Completeness, planned/request count, limit/spacing, per-DEX page coverage, source URLs/timestamps, and errors. |
| `attribution` | CoinGecko and GeckoTerminal. |

Summary objects contain `pool_count`, `reserve_known_count`, `volume_known_count`, `count_ge_1000`, `count_ge_10000`, `share_ge_1000`, `share_ge_10000`, `median_reserve`, and `total_volume24h`. Each bucket adds `age_bucket`.

## Verification

Run the stdlib calculation and collector tests:

```bash
python3 -m unittest discover -s tests -v
```

Tests use explicitly synthetic in-memory inputs for boundaries and error paths; they are never written as dashboard data.

An optional Node.js check executes the actual dashboard JavaScript against the collector's schema in memory, including threshold switching, search, missing data, partial coverage, and HTML escaping:

```bash
node tests/test_dashboard.cjs
```

After a successful live collection, validate the actual file and print its per-DEX pool counts and overall shares:

```bash
python3 scripts/verify_snapshot.py
```

Open the served dashboard, switch thresholds, expand bucket metrics, and search an address from the JSON. Confirm `generated_at` and collection coverage before capturing screenshots.

### Build verification status — December 16, 2026 (WIB)

Python compilation, seven collector/calculation tests, and the dashboard JavaScript contract checks pass, including graduation enrichment and stage-profile rendering against synthetic in-memory collector output. Live snapshots were collected on December 13, refreshed on December 14, and frozen for submission on December 16, 2026 WIB (snapshot generated 2026-12-15T19:12:05Z, complete coverage, 26/26 planned requests); `scripts/verify_snapshot.py` recomputes every aggregate from the raw pool rows and checks graduation coverage. Frozen headline numbers: 400 observable pools, 85.75% with reserves ≥ $1,000, 44.00% ≥ $10,000, median reserve $4,410.20, pump.fun graduation known for 93/100 sampled pools with 15 completed. The live app is served from GitHub Pages with CoinGecko + GeckoTerminal attribution on every data view.

## AI disclosure and human audit

Built with AI coding assistants, with copy adapted from the supplied Gemini draft. AI assistance covered architecture, Python collection, metric calculations, frontend implementation, documentation, and automated verification.

**Human-audited: pending team sign-off.** The human hackathon team should review the live snapshot, source endpoints, calculations, caveats, and UI before submission, then record the reviewer and date here. Automated checks are not represented as a completed human audit.

## Screenshots

Captured December 14, 2026 from that day's live snapshot (CoinGecko + GeckoTerminal data, attribution visible in-frame); the live app now serves the frozen December 16, 2026 (WIB) snapshot with the headline numbers above:

![Overview: KPI cards and stage profile](screenshots/overview.png)

![Lifecycle stage profile with graduation distribution](screenshots/stage-profile.png)

![Methodology and observation bounds](screenshots/methodology.png)

![Mobile view](screenshots/mobile.png)

## License

MIT. See [LICENSE](LICENSE). The license covers project code; API data remains attributed to CoinGecko and GeckoTerminal.
