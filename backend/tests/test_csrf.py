"""A request that is signed in only by its cookie must also prove that it comes from the site."""
import pytest

from config import Config
from utils.unified_config import get_config

PROJECT = {'title': 'Made from a cookie', 'description': 'd', 'technologies': 'Python'}


@pytest.fixture
def cookie_client(app, test_user, monkeypatch):
    # The suite turns the protection off. This uses the value the app really starts with.
    monkeypatch.setitem(app.config, 'JWT_COOKIE_CSRF_PROTECT', Config.JWT_COOKIE_CSRF_PROTECT)
    client = app.test_client()
    signed_in = client.post('/api/auth/login', json={'username': test_user['username'], 'password': test_user['password']})
    assert signed_in.status_code == 200
    return client


def test_a_cookie_alone_cannot_change_anything(cookie_client):
    assert cookie_client.get('/api/projects').status_code == 200       # the cookie does sign them in
    refused = cookie_client.post('/api/projects', json=PROJECT)
    assert refused.status_code == 401
    assert cookie_client.get('/api/projects').json['projects'] == []


def test_a_cookie_with_its_csrf_token_can(cookie_client):
    token = cookie_client.get_cookie('csrf_access_token').value
    made = cookie_client.post('/api/projects', json=PROJECT, headers={'X-CSRF-TOKEN': token})
    assert made.status_code == 201


@pytest.mark.parametrize('environment', ['production', 'development'])
def test_the_protection_is_on_in_every_environment(monkeypatch, environment):
    monkeypatch.setenv('APP_ENV', environment)
    settings = get_config().get_flask_config()
    assert settings['JWT_COOKIE_CSRF_PROTECT'] is True
    assert settings['JWT_COOKIE_HTTPONLY'] is True
