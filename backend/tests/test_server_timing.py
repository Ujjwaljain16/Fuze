"""X-Server-Timing: 1 returns where a request's time went; ordinary requests see nothing."""
import re
from unittest.mock import patch

import pytest

import numpy as np

from core.server_timing import header_value, total_ms


def _durations(header):
    return {name: float(value) for name, value in re.findall(r'(\w+);dur=([\d.]+)', header)}


def test_header_value_format():
    value = header_value({'embed': 640.2, 'db': 1083.5, 'db_statements': 5}, 2154.0)
    assert value == 'total;dur=2154.0, embed;dur=640.2, db;dur=1083.5, dbn;desc="5 statements"'
    assert header_value({}, 3.14159) == 'total;dur=3.1'   # nothing else recorded: just the total
    assert header_value({'db': 430.0, 'db_statements': 1, 'dbconnect': 1890.4, 'dbping': 215.0}, 2600.0) == (
        'total;dur=2600.0, db;dur=430.0, dbconnect;dur=1890.4, dbping;dur=215.0, dbn;desc="1 statements"')


def test_no_header_unless_the_request_asks_for_it(client, auth_headers):
    assert 'Server-Timing' not in client.get('/api/search/text?q=docker', headers=auth_headers).headers
    other = client.get('/api/search/text?q=docker', headers={**auth_headers, 'X-Server-Timing': '0'})
    assert 'Server-Timing' not in other.headers


def test_a_keyword_search_reports_total_and_database_time(client, auth_headers):
    response = client.get('/api/search/text?q=docker', headers={**auth_headers, 'X-Server-Timing': '1'})
    assert response.status_code == 200
    timing = _durations(response.headers['Server-Timing'])
    assert 'db' in timing and timing['total'] >= timing['db'] >= 0   # a local SQLite query can round to 0.0 ms
    assert 'statements' in response.headers['Server-Timing']


def test_a_semantic_search_also_reports_the_embedding_time(client, auth_headers):
    with patch('services.search_service.embed_query', return_value=np.ones(384, dtype=np.float32)):
        response = client.post('/api/search/supabase-semantic', json={'query': 'docker containers'},
                               headers={**auth_headers, 'X-Server-Timing': '1'})
    assert response.status_code == 200, response.get_json()
    timing = _durations(response.headers['Server-Timing'])
    assert timing['total'] >= timing['embed'] >= 0
    assert 'embed' in timing and 'db' in timing


def test_total_counts_from_the_first_sql_statement_when_another_hook_queried_first():
    """On Postgres an earlier request hook queried the database before this module's hook started its clock,
    so db (1.4 ms) exceeded total (1.2 ms)."""
    assert total_ms(request_started=10.0, first_statement_started=9.998, now=10.001) == pytest.approx(3.0)
    assert total_ms(request_started=10.0, first_statement_started=None, now=10.001) == pytest.approx(1.0)
    assert total_ms(request_started=10.0, first_statement_started=10.0005, now=10.001) == pytest.approx(1.0)  # a later first statement changes nothing


def test_opening_a_connection_and_pinging_an_idle_one_are_reported_apart_from_queries(tmp_path):
    from flask import Flask, g
    from sqlalchemy import create_engine, text

    from core import server_timing
    from utils import db_pool

    app = Flask(__name__)
    engine = create_engine(f"sqlite:///{tmp_path / 'timing.db'}", pool_size=1, max_overflow=0)
    server_timing.install(app, engine)
    db_pool.install_idle_ping(engine, 15)
    clock = [1000.0]
    try:
        with patch('utils.db_pool.time.monotonic', side_effect=lambda: clock[0]):
            with app.test_request_context():
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                assert 'dbconnect' in g.server_timings and 'dbping' not in g.server_timings
            clock[0] += 60
            with app.test_request_context():
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                assert 'dbping' in g.server_timings and 'dbconnect' not in g.server_timings
    finally:
        engine.dispose()
