"""
Extractor Pipeline Module
Orchestrates execution of pluggable extraction plugins across RawFetchResult HTML.
"""

import codecs
import re
from typing import Dict, List, Optional

from bs4.dammit import EncodingDetector, UnicodeDammit
from scrapers.extractors.base import ExtractorPlugin
from scrapers.extractors.registry import ExtractorRegistry
import scrapers.extractors.opengraph_plugin
import scrapers.extractors.jsonld_plugin
import scrapers.extractors.readability_plugin
import scrapers.extractors.markdown_plugin
import scrapers.extractors.image_plugin
import scrapers.extractors.table_code_plugin
import scrapers.extractors.main_content_plugin  # noqa: F401 -- imported to register the plugin
from scrapers.text_cleanup import clean_body
from scrapers.models import RawFetchResult, ParsedDocument, ExtractionResult
from core.logging_config import get_logger

logger = get_logger(__name__)


def _decode_html(raw: bytes, headers: Optional[Dict[str, str]]) -> str:
    """The page as text: UTF-8 when it is valid UTF-8, else the charset the server or the page names."""
    try:
        # Incremental, so a page cut off in the middle of a character still counts as UTF-8.
        return codecs.getincrementaldecoder('utf-8')().decode(raw)
    except UnicodeDecodeError:
        pass
    content_type = next((v for k, v in (headers or {}).items() if k.lower() == 'content-type'), '') or ''
    named = re.search(r'charset=["\']?([\w.:-]+)', content_type, re.I)
    charset = named.group(1) if named else EncodingDetector.find_declared_encoding(raw, is_html=True)
    if charset:
        if charset.lower() in ('iso-8859-1', 'latin-1', 'latin1', 'us-ascii', 'ascii'):
            charset = 'cp1252'  # what these labels mean on the web
        try:
            return raw.decode(charset, errors='replace')
        except LookupError:
            pass
    return UnicodeDammit(raw, is_html=True).unicode_markup or raw.decode('utf-8', errors='replace')


class ExtractorPipeline:
    """
    Executes a sequence of ExtractorPlugins dynamically loaded from ExtractorRegistry.
    """
    def __init__(self, plugins: Optional[List[ExtractorPlugin]] = None):
        self.plugins = plugins if plugins is not None else ExtractorRegistry.get_all_plugins()

    def process(self, fetch_result: RawFetchResult) -> ParsedDocument:
        html_str = ""
        if fetch_result.raw_content:
            html_str = _decode_html(fetch_result.raw_content, fetch_result.headers)

        plugin_results: List[ExtractionResult] = []
        parsed_title: Optional[str] = None
        clean_text: str = ""
        markdown_body: str = ""
        main_body: str = ""
        short_text: str = ""

        for plugin in self.plugins:
            try:
                result = plugin.extract(html_str, fetch_result.url)
                plugin_results.append(result)

                if result.plugin_name == "readability" and not result.success:
                    # Below the plugin's length threshold, but still the page's real text.
                    short_text = result.extracted_data.get("clean_text", "") or ""

                if result.plugin_name == "readability" and result.success:
                    parsed_title = result.extracted_data.get("title")
                    clean_text = result.extracted_data.get("clean_text", "")

                if result.plugin_name == "markdown" and result.success:
                    markdown_body = result.extracted_data.get("markdown_body", "")

                if result.plugin_name == "main_content" and result.success:
                    main_body = result.extracted_data.get("markdown_body", "")

            except Exception as e:
                logger.warning(
                    "extractor_plugin_failed",
                    extra={"plugin": plugin.plugin_name, "url": fetch_result.url, "error": str(e)}
                )
                plugin_results.append(
                    ExtractionResult(plugin_name=plugin.plugin_name, success=False, confidence=0.0, extracted_data={}, plugin_version=plugin.plugin_version)
                )

        # Body priority: main content (no menus/footers) > readability text > whole-page markdown.
        # The whole-page converter walks every heading/list/paragraph, navigation included, so it
        # is only a last resort.
        if main_body:
            markdown_body = main_body
        elif clean_text:
            markdown_body = clean_text
        elif not markdown_body and short_text:
            markdown_body = short_text
        markdown_body = clean_body(markdown_body)

        logger.info(
            "extractor_pipeline_complete",
            extra={"url": fetch_result.url, "plugins_run": len(self.plugins), "plugins_succeeded": sum(1 for r in plugin_results if r.success)}
        )

        return ParsedDocument(
            url=fetch_result.url,
            raw_title=parsed_title,
            raw_html=html_str,
            clean_text=clean_text,
            markdown_body=markdown_body,
            plugin_results=plugin_results,
            fetch_metadata=fetch_result.fetch_metadata
        )
