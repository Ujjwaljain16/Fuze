"""Bookmark addresses: how long they may be, and when two of them are the same page."""
from urllib.parse import urlparse, urlunparse

TRACKING_PARAMS = {'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
                   'fbclid', 'gclid', 'ref', 'source', 'campaign'}

# The (user_id, url) unique index is a B-tree, whose entries must fit in about a third of a page
# (~2.7 KB); a longer URL makes the INSERT fail. 2048 bytes covers every URL browsers accept.
MAX_URL_BYTES = 2048


def url_too_long(url: str) -> bool:
    return len(url.encode('utf-8')) > MAX_URL_BYTES


def normalize_url(url):
    """Canonical form used to compare URLs: same resource -> same string.

    Lowercases scheme and host, drops the fragment, tracking params and a trailing
    path slash, and sorts the remaining query params. Params that identify the
    resource (YouTube ?v=, HN ?id=) are kept, so different resources stay different.
    """
    if not url:
        return url
    parsed = urlparse(url.strip())
    params = [p for p in parsed.query.split('&') if p and p.split('=')[0].lower() not in TRACKING_PARAMS]
    return urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path.rstrip('/'),
        parsed.params,
        '&'.join(sorted(params)),
        '',
    ))
