# Performance measurements

Raw results are the JSON files here. Live runs come from `scripts/bench_live.py` (30 samples per endpoint),
run against the deployed Hugging Face Space from India; the network floor is the `/health/liveness` p50, which
touches no database. Since run 4 each result also carries the server's own breakdown (`server`: `total`, `embed`,
`db`, SQL statement count) from the `X-Server-Timing: 1` request header, as medians over the samples.
`readonly-bench.json` holds read-only measurements of the production database and the Space's latency to it.

## Live API, p50 / p95 in milliseconds

| Endpoint | 0 baseline | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|---|
| Network floor, no DB | 314 / 421 | 311 / 333 | 297 / 617 | 311 / 423 | 277 / 415 | 305 / 384 | 307 / 509 | 282 / 356 | 411 / 619 | 653 / 1651 |
| Bookmark list (cached) | 317 / 1756 | 319 / 3604 | 359 / 1635 | 316 / 3573 | 263 / 1503 | 327 / 1231 | 1176 / 1474 (*) | 300 / 1521 | 516 / 3391 | 748 / 1094 |
| Dashboard summary (cached) | 318 / 432 | 315 / 391 | 306 / 424 | 305 / 454 | 286 / 446 | 313 / 441 | 1869 / 2240 (*) | 297 / 483 | 341 / 1658 | 683 / 1146 |
| Keyword search | 1239 / 1347 | 1031 / 3540 | 1032 / 3294 | 983 / 1320 | 991 / 1464 | 952 / 1185 | 948 / 3170 | 968 / 1352 | 1018 / 1474 | 632 / 916 |
| **Semantic search** | **3026 / 3915** | 2104 / 2569 | 2154 / 2604 | 2209 / 2605 | 2167 / 4310 | 1833 / 2302 | **1661 / 2071** | **1686 / 2656** | **1663 / 1962** | **704 / 1187** |
| SQL statements per semantic search | about 7 + ping, BEGIN, ROLLBACK | 3 | 3 | 3 | 2 | 1 | 1 | 1 | 1 | 1 |

What each run measured:

- **0** is the baseline before any optimization (`baseline-before-optimizations-live-bench-*.json`).
- **1-3** are after the round-trip reduction (commits cc04bd3, e170404): the search made 7 SQL statements plus a
  connection ping, `BEGIN` and `ROLLBACK`, each costing one round trip; it now makes 3 and pings only idle
  connections.
- **4** is after the vector-search settings were made database defaults (`hnsw.iterative_scan`, `hnsw.ef_search`,
  migrations 0015-0018) so a search no longer sends a settings statement. On Supabase the pooler kept reusing
  database connections that started before the migration, so the defaults did not apply yet: still 2 statements.
- **5** is after the stale pooled connections were recycled: 1 statement per search.
- **6** is the same code, but **(\*)** it ran while the Redis plan's monthly command quota was exhausted, so the
  cache layer was down and the "cached" endpoints went to the database. Ignore those two cells; they are not a
  regression of the cache.

- **7** is after the Redis quota problem was fixed and the passage text was trimmed to 700 characters in SQL
  (41-54 KB returned instead of 60-140 KB). The cached endpoints are back at the network floor (300 and 297 ms
  against 282). Semantic search did not move (1686 against 1661 ms; database time 1138 against 1122 ms for the
  same single statement), so returning less text did **not** remove the time. Its server-side `other` column in
  that file is computed over cache-miss samples only for the cached endpoints (a script bug, fixed afterwards).

- **8** is the build deployed on 14 Oct (the semantic-search code is unchanged since run 5), run by the owner in
  the evening on a slower connection: the network floor was 411 ms against 282 ms in run 7, so every absolute figure is shifted up by
  about that much. Read it against its own floor: semantic search is 1663 ms, 1252 ms above the floor (run 7:
  1404 above). The server's own breakdown is the same as run 7 (total 1314 ms, embedding 2.5 ms, database
  1084 ms in one statement). The cached endpoints' 8 ms of server time (no database) is the other fixed point;
  their p95 of 1.7-3.4 s is the occasional slow request on that connection, not the server.

- **9** is after the database moved next to the backend (2026-12-26) and the pool stopped reopening connections
  every 5 minutes. It ran on a slow connection: the network floor was 653 ms, more than twice run 7's. Even so,
  both searches are faster than in any earlier run, because the server's own time collapsed. Semantic search: total 58 ms in the server
  (embedding 15 ms, database 17 ms in one statement) against 1,358 ms in run 6, so it is now about 51 ms above
  the floor instead of about 1,350 ms. Keyword search: 18 ms in the server (10 ms in the database) against 699 ms.
  The cached endpoints stay at about 6 ms in the server; their p50 follows the network floor.

Semantic search: p50 **-45%** (3026 to 1661 ms) and p95 **-47%** from the query changes alone (runs 0-8). With
the database moved (run 9) p50 is **704 ms (-77% from the baseline)** and p95 1187 ms (-70%), on a network floor
of 653 ms against the baseline's 314 ms. The server's own time per search fell from 1,358 ms to 58 ms (-96%).

## Where the time goes

Per semantic search (medians, run 7): server total 1388 ms, embedding 15 ms, database 1138 ms in **one** statement,
about 235 ms of other request handling. Postgres runs that statement in about 2 ms (`EXPLAIN (ANALYZE, BUFFERS)`:
HNSW index scan, about 1,000 buffers), and from a laptop the same statement takes about 60 ms end to end. The
Space measures **213-228 ms** to the database (Supabase, Singapore; `GET /health/readiness?timing=1`, a trivial
`SELECT 1`) and **2-3.5 ms** to Redis. So one statement costs about **900 ms more** than a trivial one, and that
is not query execution.

What the runs rule out and what they do not:

- It is **not** the SQL statement count (already 1), the embedding (15 ms), or the amount of passage text:
  returning 41-54 KB instead of 60-140 KB left the database time at 1138 ms against 1122 ms.
- Statement cost grows with the statement: bookmark list about 340 ms per statement, keyword search 458 ms for one
  small statement, the semantic search 1138 ms. Cost per statement is therefore not a constant round trip.
- Not yet tested: whether the cost scales with result size at all on this path (time `SELECT repeat('x', n)` of
  1, 10 and 50 KB from the Space), and whether it is spent in the pooler (Supavisor, session mode) or in the
  network between regions.

The likely fix either way is the one in [../REGION_MOVE.md](../REGION_MOVE.md): move the database next to the
backend, which removes distance for every statement whatever the cause.

**Update, 2026-12-26:** the database was moved to `us-east-1`. The Space now measures 3-4.4 ms to the database,
and in run 9 the same single statement took 17 ms instead of 1,122 ms, so the extra time was the distance between
regions. Details in [../REGION_MOVE.md](../REGION_MOVE.md#measured-result-2026-12-26).

## Retrieval quality

See `backend/eval/results/` (BEIR SciFact through the production search code): nDCG@10 0.718, p95 31 ms
retrieval inside Postgres. A BM25 baseline (`backend/scripts/eval_bm25.py`, same queries and metric code) scores
0.652 on the same corpus (published: 0.665).

The "long" variant is a **synthetic stress test**, not a natural corpus: each relevant abstract is buried among 8
unrelated ones and never placed first, so a model that reads only the start of a document cannot see it. There,
whole-document embedding scores 0.016, passage-level retrieval 0.504, and BM25 0.5035 (a tie). It shows that
passages avoid the truncation failure, not that they beat a lexical baseline. On the standard corpus the gain from
passages is small (0.718 against 0.713).

## Load test

Measured on 2026-12-27 on a laptop (i5-13450HX, WSL), not on the live deployment, whose rate limits and free plans a
load test would hit. Gunicorn ran with the production settings and pinned packages, and shared two CPU cores with the
page worker. Postgres and Redis were local, with 200 accounts and 16,000 bookmarks (241 MB). The AI provider was a stub
that answers after 4 seconds.

Each simulated person keeps live updates open and does something every 3 to 9 seconds: 35% open a page of bookmarks,
18% search words, 20% search by meaning, 10% open the dashboard, 10% save a page and 7% ask for suggestions. Each step
ran for 40 seconds after a 10-second start. Times are median / 95th percentile in milliseconds, as seen by the client.

| | 70 people | 100 people | 200 people | 200 people, before the shared live-update reader |
|---|---:|---:|---:|---:|
| Requests per second | 11.3 | 16.7 | 32.4 | 42.1 (28% of them tabs reconnecting) |
| Live connections open | 70 | 100 | 200 | 80 working, the rest dropped and retried |
| Bookmarks page | 12 / 35 | 15 / 52 | 59 / 469 | 121 / 3,472 |
| Word search | 11 / 25 | 11 / 36 | 47 / 367 | 108 / 4,024 |
| Search by meaning | 90 / 132 | 93 / 144 | 187 / 674 | 284 / 4,587 |
| Save a page | 182 / 284 | 166 / 263 | 286 / 1,082 | 524 / 6,365 |
| Suggestions | 531 / 1,033 | 568 / 974 | 1,337 / 2,918 | 1,725 / 5,871 |
| Failed requests | 0 | 0 | 0 | 0 |
| CPU, of two cores | 72% | 80% | 96% | 97% |

At 200 people the two cores are full, and the page worker, which runs at low priority, falls behind. The hosted cores
may be slower than the laptop's, and the times leave out the network: the browser, the database (about 4 ms a
statement) and Upstash.
