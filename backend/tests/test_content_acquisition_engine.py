"""
Unit & Integration Tests for 5-Stage Content Acquisition Engine & Pipeline Sub-Components.
"""

import pytest
from unittest.mock import MagicMock, patch
from scrapers.models import (
    QualityMetrics, FetchMetadata, RawFetchResult,
    ContentDocument, compute_content_hash
)
from scrapers.quality_evaluator import QualityEvaluator
from scrapers.decision_engine import DecisionEngine
from scrapers.fetch_policy import FetchPolicy
from scrapers.extractors.registry import ExtractorRegistry
from scrapers.extractor_pipeline import ExtractorPipeline
from scrapers.normalizer import MetadataNormalizer
from scrapers.acquisition_engine import ContentAcquisitionEngine
from services.pipeline_orchestrator import PipelineOrchestrator
from core.events import ScrapingCompleted


def test_content_hash_computation():
    text1 = "  # Sample Article\n\nThis is a test article content.  "
    text2 = "# Sample Article\n\nThis is a test article content."
    assert compute_content_hash(text1) == compute_content_hash(text2)
    assert len(compute_content_hash(text1)) == 64


def test_quality_evaluator_multidimensional():
    html = """
    <html>
      <head><title>Clean Engineering Article</title></head>
      <body>
        <article>
          <h1>Clean Engineering Article</h1>
          <p>""" + ("This is high quality article body text with lots of detail. " * 30) + """</p>
        </article>
      </body>
    </html>
    """
    clean_text = "Clean Engineering Article " + ("This is high quality article body text with lots of detail. " * 30)
    evaluator = QualityEvaluator()
    metrics = evaluator.evaluate(html, clean_text, title="Clean Engineering Article")

    assert metrics.score >= 70
    assert metrics.content_density == 100
    assert metrics.metadata_completeness == 100
    assert metrics.structure_quality == 100
    assert metrics.has_title is True
    assert metrics.has_article_body is True
    assert metrics.challenge_detected is False


def test_quality_evaluator_cloudflare_challenge():
    html = "<html><head><title>Just a moment...</title></head><body>Checking your browser before accessing example.com</body></html>"
    evaluator = QualityEvaluator()
    metrics = evaluator.evaluate(html, "Checking your browser before accessing example.com", title="Just a moment...")

    assert metrics.score <= 10
    assert metrics.challenge_detected is True


def test_a_page_asking_whether_you_are_human_is_a_challenge():
    text = "Verify to continue. To continue, please confirm that you're a human (and not a spambot)."
    assert QualityEvaluator().evaluate("", text, title="The New Vimeo Player").challenge_detected is True


def test_decision_engine_http_only():
    engine = DecisionEngine(quality_threshold=70)

    metrics_challenge = QualityMetrics(score=10, has_title=False, has_article_body=False, word_count=10, hydration_detected=False, challenge_detected=True)
    assert engine.evaluate(metrics_challenge, current_strategy="HTTP").action == "FAIL"

    metrics_thin = QualityMetrics(score=40, has_title=True, has_article_body=False, word_count=20, hydration_detected=False, challenge_detected=False)
    assert engine.evaluate(metrics_thin, current_strategy="HTTP").action == "FAIL"

    metrics_ok = QualityMetrics(score=50, has_title=True, has_article_body=True, word_count=200, hydration_detected=False, challenge_detected=False)
    assert engine.evaluate(metrics_ok, current_strategy="HTTP").action == "ACCEPT"

    metrics_high = QualityMetrics(score=95, has_title=True, has_article_body=True, word_count=500, hydration_detected=False, challenge_detected=False)
    assert engine.evaluate(metrics_high, current_strategy="HTTP").action == "ACCEPT"


def _metrics(score=40, words=20, challenge=False, hydration=False):
    return QualityMetrics(score=score, has_title=True, has_article_body=False, word_count=words,
                          hydration_detected=hydration, challenge_detected=challenge)


@pytest.mark.parametrize("metrics,remaining,action,next_strategy,reason", [
    # Thin, hydration-only and challenge pages go to the reader when it is in the plan.
    (_metrics(words=20), ["READER"], "ESCALATE", "READER", "insufficient_content"),
    (_metrics(score=25, words=80, hydration=True), ["READER", "ARCHIVE"], "ESCALATE", "READER", "hydration_only"),
    (_metrics(score=10, challenge=True), ["READER", "ARCHIVE"], "ESCALATE", "READER", "challenge_page_returned"),
    # Without the reader, a challenge page still has the archive; a thin page has nothing.
    (_metrics(score=10, challenge=True), ["ARCHIVE"], "ESCALATE", "ARCHIVE", "challenge_page_returned"),
    (_metrics(words=20), ["ARCHIVE"], "FAIL", None, "insufficient_content"),
    # Without later tiers: the plain-HTTP behaviour.
    (_metrics(score=25, words=80, hydration=True), [], "ACCEPT", None, "best_effort_accepted"),
    (_metrics(score=10, challenge=True), [], "FAIL", None, "challenge_page_returned"),
    # Good pages are never escalated.
    (_metrics(score=90, words=600), ["READER", "ARCHIVE"], "ACCEPT", None, "quality_metrics_passed"),
    (_metrics(score=50, words=200), ["READER"], "ACCEPT", None, "best_effort_accepted"),
])
def test_decision_engine_escalates_to_remaining_tiers(metrics, remaining, action, next_strategy, reason):
    decision = DecisionEngine().evaluate(metrics, "HTTP", remaining)
    assert (decision.action, decision.next_strategy, decision.reason) == (action, next_strategy, reason)


@pytest.mark.parametrize("status,challenge,page_blocked,remaining,action,next_strategy", [
    (403, False, False, ["READER", "ARCHIVE"], "ESCALATE", "READER"),   # bot-blocked
    (503, True, False, ["READER", "ARCHIVE"], "ESCALATE", "READER"),    # challenge served as 503
    (403, False, False, ["ARCHIVE"], "ESCALATE", "ARCHIVE"),
    (404, False, False, ["READER", "ARCHIVE"], "ESCALATE", "ARCHIVE"),  # gone: the reader can't help
    (410, False, False, ["READER"], "FAIL", None),
    (None, False, True, ["ARCHIVE"], "ESCALATE", "ARCHIVE"),             # reader timed out on a blocked page
    (None, False, False, ["ARCHIVE"], "FAIL", None),                     # timeout on a thin page: keep it
    (503, False, False, ["READER", "ARCHIVE"], "FAIL", None),            # server error: retried later
    (429, False, False, ["READER", "ARCHIVE"], "FAIL", None),
    (403, False, False, [], "FAIL", None),
])
def test_decision_engine_on_failed_fetches(status, challenge, page_blocked, remaining, action, next_strategy):
    decision = DecisionEngine().evaluate_failure(status, challenge, remaining, page_blocked)
    assert (decision.action, decision.next_strategy) == (action, next_strategy)


def test_fetch_policy_matching():
    policy = FetchPolicy()
    assert policy.get_strategy_plan("https://medium.com/@user/story") == ["HTTP"]
    assert policy.get_strategy_plan("https://example.com/blog/post") == ["HTTP"]


def test_extractor_registry():
    registered_names = ExtractorRegistry.list_registered_names()
    assert "opengraph" in registered_names
    assert "json_ld" in registered_names
    assert "readability" in registered_names
    assert "markdown" in registered_names

    plugins = ExtractorRegistry.get_all_plugins()
    assert len(plugins) >= 4


def test_provenance_and_confidence_resolution():
    html = """
    <html>
      <head>
        <title>OG Title</title>
        <meta property="og:title" content="OpenGraph Title">
        <meta property="og:description" content="OpenGraph Description">
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "Article",
          "headline": "Schema JSON-LD Title",
          "author": {"@type": "Person", "name": "Jane Doe"}
        }
        </script>
      </head>
      <body><main><h1>HTML Heading Title</h1><p>Body text...</p></main></body>
    </html>
    """
    pipeline = ExtractorPipeline()
    meta = FetchMetadata(strategy="HTTP", attempts=1, http_status=200, redirected=False)
    raw_res = RawFetchResult(url="https://example.com", final_url="https://example.com", http_status=200, headers={}, raw_content=html.encode('utf-8'), fetch_metadata=meta)
    
    parsed = pipeline.process(raw_res)
    normalizer = MetadataNormalizer()
    norm_doc = normalizer.normalize(parsed)

    # JSON-LD headline confidence (0.98) beats OpenGraph title (0.9)
    assert norm_doc.metadata.title == "Schema JSON-LD Title"
    assert norm_doc.metadata.field_provenance["title"] == "json_ld"
    assert norm_doc.metadata.field_confidence["title"] == 0.98
    assert norm_doc.metadata.author == "Jane Doe"
    assert norm_doc.metadata.field_provenance["author"] == "json_ld"


def test_orchestrator_backpressure():
    orchestrator = PipelineOrchestrator(max_backlog=2)
    mock_queue = MagicMock()
    mock_queue.__len__.return_value = 5  # Exceeds max_backlog 2

    orchestrator._get_queue = MagicMock(return_value=mock_queue)

    event = ScrapingCompleted(
        bookmark_id=1, user_id=10, url="https://example.com",
        content_hash="abc", quality_score=90, strategy_used="HTTP"
    )
    with patch('services.page_queue.add', return_value=False):  # RQ is used only when the page queue fails
        result = orchestrator.handle_event(event)

    # Backpressure should defer downstream enqueue
    assert result is False
    mock_queue.enqueue.assert_not_called()


def test_acquisition_engine_integration(mocker):
    from scrapers.models import RawFetchResult, FetchMetadata
    html_bytes = """
    <html>
      <head>
        <title>Integration Test Title</title>
        <meta property="og:title" content="OG Title" />
      </head>
      <body>
        <article><p>This is a high quality article body content for testing the acquisition engine pipeline integration.</p></article>
      </body>
    </html>
    """.encode('utf-8')

    mock_fetch_result = RawFetchResult(
        url="https://fuze-test.org/test-article",
        final_url="https://fuze-test.org/test-article",
        http_status=200,
        headers={"content-type": "text/html"},
        raw_content=html_bytes,
        fetch_metadata=FetchMetadata(strategy="HTTP", attempts=1, http_status=200, redirected=False, redirect_chain=[], cache_hit=False, robots_checked=True, fetch_latency_ms=45)
    )

    mocker.patch("scrapers.rate_limiter.DomainRateLimiter.acquire", return_value=(True, 0.0))
    mocker.patch("scrapers.robots_manager.RobotsManager.can_fetch", return_value=True)
    mocker.patch("core.circuit_breaker.RedisCircuitBreaker.allow_request", return_value=True)
    # fuze-test.org is a fake domain with no real DNS record; the SSRF guard
    # (scrapers.url_safety.is_safe_url) does a real DNS lookup, so mock it here
    # the same way the other real-infra checks above are mocked.
    mocker.patch("scrapers.acquisition_engine.is_safe_url", return_value=True)

    engine = ContentAcquisitionEngine()
    mocker.patch.object(engine.fetchers["HTTP"], "fetch", return_value=mock_fetch_result)

    doc = engine.acquire_and_normalize("https://fuze-test.org/test-article")

    assert isinstance(doc, ContentDocument)
    assert doc.url == "https://fuze-test.org/test-article"
    assert len(doc.content_hash) == 64
    assert doc.fetch_metadata.strategy == "HTTP"
    assert "opengraph" in doc.plugin_versions
    assert "title" in doc.metadata.field_provenance
