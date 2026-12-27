"""Single saves wait in Postgres too

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-27

queued_for says what a saved bookmark waits for, 'fetch' or 'index' (services/page_queue.py). It is NULL on imported
bookmarks, which go after the saved ones.
"""
from alembic import op

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE saved_content ADD COLUMN IF NOT EXISTS queued_for VARCHAR(10)")


def downgrade():
    op.execute("ALTER TABLE saved_content DROP COLUMN IF EXISTS queued_for")
