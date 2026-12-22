"""Fewer database round trips per search, without ever changing what a search returns."""
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from services import hybrid_search
from services.hybrid_search import configure_filtered_ann, retrieve_with_unchunked


def _session(defaults):
    """A session whose connection reports `defaults` as what the database gave it at connect time."""
    session = MagicMock()
    session.info = {}
    session.get_transaction.return_value = object()
    session.connection.return_value.connection.info = {"ann_defaults": defaults}
    return session


@pytest.mark.unit
@pytest.mark.parametrize("defaults, k, sends", [
    (("relaxed_order", 60), 60, False),    # the database defaults already cover it: no round trip
    (("relaxed_order", 60), 10, False),    # a smaller ef_search is covered too
    (("relaxed_order", 60), 100, True),    # a bigger one is not: set it for this transaction
    (("strict_order", 60), 60, True),      # the wrong scan mode: set it
    (("off", 60), 60, True),
    (None, 60, True),                      # a database without the migration, or a failed check
])
def test_the_settings_statement_is_skipped_only_when_the_connection_already_has_them(defaults, k, sends):
    session = _session(defaults)
    configure_filtered_ann(session, k)
    assert (session.execute.call_count == 1) is sends


@pytest.mark.unit
def test_anything_unexpected_about_the_connection_falls_back_to_sending_the_settings():
    session = MagicMock()                  # a bare mock: .info.get() would return a truthy MagicMock
    session.info = {}
    session.get_transaction.return_value = object()
    configure_filtered_ann(session, 60)
    assert session.execute.call_count == 1

    broken = _session(("relaxed_order", 60))
    broken.connection.side_effect = RuntimeError("no connection")
    configure_filtered_ann(broken, 60)
    assert broken.execute.call_count == 1  # never wrong, only slower


def _row(src, id, similarity, **extra):
    base = {"src": src, "id": id, "passage": None if src == "d" else f"passage {id}", "similarity": similarity,
            "title": f"T{id}", "url": f"https://e.com/{id}", "notes": "", "saved_at": None, "has_content": True,
            "kind": None if src == "d" else "passage"}
    return {**base, **extra}


@pytest.mark.unit
def test_one_statement_returns_passages_and_unchunked_documents_in_the_shapes_callers_expect():
    session = _session(("relaxed_order", 60))
    session.execute.return_value.mappings.return_value = [
        _row("p", 1, 0.70), _row("p", 1, 0.90, passage="the better passage"),   # two passages of one bookmark
        _row("p", 2, 0.80), _row("d", 9, 0.40), _row("d", 8, 0.60)]
    with patch.object(hybrid_search, "active_embedding_model_name", return_value="m"):
        passages, documents = retrieve_with_unchunked(session, 7, np.ones(384, dtype=np.float32), doc_limit=10)
    assert session.execute.call_count == 1                       # the whole search retrieval: one statement
    assert [p["content_id"] for p in passages] == [1, 2]          # one entry per bookmark, best first
    assert passages[0]["passage"] == "the better passage" and passages[0]["title"] == "T1"
    assert [d["id"] for d in documents] == [8, 9]                 # unchunked documents, best first
    assert set(documents[0]) == {"id", "title", "url", "notes", "saved_at", "has_content", "similarity"}


@pytest.mark.unit
def test_the_combined_statement_keeps_each_branch_hnsw_friendly_and_tenant_scoped():
    sql = hybrid_search._COMBINED_SQL
    assert sql.count("ORDER BY c.embedding <=>") == 1 and sql.count("ORDER BY s.embedding <=>") == 1
    assert sql.count("LIMIT :k") == 1 and sql.count("LIMIT :doc_limit") == 1   # each branch is LIMITed
    assert sql.count("user_id = :uid") == 3    # passages, their bookmark join, and the unchunked branch
    assert "NOT EXISTS" in sql                  # only bookmarks without chunks come back from the document branch


@pytest.mark.unit
def test_the_combined_statement_returns_only_the_start_of_each_passage():
    """60 whole passages were 60-140 KB per search; the result list shows 300 characters of one."""
    from services.search_service import SearchService
    import re
    limit = int(re.search(r"END, (\d+)\) AS passage", hybrid_search._COMBINED_SQL).group(1))
    assert 300 <= limit <= 1000      # enough for the snippet after whitespace is collapsed, far less than a chunk
    assert "x.text AS passage" not in hybrid_search._COMBINED_SQL
    long_passage = ("word " * 50).join(["\n\n"] * 3) + "tail " * 400
    row = {"src": "p", "id": 1, "passage": long_passage[:limit], "similarity": 0.9, "title": "T", "url": "u",
           "notes": "", "saved_at": None, "has_content": True, "kind": "passage"}
    session = _session(("relaxed_order", 60))
    session.execute.return_value.mappings.return_value = [row]
    with patch.object(hybrid_search, "active_embedding_model_name", return_value="m"):
        passages, _ = retrieve_with_unchunked(session, 7, np.ones(384, dtype=np.float32))
    snippet = " ".join(passages[0]["passage"].split())
    assert len(snippet) >= 300       # collapsing whitespace in the kept part still leaves a full snippet
    assert SearchService._result(7, 1, "u", "T", snippet, 0.9, "x")["content_snippet"].endswith("…")


@pytest.mark.unit
def test_a_search_makes_one_retrieval_statement_unless_reranking():
    from services.search_service import SearchService
    uow = MagicMock()
    uow.session.get_bind.return_value.dialect.name = "postgresql"
    service = SearchService(uow)
    candidates = [{"content_id": 1, "passage": "p", "similarity": 0.9, "id": 1, "title": "T", "url": "u",
                   "notes": "", "saved_at": None}]
    with patch("services.search_service.embed_query", return_value=np.ones(384, dtype=np.float32)), \
         patch("services.hybrid_search.rerank_enabled", return_value=False), \
         patch("services.hybrid_search.retrieve_with_unchunked", return_value=(candidates, [])) as combined, \
         patch.object(SearchService, "_document_hits") as separate:
        result = service.supabase_semantic_search(7, "docker", limit=5)
    assert combined.call_count == 1
    separate.assert_not_called()          # the second statement is gone
    assert result["results"][0]["id"] == 1

    with patch("services.search_service.embed_query", return_value=np.ones(384, dtype=np.float32)), \
         patch("services.hybrid_search.rerank_enabled", return_value=True), \
         patch("services.hybrid_search.retrieve_with_unchunked") as combined, \
         patch("services.hybrid_search.semantic_search", return_value=[]), \
         patch.object(SearchService, "_document_hits", return_value=[]) as separate:
        service.supabase_semantic_search(7, "docker", limit=5)
    combined.assert_not_called()          # reranking keeps the original two-step path
    separate.assert_called_once()


@pytest.fixture
def postgres_only(app):
    from models import db
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('needs Postgres (run with TEST_DATABASE_URL=postgresql://...localhost...)')


def _statements_of_one_search(app, user_id):
    """The SQL a real semantic search sends, counted at the driver."""
    from sqlalchemy import event
    from models import db
    from uow.unit_of_work import UnitOfWork
    from services.search_service import SearchService
    sent = []

    def record(conn, cursor, statement, parameters, context, executemany):
        sent.append(' '.join(statement.split()))
    with app.app_context():
        event.listen(db.engine, 'before_cursor_execute', record)
        try:
            with patch('services.search_service.embed_query', return_value=np.ones(384, dtype=np.float32)), \
                 patch('services.search_service.active_embedding_model_name', return_value='m'), \
                 patch('services.hybrid_search.active_embedding_model_name', return_value='m'), \
                 patch('services.hybrid_search.rerank_enabled', return_value=False), \
                 UnitOfWork() as uow:
                SearchService(uow).supabase_semantic_search(user_id, 'anything', limit=10)
        finally:
            event.remove(db.engine, 'before_cursor_execute', record)
    return sent


def _set_defaults(app, enabled, level):
    """Set (or clear) the vector-search defaults the way migrations 0015 (database) and 0017 (role) do."""
    from sqlalchemy import text
    from models import db
    with app.app_context():
        name = db.session.execute(text('SELECT current_database()')).scalar()
        db.session.commit()
        target = f'DATABASE "{name}"' if level == 'database' else 'ROLE CURRENT_USER'
        with db.engine.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
            for setting, value in (('hnsw.iterative_scan', 'relaxed_order'), ('hnsw.ef_search', '60')):
                if enabled:
                    conn.execute(text(f"ALTER {target} SET {setting} = '{value}'"))
                else:
                    conn.execute(text(f'ALTER {target} RESET {setting}'))
        db.engine.dispose()   # new connections pick the defaults up (and record them) at connect time


@pytest.mark.parametrize('level', ['database', 'role'])   # 0015 where the database is ours, 0017 on Supabase
def test_a_real_search_sends_one_statement_when_the_connection_has_the_defaults(app, test_user, postgres_only, level):
    _set_defaults(app, True, level)
    try:
        sent = _statements_of_one_search(app, test_user['id'])
    finally:
        _set_defaults(app, False, level)
    assert len(sent) == 1 and sent[0].startswith("SELECT 'p' AS src"), sent   # was 3 statements, then 2


def test_without_the_defaults_a_real_search_still_works_with_one_extra_statement(app, test_user, postgres_only):
    _set_defaults(app, False, 'database')
    _set_defaults(app, False, 'role')
    sent = _statements_of_one_search(app, test_user['id'])
    assert len(sent) == 2 and 'set_config' in sent[0] and sent[1].startswith("SELECT 'p' AS src"), sent


@pytest.mark.unit
def test_a_profile_row_ranks_its_bookmark_but_a_page_passage_is_shown():
    """The profile row ("Useful when: ... Key concepts: ...") is Fuze's own index text: it showed up as the
    search snippet and as a recommendation's "why" whenever it matched better than the page's passages."""
    session = _session(("relaxed_order", 60))
    session.execute.return_value.mappings.return_value = [
        _row("p", 1, 0.95, kind="profile", passage="first page passage"),   # the SQL swaps the profile text out
        _row("p", 1, 0.70, passage="the matching page passage"),
        _row("p", 2, 0.90, kind="profile", passage="page two opening"),     # only its profile matched
    ]
    with patch.object(hybrid_search, "active_embedding_model_name", return_value="m"):
        passages, _ = retrieve_with_unchunked(session, 7, np.ones(384, dtype=np.float32))
    assert [(p["content_id"], p["similarity"]) for p in passages] == [(1, 0.95), (2, 0.90)]   # ranking unchanged
    assert passages[0]["passage"] == "the matching page passage"
    assert passages[1]["passage"] == "page two opening"
    assert "_page_similarity" not in passages[0]


@pytest.mark.unit
def test_the_retrieval_statements_never_return_the_profile_text_itself():
    for sql in (hybrid_search._ANN_SQL, hybrid_search._COMBINED_SQL):
        assert "WHEN x.kind = 'profile' THEN" in sql and "p.kind = 'passage'" in sql


def _unit(*head):
    v = np.zeros(384, dtype=np.float32)
    v[:len(head)] = head
    return (v / np.linalg.norm(v)).tolist()


def test_real_retrieval_shows_a_page_passage_when_the_profile_row_matched_best(app, test_user, postgres_only):
    from sqlalchemy import text
    from models import db, SavedContent
    from services.hybrid_search import retrieve, retrieve_with_unchunked, _vec_literal
    query = np.asarray(_unit(1.0), dtype=np.float32)
    with app.app_context():
        ids = []
        for title in ('Bookmark with a matching passage', 'Bookmark matched only by its profile'):
            bm = SavedContent(user_id=test_user['id'], url=f'https://e.com/{len(ids)}', title=title, extracted_text='x')
            db.session.add(bm)
            db.session.flush()
            ids.append(bm.id)
        rows = [  # (bookmark, kind, index, text, embedding)
            (ids[0], 'profile', 0, 'Useful when: never shown. Key concepts: index text', _unit(1.0)),
            (ids[0], 'passage', 0, 'opening of page one', _unit(0.0, 1.0)),
            (ids[0], 'passage', 1, 'the passage that matches', _unit(0.8, 0.2)),
            (ids[1], 'profile', 0, 'Useful when: also never shown. Covers: x', _unit(0.9, 0.1)),
            (ids[1], 'passage', 0, 'opening of page two', _unit(0.0, 0.0, 1.0)),
        ]
        for cid, kind, idx, body, emb in rows:
            db.session.execute(text(
                "INSERT INTO content_chunks (content_id, user_id, kind, chunk_index, text, embedding, embedding_model) "
                "VALUES (:c, :u, :k, :i, :t, CAST(:e AS vector), 'm')"),
                {"c": cid, "u": test_user['id'], "k": kind, "i": idx, "t": body, "e": _vec_literal(emb)})
        db.session.commit()
        with patch('services.hybrid_search.active_embedding_model_name', return_value='m'):
            for found in (retrieve(db.session, test_user['id'], [query], k=10),
                          retrieve_with_unchunked(db.session, test_user['id'], query, k=10)[0]):
                by_id = {r['content_id']: r for r in found}
                assert by_id[ids[0]]['passage'] == 'the passage that matches'
                assert by_id[ids[1]]['passage'] == 'opening of page two'
                assert by_id[ids[0]]['similarity'] > 0.99          # still ranked by its profile row
                assert not any('Useful when' in (r['passage'] or '') for r in found)
        db.session.rollback()
