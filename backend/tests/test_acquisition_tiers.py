"""Escalation tiers after our own fetch: the remote reader and the Wayback Machine. All network
calls are mocked."""
from contextlib import ExitStack
from unittest.mock import patch

import pytest
import requests

from scrapers.fetchers import archive_fetcher as af
from scrapers.fetchers import reader_fetcher as rf
from scrapers.fetchers.archive_fetcher import ArchiveFetcher, ArchiveResult, Snapshot
from scrapers.fetchers.reader_fetcher import ReaderFetcher, ReaderResult
from scrapers.models import FetchMetadata, RawFetchResult
from scrapers.safe_http import SafeResponse
from scrapers.url_safety import is_shareable_with_third_party

ARTICLE = " ".join(["Vector indexes trade a little recall for a lot of speed on large embedding sets."] * 30)
JS_SHELL = b'<html><head><title>App</title></head><body><div id="root"></div><script>window.__NEXT_DATA__={}</script></body></html>'
CHALLENGE = b"<html><head><title>Just a moment...</title></head><body>Checking your browser before accessing</body></html>"


def _page(body: bytes, status: int = 200, url: str = "https://example.com/post") -> RawFetchResult:
    meta = FetchMetadata(strategy="HTTP", attempts=1, http_status=status, redirected=False)
    return RawFetchResult(url=url, final_url=url, http_status=status, headers={}, raw_content=body, fetch_metadata=meta)


def _reader_ok(content=ARTICLE, title="Vector indexes", **kw) -> ReaderResult:
    return ReaderResult(ok=True, content=content, title=title, final_url="https://example.com/post",
                        http_status=200, **kw)


@pytest.fixture
def tiers_on(monkeypatch):
    monkeypatch.setenv("ENABLE_READER_FALLBACK", "true")


def _engine(stack: ExitStack, http_page: RawFetchResult, reader_result=None, robots_ok=True):
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    engine = ContentAcquisitionEngine()
    stack.enter_context(patch("scrapers.acquisition_engine.is_safe_url", return_value=True))
    stack.enter_context(patch("scrapers.source_adapters.fetch_from_source", return_value=None))
    stack.enter_context(patch.object(engine.robots_manager, "can_fetch", return_value=robots_ok))
    stack.enter_context(patch("scrapers.rate_limiter.DomainRateLimiter.acquire", return_value=(True, 0.0)))
    stack.enter_context(patch("core.circuit_breaker.RedisCircuitBreaker.allow_request", return_value=True))
    stack.enter_context(patch.object(engine.fetchers["HTTP"], "fetch", return_value=http_page))
    reader = stack.enter_context(patch.object(engine.reader, "fetch", return_value=reader_result or _reader_ok()))
    return engine, reader


# --- what may be sent to a third party ------------------------------------------------------

@pytest.mark.parametrize("url,shareable", [
    ("https://example.com/post?utm_source=x&page=2", True),
    ("https://example.com/post?author=jane&design=dark", True),
    ("https://bucket.s3.amazonaws.com/f.pdf?X-Amz-Signature=abc&X-Amz-Credential=k", False),
    ("https://example.com/reset?token=abc", False),
    ("https://docs.example.com/d/1?key=abc", False),
    ("https://example.com/share?access_token=abc", False),
    ("https://example.com/cb?code=abc", False),
    ("https://user:pw@example.com/", False),
    ("ftp://example.com/file", False),
])
def test_only_urls_without_secrets_are_shared(url, shareable):
    assert is_shareable_with_third_party(url) is shareable


# --- the reader fetcher ---------------------------------------------------------------------

def _json_response(payload, status=200):
    import json
    return SafeResponse(url="https://r.jina.ai/x", status_code=status,
                        headers={"Content-Type": "application/json"}, content=json.dumps(payload).encode())


@pytest.fixture
def public_url():
    with patch("scrapers.url_safety.is_safe_url", return_value=True):
        yield


def test_reader_sends_only_the_url_with_privacy_headers(public_url, monkeypatch):
    monkeypatch.setenv("READER_API_KEY", "test-reader-key")
    payload = {"code": 200, "data": {"title": "Post", "content": ARTICLE, "url": "https://example.com/post",
                                     "httpStatus": 200, "publishedTime": "2026-01-02",
                                     "metadata": {"author": "Jane", "og:image": "https://example.com/i.png"}}}
    with patch.object(rf, "safe_get", return_value=_json_response(payload)) as get:
        result = ReaderFetcher().fetch("https://example.com/post?page=2#comments")
    assert result.ok and result.title == "Post" and result.author == "Jane" and result.published_at == "2026-01-02"
    url = get.call_args.args[0]
    assert url == "https://r.jina.ai/https://example.com/post?page=2"  # no fragment
    headers = get.call_args.kwargs["headers"]
    assert headers["X-No-Cache"] == "true" and headers["DNT"] == "1" and headers["X-Robots-Txt"] == "FuzeBot"
    assert headers["Authorization"] == "Bearer test-reader-key"
    assert get.call_args.kwargs["max_bytes"] == rf.MAX_READER_BYTES
    assert get.call_args.kwargs["timeout"] == rf.DEFAULT_TIMEOUT_SECONDS


def test_reader_never_sees_internal_or_secret_urls():
    with patch.object(rf, "safe_get") as get:
        # A real DNS check: localhost is internal.
        assert ReaderFetcher().fetch("http://localhost:6379/").error == "url_not_shareable"
        with patch("scrapers.url_safety.is_safe_url", return_value=True):
            assert ReaderFetcher().fetch("https://example.com/r?token=abc").error == "url_not_shareable"
    get.assert_not_called()


@pytest.mark.parametrize("side_effect,status,retryable", [
    (requests.Timeout("read timed out"), None, True),
    (requests.ConnectionError("reset"), None, True),
    (None, 429, True),
    (None, 503, True),
    (None, 402, False),  # out of balance: retrying won't help
    (None, 401, True),  # our address is refused without a key: says nothing about the page
    (None, 422, False),
])
def test_reader_failures_and_retryability(public_url, side_effect, status, retryable):
    response = None if side_effect else _json_response({"code": status, "message": "nope", "data": None}, status)
    with patch.object(rf, "safe_get", side_effect=side_effect, return_value=response):
        result = ReaderFetcher().fetch("https://example.com/post")
    assert not result.ok and result.retryable is retryable


def test_reader_reports_the_target_status(public_url):
    payload = {"code": 200, "data": {"title": "Home", "content": "fallback page", "httpStatus": 404}}
    with patch.object(rf, "safe_get", return_value=_json_response(payload)):
        result = ReaderFetcher().fetch("https://example.com/gone")
    assert not result.ok and result.http_status == 404 and not result.retryable


# --- escalation in the engine ---------------------------------------------------------------

@pytest.mark.parametrize("http_page,reason", [
    (_page(JS_SHELL), "hydration shell"),
    (_page(b"<html><head><title>Hi</title></head><body><p>Loading...</p></body></html>"), "thin"),
    (_page(CHALLENGE), "challenge page"),
    (_page(CHALLENGE, status=403), "challenge served as 403"),
    (_page(b"Forbidden", status=403), "bot UA refused"),
])
def test_reader_recovers_pages_our_fetch_could_not(tiers_on, http_page, reason):
    with ExitStack() as stack:
        engine, reader = _engine(stack, http_page)
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_called_once_with("https://example.com/post")
    assert doc.outcome == "ok", reason
    assert doc.fetch_metadata.strategy == "READER"
    assert doc.metadata.field_provenance["body"] == "READER" and doc.metadata.field_provenance["title"] == "READER"
    assert "Vector indexes trade" in doc.markdown_content
    assert doc.provider_raw_payload["reader"]["service"] == "jina"


def test_good_pages_never_reach_the_reader(tiers_on):
    html = f"<html><head><title>Post</title></head><body><article><h1>Post</h1><p>{ARTICLE}</p></article></body></html>"
    with ExitStack() as stack:
        engine, reader = _engine(stack, _page(html.encode()))
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()
    assert doc.outcome == "ok" and doc.fetch_metadata.strategy == "HTTP"


@pytest.mark.parametrize("status", [404, 410, 500, 503, 429])
def test_gone_and_erroring_pages_skip_the_reader(tiers_on, status):
    with ExitStack() as stack:
        engine, reader = _engine(stack, _page(b"<html><body>Error</body></html>", status=status))
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()
    assert doc.outcome == "failed" and doc.retryable is (status >= 500 or status == 429)


def test_robots_disallow_is_not_bypassed_by_the_reader(tiers_on):
    with ExitStack() as stack:
        engine, reader = _engine(stack, _page(JS_SHELL), robots_ok=False)
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()
    assert doc.outcome == "disallowed"


def test_unsafe_urls_never_reach_the_reader(tiers_on):
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    engine = ContentAcquisitionEngine()
    with patch.object(engine.reader, "fetch") as reader, patch.object(engine.fetchers["HTTP"], "fetch") as http:
        doc = engine.acquire_and_normalize("http://169.254.169.254/latest/meta-data/")
    reader.assert_not_called()
    http.assert_not_called()
    assert doc.outcome == "failed"


def test_reader_timeout_on_a_blocked_page_is_retryable(tiers_on):
    timeout = ReaderResult(ok=False, retryable=True, error="reader_timeout")
    with ExitStack() as stack:
        engine, _ = _engine(stack, _page(CHALLENGE), reader_result=timeout)
        doc = engine.acquire_and_normalize("https://example.com/post")
    assert doc.outcome == "blocked" and doc.retryable is True


def test_reader_timeout_on_a_403_is_retryable(tiers_on):
    timeout = ReaderResult(ok=False, retryable=True, error="reader_timeout")
    with ExitStack() as stack:
        engine, _ = _engine(stack, _page(b"Forbidden", status=403), reader_result=timeout)
        doc = engine.acquire_and_normalize("https://example.com/post")
    assert doc.outcome == "failed" and doc.retryable is True


def test_reader_refusal_keeps_the_original_verdict(tiers_on):
    refused = ReaderResult(ok=False, http_status=403, error="target_http_403")
    with ExitStack() as stack:
        engine, _ = _engine(stack, _page(b"Forbidden", status=403), reader_result=refused)
        doc = engine.acquire_and_normalize("https://example.com/post")
    assert doc.outcome == "failed" and doc.retryable is False and doc.fetch_metadata.http_status == 403


def test_thin_page_is_kept_when_the_reader_fails(tiers_on):
    thin = b"<html><head><title>Short note</title></head><body><p>Just a short note here.</p></body></html>"
    with ExitStack() as stack:
        engine, reader = _engine(stack, _page(thin), reader_result=ReaderResult(ok=False, retryable=True))
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_called_once()
    # As before the tiers existed: the thin page is stored rather than failing the bookmark.
    assert doc.outcome == "ok" and doc.fetch_metadata.strategy == "HTTP" and "short note" in doc.markdown_content


def test_reader_challenge_page_is_blocked(tiers_on):
    challenge = _reader_ok(content="Checking your browser before accessing example.com", title="Just a moment...")
    with ExitStack() as stack:
        engine, _ = _engine(stack, _page(b"Forbidden", status=403), reader_result=challenge)
        doc = engine.acquire_and_normalize("https://example.com/post")
    assert doc.outcome == "blocked" and doc.retryable is False


def test_reader_is_rate_limited_by_us(tiers_on):
    with ExitStack() as stack:
        engine, reader = _engine(stack, _page(b"Forbidden", status=403))
        limited = {"https://reader-quota.invalid/": (False, 30.0)}
        # A MagicMock on the class is not bound, so it is called with the URL alone.
        stack.enter_context(patch("scrapers.rate_limiter.DomainRateLimiter.acquire",
                                  side_effect=lambda u: limited.get(u, (True, 0.0))))
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()
    assert doc.outcome == "failed" and doc.retryable is True


def test_tiers_disabled_keeps_plain_http_behaviour(monkeypatch):
    monkeypatch.setenv("ENABLE_READER_FALLBACK", "false")
    from scrapers.fetch_policy import FetchPolicy
    assert FetchPolicy().get_strategy_plan("https://example.com/") == ["HTTP"]
    with ExitStack() as stack:
        engine, reader = _engine(stack, _page(CHALLENGE))
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()
    assert doc.outcome == "blocked" and doc.retryable is False


def test_reader_is_on_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_READER_FALLBACK", raising=False)
    from scrapers.fetch_policy import FetchPolicy
    assert FetchPolicy().get_strategy_plan("https://example.com/")[:2] == ["HTTP", "READER"]


# --- the archive tier -----------------------------------------------------------------------

ARCHIVED_HTML = (f"<html><head><title>Old post</title></head><body><article><h1>Old post</h1>"
                 f"<p>{ARTICLE}</p></article></body></html>").encode()
AVAILABLE = {"url": "example.com/post", "archived_snapshots": {"closest": {
    "status": "200", "available": True, "timestamp": "20250314092653",
    "url": "http://web.archive.org/web/20250314092653/https://example.com/post"}}}


@pytest.fixture
def archive_on(monkeypatch):
    monkeypatch.setenv("ENABLE_ARCHIVE_FALLBACK", "true")


def _snapshot_page() -> ArchiveResult:
    snap = Snapshot("20250314092653", "https://web.archive.org/web/20250314092653/https://example.com/post",
                    "https://web.archive.org/web/20250314092653id_/https://example.com/post")
    meta = FetchMetadata(strategy="ARCHIVE", attempts=1, http_status=200, redirected=False)
    page = RawFetchResult(url="https://example.com/post", final_url=snap.raw_url, http_status=200, headers={},
                          raw_content=ARCHIVED_HTML, fetch_metadata=meta)
    return ArchiveResult(snapshot=snap, page=page)


def test_archive_fetches_the_raw_snapshot(public_url):
    raw_url = "https://web.archive.org/web/20250314092653id_/https://example.com/post"
    responses = {
        af.AVAILABILITY_API: _json_response(AVAILABLE),
        raw_url: SafeResponse(url=raw_url, status_code=200, headers={"Content-Type": "text/html"},
                              content=ARCHIVED_HTML),
    }
    with patch.object(af, "safe_get", side_effect=lambda u, **kw: responses[u]) as get:
        result = ArchiveFetcher().fetch("https://example.com/post")
    assert get.call_args_list[0].kwargs["params"] == {"url": "https://example.com/post"}
    assert get.call_args_list[1].kwargs["max_bytes"] == af.MAX_SNAPSHOT_BYTES
    assert result.snapshot.archived_at == "2025-03-14T09:26:53+00:00"
    assert result.page.url == "https://example.com/post" and result.page.raw_content == ARCHIVED_HTML


@pytest.mark.parametrize("payload", [
    {"archived_snapshots": {}},
    {"archived_snapshots": {"closest": {**AVAILABLE["archived_snapshots"]["closest"], "status": "404"}}},
    {"archived_snapshots": {"closest": {**AVAILABLE["archived_snapshots"]["closest"],
                                        "url": "http://evil.example/web/20250314092653/x"}}},
])
def test_archive_without_a_usable_snapshot(public_url, payload):
    with patch.object(af, "safe_get", return_value=_json_response(payload)) as get:
        assert ArchiveFetcher().fetch("https://example.com/post") is None
    assert get.call_count == 1  # never fetched a snapshot


def test_archive_errors_are_swallowed(public_url):
    with patch.object(af, "safe_get", side_effect=requests.Timeout("slow")):
        assert ArchiveFetcher().fetch("https://example.com/post") is None


def test_archive_never_sees_secret_urls():
    with patch.object(af, "safe_get") as get, patch("scrapers.url_safety.is_safe_url", return_value=True):
        assert ArchiveFetcher().fetch("https://example.com/doc?token=abc") is None
    get.assert_not_called()


def _engine_with_archive(stack, http_page, archive_result, reader_result=None):
    engine, reader = _engine(stack, http_page, reader_result)
    archive = stack.enter_context(patch.object(engine.archive, "fetch", return_value=archive_result))
    return engine, reader, archive


@pytest.mark.parametrize("status", [404, 410])
def test_gone_pages_come_back_from_the_archive(archive_on, tiers_on, status):
    with ExitStack() as stack:
        engine, reader, archive = _engine_with_archive(stack, _page(b"Not found", status=status), _snapshot_page())
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()  # a gone page can't be rendered back
    archive.assert_called_once_with("https://example.com/post")
    assert doc.outcome == "ok" and doc.fetch_metadata.strategy == "ARCHIVE"
    assert doc.provider_raw_payload["archive"] == {
        "source": "wayback", "timestamp": "20250314092653", "archived_at": "2025-03-14T09:26:53+00:00",
        "snapshot_url": "https://web.archive.org/web/20250314092653/https://example.com/post"}
    assert doc.metadata.field_provenance["body"] == "ARCHIVE"
    assert doc.canonical_url == "https://example.com/post" and "Vector indexes trade" in doc.markdown_content


def test_blocked_page_tries_reader_then_archive(archive_on, tiers_on):
    refused = ReaderResult(ok=False, http_status=403, error="target_http_403")
    with ExitStack() as stack:
        engine, reader, archive = _engine_with_archive(stack, _page(CHALLENGE), _snapshot_page(), refused)
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_called_once()
    archive.assert_called_once()
    assert doc.outcome == "ok" and doc.fetch_metadata.strategy == "ARCHIVE"


def test_archive_only_without_the_reader(archive_on):
    with ExitStack() as stack:
        engine, reader, archive = _engine_with_archive(stack, _page(b"Forbidden", status=403), _snapshot_page())
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()
    assert doc.outcome == "ok" and doc.fetch_metadata.strategy == "ARCHIVE"


def test_no_snapshot_keeps_the_failure(archive_on, tiers_on):
    with ExitStack() as stack:
        engine, _, archive = _engine_with_archive(stack, _page(b"Not found", status=404), None)
        doc = engine.acquire_and_normalize("https://example.com/post")
    archive.assert_called_once()
    assert doc.outcome == "failed" and doc.retryable is False and doc.fetch_metadata.http_status == 404


def test_reader_timeout_then_no_snapshot_stays_retryable(archive_on, tiers_on):
    timeout = ReaderResult(ok=False, retryable=True, error="reader_timeout")
    with ExitStack() as stack:
        engine, _, archive = _engine_with_archive(stack, _page(CHALLENGE), None, timeout)
        doc = engine.acquire_and_normalize("https://example.com/post")
    archive.assert_called_once()
    assert doc.outcome == "blocked" and doc.retryable is True


@pytest.mark.parametrize("status", [500, 503, 429])
def test_server_errors_are_retried_not_archived(archive_on, tiers_on, status):
    with ExitStack() as stack:
        engine, _, archive = _engine_with_archive(stack, _page(b"oops", status=status), _snapshot_page())
        doc = engine.acquire_and_normalize("https://example.com/post")
    archive.assert_not_called()
    assert doc.outcome == "failed" and doc.retryable is True


def test_thin_live_pages_are_not_archived(archive_on):
    with ExitStack() as stack:
        engine, _, archive = _engine_with_archive(stack, _page(JS_SHELL), _snapshot_page())
        doc = engine.acquire_and_normalize("https://example.com/post")
    archive.assert_not_called()
    assert doc.outcome == "ok" and doc.fetch_metadata.strategy == "HTTP"


def test_robots_disallow_is_not_bypassed_by_the_archive(archive_on):
    with ExitStack() as stack:
        engine, _, archive = _engine_with_archive(stack, _page(b"Not found", status=404), _snapshot_page())
        stack.enter_context(patch.object(engine.robots_manager, "can_fetch", return_value=False))
        doc = engine.acquire_and_normalize("https://example.com/post")
    archive.assert_not_called()
    assert doc.outcome == "disallowed"


def test_all_tiers_in_order_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_READER_FALLBACK", raising=False)
    monkeypatch.delenv("ENABLE_ARCHIVE_FALLBACK", raising=False)
    from scrapers.fetch_policy import FetchPolicy
    assert FetchPolicy().get_strategy_plan("https://example.com/") == ["HTTP", "READER", "ARCHIVE"]


def test_a_dns_failure_is_retried_not_blocked():
    """A flaky resolver used to mark public sites as unsafe for good (BLOCKED, never retried)."""
    import socket
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    from scrapers.url_safety import is_safe_url, is_unresolved_host
    with patch("scrapers.safe_http.socket.getaddrinfo", side_effect=socket.gaierror(11002, "getaddrinfo failed")):
        assert not is_safe_url("https://tc39.es/ecma262/")
        assert is_unresolved_host("https://tc39.es/ecma262/")
        doc = ContentAcquisitionEngine().acquire_and_normalize("https://tc39.es/ecma262/")
    assert doc.outcome == "failed" and doc.retryable


def test_a_private_address_is_still_blocked_not_retried():
    from scrapers.url_safety import is_unresolved_host
    with patch("scrapers.safe_http.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.0.0.5", 0))]):
        assert not is_unresolved_host("https://internal.example/")


# --- what counts against a site -------------------------------------------------------------

@pytest.mark.parametrize("status, counts_as_down", [(404, False), (403, False), (410, False), (429, True), (500, True)])
def test_only_trouble_with_the_site_itself_trips_its_breaker(status, counts_as_down):
    """Five dead links on one site used to stop fetches of every other page there."""
    with ExitStack() as stack:
        engine, _ = _engine(stack, _page(b"<html><title>x</title></html>", status=status))
        failure = stack.enter_context(patch("core.circuit_breaker.RedisCircuitBreaker.record_failure"))
        engine.acquire_and_normalize("https://example.com/post")
        assert failure.called is counts_as_down


def test_a_reader_call_that_never_happened_does_not_keep_the_reader_blocked():
    """Its breaker allows one trial request after an outage; being over our own limit is not an outcome."""
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    with patch("scrapers.acquisition_engine.RedisCircuitBreaker") as breaker, \
         patch("scrapers.acquisition_engine.DomainRateLimiter") as limiter:
        breaker.return_value.allow_request.return_value = True
        limiter.return_value.acquire.return_value = (False, 10.0)
        attempt = ContentAcquisitionEngine()._attempt_reader("https://example.com/post", None)
    assert attempt.retryable
    breaker.return_value.release_probe.assert_called_once()


# --- page encodings -------------------------------------------------------------------------

def _title_of(body: bytes, content_type: str = "text/html") -> str:
    from scrapers.extractor_pipeline import _decode_html
    return _decode_html(body, {"content-type": content_type})


@pytest.mark.parametrize("body, content_type, expected", [
    ("Привет".encode("windows-1251"), "text/html; charset=windows-1251", "Привет"),
    ('<meta charset="shift_jis">日本語'.encode("shift_jis"), "text/html", '<meta charset="shift_jis">日本語'),
    ("naïve “quotes”".encode("cp1252"), "text/html; charset=ISO-8859-1", "naïve “quotes”"),
    ("héllo ✓".encode("utf-8"), "text/html; charset=ISO-8859-1", "héllo ✓"),
    ("ok ✓".encode("utf-8")[:-1], "text/html", "ok "),                       # cut off mid-character
    ("ab".encode() + b"\xff" + "✓".encode("utf-8"), "text/html; charset=utf-8", "ab\ufffd✓"),
    ("ab".encode() + b"\xe9!", "text/html; charset=no-such-charset", "abé!"),
])
def test_pages_are_read_in_the_charset_they_use(body, content_type, expected):
    assert _title_of(body, content_type) == expected


# --- documents that are not web pages -------------------------------------------------------

# Long enough that, read as text, it passes the quality bar the way real PDFs did.
PDF_BYTES = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n" + b"15 0 obj << /Length 1535 /Filter /FlateDecode >> stream x\x9c\xed endstream endobj " * 400
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"IDAT chunk data with bytes that decode as words " * 400


def _file(body: bytes, content_type: str) -> RawFetchResult:
    from dataclasses import replace
    return replace(_page(body), headers={"Content-Type": content_type})


@pytest.mark.parametrize("http_page", [
    _file(PDF_BYTES, "application/pdf"),
    _file(PDF_BYTES, "application/octet-stream"),
    _file(PNG_BYTES, "image/png"),
])
def test_documents_go_to_the_reader_instead_of_being_parsed_as_html(tiers_on, http_page):
    with ExitStack() as stack:
        engine, reader = _engine(stack, http_page)
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_called_once_with("https://example.com/post")
    assert doc.outcome == "ok" and doc.fetch_metadata.strategy == "READER"
    assert "Vector indexes trade" in doc.markdown_content


def test_a_document_the_reader_cannot_read_is_a_failure_not_binary_text(tiers_on):
    with ExitStack() as stack:
        engine, _ = _engine(stack, _file(PDF_BYTES, "application/pdf"),
                            reader_result=ReaderResult(ok=False, http_status=None, error="unsupported"))
        doc = engine.acquire_and_normalize("https://example.com/post")
    assert doc.outcome == "failed" and doc.retryable is False
    assert "endstream" not in doc.markdown_content


@pytest.mark.parametrize("headers", [{"Content-Type": "application/pdf"}, {}])
def test_an_archived_copy_of_a_document_is_a_failure_not_binary_text(archive_on, tiers_on, headers):
    from dataclasses import replace
    archived = _snapshot_page()
    archived = replace(archived, page=replace(archived.page, raw_content=PDF_BYTES, headers=headers))
    with ExitStack() as stack:
        engine, _, archive = _engine_with_archive(
            stack, _page(b"Forbidden", status=403), archived,
            ReaderResult(ok=False, http_status=None, error="timeout"))
        doc = engine.acquire_and_normalize("https://example.com/post")
    archive.assert_called_once()
    assert doc.outcome == "failed"
    assert "endstream" not in doc.markdown_content


def test_a_document_without_the_reader_is_a_failure_not_binary_text(monkeypatch):
    monkeypatch.setenv("ENABLE_READER_FALLBACK", "false")
    with ExitStack() as stack:
        engine, reader = _engine(stack, _file(PDF_BYTES, "application/pdf"))
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()
    assert doc.outcome == "failed" and doc.markdown_content == ""


@pytest.mark.parametrize("content_type", ["text/html; charset=utf-8", "application/xhtml+xml", "text/plain", ""])
def test_html_and_text_responses_are_still_parsed(tiers_on, content_type):
    html = f"<html><head><title>Post</title></head><body><article><h1>Post</h1><p>{ARTICLE}</p></article></body></html>"
    with ExitStack() as stack:
        engine, reader = _engine(stack, _file(html.encode(), content_type))
        doc = engine.acquire_and_normalize("https://example.com/post")
    reader.assert_not_called()
    assert doc.outcome == "ok" and doc.fetch_metadata.strategy == "HTTP"


@pytest.mark.parametrize("waits", [True, False])
def test_a_background_job_waits_for_a_site_that_is_being_read_too_fast(waits):
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    engine = ContentAcquisitionEngine()
    with patch("scrapers.acquisition_engine.is_safe_url", return_value=True), \
         patch.object(engine, "_acquire_from_source_api", return_value=None), \
         patch.object(engine.robots_manager, "can_fetch", return_value=True), \
         patch.object(engine.rate_limiter, "acquire", side_effect=[(False, 3.5), (True, 0.0)]) as acquire, \
         patch.object(engine.fetch_policy, "get_strategy_plan", return_value=[]), \
         patch("scrapers.acquisition_engine.time.sleep") as sleep:
        engine.acquire_and_normalize("https://example.com/post", wait_for_turn=waits)
    assert acquire.call_count == (2 if waits else 1)
    assert [c.args for c in sleep.call_args_list] == ([(3.5,)] if waits else [])
