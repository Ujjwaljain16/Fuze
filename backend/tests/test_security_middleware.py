import pytest
from flask import Response
from middleware.security_middleware import (
    validate_input,
    is_web_url,
    add_security_headers,
    validate_user_owns_resource
)


def test_validate_input_natural_text_allowed():
    """Verify natural technical text containing SQL keywords is NOT falsely flagged"""
    is_valid, error = validate_input({
        'title': 'How SELECT and JOIN work in PostgreSQL',
        'description': 'Tutorial about SQL queries'
    })
    assert is_valid is True
    assert error == ""


@pytest.mark.parametrize('title', [
    'How to execute a query', 'DROP TABLE explained', 'What does onclick= do', '<script> tags, explained',
])
def test_titles_about_sql_and_javascript_are_accepted(title):
    assert validate_input({'title': title, 'tags': [title]}) == (True, "")


def test_length_is_checked_inside_nested_values():
    is_valid, error = validate_input({'tasks': [{'title': 'fine'}, {'title': 'x' * 10001}]})
    assert is_valid is False
    assert 'title' in error
    assert validate_input({'tags': ['x' * 10001]})[0] is False


@pytest.mark.parametrize('url,ok', [
    ('https://example.com/a?b=1', True), ('HTTP://example.com', True), ('http://localhost:3000/x', True),
    ('javascript:alert(1)', False), ('java\tscript:alert(1)', False), ('data:text/html,x', False),
    ('file:///etc/passwd', False), ('example.com', False), ('https://', False), ('http://[bad', False),
    ('', False), (None, False), (5, False),
])
def test_is_web_url(url, ok):
    assert is_web_url(url) is ok


def test_add_security_headers():
    """Verify modern security headers are added to response"""
    resp = Response("OK")
    resp = add_security_headers(resp)
    assert resp.headers.get('X-Content-Type-Options') == 'nosniff'
    assert resp.headers.get('X-Frame-Options') == 'DENY'
    assert 'max-age=31536000' in resp.headers.get('Strict-Transport-Security', '')
    assert 'same-origin' in resp.headers.get('Cross-Origin-Opener-Policy', '')
    assert 'X-XSS-Protection' not in resp.headers


def test_validate_user_owns_resource():
    assert validate_user_owns_resource(10, 10) is True
    assert validate_user_owns_resource(10, 20) is False
