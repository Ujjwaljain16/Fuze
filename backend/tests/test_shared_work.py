"""Identical saves reuse vectors and the AI description; anything that differs, or a private note, does not."""
import uuid
from unittest.mock import patch

import numpy as np
import pytest
from sqlalchemy import text

from models import ContentAnalysis, SavedContent, User, db
from scrapers.models import compute_content_hash
from services import bookmark_processing_service as pipeline
from services.content_profile import analysis_payload

PROFILE = {'summary': 'About vectors.', 'teaches_or_solves': ['storing vectors'], 'key_concepts': ['pgvector'],
           'use_when': 'You need vector search.', 'audience_level': 'mixed', 'content_type': 'article', 'technologies': []}
PAGE = 'Vectors live in Postgres. ' * 200


@pytest.fixture
def save(app):
    """Saves a page as a new user; described=True gives it a finished description."""
    def _save(url, title='Vectors', body=PAGE, notes='', described=False):
        tag = uuid.uuid4().hex[:10]
        user = User(username=tag, email=f'{tag}@example.com', password_hash='x')
        db.session.add(user)
        db.session.flush()
        bookmark = SavedContent(user_id=user.id, url=url, title=title, extracted_text=body, notes=notes,
                                content_hash=compute_content_hash(body), strategy_used='HTTP', scrape_status='SUCCESS')
        db.session.add(bookmark)
        db.session.flush()
        if described:
            bookmark.analysis_status = 'SUCCESS'
            db.session.add(ContentAnalysis(content_id=bookmark.id, analysis_data=analysis_payload(PROFILE, 'gemini')))
        db.session.commit()
        return bookmark.id, user.id
    with app.app_context():
        yield _save


def _embed(bookmark_id, user_id):
    """Index one bookmark. Returns (passages the model encoded, whether an AI description was asked for)."""
    encoded = []

    def batch(texts):
        encoded.extend(texts)
        return np.random.default_rng(len(encoded)).normal(size=(len(texts), 384)).astype(np.float32)

    with patch.object(pipeline, 'get_embedding', return_value=np.ones(384, dtype=np.float32)), \
         patch('utils.embedding_utils.get_embedding', return_value=np.ones(384, dtype=np.float32)), \
         patch('services.hybrid_search.get_embeddings_batch', side_effect=batch), \
         patch('services.task_queue.get_queue'), patch('services.task_queue.enqueue_unique') as job:
        pipeline.generate_embedding_task(bookmark_id, user_id)
    db.session.expire_all()
    return encoded, job.called


def _url():
    return f'https://e.com/{uuid.uuid4().hex}'


def test_the_same_page_is_described_once(save):
    url = _url()
    save(url, described=True)
    second = save(url)
    _, asked = _embed(*second)
    assert not asked
    bookmark = db.session.get(SavedContent, second[0])
    assert bookmark.analysis_status == 'SUCCESS' and bookmark.analyzed_at
    stored = ContentAnalysis.query.filter_by(content_id=second[0]).one()
    assert stored.analysis_data['summary'] == PROFILE['summary'] and stored.key_concepts == 'pgvector'


@pytest.mark.parametrize('first, second', [
    ({'notes': 'my private plan'}, {}),                     # described with someone's note in the prompt
    ({}, {'notes': 'for my thesis on search'}),             # this owner's note should shape the description
    ({'title': 'A title its owner typed'}, {}),
    ({}, {'body': PAGE + 'One more line.'}),
])
def test_anything_that_differs_gets_its_own_description(save, first, second):
    url = _url()
    save(url, described=True, **first)
    mine = save(url, **second)
    _, asked = _embed(*mine)
    assert asked
    assert ContentAnalysis.query.filter_by(content_id=mine[0]).count() == 0


def test_the_same_text_at_another_address_gets_its_own_description(save):
    save(_url(), described=True)
    assert _embed(*save(_url()))[1]


def test_the_same_passages_are_encoded_once(save):
    if db.engine.dialect.name != 'postgresql':
        pytest.skip('needs Postgres (run with TEST_DATABASE_URL=postgresql://...localhost...)')
    url, tag = _url(), uuid.uuid4().hex
    body = f'{tag} {PAGE}'
    first, second, noted = save(url, body=body), save(url, body=body), save(url, body=body, notes='A thought of my own.')

    def vectors(bookmark_id):
        return db.session.execute(text("SELECT chunk_index, text, embedding::text FROM content_chunks WHERE content_id = :i "
                                       "AND kind = 'passage' ORDER BY chunk_index"), {'i': bookmark_id}).all()

    encoded, _ = _embed(*first)
    assert len(encoded) == len(vectors(first[0])) > 3
    assert _embed(*second)[0] == []
    assert vectors(second[0]) == vectors(first[0])
    encoded, _ = _embed(*noted)                              # only the passages that contain the note
    assert encoded and all('A thought of my own.' in p for p in encoded)
    assert len(vectors(noted[0])) >= len(vectors(first[0]))
