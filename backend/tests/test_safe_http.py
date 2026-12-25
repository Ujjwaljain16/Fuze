"""Server-side fetches of user URLs must never reach internal addresses."""
import gzip
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest
import requests

from scrapers import safe_http
from scrapers.safe_http import UnsafeURLError, is_public_ip, safe_get


def _addrinfo(*ips):
    return [(socket.AF_INET6 if ':' in ip else socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 0)) for ip in ips]


@pytest.mark.parametrize('ip,public', [
    ('93.184.216.34', True), ('127.0.0.1', False), ('10.1.2.3', False), ('169.254.169.254', False),
    ('100.64.0.1', False), ('::1', False), ('::ffff:127.0.0.1', False), ('fd00::1', False), ('224.0.0.1', False),
    ('2606:4700::1111', True),
])
def test_address_policy(ip, public):
    assert is_public_ip(ip) is public


@pytest.mark.parametrize('url', ['file:///etc/passwd', 'gopher://x/', 'http://user:pw@example.com/', 'http:///nohost'])
def test_rejects_disallowed_urls(url):
    with pytest.raises(UnsafeURLError):
        safe_get(url)


def test_host_with_any_internal_address_is_rejected():
    with patch('scrapers.safe_http.socket.getaddrinfo', return_value=_addrinfo('93.184.216.34', '10.0.0.5')), \
         patch.object(safe_http, '_fetch_once') as fetch:
        with pytest.raises(UnsafeURLError):
            safe_get('http://split-horizon.example/')
    fetch.assert_not_called()


def test_connects_to_the_address_that_was_checked():
    """DNS rebinding: a second lookup returning 127.0.0.1 must not be used for the connection."""
    answers = iter([_addrinfo('93.184.216.34'), _addrinfo('127.0.0.1')])
    with patch('scrapers.safe_http.socket.getaddrinfo', side_effect=lambda *a, **k: next(answers)), \
         patch.object(safe_http, '_fetch_once', return_value=(200, {}, b'ok', False)) as fetch:
        safe_get('http://rebind.example/')
    assert fetch.call_args.args[1] == '93.184.216.34'


def test_redirect_to_internal_address_is_blocked():
    def resolve(host, *a, **k):
        return _addrinfo('93.184.216.34' if host == 'public.example' else '127.0.0.1')
    with patch('scrapers.safe_http.socket.getaddrinfo', side_effect=resolve), \
         patch.object(safe_http, '_fetch_once', return_value=(302, {'Location': 'http://internal.example/admin'}, b'', False)):
        with pytest.raises(UnsafeURLError):
            safe_get('http://public.example/')


class _Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = b'<p>' + b'x' * 2000 + b'</p>'
        if self.path == '/gzip':
            body = gzip.compress(body)
            self.send_response(200)
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == '/chunked':
            self.protocol_version = 'HTTP/1.1'
            self.send_response(200)
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            for part in (body[:700], body[700:]):
                self.wfile.write(b'%x\r\n%s\r\n' % (len(part), part))
            self.wfile.write(b'0\r\n\r\n')
        elif self.path == '/drip':
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(200):
                    self.wfile.write(b'.')
                    time.sleep(0.05)
            except OSError:
                pass
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)


@pytest.fixture
def site():
    server = ThreadingHTTPServer(('127.0.0.1', 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with patch('scrapers.safe_http.is_public_ip', return_value=True):
        yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize('path', ['/plain', '/gzip', '/chunked'])
def test_the_whole_body_is_read_and_can_be_capped(site, path):
    whole = safe_get(site + path)
    assert whole.content == b'<p>' + b'x' * 2000 + b'</p>' and not whole.truncated
    capped = safe_get(site + path, max_bytes=1000)
    assert capped.content == b'<p>' + b'x' * 997 and capped.truncated


def test_a_page_sent_a_byte_at_a_time_is_abandoned(site, monkeypatch):
    """Each byte arrived within the read timeout, so such a download could last for hours."""
    monkeypatch.setattr(safe_http, 'TOTAL_SECONDS', 0.5)
    started = time.monotonic()
    with pytest.raises(requests.Timeout):
        safe_get(site + '/drip')
    assert time.monotonic() - started < 3


def test_robots_txt_is_not_fetched_for_unsafe_hosts():
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    engine = ContentAcquisitionEngine()
    with patch.object(engine.robots_manager, 'can_fetch') as can_fetch, \
         patch('scrapers.rate_limiter.DomainRateLimiter.acquire', return_value=(True, 0.0)):
        doc = engine.acquire_and_normalize('http://169.254.169.254/latest/meta-data/')
    can_fetch.assert_not_called()
    assert doc.markdown_content == ''


@pytest.mark.parametrize('status, remembered', [(404, True), (403, True), (503, False)])
def test_a_missing_robots_txt_is_remembered(status, remembered):
    from unittest.mock import MagicMock
    from scrapers.robots_manager import RobotsManager
    manager = RobotsManager()
    manager._redis = MagicMock()
    manager._redis.get.return_value = None
    with patch('scrapers.safe_http.safe_get', return_value=safe_http.SafeResponse('u', status, {}, b'nope')):
        assert manager.can_fetch('https://example.com/a') is True
    assert manager._redis.setex.called is remembered
