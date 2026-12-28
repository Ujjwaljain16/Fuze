"""Old sessions are cleaned up, and a password check holds no database connection."""
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from core.sessions import delete_expired_sessions
from models import TokenFamily, db
from services.auth_service import AuthService


def test_only_sessions_nobody_can_continue_are_deleted(app, test_user):
    now, lifetime = datetime.utcnow(), app.config['JWT_REFRESH_TOKEN_EXPIRES']
    ages = {'in-use': timedelta(0), 'almost-out': lifetime - timedelta(hours=1), 'run-out': lifetime + timedelta(days=2)}
    with app.app_context():
        for name, age in ages.items():
            db.session.add(TokenFamily(user_id=test_user['id'], family_id=name, current_jti=name, last_used_at=now - age))
        db.session.commit()
        delete_expired_sessions(now)
        left = {f.family_id for f in db.session.query(TokenFamily).filter(TokenFamily.family_id.in_(ages))}
    assert left == {'in-use', 'almost-out'}


@pytest.mark.parametrize('pruned,cleaned', [(0, 1), (None, 0)])     # None: already done today
def test_sessions_are_cleaned_up_once_a_day(app, pruned, cleaned):
    from services import pipeline_reconciler as reconciler

    class OnePass:
        def __init__(self):
            self.answers = iter([False, True])

        def wait(self, _):
            return next(self.answers)
    with patch.object(reconciler, 'reconcile'), patch.object(reconciler, 'prune_bookmark_events', return_value=pruned), \
         patch('core.sessions.delete_expired_sessions') as clean:
        reconciler.run_forever(app, stop_event=OnePass())
    assert clean.call_count == cleaned


@pytest.mark.parametrize('password_is_right', [True, False])
def test_the_connection_is_free_while_a_password_is_checked(client, test_user, password_is_right):
    check, held = AuthService.verify_password, []

    def slow_check(self, password_hash, password):
        held.append(db.session().in_transaction())
        return check(self, password_hash, password)
    with patch.object(AuthService, 'verify_password', slow_check):
        response = client.post('/api/auth/login', json={'email': test_user['email'],
                                                        'password': test_user['password'] if password_is_right else 'wrong'})
    assert (response.status_code, held) == (200 if password_is_right else 401, [False])


def test_the_connection_is_free_for_an_unknown_account_too(client):
    held = []
    with patch('blueprints.auth._constant_time_fail', lambda _: held.append(db.session().in_transaction())):
        assert client.post('/api/auth/login', json={'email': 'no-such-account@example.com', 'password': 'x'}).status_code == 401
    assert held == [False]
