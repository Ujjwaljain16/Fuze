"""Migrations on a database that already holds rows. Needs Postgres (run with TEST_DATABASE_URL=postgresql://...localhost...)."""
import os
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import create_engine, text

REPO = os.path.join(os.path.dirname(__file__), '..', '..')


@pytest.fixture
def old_database(app):
    """An empty database of its own on the test server: the suite's tables come from the models, not from migrations."""
    from models import db
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('needs Postgres (run with TEST_DATABASE_URL=postgresql://...localhost...)')
        url = db.engine.url
    name = f'migrations_{uuid.uuid4().hex[:8]}'
    server = create_engine(url, isolation_level='AUTOCOMMIT')
    with server.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name}'))
    engine = create_engine(url.set(database=name))
    try:
        yield engine
    finally:
        engine.dispose()
        with server.connect() as conn:
            conn.execute(text(f'DROP DATABASE {name} WITH (FORCE)'))
        server.dispose()


def _upgrade(engine, revision):
    env = {**os.environ, 'APP_ENV': 'testing', 'PYTHONPATH': 'backend',
           'DATABASE_URL': engine.url.render_as_string(hide_password=False)}
    done = subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', revision], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]


def test_only_superseded_rows_are_deleted_and_every_table_is_locked(old_database):
    _upgrade(old_database, '0003')
    with old_database.begin() as conn:
        conn.execute(text("INSERT INTO users (id, username, email, password_hash) VALUES "
                          "(1, 'one', 'one@example.com', 'x'), (2, 'two', 'two@example.com', 'x')"))
        conn.execute(text("INSERT INTO projects (id, user_id, title) VALUES (1, 1, 'API'), (2, 1, 'App')"))
        conn.execute(text("""
            INSERT INTO saved_content (id, user_id, url, title, saved_at) VALUES
                (1, 1, 'https://e.com/a', 'older copy', '2026-01-01'),
                (2, 1, 'https://e.com/a', 'newest copy', '2026-03-01'),
                (3, 1, 'https://e.com/a', 'copy without a date', NULL),
                (4, 2, 'https://e.com/a', 'someone else', '2026-01-01'),
                (5, 1, 'https://e.com/b', 'another page', '2026-01-01')
        """))

    _upgrade(old_database, '0018')
    with old_database.begin() as conn:
        assert conn.execute(text('SELECT id FROM saved_content ORDER BY id')).scalars().all() == [2, 4, 5]
        conn.execute(text("""
            INSERT INTO user_feedback (id, user_id, content_id, project_id, feedback_type) VALUES
                (1, 1, 2, 1, 'relevant'), (2, 1, 2, 1, 'not_relevant'),
                (3, 1, 2, 2, 'relevant'),
                (4, 1, 2, NULL, 'relevant'), (5, 1, 2, NULL, 'not_relevant'),
                (6, 2, 4, NULL, 'relevant')
        """))

    _upgrade(old_database, 'head')
    with old_database.connect() as conn:
        assert conn.execute(text('SELECT id FROM user_feedback ORDER BY id')).scalars().all() == [2, 3, 5, 6]
        assert conn.execute(text('SELECT id FROM saved_content ORDER BY id')).scalars().all() == [2, 4, 5]
        # Supabase serves every table without row security to anyone who has the public key.
        unlocked = conn.execute(text("SELECT relname FROM pg_class WHERE relkind = 'r' "
                                     "AND relnamespace = 'public'::regnamespace AND NOT relrowsecurity")).scalars().all()
    assert unlocked == []
