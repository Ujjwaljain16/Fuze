"""Imported bookmarks wait in Postgres instead of Redis

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-27

import_queued_at is set on the bookmarks of a bulk import until the import worker takes them (services/import_queue.py).
The index covers only the waiting rows, so it is empty when no import is running.
"""
from alembic import op

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE saved_content ADD COLUMN IF NOT EXISTS import_queued_at TIMESTAMPTZ")
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_saved_content_import_queue "
                   "ON saved_content (user_id, id) WHERE import_queued_at IS NOT NULL")


def downgrade():
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_saved_content_import_queue")
    # Rows still waiting stay PENDING, so the reconciler queues them.
    op.execute("ALTER TABLE saved_content DROP COLUMN IF EXISTS import_queued_at")
