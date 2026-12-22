"""
Seed one realistic account for UI work against a LOCAL database only.

Unlike seed_loadtest_data.py this uses the app's own embedding model, chunking and
profile storage, so search, Ask and recommendations behave like they do for a real user.
Refuses to run unless APP_ENV is development/testing and DATABASE_URL is local.

Usage (from the repo root, with DATABASE_URL/REDIS_URL pointing at local services):
    python scripts/seed_ui_demo.py

Sign in as ui_demo / UiDemo!2026local (local test account only).
"""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))

USERNAME = 'ui_demo'
EMAIL = 'ui_demo@example.com'
PASSWORD = 'UiDemo!2026local'

BOOKMARKS = [
    dict(
        title='Using Service Workers', url='https://developer.mozilla.org/en-US/docs/Web/API/Service_Worker_API/Using_Service_Workers',
        days=2, category='web', tags='pwa,offline,service-worker', notes='Start here for the offline shell.',
        text=[
            'A service worker is a script the browser runs in the background, separate from the page. It sits between the app and the network, so it can answer requests from a cache when the user is offline.',
            'Registration happens from the page. The worker then goes through install and activate events. Install is the usual place to pre-cache the app shell; activate is where old caches get cleaned up so stale files do not linger.',
            'The fetch event lets the worker decide, request by request, whether to go to the network, the cache, or both. Getting this choice right is most of the work of an offline-capable app.',
        ],
        profile=dict(summary='MDN guide to registering a service worker and handling its install, activate and fetch events to serve an app offline.',
                     use_when='You are making a web app load and work without a network connection.',
                     key_concepts=['service worker lifecycle', 'cache storage', 'fetch interception', 'app shell'],
                     technologies=['JavaScript', 'Service Worker API', 'Cache API'], content_type='guide', level='intermediate'),
    ),
    dict(
        title='The offline cookbook', url='https://web.dev/articles/offline-cookbook',
        days=3, category='web', tags='pwa,offline,caching',
        text=[
            'There is no single caching strategy that fits every request. Static assets suit cache-first; frequently updated data suits network-first with a cache fallback; some content can be shown from cache while a fresh copy is fetched in the background.',
            'Stale-while-revalidate gives instant responses and keeps content reasonably fresh, at the cost of sometimes showing the previous version once.',
            'For user-generated content, queue writes while offline and replay them when the connection returns, rather than failing the action.',
        ],
        profile=dict(summary='A catalogue of caching patterns for service workers: cache-first, network-first, stale-while-revalidate and queued writes.',
                     use_when='You need to pick a caching strategy per request type in an offline-first app.',
                     key_concepts=['cache-first', 'network-first', 'stale-while-revalidate', 'background sync'],
                     technologies=['Service Worker API', 'Cache API'], content_type='reference', level='intermediate'),
    ),
    dict(
        title='Using IndexedDB', url='https://developer.mozilla.org/en-US/docs/Web/API/IndexedDB_API/Using_IndexedDB',
        days=5, category='web', tags='indexeddb,storage,offline',
        text=[
            'IndexedDB is a transactional object store built into the browser. Data lives in object stores, which can have indexes on any property for fast lookups.',
            'Every read and write happens inside a transaction. Schema changes such as creating stores or indexes are only allowed in the upgradeneeded event, which fires when the database version number goes up.',
            'The raw API is event based and verbose, which is why many apps wrap it in a small promise helper before using it widely.',
        ],
        profile=dict(summary='MDN walkthrough of IndexedDB: object stores, indexes, transactions and versioned schema upgrades.',
                     use_when='You need structured client-side storage larger than localStorage can handle.',
                     key_concepts=['object stores', 'indexes', 'transactions', 'version upgrades'],
                     technologies=['IndexedDB', 'JavaScript'], content_type='documentation', level='intermediate'),
    ),
    dict(
        title='Local-first software', url='https://www.inkandswitch.com/local-first/',
        days=9, category='essays', tags='local-first,crdt,sync', notes='The seven ideals section is the useful part.',
        text=[
            'Local-first software keeps the primary copy of the data on the user\'s device and treats the server as a place to sync, not the source of truth. The app stays fast and usable offline.',
            'The essay lists ideals such as no spinners, work across devices, collaboration, longevity and user ownership of data, and scores existing tools against them.',
            'Conflict-free replicated data types are presented as a promising way to merge concurrent edits without a central server deciding the winner.',
        ],
        profile=dict(summary='Essay arguing for apps that keep data on the device first and sync second, with CRDTs as the merge mechanism.',
                     use_when='You are deciding where the source of truth lives in a syncing app.',
                     key_concepts=['local-first', 'CRDT', 'offline sync', 'data ownership'],
                     technologies=['CRDT'], content_type='research', level='advanced'),
    ),
    dict(
        title='You might not need an effect', url='https://react.dev/learn/you-might-not-need-an-effect',
        days=12, category='react', tags='react,hooks',
        text=[
            'Effects are for synchronising with something outside React. If you are only transforming data for rendering, compute it during render instead of storing it in state from an effect.',
            'Resetting state when a prop changes is better done with a key than with an effect that watches the prop.',
            'Handling a user event belongs in the event handler. Moving it into an effect that reacts to state changes makes the flow harder to follow and can run it twice.',
        ],
        profile=dict(summary='React docs page listing common cases where useEffect is unnecessary and what to write instead.',
                     use_when='A component has effects that only derive state or respond to user events.',
                     key_concepts=['derived state', 'useEffect', 'keys to reset state', 'event handlers'],
                     technologies=['React'], content_type='guide', level='intermediate'),
    ),
    dict(
        title='useSyncExternalStore', url='https://react.dev/reference/react/useSyncExternalStore',
        days=13, category='react', tags='react,hooks,state',
        text=[
            'useSyncExternalStore subscribes a component to a store that lives outside React, such as browser APIs or a small hand-written store.',
            'It takes a subscribe function and a getSnapshot function. The snapshot must be immutable and stable between calls, or React will re-render in a loop.',
            'A common use is reading navigator.onLine and updating when the online and offline events fire.',
        ],
        profile=dict(summary='Reference for subscribing React components to external stores with useSyncExternalStore.',
                     use_when='You need React to re-render from a value that lives outside React state.',
                     key_concepts=['external store', 'subscribe', 'snapshot', 'online status'],
                     technologies=['React'], content_type='reference', level='intermediate'),
    ),
    dict(
        title='Controlling text search', url='https://www.postgresql.org/docs/current/textsearch-controls.html',
        days=15, category='databases', tags='postgres,full-text-search',
        text=[
            'Postgres full text search turns documents into tsvector values and queries into tsquery values. to_tsvector normalises words to lexemes using a configuration such as english.',
            'websearch_to_tsquery accepts the kind of syntax people type into search boxes, including quoted phrases and a leading minus to exclude a word.',
            'ts_rank and ts_rank_cd score matches, and ts_headline returns a snippet with the matched words marked, which is useful for result previews.',
        ],
        profile=dict(summary='Postgres documentation on parsing documents and queries for full text search, ranking results and building highlighted snippets.',
                     use_when='You are adding keyword search with ranked, highlighted results to a Postgres-backed app.',
                     key_concepts=['tsvector', 'websearch_to_tsquery', 'ts_rank', 'ts_headline'],
                     technologies=['PostgreSQL'], content_type='documentation', level='intermediate'),
    ),
    dict(
        title='pgvector: open-source vector similarity search for Postgres', url='https://github.com/pgvector/pgvector',
        days=16, category='databases', tags='postgres,pgvector,embeddings',
        text=[
            'pgvector adds a vector column type and distance operators to Postgres, so embeddings can live next to the rows they describe.',
            'Exact search scans every row. For larger tables, HNSW and IVFFlat indexes trade a little recall for much faster approximate search.',
            'Filtering with a WHERE clause on top of an approximate index can return fewer rows than asked for; iterative index scans help by continuing the scan until enough rows pass the filter.',
        ],
        profile=dict(summary='README for the pgvector extension: the vector type, distance operators, HNSW and IVFFlat indexes and filtering caveats.',
                     use_when='You want semantic search without running a separate vector database.',
                     key_concepts=['vector type', 'HNSW', 'IVFFlat', 'filtered search'],
                     technologies=['PostgreSQL', 'pgvector'], content_type='repository', level='intermediate'),
    ),
    dict(
        title='Okapi BM25', url='https://en.wikipedia.org/wiki/Okapi_BM25',
        days=18, category='search', tags='ranking,information-retrieval',
        text=[
            'BM25 ranks documents by how often query terms appear in them, discounted by how common the term is across all documents and normalised for document length.',
            'Two parameters tune it: k1 controls how quickly repeated terms stop adding to the score, and b controls how strongly long documents are penalised.',
            'It remains a strong baseline, and hybrid systems often combine BM25 scores with vector similarity.',
        ],
        profile=dict(summary='Encyclopedia entry explaining the BM25 ranking function and its k1 and b parameters.',
                     use_when='You are tuning keyword ranking or combining it with semantic search.',
                     key_concepts=['term frequency', 'inverse document frequency', 'length normalisation', 'hybrid search'],
                     technologies=[], content_type='reference', level='intermediate'),
    ),
    dict(
        title='Semantic search with sentence embeddings', url='https://sbert.net/examples/applications/semantic-search/README.html',
        days=20, category='search', tags='embeddings,semantic-search,python',
        text=[
            'Semantic search embeds the corpus and the query into the same vector space and returns the nearest corpus entries, so results can match meaning rather than exact words.',
            'Symmetric search compares texts of similar length; asymmetric search pairs a short query with longer passages and benefits from models trained for that case.',
            'For large corpora, an approximate nearest neighbour index keeps query time low.',
        ],
        profile=dict(summary='Sentence-Transformers guide to embedding a corpus and querying it by meaning, including symmetric versus asymmetric search.',
                     use_when='You are building search that should match paraphrases, not just keywords.',
                     key_concepts=['embeddings', 'cosine similarity', 'asymmetric search', 'approximate nearest neighbours'],
                     technologies=['Python', 'sentence-transformers'], content_type='tutorial', level='intermediate'),
    ),
    dict(
        title='Scaling your API with rate limiters', url='https://stripe.com/blog/rate-limiters',
        days=24, category='backend', tags='rate-limiting,redis,api', notes='Token bucket section maps directly to our limiter.',
        text=[
            'A request rate limiter caps how many requests each user can make per second. A concurrent request limiter caps how many can be in flight at once, which protects expensive endpoints.',
            'The token bucket algorithm gives each user a bucket that refills at a steady rate; each request takes a token and is rejected when the bucket is empty.',
            'Limits should fail open if the store behind them is down, and clients should get a clear 429 with a hint about when to retry.',
        ],
        profile=dict(summary='Engineering post describing four kinds of rate limiters and a Redis-backed token bucket implementation.',
                     use_when='You are protecting a public API from bursts and abusive clients.',
                     key_concepts=['token bucket', 'concurrent request limiter', 'load shedding', 'HTTP 429'],
                     technologies=['Redis'], content_type='article', level='advanced'),
    ),
    dict(
        title='Write-ahead logging', url='https://www.sqlite.org/wal.html',
        days=30, category='databases', tags='sqlite,durability',
        text=[
            'In WAL mode, changes are appended to a separate log file instead of overwriting the database directly. Readers keep reading the old pages while a writer appends.',
            'A checkpoint later copies the log back into the main database file. Checkpoints run automatically once the log reaches a size threshold.',
            'WAL allows concurrent readers with one writer, but all processes must be on the same host because it relies on shared memory.',
        ],
        profile=dict(summary='SQLite documentation on write-ahead logging, checkpoints and the concurrency it allows.',
                     use_when='You need concurrent reads during writes in an embedded database.',
                     key_concepts=['write-ahead log', 'checkpoint', 'concurrent readers', 'shared memory'],
                     technologies=['SQLite'], content_type='documentation', level='advanced'),
    ),
    dict(
        title='Understanding SC 1.4.3: Contrast (minimum)', url='https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html',
        days=34, category='design', tags='accessibility,contrast',
        text=[
            'Body text needs a contrast ratio of at least 4.5 to 1 against its background. Large text, meaning 18 point or 14 point bold and up, needs at least 3 to 1.',
            'The ratio is computed from relative luminance, so two colours that look different in hue can still fail if they are close in lightness.',
            'Placeholder text and disabled controls are common failures because designers lighten them for hierarchy.',
        ],
        profile=dict(summary='W3C explanation of the minimum contrast ratios for text and how they are calculated.',
                     use_when='You are choosing text and background colours and need them to pass WCAG AA.',
                     key_concepts=['contrast ratio', 'relative luminance', 'large text', 'WCAG AA'],
                     technologies=[], content_type='reference', level='beginner'),
    ),
    dict(
        title='Interaction to Next Paint (INP)', url='https://web.dev/articles/inp',
        days=40, category='web', tags='performance,core-web-vitals',
        text=[
            'INP measures how long a page takes to show a visual response after a click, tap or key press, across the whole visit, and reports one of the slowest.',
            'Long tasks on the main thread are the usual cause. Breaking work into smaller chunks and yielding to the browser lets it paint sooner.',
            'A good INP is 200 milliseconds or less.',
        ],
        profile=dict(summary='Explainer for the Interaction to Next Paint metric, what makes it slow and how to improve it.',
                     use_when='Your app feels sluggish when users click or type.',
                     key_concepts=['input delay', 'long tasks', 'yielding', 'responsiveness'],
                     technologies=['JavaScript'], content_type='article', level='intermediate'),
    ),
    dict(
        title='Coroutines and tasks', url='https://docs.python.org/3/library/asyncio-task.html',
        days=47, category='python', tags='python,asyncio',
        text=[
            'Coroutines declared with async def do nothing until awaited or wrapped in a task. asyncio.create_task schedules a coroutine to run concurrently.',
            'TaskGroup runs several tasks and waits for all of them, cancelling the rest if one fails, which is safer than gathering bare tasks.',
            'asyncio.timeout wraps an await with a deadline and raises TimeoutError if it is not met.',
        ],
        profile=dict(summary='Python documentation for coroutines, tasks, task groups and timeouts in asyncio.',
                     use_when='You are running several I/O calls concurrently in Python.',
                     key_concepts=['coroutines', 'create_task', 'TaskGroup', 'timeouts'],
                     technologies=['Python', 'asyncio'], content_type='documentation', level='intermediate'),
    ),
    dict(
        title='Patterns of distributed systems', url='https://martinfowler.com/articles/patterns-of-distributed-systems/',
        days=58, category='backend', tags='distributed-systems,architecture',
        text=[
            'The catalogue collects recurring solutions found in systems like Kafka, Cassandra and etcd, such as write-ahead logs, leader and followers, and heartbeats.',
            'Each pattern names a problem, for example detecting a failed node, and the mechanism real systems use to solve it.',
            'Reading the patterns together explains why so many systems converge on the same building blocks.',
        ],
        profile=dict(summary='A catalogue of patterns used in real distributed systems, from write-ahead logs to leader election.',
                     use_when='You are designing or debugging replication, consensus or failure detection.',
                     key_concepts=['write-ahead log', 'leader and followers', 'heartbeat', 'quorum'],
                     technologies=['Kafka', 'etcd'], content_type='reference', level='advanced'),
    ),
]

# Items still in the pipeline or unreadable, so those states can be designed for.
UNFINISHED = [
    dict(title='How we cut cold-start time in half', url='https://example.com/blog/cold-start', days=0,
         scrape='PENDING', embedding='PENDING', analysis='PENDING'),
    dict(title='Members-only: caching deep dive', url='https://example.com/members/caching', days=6,
         scrape='FAILED', embedding='PENDING', analysis='PENDING'),
]

PROJECTS = [
    dict(title='Offline notes app', technologies='React, IndexedDB, Service Workers',
         description='A notes app that works fully offline and syncs when the connection returns.',
         tasks=[
             ('Cache the app shell', 'Pre-cache HTML, CSS and JS on install.', [('Register the service worker', 1), ('Pick a strategy for API calls', 0)]),
             ('Store notes locally', 'Move notes from localStorage to IndexedDB.', [('Define object stores and indexes', 1), ('Migrate existing notes', 0), ('Handle version upgrades', 0)]),
             ('Show online status', None, []),
         ]),
    dict(title='Docs search', technologies='PostgreSQL, pgvector, Python',
         description='Search across the team docs that matches meaning, not just keywords, and shows the matching passage.',
         tasks=[
             ('Hybrid ranking', 'Combine full text rank with vector similarity.', [('Add a tsvector column', 1), ('Add an HNSW index', 1), ('Tune the blend', 0)]),
             ('Result snippets', 'Highlight the matched words in each result.', [('Try ts_headline', 0)]),
         ]),
    dict(title='Public API rate limits', technologies='Python, Redis',
         description='Per-key limits for the public API with clear 429 responses.',
         tasks=[('Token bucket in Redis', None, [('Lua script for atomic take', 0)])]),
]


def seed():
    from core.destructive_guard import require_safe_target
    # No argv: the guard's --i-know=<host> override must not apply to a seed script.
    require_safe_target(os.environ.get('DATABASE_URL', ''), argv=())

    from run_production import create_app
    from models import db, User, SavedContent, Project, Task, Subtask
    from werkzeug.security import generate_password_hash
    from services.bookmark_processing_service import generate_comprehensive_embedding
    from services.hybrid_search import index_content_chunks
    from services.content_profile import store_profile, index_profile_chunk
    from utils.embedding_utils import active_embedding_model_name

    app = create_app('development')
    with app.app_context():
        if User.query.filter_by(username=USERNAME).first():
            print(f'{USERNAME} already exists; nothing to do.')
            return

        user = User(username=USERNAME, email=EMAIL, password_hash=generate_password_hash(PASSWORD),
                    technology_interests='React, PostgreSQL, Python, web performance')
        db.session.add(user)
        db.session.flush()
        now = datetime.utcnow()
        model = active_embedding_model_name()

        for b in BOOKMARKS:
            body = '\n\n'.join(b['text'])
            saved = now - timedelta(days=b['days'], hours=3)
            content = SavedContent(
                user_id=user.id, url=b['url'], title=b['title'], source='extension', extracted_text=body,
                notes=b.get('notes'), tags=b['tags'], category=b['category'], quality_score=8, saved_at=saved,
                scrape_status='SUCCESS', embedding_status='SUCCESS', analysis_status='SUCCESS',
                scraped_at=saved, embedded_at=saved, analyzed_at=saved, reading_time=max(1, len(body.split()) // 200),
                embedding=generate_comprehensive_embedding(b['title'], b.get('notes') or '', '', [], body, b['url']),
                embedding_metadata={'model': model},
            )
            db.session.add(content)
            db.session.flush()
            index_content_chunks(db.session, content.id)
            p = b['profile']
            profile = dict(summary=p['summary'], teaches_or_solves=p['key_concepts'][:3], key_concepts=p['key_concepts'],
                           use_when=p['use_when'], audience_level=p['level'], content_type=p['content_type'],
                           technologies=p['technologies'])
            store_profile(db.session, content, profile, 'seed')
            index_profile_chunk(db.session, content.id, user.id, b['title'], profile)

        for u in UNFINISHED:
            db.session.add(SavedContent(user_id=user.id, url=u['url'], title=u['title'], source='extension',
                                        saved_at=now - timedelta(days=u['days'], minutes=10), scrape_status=u['scrape'],
                                        embedding_status=u['embedding'], analysis_status=u['analysis']))

        for pr in PROJECTS:
            project = Project(user_id=user.id, title=pr['title'], description=pr['description'], technologies=pr['technologies'])
            db.session.add(project)
            db.session.flush()
            for title, desc, subtasks in pr['tasks']:
                # The tasks API stores '' rather than NULL when there is no description.
                task = Task(project_id=project.id, title=title, description=desc or '')
                db.session.add(task)
                db.session.flush()
                for st_title, done in subtasks:
                    db.session.add(Subtask(task_id=task.id, title=st_title, completed=done))

        db.session.commit()
        print(f'Seeded {USERNAME}: {len(BOOKMARKS) + len(UNFINISHED)} bookmarks, {len(PROJECTS)} projects.')


if __name__ == '__main__':
    seed()
