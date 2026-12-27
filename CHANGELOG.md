# Changelog

## Unreleased

- A saved YouTube video is found by what is said in it, not only by its title. The extension sends the transcript that
  YouTube shows in the browser; for a video up to 90 minutes shared from a phone, one Gemini request makes both notes
  with times and the AI description, or none when someone already had it read. The whole description is stored.
- Videos saved from a phone can get their transcript too: an option in the extension fetches it while Chrome is open.
- Live updates no longer stop at 80 open tabs: all tabs of a web process share one Redis connection, and an idle tab
  uses no Redis commands of its own (it used 144 an hour). People who share an address can open more of them.
- A page that someone else already saved with the same text is not embedded or described by Gemini a second time.
- Saved pages wait in Postgres instead of Redis, single saves ahead of bulk imports, and people importing at the same
  time take turns (migrations 0021 and 0022). Redis commands for one bookmark: 6 instead of 150 to fetch and index an
  imported one, 29 instead of 229 for a single save with its AI description.
- AI descriptions wait in Postgres too, and are written beside the pages, so a slow Gemini holds up neither.
- Clearing a user's caches no longer scans every key in Redis.
- An account holds at most 2,000 bookmarks, and nobody can save more once the database is nearly full.
- Requests are counted in memory for rate limiting, which saves four Redis commands on every request.
- Scoring recommendations and previewing a page no longer hold up other people's requests.
- Up to 60 sign-ups an hour and 50 logins in 15 minutes from one address, so an office or college can share one.
  Five wrong passwords still block an address from that account.
- Notes and descriptions hold at most 10,000 characters.
- A page that failed because of an error in Fuze is tried again later.
- Search is exact and takes about 40% less space per bookmark: the vector, word and title indexes that covered every
  user's rows are gone, and passage vectors are stored in half precision (migration 0020).
- At most the first 100,000 characters of a page are stored, which is all that search reads.

## 1.0.0 - 2026-10-14

The first release that is documented, measured and deployed end to end: web app on Vercel, API and workers on a
Hugging Face Space, Postgres + pgvector on Supabase, Redis on Upstash, and a Manifest V3 Chrome extension.
Measurements are in [docs/perf/](docs/perf/README.md) and [backend/eval/results/](backend/eval/results/).

### Recommendations and search

- Bookmarks are split into overlapping passages (about 200 words) that are embedded and stored with the embedding
  model that produced them; a bookmark is ranked by its best passage. On BEIR SciFact (300 queries) nDCG@10 is
  0.718 against 0.652 for a BM25 baseline (published: 0.665). On a synthetic stress test that buries each relevant
  abstract among 8 unrelated ones, passages score 0.504 where one vector per document scores 0.016, and BM25 scores
  0.5035, so passages remove the single-vector collapse but do not beat BM25 there. On the standard corpus passages
  add only +0.005 over one vector per document (0.718 against 0.713).
- One Gemini (or OpenAI-compatible) call per bookmark produces a content profile, which is embedded as its own
  searchable row.
- The recommendation engine ranks with embeddings, MMR and an optional cross-encoder only; the earlier rule-based
  stack was removed (ADR-007).
- Results the cross-encoder does not tie to the project or task are marked `weak_match` and folded behind
  "Show N weaker matches". Order is unchanged; `RECOMMENDATION_CONFIDENCE_ENABLED=false` turns it off.
- "General" searches each of the technology interests saved on the profile on its own and interleaves the lists,
  judging every result against its own interest (one blended query matched none of the topics well: 6 of 10
  results strong against 9 of 10 per interest on a real library). "Surprise Me" searches one interest at random.
  With no interests saved a generic sentence is used.
- Feedback (helpful, not relevant, clicked) is stored with the project it was judged for, and can be exported as a
  BEIR-format evaluation set. One current rating is kept per user, bookmark and project, enforced by a unique
  index (migration 0019): rating again replaces it.

### Performance

- Semantic search: p50 3026 to 1661 ms (-45%) and p95 -47% on the live Space (1663 / 1962 ms again on the deployed
  build, `docs/perf/` run 8); SQL statements per search 7 to 1 (the connection ping, which came on top, now runs only on idle connections). HNSW settings are database/role defaults (migrations 0015-0018), related details are joined into the
  passage query, and pooled connections are pinged only after sitting idle.
- Opt-in `X-Server-Timing: 1` header (total, embedding, database, statement count) and `scripts/bench_live.py`.
- Redis use fits the free Upstash plan: no RQ scheduler, one `MGET` per reconciler pass, 30-minute worker
  registration. An idle 10-minute sample read 2 commands.

### Ingestion

- Page text is recovered without a browser on the server: extension capture, official site APIs, HTTP fetch, a
  remote reader, then the Wayback Machine. Private addresses are refused and a robots.txt disallow stops every tier.
- A reconciler re-queues stuck fetches, embeddings and analyses with backoff.
- A processing job always fetches the bookmark's stored URL and refuses a bookmark that is not the job's user's.
- LinkedIn posts a user saves (shared from the phone to the PWA, or a pasted link) are read by a LinkedIn adapter:
  one plain request for the post's public page, reading its structured data (text, topic title, author, date; not the
  replies). Unicode "bold" letters (`𝐆𝐢𝐭𝐇𝐮𝐛`) are turned into ordinary letters so search and the embedding read them as
  words. This is a deliberate, documented exception to the robots.txt rule, on by default and switchable with
  `LINKEDIN_PUBLIC_FETCH_ENABLED=false`. It has been checked from the hosted Space's own address.
- The extension (1.1.2) captures a post the page publishes as structured data as that post alone, without the replies
  and interface, and saves it under its own topic instead of the tab's "Post | LinkedIn" unless the title was edited.
- A bookmark whose page could not be read says why under its title (a site that forbids automated reading, or a
  failed read) and what to do instead (save it with the extension while viewing it, or paste the text into the
  notes). `GET /api/bookmarks` returns `scrape_status` for this.

### Security and operations

- Dependencies are hash-locked; the container runs as an unprivileged user.
- Request bodies over the limit are refused with 413; performance metrics are scoped to the caller.
- Database-writing evaluation scripts refuse any target except a throwaway local Postgres.
- Runbooks for deployment, backups and restore, the Redis budget, and a database region move
  ([docs/](docs/README.md)).
- The nightly encrypted database backup and the weekly restore drill both run end to end and pass (the drill restores
  the newest backup into a scratch Postgres and checks the schema revision and the core tables). Getting there fixed
  a missing passphrase secret, a verify step that broke gpg's pipe, and a restore that lacked the `pg_trgm` extension.

### Interface

- The dashboard counts bookmarks whose page could not be read ("Couldn't read"), so the pipeline stages add up to the
  total, and no longer shows +100% on both the total and weekly cards.
- Form labels are tied to their inputs; server messages are shown for errors the user can act on.
- The thumbs up and down on a recommendation show the saved rating and say if saving failed, and ignore clicks
  while a rating is being sent.
- Profile page: "Member Since" is fetched from the full profile when the page opens (the sign-in response does not
  carry it). The form saves username and interests with one `PUT /api/profile`, which treats your own username as
  available and checks usernames case-insensitively; the live username check no longer reports your own name, or a
  check that failed, as taken, and says when a name really is taken.
- Phone layout, found by opening every page at 375px: the sidebar's desktop margin no longer applies on phones (every
  signed-in page had been squeezed into a ~100px column), the navigation drawer starts closed, page headers stay a
  row, stat tiles are two columns, the project page fits, and actions that appear on hover also show on touch screens.
  Desktop layout is unchanged.
- Gradient buttons now have their background: a leftover Tailwind 3 copy of the gradient classes had overridden
  Tailwind 4's. The secondary button (Cancel) is a quiet outline instead of a copy of the primary one.
- PWA: real PNG icons (192, 512, maskable, apple-touch), so Android installs the app and lists it in the share sheet;
  the service worker is served uncached (a later header rule had made it immutable for a year); shared links are not
  stored in its cache.
- Sharing to the PWA: a share opened while signed out keeps its title and text through the login (and a Google
  sign-in returns to it instead of the dashboard); the title that came with a share is not replaced by the server's
  "Untitled".

### Removed

- The earlier recommendation stack (domain model, strategy pipeline, shadow-mode rollout, ADR-001 to 006),
  unused modules, one-off scripts and 22 unused dependency pins.
- The `feedback` table and its `/api/feedback` endpoint, which nothing called and production never filled
  (`user_feedback` replaced them), and `saved_content.published_at`, which no code ever wrote (migration 0019).
  The account export no longer has a `feedback` key; `recommendation_feedback` is unchanged.

### Known limitations

- The database (Supabase, Singapore) is in a different region from the backend. Each statement costs about
  215 ms, and about 900 ms of a semantic search is still unexplained. A move is documented in
  [docs/REGION_MOVE.md](docs/REGION_MOVE.md) and deferred.
- Pages that need a login or a browser may come back with little or no text; they show as "Couldn't read".
- Single container on free tiers; horizontal scaling is designed for (stateless web workers, queues) but not tested.
- Feedback is recorded but does not change ranking.
- The LinkedIn exception above goes against LinkedIn's terms and robots.txt, so it is a risk the operator accepts;
  LinkedIn may refuse the hosted Space's address at any time, and the post then shows as "couldn't read".
- iOS does not support the Web Share Target, so a share from an iPhone cannot open the installed app.
