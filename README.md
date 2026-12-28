<div align="center">

<img src="frontend/public/icons/icon.svg" alt="Fuze" width="96" height="96" />

### A personal knowledge base for everything you save.

Save pages, Instagram Reels and YouTube videos, search them by meaning,
ask questions with source citations, and rediscover useful resources
while working on projects.

[![Backend CI](https://github.com/Ujjwaljain16/Fuze/actions/workflows/backend-ci.yml/badge.svg)](https://github.com/Ujjwaljain16/Fuze/actions/workflows/backend-ci.yml)
[![Frontend CI](https://github.com/Ujjwaljain16/Fuze/actions/workflows/frontend-ci.yml/badge.svg)](https://github.com/Ujjwaljain16/Fuze/actions/workflows/frontend-ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![React](https://img.shields.io/badge/React-19-20232A?logo=react&logoColor=61DAFB)](https://react.dev/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)](https://github.com/pgvector/pgvector)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[Preview](#preview) · [Features](#features) · [Architecture](#architecture) · [Benchmarks](#benchmarks) · [Quickstart](#quickstart) · [Documentation](#documentation)

</div>

---

## Overview

You save an article about database indexing. Three months later, you're
debugging a slow query and can't remember the article's title, author,
or where you found it.

Fuze lets you search for *"how to speed up database queries"* and find
the relevant passage inside that article. You can also ask a question
across your bookmarks or discover saved resources related to the task
you're working on.

Fuze combines semantic retrieval, retrieval-augmented generation (RAG),
and project-aware recommendations into a personal knowledge management
platform.

## Preview

![Searching bookmarks by meaning, with the matching sentences marked](docs/screenshots/search.png)

Search by meaning: the sentences of each result that share words with the query are marked.

| Ask your bookmarks | Dashboard |
|---|---|
| ![Ask: an answer written from saved pages, with numbered sources](docs/screenshots/ask.png) | ![Dashboard with library figures, processing status and recent items](docs/screenshots/dashboard.png) |
| Answers come only from pages you saved, with a source for each claim. | What you saved, what is still being read, and your projects. |

<details>
<summary><strong>More screenshots</strong></summary>

### Project workspace

![A project with its tasks and subtasks](docs/screenshots/project.png)

### Dark theme

![Bookmark search in the dark theme](docs/screenshots/search-dark.png)

### Landing page

![Landing page](docs/screenshots/landing.png)

</details>

## Engineering highlights

| Area | Measured result |
|---|---|
| Semantic retrieval | **0.718 nDCG@10** on BEIR SciFact across 300 queries |
| BM25 baseline | 0.652 nDCG@10 on the same benchmark |
| Long-document retrieval | **0.016 → 0.504 nDCG@10** using passage-level indexing (synthetic stress test; BM25 scores 0.5035) |
| Semantic search latency | **3,026 → 704 ms (−77%)** median on the reference deployment; server time 1,358 → 58 ms |
| SQL statements per semantic search | **7 → 1** (and the connection ping now runs only on idle connections) |
| Embedding model | 384-dimensional vectors using BGE-small-en-v1.5 |

[Retrieval benchmarks](#benchmarks) ·
[Evaluation artifacts](backend/eval/results/) ·
[Performance measurements](docs/perf/)

## Features

### Save content from anywhere

- Save webpages using the Chrome extension.
- Save public Instagram Reels and find them by what is said and shown in them, also in English when the speech is not.
- Save YouTube videos with their transcript (from the extension) or timed notes on the whole video.
- Import existing Chrome bookmarks.
- Capture supported LinkedIn posts and articles.
- Install Fuze as a Progressive Web App.
- Share content from supported mobile devices.
- Extract and process page content asynchronously.

### Search by meaning

Find saved resources even when you cannot remember their original wording.

- Search by meaning (passage-level embeddings) or by keyword (full-text search with stemmed word matching over
  titles, notes and page text, plus substrings of titles, notes and links), as two separate modes.
- Passage-level embeddings for long documents.
- Vector similarity search using PostgreSQL and pgvector.
- Relevant passage snippets alongside search results.

### Ask your bookmarks

Ask natural-language questions across your saved knowledge base.

Fuze retrieves relevant passages and generates an answer with numbered
citations linking back to the original bookmarks. When the retrieved
material is insufficient, it can decline to answer.

**Example questions**

> What techniques have I saved for reducing API latency?

> Which articles explain the trade-offs between SQL and NoSQL?

> What resources should I revisit before implementing authentication?

### Project-aware recommendations

Organize work into projects, tasks, and subtasks. Fuze uses the context
of your current task to retrieve relevant resources from your own library.

- Contextual recommendations based on task intent.
- Matching passages that explain why a resource was retrieved.
- Optional AI-generated explanations of how a resource can help.
- Result diversification to reduce repetitive suggestions.

### Automated content understanding

Saved pages are processed into structured content profiles containing:

- A concise summary.
- Key concepts and topics.
- Problems the resource addresses.
- What the resource teaches.
- Situations where the resource may be useful.

These profiles complement the original document passages during retrieval.

## Architecture

```mermaid
flowchart TB
    subgraph Clients
        A[React Web App]
        B[Chrome Extension]
        C[Progressive Web App]
    end

    subgraph Backend
        D[Flask API]
        E[Search and Retrieval]
        F[Recommendation Engine]
        G[Question Answering]
    end

    subgraph Processing
        H[Page Queue in PostgreSQL]
        I[Background Workers]
        J[Content Extraction]
        K[Passage Chunking]
        L[Embedding Model]
        M[Gemini Content Analysis]
    end

    subgraph Storage
        N[(PostgreSQL + pgvector)]
        O[(Redis Cache)]
    end

    A --> D
    B --> D
    C --> D

    D --> E
    D --> F
    D --> G
    D --> H
    D --> O
    D --> N

    H --> I
    I --> J
    J --> K
    J --> M
    K --> L

    L --> N
    M --> N

    E --> N
    F --> E
    G --> E
```

The API handles interactive requests while background workers process
saved content. PostgreSQL stores application data and vector embeddings,
and the queue of saved pages. Redis provides shared caching, live updates
and the queue for the remaining background jobs.

Web and worker processes share persistent state through PostgreSQL and
Redis, allowing them to run independently.

[Explore the system architecture](docs/ARCHITECTURE.md)

## How retrieval works

### 1. Content ingestion

When a user saves a URL, Fuze queues background jobs to fetch the page,
extract readable content, and prepare it for retrieval.

```mermaid
flowchart LR
    A[Saved URL] --> B[Content Extraction]
    B --> C[Overlapping Passages]
    B --> D[Content Profile]
    C --> E[Embeddings]
    D --> F[(PostgreSQL)]
    E --> G[(pgvector)]
```

Background processing keeps expensive extraction and embedding work
outside the initial bookmark request.

### 2. Passage-level indexing

A single embedding for an entire article can miss information beyond
the embedding model's input window.

Fuze splits documents into overlapping passages and indexes them
individually. This allows a relevant paragraph deep inside a long
document to match a query directly.

| Component | Implementation |
|---|---|
| Embedding model | BAAI/bge-small-en-v1.5 |
| Embedding dimensions | 384 |
| Vector storage | PostgreSQL + pgvector |
| Vector search | Exact, over one user's passages |
| Retrieval unit | Overlapping document passages |
| Result context | Best-matching passage |

### 3. Contextual recommendations

```mermaid
flowchart TD
    A[Project or Task] --> B[Intent Extraction]
    B --> C[Query Generation]
    C --> D[Vector Retrieval]
    D --> E[Candidate Ranking]
    E --> F[MMR Diversification]
    F --> G[Recommended Bookmarks]
    G --> H[Matching Passages]
```

The recommendation engine converts task context into retrieval queries
and searches the user's saved content.

Maximal Marginal Relevance (MMR) balances relevance and diversity so
that similar resources do not dominate the results.

[Read the recommendation engine design](docs/RECOMMENDATIONS.md)

### 4. Retrieval-augmented question answering

```mermaid
flowchart LR
    A[Question] --> B[Retrieve Passages]
    B --> C[Build Source Context]
    C --> D[Language Model]
    D --> E[Answer with Citations]
    D --> F[Insufficient Evidence]
```

Answers are generated from retrieved bookmark content. Citations allow
users to inspect the underlying sources and verify the response.

## Benchmarks

### Retrieval quality

Fuze's retrieval pipeline was evaluated against BEIR SciFact using
300 queries and a PostgreSQL database with pgvector.

The evaluation runs the application's retrieval code through
[`eval_retrieval.py`](backend/scripts/eval_retrieval.py). The BM25 baseline comes from
[`eval_bm25.py`](backend/scripts/eval_bm25.py) on the same corpora, with the same metric code; every
result file is in [`backend/eval/results/`](backend/eval/results/).

| Retrieval approach | nDCG@10 |
|---|---:|
| BM25 — reproduced baseline | 0.652 |
| MiniLM-based retrieval | 0.652 |
| **BGE-small-en-v1.5 retrieval** | **0.718** |

The BGE model improved nDCG@10 by approximately **10.1%** relative to
MiniLM while maintaining the same 384-dimensional embedding size.

The published BM25 reference score is 0.665. The table uses the
locally reproduced baseline.

### Long-document retrieval

A synthetic stress test placed relevant information beyond the
embedding model's initial input window.

| Approach | nDCG@10 |
|---|---:|
| Single vector per bookmark | 0.016 |
| BM25 | 0.5035 |
| **Passage-level retrieval** | **0.504** |

Passage-level indexing substantially improved retrieval over the
previous single-vector approach and matched BM25 on this stress test.

The synthetic benchmark isolates document truncation. It does not
represent average performance across real user bookmark collections.

### Reranking experiment

A cross-encoder reranker was evaluated as an additional retrieval stage.

| Observation | Result |
|---|---|
| Quality improvement | No measurable gain in the evaluation |
| Additional latency | Approximately 700 ms per query |
| Decision | Disabled by default |

### Backend performance

| Metric | Before | After |
|---|---:|---:|
| Median semantic search latency | 3,026 ms | 704 ms |
| Server time per semantic search | 1,358 ms | 58 ms |
| SQL statements per search | 7, plus a connection ping, `BEGIN` and `ROLLBACK` | 1 |

The live measurements used 30 samples per endpoint from India against
the reference deployment.

Cutting the statements per search improved median semantic search latency by **45%** (3,026 → 1,661 ms).
Moving the database next to the backend took it to **704 ms**, even though the network floor in that run was
653 ms against 314 ms for the baseline (30 samples per run; [docs/perf/README.md](docs/perf/README.md)).
`BEGIN` and `ROLLBACK` still cost a round trip each, so the statements row compares SQL statements, not every
round trip.

On 2026-12-26 the database moved to the backend's region (US East). The round trip measured from
the backend fell from about 215 ms to about 4 ms. A search now spends about 58 ms in the server, so
nearly all of the remaining time is the network between the user and the Space.

In a local load test of the production server setup on two CPU cores, 200 simulated people browsed, searched
and saved at the same time without a failed request. The median bookmarks page took 59 ms and the 95th
percentile 469 ms, without network latency ([how it was measured](docs/perf/README.md#load-test)).

[Evaluation results](backend/eval/results/) ·
[Live performance measurements](docs/perf/) ·
[Database region analysis](docs/REGION_MOVE.md)

## Reliability and background processing

Fuze separates content ingestion from interactive user requests. Saved pages
wait in PostgreSQL, single saves ahead of bulk imports, and a page worker
fetches, indexes and describes them. Redis Queue (RQ) runs retries and the
other background jobs.

| Mechanism | Purpose |
|---|---|
| Stage-specific jobs | Process bookmark ingestion in independent stages |
| Retry policies | Recover from transient failures |
| Reconciliation | Re-enqueue lost or deferred work |
| Explicit failure states | Track unsuccessful content extraction |
| Shared Redis caching | Reuse results across application processes |
| Shared live-update reader | Serve every open tab of a web process over one Redis connection |
| Connection pooling | Reuse database connections |
| Migration checks | Prevent startup against an unsuccessful migration |

Embedding models are loaded once per process. RQ workers load the model
before forking to avoid repeatedly initializing it for individual jobs.

## Tech stack

| Layer | Technologies |
|---|---|
| Frontend | React 19, Vite |
| Backend | Python 3.11, Flask |
| Database | PostgreSQL, pgvector |
| Semantic retrieval | Sentence Transformers, BGE-small-en-v1.5, pgvector |
| Generative AI | Google Gemini |
| Background processing | PostgreSQL queue, Redis, RQ |
| Database migrations | Alembic |
| Client integrations | Chrome Extension, PWA |
| Infrastructure | Docker, Docker Compose, Caddy |
| CI/CD | GitHub Actions |

## Quickstart

### Prerequisites

- Python 3.11+
- Node.js 22.12+ (or 20.19+)
- PostgreSQL 15+ with pgvector
- Redis
- A Gemini API key for Gemini-powered features

### 1. Clone the repository

```bash
git clone https://github.com/Ujjwaljain16/Fuze.git
cd Fuze
```

### 2. Install backend dependencies

```bash
python -m venv venv
source venv/bin/activate

pip install -r requirements-dev.txt
```

On Windows, activate the virtual environment using:

```powershell
venv\Scripts\Activate.ps1
```

### 3. Configure environment variables

```bash
cp .env.example .env
```

Configure the root `.env` file with your local credentials.

```dotenv
APP_ENV=development
DEBUG=true

DATABASE_URL=postgresql://user:password@localhost:5432/fuze
REDIS_URL=redis://localhost:6379/0

SECRET_KEY=replace-with-a-random-secret
JWT_SECRET_KEY=replace-with-another-random-secret

GEMINI_API_KEY=your-gemini-api-key
```

Create the `fuze` database and ensure pgvector is available before
running migrations.

Use separate, randomly generated application secrets. Never commit
your `.env` file.

See [`.env.example`](.env.example) for the complete configuration.

### 4. Initialize the database

```bash
python -m alembic -c alembic.ini upgrade head
```

### 5. Start the application

Run the following commands in separate terminals from the repository
root. Activate the Python virtual environment in each backend terminal.

**Terminal 1 — Backend API**

```bash
cd backend
python run_production.py
```

**Terminal 2 — Page worker** (fetches and indexes what you save)

```bash
python backend/page_worker.py
```

**Terminal 3 — Job worker** (AI descriptions, retries and other jobs)

```bash
python backend/worker.py
```

**Terminal 4 — Frontend**

```bash
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite.

The frontend uses `http://127.0.0.1:5000` as its default backend origin.
Additional settings are documented in
[`frontend/.env.example`](frontend/.env.example).

## Testing

Run the backend test suite from the repository root with the virtual
environment activated.

```bash
cd backend
pytest
```

The default test configuration uses SQLite. To exercise PostgreSQL
and vector-specific functionality, configure `TEST_DATABASE_URL`
with a dedicated test database that supports pgvector.

```bash
export TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/fuze_test
pytest
```

[Testing documentation](docs/TESTING.md)

## Deployment

The reference deployment uses the following infrastructure.

| Service | Platform |
|---|---|
| Frontend | Vercel |
| Backend | Hugging Face Spaces — Docker SDK |
| Worker for sites the Space can't reach (Instagram, YouTube, Telegram) | Northflank |
| PostgreSQL and pgvector | Supabase |
| Redis | Upstash |

The reference deployment operates on free-tier infrastructure.

Content extraction uses HTTP requests with recovery through a remote
reader and the Wayback Machine. Browser automation is excluded from
the Hugging Face deployment due to hosting restrictions.

A self-hosted deployment configuration using Docker Compose and Caddy
is available in [`deploy/`](deploy/).

[Deployment guide](docs/DEPLOYMENT.md) ·
[Content acquisition](docs/CONTENT_ACQUISITION.md) ·
[Host-specific restrictions](docs/RE_ENABLE_ON_NEW_HOST.md)

## Roadmap

- [x] Chrome extension and bulk bookmark import
- [x] Progressive Web App support
- [x] Passage-level semantic retrieval
- [x] Project-aware recommendations
- [x] Question answering with source citations
- [x] Reproducible retrieval benchmarks
- [x] Background processing and job reconciliation
- [x] Reduce cross-region database latency
- [ ] Benchmark question answering on the live deployment
- [x] Load-test the production server setup with 200 simulated people
- [x] Read Instagram Reels and YouTube videos

## Documentation

| Resource | Description |
|---|---|
| [Documentation index](docs/README.md) | Complete technical documentation |
| [System architecture](docs/ARCHITECTURE.md) | Application components and data flow |
| [API reference](docs/API_ARCHITECTURE.md) | Backend endpoints and API design |
| [Recommendation engine](docs/RECOMMENDATIONS.md) | Retrieval, ranking, and evaluation |
| [Content acquisition](docs/CONTENT_ACQUISITION.md) | Extraction strategies and recovery |
| [Performance](docs/OPTIMIZATIONS.md) | Backend optimizations |
| [Testing](docs/TESTING.md) | Test configuration and execution |
| [Operations](docs/OPERATIONS.md) | Operational procedures |
| [Architecture decisions](docs/adr/) | Engineering decisions and trade-offs |

## Contributing

Contributions are welcome, particularly in the following areas:

- Retrieval quality and ranking evaluation.
- Content extraction reliability.
- Accessibility and mobile experience.
- Database performance and query optimization.
- Test coverage and developer tooling.

For significant architectural changes, please review the existing
[architecture decisions](docs/adr/) and open an issue to discuss
the proposed approach.

When changing Python dependencies, update `requirements.txt`, run
`scripts/lock-requirements.sh`, and commit the resulting lockfile.

## License

Fuze is licensed under the [MIT License](LICENSE).

<div align="center">

Built by [Ujjwal Jain](https://github.com/Ujjwaljain16)

</div>
