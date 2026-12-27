# Deployment

How Fuze is deployed today, how a change reaches production, and what a new backend host needs.
Day-to-day operations (backups, restore drill, migrations, secrets rotation, Redis budget) are in
[OPERATIONS.md](OPERATIONS.md); the self-hosted alternative is in [`deploy/`](../deploy/README.md).

## What runs where

| Part | Where | Notes |
|---|---|---|
| Web app | Vercel, `https://itsfuze.vercel.app` | Built from `frontend/` (`vercel.json`): Vite build, SPA rewrite, security headers and CSP |
| API and workers | Hugging Face Space `Ujjwaljain16/fuze-backend` (Docker, free `cpu-basic`) | One container: gunicorn and the RQ workers under supervisord, port 7860 |
| Database | Supabase Postgres with `pgvector` | Referenced by `DATABASE_URL`; schema managed by Alembic |
| Queue and cache | Upstash Redis | Referenced by `REDIS_URL` (`rediss://`) |
| Browser extension | `BookmarkExtension` (separate repository, pinned commit) | The web app serves the packed zip at `frontend/public/extension/fuze-web-clipper.zip` |

## How a change reaches production

1. **Push to `main`.** Backend CI runs (tests on SQLite and on Postgres, migrations and drift check, `ruff`,
   `mypy`, `pip-audit`). Frontend CI, the CSS check and the Docker build run on their own paths.
2. **Backend:** when Backend CI succeeds on a push to `main`, `.github/workflows/sync-to-hf-space.yml`
   copies `backend/` and the root runtime files (`Dockerfile`, `requirements*.txt`/`.lock`, `start.sh`,
   `supervisord.conf`, `gunicorn.conf.py`, `alembic.ini`) into the Space's repository and pushes. Hugging Face
   rebuilds the image. The job then polls `/health/readiness` for up to 15 minutes and fails unless the Space
   reports ready on the current schema.
3. **Frontend:** Vercel builds and deploys `main` on its own; pull requests get preview deployments.
4. **Extension zip:** `scripts/build_extension_zip.py` rebuilds it from the pinned `BookmarkExtension`
   commit; Extension CI checks that the committed zip matches (`--check`).
5. **Migrations** run when the container starts (`start.sh`: `alembic upgrade head`). If one fails the
   container refuses to start and the schema stays at the last good revision.

## The backend container

`Dockerfile` builds one image (Python 3.11, CPU-only torch, the embedding and cross-encoder models baked in,
non-root user). `start.sh` runs the migrations, then supervisord starts:

| Process | Command |
|---|---|
| Web | `gunicorn backend.wsgi:app -c /app/gunicorn.conf.py`: 2 gevent workers, 60 s timeout, bound to `$PORT` (7860) |
| Workers | `python backend/worker.py --queue default` and `--queue high` (RQ) |
| Page worker | `python backend/page_worker.py`: fetches and indexes saved pages, which wait in Postgres |

Health: `/health/liveness` (the Docker healthcheck), `/health/readiness` (503 names what is not ready:
database, schema or Redis; the deploy job waits on it) and `/api/health`. `/api/health/queue`,
`/api/health/detailed` and `/metrics` return 404 unless their tokens are set (below).

Locally, `python backend/wsgi.py` serves the same app on port 5000 (`PORT` overrides it); see
[TESTING.md](TESTING.md) for running the suites. A local `.env` normally points at production services, so
override `DATABASE_URL` and `REDIS_URL` before starting anything.

## Environment variables

`.env.example` lists every backend variable with comments; `frontend/.env.example` has the one frontend
variable. On Hugging Face, put credentials (`DATABASE_URL`, `REDIS_URL`, `SECRET_KEY`, `JWT_SECRET_KEY`,
`API_KEY_ENCRYPTION_KEY`, `GEMINI_API_KEY`, `LLM_API_KEY`, tokens) in the Space's **Secrets**, not
Variables: variables are visible on a public Space, and a name cannot be both.

**Required**

| Variable | Notes |
|---|---|
| `DATABASE_URL` | `postgresql://…`; the `pgvector` and `pg_trgm` extensions must be available |
| `REDIS_URL` | `rediss://default:<password>@<host>:6379` for Upstash (note the double `s`) |
| `SECRET_KEY`, `JWT_SECRET_KEY` | 16+ random characters each (`python -c "import secrets; print(secrets.token_urlsafe(32))"`). In production the app refuses to start with a missing, short or default key. Moving hosts: reuse the old values, or every session ends |

`APP_ENV` selects the environment and defaults to production when unset, so a forgotten variable makes the app
stricter, not looser.

Users' saved Gemini keys are encrypted with `API_KEY_ENCRYPTION_KEY` if it is set, otherwise with a key derived
from `SECRET_KEY`. Setting it lets `SECRET_KEY` be rotated without losing them
(`backend/scripts/reencrypt_api_keys.py` moves stored keys over). Moving hosts: reuse whichever of the two is in
use, or saved keys can no longer be decrypted.

**AI**

| Variable | Notes |
|---|---|
| `GEMINI_API_KEY`, `SYSTEM_GEMINI_DAILY_LIMIT_PER_USER` | The server's Gemini key, shared by users without their own up to the daily limit each; also the fallback when the provider below fails |
| `LLM_PROVIDER=openai_compat`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Route every LLM call through an OpenAI-compatible provider instead; see [OPERATIONS.md](OPERATIONS.md#llm-provider-gemini-or-openai-compatible) |

**Optional**

| Variable | Notes |
|---|---|
| `CORS_ORIGINS` | Extra frontend origins, exact (no wildcards). `https://itsfuze.vercel.app` and this project's Vercel previews are always allowed; `localhost` is refused in production |
| `METRICS_AUTH_TOKEN` | Enables `/metrics` for a Bearer token |
| `INTERNAL_HEALTH_TOKEN` | Enables `/api/health/queue` and `/api/health/detailed` (`X-Internal-Token`) |
| `SENTRY_DSN` | Error tracking; see [OPERATIONS.md](OPERATIONS.md#error-tracking-sentry) |
| `LINKEDIN_PUBLIC_FETCH_ENABLED` | `false` turns off reading public LinkedIn posts ([CONTENT_ACQUISITION.md](CONTENT_ACQUISITION.md)) |
| `INSTAGRAM_PUBLIC_FETCH_ENABLED` | `false` turns off reading public Instagram Reels and posts ([CONTENT_ACQUISITION.md](CONTENT_ACQUISITION.md)) |
| `INSTAGRAM_OWN_WORKER` | `true` leaves Instagram and `huggingface.co` pages to a worker on another host, because a Hugging Face Space can't reach them ([deploy/README.md](../deploy/README.md#instagram-worker-on-its-own-host)). Set it only once that worker runs |

**Frontend (Vercel):** `VITE_API_URL`, the API's origin (for example `https://ujjwaljain16-fuze-backend.hf.space`).
It is read at build time, so redeploy after changing it, and make sure that origin is allowed by the CSP's
`connect-src` in `frontend/vercel.json`. Signed-in requests go through the app's own domain instead (the `/api`
rewrite in the same file), which saves the browser's CORS preflight. Its destination must be the same API.
Sign-in, requests without a valid token and the live event stream call the API directly, because the API counts
visitors by IP address there or keeps the connection open.

GitHub Actions secrets (`HF_TOKEN`, the backup passphrase and database URL, keep-alive URLs) are listed in
[OPERATIONS.md](OPERATIONS.md#repository-secrets-and-variables).

## Setting up a new backend host

- **Hugging Face:** creating a *new* Docker Space on the free `cpu-basic` hardware has required a PRO
  subscription (a `402 Payment Required` when this was last tried); the existing Space keeps running. To
  recreate one: create a Docker Space, add the Secrets above, point the sync workflow at it (Space id in
  `sync-to-hf-space.yml`, token in `HF_TOKEN`) and push to `main`.
- **Self-hosted (free VM):** [`deploy/`](../deploy/README.md) runs the same image with Docker Compose behind
  Caddy for HTTPS. Its README covers the VM, the hostname, the frontend and the extension's API URL.
- **Then:** set `VITE_API_URL` on Vercel and redeploy the frontend, add the new origin to the CSP
  `connect-src`, point the `/api` rewrite at it (both in `frontend/vercel.json`), and check `/health/readiness`.
- Browser-based page fetching was removed to fit Hugging Face; [RE_ENABLE_ON_NEW_HOST.md](RE_ENABLE_ON_NEW_HOST.md)
  lists what to restore on a host that allows it. A database region move is in [REGION_MOVE.md](REGION_MOVE.md).

## Hugging Face specifics

- **CORS is answered by the platform.** Preflight (`OPTIONS`) requests never reach the app: Hugging Face's proxy
  answers them, echoing any origin and without `Access-Control-Allow-Credentials`. Two consequences: CORS is not an
  access control on this host (the API authenticates with bearer tokens, so this exposes no user data), and a
  browser request that sends credentials and needs a preflight is blocked. The web app therefore sends no
  credentials on requests that need a preflight, the token refresh included (the live event stream is a plain
  `GET` with no preflight). On the self-hosted setup the app's own allowlist
  (`backend/utils/cors_utils.py`) applies as written.
- The uptime workflow pings the Space every 30 minutes, which also keeps the free hardware from going to sleep.
- Logs: the Space's **Logs** tab, or `GET https://huggingface.co/api/spaces/<id>/logs/run` with an HF token.

## Troubleshooting

| Symptom | Check |
|---|---|
| Container exits with `FATAL: database migration failed; refusing to start.` | The migration error just above it in the log; the schema stays at the last good revision |
| `Refusing to start in production with unsafe secrets` | `SECRET_KEY` / `JWT_SECRET_KEY` are set, 16+ characters and not a default (or set `APP_ENV=development` locally) |
| Deploy job fails "did not report ready with the current schema" | `/health/readiness`: a 503 says whether the database, the schema or Redis is the problem; then the Space's build and run logs |
| Requests time out or pages load slowly | `/health/readiness`; don't raise gunicorn's 60 s timeout (each query has a 15 s `statement_timeout`); long work belongs in RQ jobs |
| `DATABASE_URL` errors (`could not parse`, connection refused) | URI format `postgresql://user:pass@host:port/db`, special characters in the password URL-encoded, `pgvector` enabled |
| Redis connection failed | `REDIS_URL` starts with `rediss://` for Upstash |
| CORS errors in the browser | On Hugging Face, see above; elsewhere, add the exact frontend origin to `CORS_ORIGINS` |
| AI features fail with "out of credit" or quota messages | [OPERATIONS.md](OPERATIONS.md#llm-provider-gemini-or-openai-compatible): provider credit, or the Gemini key's quota |
