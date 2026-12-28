"""Drop indexes that no query can use

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-28

The two on bookmark_events are the first column of a composite index on the same table. Nothing filters or sorts by
the others: a Google account is looked up by provider_user_id, and feedback is read per user.
"""
from alembic import op

revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None

_INDEXES = {
    "ix_bookmark_events_bookmark_id": "bookmark_events (bookmark_id)",
    "ix_bookmark_events_user_id": "bookmark_events (user_id)",
    "idx_saved_content_user_quality": "saved_content (user_id, quality_score)",
    "idx_user_feedback_timestamp": "user_feedback (timestamp)",
    "idx_users_created_at": "users (created_at)",
    "ix_users_provider_name": "users (provider_name)",
}


def upgrade():
    with op.get_context().autocommit_block():
        for name in _INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")


def downgrade():
    with op.get_context().autocommit_block():
        for name, definition in _INDEXES.items():
            op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {definition}")
