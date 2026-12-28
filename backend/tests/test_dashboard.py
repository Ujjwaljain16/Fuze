"""
Unit tests for dashboard blueprint
"""

import pytest

@pytest.mark.unit
@pytest.mark.requires_db
class TestDashboard:
    """Test dashboard summary endpoint"""

    def test_get_dashboard_summary_success(self, client, auth_headers, test_user):
        """Test getting aggregated dashboard summary"""
        response = client.get('/api/dashboard/summary', headers=auth_headers)
        assert response.status_code == 200
        data = response.json

        assert 'profile' in data
        assert data['profile']['id'] == test_user['id']
        assert 'apiKeyStatus' in data
        assert 'stats' in data
        assert 'recentBookmarks' in data
        assert 'recentProjects' in data
        assert 'totalBookmarks' in data
        assert 'totalProjects' in data


@pytest.mark.unit
class TestStatChanges:
    """The change line under the stat cards must say only what the numbers support."""

    def test_a_bulk_import_in_the_first_week_is_not_called_plus_100_percent(self):
        from blueprints.dashboard import stat_changes
        changes = stat_changes(saved_this_week=238, saved_last_week=0)
        assert changes['total_bookmarks'] == {'change': '+238 this week', 'change_value': 238}
        assert changes['weekly_saves'] == {'change': '', 'change_value': 0}   # no earlier week to compare with

    def test_weekly_saves_compare_with_the_week_before(self):
        from blueprints.dashboard import stat_changes
        assert stat_changes(15, 10)['weekly_saves'] == {'change': '+50% vs last week', 'change_value': 50}
        assert stat_changes(5, 10)['weekly_saves'] == {'change': '-50% vs last week', 'change_value': -50}
        assert stat_changes(10, 10)['weekly_saves'] == {'change': '+0% vs last week', 'change_value': 0}

    def test_a_quiet_week_shows_no_change(self):
        from blueprints.dashboard import stat_changes
        changes = stat_changes(0, 0)
        assert changes['total_bookmarks']['change'] == '' and changes['weekly_saves']['change'] == ''
        assert stat_changes(0, 8)['weekly_saves'] == {'change': '-100% vs last week', 'change_value': -100}


@pytest.mark.unit
@pytest.mark.requires_db
def test_the_pipeline_counters_add_up_to_the_total(app, client, auth_headers, test_user):
    """Bookmarks whose page could not be read were in no counter, so 207 + 5 showed against a total of 238."""
    from datetime import datetime
    from models import db, SavedContent
    now = datetime.utcnow()
    with app.app_context():
        SavedContent.query.filter_by(user_id=test_user['id']).delete()
        rows = [
            dict(scrape_status='SUCCESS', embedding_status='SUCCESS', analysis_status='SUCCESS', extracted_text='text'),
            dict(scrape_status='SUCCESS', embedding_status='SUCCESS', analysis_status='SUCCESS', extracted_text='text'),
            dict(scrape_status='SUCCESS', embedding_status='SUCCESS', analysis_status='PENDING', extracted_text='text'),
            dict(scrape_status='DISALLOWED', embedding_status='SUCCESS', analysis_status='PENDING', extracted_text=None),
            dict(scrape_status='FAILED_FETCH', embedding_status='SUCCESS', analysis_status='PENDING', extracted_text=''),
            dict(scrape_status='BLOCKED', embedding_status='SUCCESS', analysis_status='PENDING', extracted_text=None),
            dict(scrape_status='PENDING', embedding_status='PENDING', analysis_status='PENDING', extracted_text=None),
            dict(scrape_status='SUCCESS', embedding_status='PENDING', analysis_status='PENDING', extracted_text='text'),
        ]
        for i, fields in enumerate(rows):
            db.session.add(SavedContent(user_id=test_user['id'], url=f'https://e.com/pipeline/{i}', title=f't{i}',
                                        saved_at=now, **fields))
        db.session.commit()
    data = client.get('/api/dashboard/summary', headers=auth_headers).json
    stages = data['pipeline_stats']
    assert stages == {'scraping': 1, 'embedding': 1, 'analyzing': 1, 'analyzed': 2, 'unreadable': 3}
    assert sum(stages.values()) == len(rows) == data['stats']['total_bookmarks']['value']


def test_every_bookmark_is_in_exactly_one_stage_and_the_rate_is_done_over_total(app, client, auth_headers, test_user):
    """249 bookmarks showed stages adding up to 243, and "Fully processed" read 89% against 217 done (87%):
    failed embeddings, failed analyses and pages read with no text were in no stage, a failed read still being
    indexed was in two, and the rate counted bookmarks that were read and embedded, not done."""
    from datetime import datetime
    from models import db, SavedContent
    now = datetime.utcnow()
    rows = [  # (scrape, embedding, analysis, text) -> the one stage it belongs to
        (('SUCCESS', 'SUCCESS', 'SUCCESS', 'text'), 'analyzed'),
        (('DISALLOWED', 'SUCCESS', 'SUCCESS', None), 'analyzed'),        # analysed from its title and notes
        (('SUCCESS', 'FAILED', 'PENDING', 'text'), 'embedding'),         # the reconciler retries the embedding
        (('SUCCESS', 'SUCCESS', 'FAILED', 'text'), 'analyzing'),         # ...and the analysis
        (('SUCCESS', 'SUCCESS', 'GAVE_UP', 'text'), 'analyzed'),         # searchable by its text; not tried again
        (('SUCCESS', 'SUCCESS', 'PENDING', ''), 'unreadable'),           # read, but no text came back
        (('FAILED_FETCH', 'PENDING', 'PENDING', None), 'unreadable'),    # was counted as indexing too
        (('FAILED_FETCH', 'SUCCESS', 'PENDING', 'text'), 'analyzing'),   # read in part, and tried again later
        (('PENDING', 'PENDING', 'FAILED', None), 'scraping'),
    ]
    with app.app_context():
        SavedContent.query.filter_by(user_id=test_user['id']).delete()
        for i, ((scrape, embedding, analysis, text), _) in enumerate(rows):
            db.session.add(SavedContent(user_id=test_user['id'], url=f'https://e.com/stage/{i}', title=f't{i}',
                                        saved_at=now, scrape_status=scrape, embedding_status=embedding,
                                        analysis_status=analysis, extracted_text=text))
        db.session.commit()

    data = client.get('/api/dashboard/summary', headers=auth_headers).json
    stages = data['pipeline_stats']
    expected = {stage: sum(1 for _, s in rows if s == stage)
                for stage in ('scraping', 'embedding', 'analyzing', 'analyzed', 'unreadable')}
    assert stages == expected
    assert sum(stages.values()) == len(rows) == data['stats']['total_bookmarks']['value']
    assert data['stats']['success_rate']['value'] == round(stages['analyzed'] / len(rows) * 100, 1)


def test_the_project_count_is_the_users_own_and_costs_no_extra_query(app, client, auth_headers, test_user):
    """Every statement is a round trip to the database, so the count rides along in the stats statement."""
    import re
    from sqlalchemy import event
    from models import db, Project, User
    with app.app_context():
        other = User(username='someone_else', email='else@example.com', password_hash='x')
        db.session.add(other)
        db.session.flush()
        db.session.add_all([Project(user_id=test_user['id'], title=f'mine {i}') for i in range(3)]
                           + [Project(user_id=other.id, title='theirs')])
        db.session.commit()
        engine = db.engine
    statements = []

    def remember(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)
    event.listen(engine, 'before_cursor_execute', remember)
    try:
        response = client.get('/api/dashboard/summary', headers=auth_headers)
    finally:
        event.remove(engine, 'before_cursor_execute', remember)
    assert response.json['stats']['active_projects']['value'] == response.json['totalProjects'] == 3
    assert not [s for s in statements if re.match(r'\s*SELECT count\(projects\.id\)', s, re.I)]
    assert any('saved_content' in s and 'projects' in s for s in statements)
