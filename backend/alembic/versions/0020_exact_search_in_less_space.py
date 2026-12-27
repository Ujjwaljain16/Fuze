"""Exact vector search per user, in about half the space

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-27

Every search is for one user's bookmarks, but the vector and text indexes covered everyone's. Reading one user's
rows through idx_content_chunks_user_model (or the unique (user_id, url) index) and sorting them is exact, and fast
at the sizes one person reaches. Measured on a copy of real content for 20 users (5,080 bookmarks, 37,160 passages):

- Passages took 183 MB with the HNSW index and 77 MB without it and with halfvec (2 bytes per number, not 4).
- The HNSW query returned 94% of the true top 10. The exact query on halfvec returned all of it.
- One user holding all 37,160 passages: 65 ms per vector search, 31 ms per word search without its GIN index.

The indexes dropped on saved_content and bookmark_metadata had never been used in production (idx_scan = 0).
"""
from alembic import op

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None

INDEXES = {
    'idx_content_chunks_embedding_hnsw':
        'content_chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)',
    'idx_saved_content_embedding_hnsw':
        'saved_content USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)',
    'idx_saved_content_search_vector': 'saved_content USING gin (search_vector)',
    'idx_saved_content_title_trgm': 'saved_content USING gin (title gin_trgm_ops)',
    'idx_bookmark_metadata_jsonb': 'bookmark_metadata USING gin (jsonb_payload)',
}


def upgrade():
    with op.get_context().autocommit_block():
        for name in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
    # Rewrites the table, which also gives back the space of rows deleted earlier.
    op.execute("ALTER TABLE content_chunks ALTER COLUMN embedding TYPE halfvec(384) USING embedding::halfvec(384)")


def downgrade():
    # The numbers keep their halved precision.
    op.execute("ALTER TABLE content_chunks ALTER COLUMN embedding TYPE vector(384) USING embedding::vector(384)")
    with op.get_context().autocommit_block():
        for name, definition in INDEXES.items():
            op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {definition}")
