"""Bookmark addresses: how long they may be, and when two of them are the same page."""
import re
from typing import Optional, Tuple
from urllib.parse import parse_qs, urlparse, urlunparse

TRACKING_PARAMS = {'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
                   'fbclid', 'gclid', 'ref', 'source', 'campaign'}

# The (user_id, url) unique index is a B-tree, whose entries must fit in about a third of a page
# (~2.7 KB); a longer URL makes the INSERT fail. 2048 bytes covers every URL browsers accept.
MAX_URL_BYTES = 2048


def url_too_long(url: str) -> bool:
    return len(url.encode('utf-8')) > MAX_URL_BYTES


_YOUTUBE_HOSTS = {'youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be'}
_YOUTUBE_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
_INSTAGRAM_HOSTS = {'instagram.com', 'm.instagram.com'}
# /reel/<code>, /reels/<code>, /p/<code>, /tv/<code>, each optionally after a username. Nine characters is
# shorter than any real code and keeps out section pages such as /reels/audio/<id>.
_INSTAGRAM_POST = re.compile(r'^/(?:(?!share/)[A-Za-z0-9._]+/)?(?:reels?|p|tv)/([A-Za-z0-9_-]{9,64})/?$')
# What the app's share button gives: /share/<token>, /share/reel/<token>. It redirects to the post.
_INSTAGRAM_SHARE = re.compile(r'^/share/(?:(?:reels?|p|tv)/)?[A-Za-z0-9_-]{6,64}/?$')


def _host(parsed) -> str:
    return (parsed.hostname or '').lower().removeprefix('www.')


def is_youtube_page(url: str) -> bool:
    return _host(urlparse(url)) in _YOUTUBE_HOSTS


def youtube_id(url: str) -> Optional[str]:
    parsed = urlparse(url)
    host = _host(parsed)
    if host not in _YOUTUBE_HOSTS:
        return None
    parts = [p for p in parsed.path.split('/') if p]
    video = ''
    if host == 'youtu.be':
        video = parts[0] if parts else ''
    elif parsed.path.rstrip('/') == '/watch':
        video = (parse_qs(parsed.query).get('v') or [''])[0]
    elif len(parts) >= 2 and parts[0] in ('shorts', 'live', 'embed'):
        video = parts[1]
    return video if _YOUTUBE_ID.match(video) else None


def instagram_code(url: str) -> Optional[str]:
    """The code of an Instagram Reel or post; None for a profile, a story or any other page."""
    parsed = urlparse(url)
    if _host(parsed) not in _INSTAGRAM_HOSTS:
        return None
    match = _INSTAGRAM_POST.match(parsed.path)
    return match.group(1) if match else None


def is_instagram_share(url: str) -> bool:
    """An address that hides the post's code: only Instagram can tell which post it is."""
    parsed = urlparse(url)
    return _host(parsed) in _INSTAGRAM_HOSTS and _INSTAGRAM_SHARE.match(parsed.path) is not None


def is_instagram_post(url: str) -> bool:
    """Any address of a post, also a share link. The web app has the same rule."""
    parsed = urlparse(url)
    return is_instagram_share(url) or (
        _host(parsed) in _INSTAGRAM_HOSTS and re.search(r'/(?:reels?|p|tv)/[A-Za-z0-9_-]{9,}', parsed.path) is not None)


def is_hugging_face_page(url: str) -> bool:
    """Inside a Hugging Face Space these hosts resolve to a private address, which no fetch may connect to."""
    return _host(urlparse(url)) in ('huggingface.co', 'hf.co')


def is_telegram_page(url: str) -> bool:
    return _host(urlparse(url)) in ('t.me', 'telegram.me')


def media_key(url: str) -> Optional[Tuple[str, str]]:
    """(site, id) of a Reel, post or video. One item has many addresses, and a share adds a new tracking
    token to it every time (?igsh=, ?si=), so the id is what tells whether it was saved before."""
    try:
        for site, find in (('instagram', instagram_code), ('youtube', youtube_id)):
            if (item := find(url.strip())):
                return site, item
    except ValueError:  # an address urlparse refuses, such as a broken IPv6 host
        pass
    return None


def normalize_url(url):
    """Canonical form used to compare URLs: same resource -> same string.

    Lowercases scheme and host, drops the fragment, tracking params and a trailing
    path slash, and sorts the remaining query params. Params that identify the
    resource (HN ?id=) are kept, so different resources stay different. Every address of one
    Reel or video becomes the same one.
    """
    if not url:
        return url
    if (media := media_key(url)):
        site, item = media
        return f'https://www.instagram.com/p/{item}' if site == 'instagram' else f'https://www.youtube.com/watch?v={item}'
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
