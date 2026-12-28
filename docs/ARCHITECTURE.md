# System Architecture

How Fuze, an intelligent content manager, is put together: what runs, where the data lives, and how a request
or a saved bookmark flows through it.

> [!NOTE]
> **Hosting:** the reference deployment runs the backend on a Hugging Face Space (Docker SDK, free
> `cpu-basic`) with Supabase (Postgres + pgvector) and Upstash (Redis). [`deploy/`](../deploy/README.md)
> holds a self-hosted fallback (Caddy + Docker Compose). The image contains no browser-automation
> tooling (Hugging Face's content policy): our own fetch is plain HTTP, and pages that need a browser
> go to a remote reader service or the Wayback Machine ([`CONTENT_ACQUISITION.md`](CONTENT_ACQUISITION.md)).
> See the root [`README.md`](../README.md).

## Contents

1. [Overview](#overview)
2. [Database](#database)
3. [Caching](#caching)
4. [Statelessness and data isolation](#statelessness-and-data-isolation)
5. [Background processing](#background-processing)
6. [ML/AI](#mlai)
7. [API](#api)
8. [Frontend](#frontend)
9. [Deployment](#deployment)
10. [Scaling beyond one container](#scaling-beyond-one-container)

---

## Overview

Principles:

1. **User isolation.** Every query is scoped to the authenticated user.
2. **Stateless web workers.** No sessions and no per-worker copies of user data; state lives in Redis and
   Postgres.
3. **Shared caching.** Redis holds per-user caches; per-process caches hold only the embedding model, feature
   flags and users' API keys, still encrypted (decrypted on each use).
4. **Background processing.** Fetching, embedding and analysing saved pages run in RQ jobs, so saving never waits
   for them. Work the user asks to see right away still runs in the request, for example:
   - the save form's page preview (`POST /api/bookmarks/extract-url`) fetches the page;
   - searches, Ask and uncached recommendations embed the query; recommendations then score their picks with the
     cross-encoder (the weak-match check, on by default);
   - Ask, the AI task breakdown (`POST /api/tasks/ai-breakdown`), "Explain how this fits"
     (`POST /api/recommendations/generate-context`) and the API key test (`POST /api/user/api-key/test`) call the
     LLM.
5. **Bounded resources.** Pooled database connections, per-user and per-IP rate limits, fail-fast timeouts.
6. **Graceful degradation.** Redis is optional on the request path; failed work is retried or re-enqueued by a
   reconciler.

```mermaid
graph TB
    subgraph "Clients"
        WebApp[Web app<br/>React + Vite on Vercel]
        Extension[Chrome extension<br/>Manifest V3]
    end

    Platform[Hugging Face Space<br/>routing and TLS]

    subgraph "One container, run by supervisord"
        Web[Gunicorn<br/>2 gevent workers]
        RQ[RQ workers<br/>default and high queues]
    end

    Redis[(Redis<br/>Upstash)]
    PG[(Postgres + pgvector<br/>Supabase)]
    Gemini[Google Gemini<br/>or an OpenAI-compatible LLM]
    Web_[Web content<br/>HTTP fetch, reader service, Wayback]

    WebApp --> Platform
    Extension --> Platform
    Platform --> Web
    Web --> Redis
    Web --> PG
    Web -->|enqueue| Redis
    Redis -->|jobs| RQ
    RQ --> PG
    RQ --> Gemini
    RQ --> Web_
```

There is no custom load balancer (the platform routes), one Postgres database without replicas, and one Redis.

---

## Database

### Schema

```mermaid
erDiagram
    USERS ||--o{ SAVED_CONTENT : owns
    USERS ||--o{ PROJECTS : owns
    USERS ||--o{ USER_FEEDBACK : gives
    PROJECTS ||--o{ TASKS : has
    TASKS ||--o{ SUBTASKS : has
    SAVED_CONTENT ||--o| CONTENT_ANALYSIS : has
    SAVED_CONTENT ||--o{ CONTENT_CHUNKS : has
    SAVED_CONTENT ||--o{ USER_FEEDBACK : receives
    PROJECTS ||--o{ USER_FEEDBACK : "judged for"

    USERS {
        int id PK
        string username UK
        string email UK
        string password_hash
        json user_metadata
    }
    SAVED_CONTENT {
        int id PK
        int user_id FK
        text url
        string title
        text extracted_text
        vector embedding
        int quality_score
        string scrape_status
        string embedding_status
        string analysis_status
        datetime saved_at
    }
    CONTENT_CHUNKS {
        bigint id PK
        int content_id FK
        int user_id
        string kind "passage or profile"
        text text
        vector embedding
        string embedding_model
    }
    CONTENT_ANALYSIS {
        int id PK
        int content_id FK
        json analysis_data
        string content_type
        string difficulty_level
    }
    PROJECTS {
        int id PK
        int user_id FK
        string title
        text description
        text technologies
    }
    USER_FEEDBACK {
        int id PK
        int user_id FK
        int content_id FK
        int project_id FK
        string feedback_type
        json context_data
    }
```

Other tables: `tasks`, `subtasks`, `bookmark_metadata`, `bookmark_events`, `token_families`. Alembic
(`backend/alembic/versions/`) is the only source of schema; `start.sh` runs `alembic upgrade head` before
anything serves traffic and refuses to start if it fails.

### Indexes

Defined in the models and migrations; the ones that matter most:

- **User scoping:** `saved_content (user_id, saved_at)`, `(user_id, quality_score)`; `projects (user_id, created_at)`;
  `tasks (project_id, created_at)`; `content_chunks (user_id, embedding_model)`; unique `(user_id, url)` on
  `saved_content`.
- **Vectors and text have no index of their own** (migration `0020`). Every search is for one user, so it reads that
  user's rows through the indexes above and sorts them, which is exact. On a copy of real content for 20 users (5,080
  bookmarks, 37,160 passages), the HNSW index returned 94% of the true top 10. Without it, and with passage vectors
  stored as `halfvec`, the passages table went from 183 MB to 77 MB. One user holding all 37,160 passages would wait
  about 65 ms for the vector query. Revisit this if one user's library grows far beyond that.
- **Case-insensitive lookup:** `lower(username)` and `lower(email)` on `users`.

### Connection pooling

One SQLAlchemy engine per process, configured by `utils/unified_config.py` (the `DB_*` variables in
`.env.example`):

| Setting | Web workers | RQ workers |
|---|---|---|
| `pool_size` | 3 (`DB_POOL_SIZE`) | 2 (`DB_WORKER_POOL_SIZE`) |
| `max_overflow` | 2 (`DB_MAX_OVERFLOW`) | 1 (`DB_WORKER_MAX_OVERFLOW`) |

Also: `pool_recycle` 3600 s, `pool_timeout` 20 s, connect timeout 5 s, `statement_timeout` 15 s (set per
connection, so it works through Supabase's pooler), `sslmode=require` in production, and a ping only after a
connection has been idle (`DB_PING_IDLE_SECONDS`, default 15; `utils/db_pool.py`). All processes share the
pooler's connection limit; see the budget in [OPERATIONS.md](OPERATIONS.md).

---

## Caching

```mermaid
graph LR
    Request[API request] --> Redis{Redis}
    Redis -->|hit| Response[Response]
    Redis -->|miss, or Redis down| PG[(Postgres)]
    PG --> Store[Store in Redis] --> Response
```

- **In process:** the embedding model instance (a singleton), feature flags (5 s TTL) and users' API keys, kept
  encrypted and decrypted on each use (`_own_key` in `services/multi_user_api_manager.py`). User data is never
  cached per worker.
- **Redis** (`utils/redis_utils.py`, `RedisCache`). Every per-user key is built in `core/cache_keys.py`, so
  readers and invalidators cannot drift apart:
  - per-user pages: `profile:{id}`, `dashboard:v1:summary:{id}` (30 s), `dashboard:stats:{id}`,
    `bookmarks:{id}:{page}:{per_page}:{search}:{category}` (5 min, 1 min for a search), `bookmarks:{id}:list`,
    `projects:{id}:{page}:{per_page}:{include_tasks}`;
  - recommendation results (10 min), keyed by a per-user content version that changes on every save, edit and
    delete, so stale results are never served;
  - embeddings, keyed by a hash of model and text, 24 h TTL;
  - Gemini analysis results, `content_analysis:{content_id}`.
- Redis is optional on the request path: 2 s socket timeouts, no `PING` per operation, and at most one
  reconnect attempt every 5 s while it is down.
- **Invalidation** (`services/cache_invalidation_service.py`) uses the same key builders and wildcard patterns.
  Web requests invalidate on a background thread; RQ jobs invalidate inline, because work horses exit with
  `os._exit()` and would kill the thread first. `DELETE /api/bookmarks/all` clears synchronously.

Measured effects of caching and of the other latency work are in [OPTIMIZATIONS.md](OPTIMIZATIONS.md).

---

## Statelessness and data isolation

Authentication is a JWT (Flask-JWT-Extended); there are no server-side sessions, so any worker can serve any
request. Isolation has three layers:

1. **Application.** Every route checks ownership against the `user_id` taken from the verified token, never
   from the request body. List, search and recommendation queries filter on it in SQL. Some single-item routes
   (deleting a bookmark, projects, tasks) load the row by id and then compare its owner (a task through its
   project), answering 404 either way so another user's ids are not confirmed.
   Two background steps read another user's rows on purpose. When a page's text is identical, its passage vectors are
   copied instead of computed (`hybrid_search._vectors_of_same_text`). When title, address and text are identical and
   neither owner wrote a note, so is the AI description (`content_profile.reuse_profile`). Both are results of input
   the second user already has, so nothing private crosses over.
2. **Database.** Foreign keys cascade on delete, `saved_content` is unique per `(user_id, url)`, and indexes lead
   with `user_id`. Vector queries are filtered by `user_id` in the same statement that ranks them.
3. **Row-level security.** Migration `0013` enables RLS on every table and removes `anon` and `authenticated`
   privileges, so Supabase's REST API exposes nothing; the backend connects as the table owner.

Per-user and per-IP rate limits use Flask-Limiter, counting in memory (`middleware/rate_limiting.py`).

---

## Background processing

```mermaid
graph LR
    Save[POST /api/bookmarks] --> DB[(Postgres)]
    Save -->|201| Client
    Save -->|enqueue| Q[RQ queues in Redis]
    Q --> Fetch[fetch + extract]
    Fetch --> Embed[embed + index chunks]
    Embed --> Analyze[Gemini content profile]
    Rec[Reconciler every 5 min] -.->|re-enqueue lost or deferred work| Q
```

- **RQ workers** (`backend/worker.py`, `services/task_queue.py`): one on `default`, one on `high`, supervised by
  `supervisord.conf` next to Gunicorn. Each loads the embedding model in the parent process before forking so
  work horses share it.
- **Saved pages** don't use Redis jobs. They wait in Postgres (`saved_content.queued_for` for a single save,
  `import_queued_at` for a bulk import) and `backend/page_worker.py` fetches and embeds them
  (`services/page_queue.py`). Single saves go first; imports take turns, one bookmark per waiting user. Postgres
  `NOTIFY` wakes the worker, and it also looks every 10 seconds. RQ takes a single save over when its fetch fails for
  a passing reason or the row can't be queued. Instagram, YouTube, Telegram and Hugging Face pages go to the RQ queue `instagram` when
  another host reads them. The reconciler takes over a bookmark the worker died on after 15 minutes, a single save
  nobody took after an hour, and an import nobody took after a day.
- **AI descriptions** wait in the same rows (`queued_for = 'describe'`) and a second thread of the page worker writes
  them, so a slow Gemini does not hold up the pages. A single save's description is queued as soon as it is
  indexed; an import's come from the reconciler at the user's daily pace.
- **Jobs.** `enqueue_unique()` uses one job id per bookmark and stage, so re-enqueueing is safe. Fetch jobs
  (`default`, for the pages RQ takes over) retry twice (after 1 min, then 5 min); their embedding jobs and
  login-triggered cache warming run on `high`. Project intent jobs
  retry three times. Job timeout is 10 minutes (cache warming 30 s). Enqueueing never raises: if Redis is down
  the bookmark stays `PENDING` and the reconciler enqueues it later. Web enqueues use a 5 s socket timeout.
- **Pipeline stages** are recorded on the row (`scrape_status`, `embedding_status`, `analysis_status`).
  `process_bookmark_content_task` fetches through the acquisition engine
  ([CONTENT_ACQUISITION.md](CONTENT_ACQUISITION.md)). A failed or blocked fetch keeps the user's title and
  notes and is stored as `FAILED_FETCH`, `BLOCKED` or `DISALLOWED`, never as content; transient failures raise so
  RQ retries them. `generate_embedding_task` stores the document embedding, indexes passage chunks, and queues
  the Gemini analysis (the user's own key, or the shared system key up to `SYSTEM_GEMINI_DAILY_LIMIT_PER_USER` uses a
  day).
- **Reconciler** (`services/pipeline_reconciler.py`): a thread in the `default` worker, one pass every 5 minutes
  under a Redis lock. It re-enqueues fetches stuck in `PENDING` for 15+ minutes, retries `FAILED_FETCH` after
  1 h, 6 h and 24 h, re-enqueues bookmarks fetched but never embedded, and moves due retries back onto their
  queues. There is no RQ scheduler; this keeps idle Redis traffic low (see OPERATIONS.md, Redis command budget).
- **Bulk import** (`blueprints/bookmarks.py`): at most 5000 items per request; progress is kept in Redis
  (`import_progress:{user_id}`) and pushed over Server-Sent Events (`blueprints/events.py`).
- supervisord gives a running job up to 630 s to finish on shutdown.

---

## ML/AI

### Embeddings

- Model: `BAAI/bge-small-en-v1.5`, 384 dimensions; queries use the model's query instruction (`embed_query`).
- One model instance per process, loaded lazily on first use; RQ parents preload it.
- No silent fallback: if the model cannot load, `EmbeddingUnavailable` is raised (embedding jobs fail and retry,
  search returns 503), and an encode error raises instead of storing a zero vector. Hash vectors exist only as the
  explicit `DISABLE_EMBEDDINGS` opt-in for local work.
- Every stored vector records its model; retrieval compares only vectors from the active model.

### Recommendations and search

Recommendations come from the intent x content engine (`backend/ml/intent_engine/`); search uses the same
passage retrieval. How it works, how it is evaluated and what it scored: [RECOMMENDATIONS.md](RECOMMENDATIONS.md),
[ADR-007](adr/ADR-007-intent-engine.md).

```mermaid
graph LR
    subgraph Write
        Text[Extracted text] --> Chunks[Overlapping passages] --> PEmb[Passage embeddings]
        Text --> Profile[Gemini content profile] --> ProfEmb[Profile embedding]
        PEmb --> CC[(content_chunks)]
        ProfEmb --> CC
    end
    subgraph Read
        Ctx[Query or project/task/subtask] --> Intent[Intent text + cached Gemini statement]
        Intent --> Vec[Query vectors] --> ANN[Nearest chunks per user]
        CC --> ANN --> Rerank[Cross-encoder, optional] --> MMR[MMR diversity] --> Out[Results + matched passage]
    end
```

---

## API

Flask blueprints, all behind JWT validation, input validation and rate limiting:

| Blueprint | Prefix |
|---|---|
| auth, account, user_api_key | `/api/auth`, `/api/account`, `/api/user` |
| bookmarks | `/api/bookmarks` |
| projects, tasks | `/api/projects`, `/api/tasks` |
| recommendations, feedback | `/api/recommendations` |
| search, ask | `/api/search`, `/api/ask` |
| dashboard, profile, events (SSE) | `/api/dashboard`, `/api`, `/api` |

Health: `/health/liveness` (no dependencies; the Docker `HEALTHCHECK`), `/health/readiness` (503 unless the
database, Redis and a schema at this build's Alembic head are ready), and `/api/health` (public up/down only).
Endpoint details: [API_ARCHITECTURE.md](API_ARCHITECTURE.md).

```mermaid
sequenceDiagram
    participant C as Client
    participant W as Flask worker
    participant R as Redis
    participant D as Postgres
    participant Q as RQ

    C->>W: HTTP request + JWT
    W->>W: validate JWT, rate limit
    alt rate limit exceeded
        W-->>C: 429
    else
        W->>R: cache lookup
        alt hit
            R-->>W: cached data
        else miss
            W->>D: query (scoped to user)
            D-->>W: rows
            W->>R: store
            W->>Q: enqueue background work, if any
        end
        W-->>C: response
    end
```

---

## Frontend

React 19 with Vite, Tailwind CSS and React Router (`frontend/src`).

- **State:** React context (`AuthContext`, `ToastContext`, `SidebarContext`) and local component state; no Redux.
- **Pages:** Landing, Login, OAuthCallback, Dashboard, Bookmarks, SaveContent, ShareHandler, Projects,
  ProjectDetail, Recommendations, Ask, Profile, ExtensionDownload (`src/pages`).
- **API client:** `src/services/api.js` (axios). Access and refresh tokens are kept in `localStorage`; concurrent
  401s share one refresh request. `src/services/realtime.js` consumes the SSE stream for import progress.
- **Build:** most pages are loaded with `React.lazy`; Vite splits vendor and page chunks
  (`frontend/vite.config.js`).
- **PWA:** service worker and web app manifest with a share target ([PWA.md](PWA.md)).
- The Chrome extension (`BookmarkExtension/`, Manifest V3) saves bookmarks through the same API.

---

## Deployment

Hugging Face Space, one Docker container started by `start.sh`: migrate (exit on failure), then `supervisord`
runs:

- **Gunicorn** (`gunicorn.conf.py`): 2 workers, `worker_class = "gevent"`, 1000 connections per worker,
  `timeout = 60`, `graceful_timeout = 30`, `preload_app = False` (each worker opens its own DB and Redis
  connections after fork). `post_fork` calls `psycogreen.patch_psycopg()` so Postgres waits yield, and sets one
  torch thread per worker; CPU-bound work (query embedding, bcrypt) runs on gevent's thread pool
  (`utils/cooperative.py`).
- **RQ workers** for the `default` and `high` queues, and the **page worker**. The `instagram` queue's worker runs on
  another host.

The Space deploys only after Backend CI passes on that commit. The frontend is deployed on Vercel. Backups,
rollback, secrets, keep-alives and the database connection budget are in [OPERATIONS.md](OPERATIONS.md);
platform steps are in [DEPLOYMENT.md](DEPLOYMENT.md).

---

## Scaling beyond one container

Not implemented; the design leaves room for it:

- **More web capacity:** workers are stateless, so more containers behind a load balancer need no code change.
  Each process adds to the pooler's connection count, so lower the pool settings accordingly.
- **RQ workers** can run in separate containers against the same Redis.
- **Reads:** a single Postgres serves reads and writes today; read replicas would need read/write routing in the
  data layer, which does not exist.
- **Latency:** the largest measured cost was the round trip between the Space and the database region, until the
  database moved next to the backend on 2026-12-26 ([perf/README.md](perf/README.md),
  [REGION_MOVE.md](REGION_MOVE.md)). Embedding the query on the Space's shared CPU is now the larger part of a
  search.
