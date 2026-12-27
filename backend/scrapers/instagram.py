"""
What an Instagram post says, as text Fuze can search and recommend.

Only parsing and wording: the request itself is `source_adapters.instagram`.
"""

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import List, Optional, Set

STRATEGY = "API:instagram"  # saved_content.strategy_used of a post read by the adapter
MAX_TITLE = 90
# Distinct meaningful words a post needs before it is worth describing, and that a note needs on its own.
MIN_POST_WORDS = 3
# How services/video_reader.py labels what a post's video says and shows, after the caption.
VIDEO_SAID, VIDEO_TEXT, VIDEO_SEEN = "Said in the video:", "Text on screen:", "Seen in the video:"
VIDEO_ENGLISH = "Said in the video, in English:"
VIDEO_NOTES = "Fuze's notes on the video:"
MIN_NOTE_WORDS = 2

_CONTEXT = re.compile(r'"contextJSON":"((?:\\.|[^"\\])*)"')
_HASHTAG = re.compile(r"#([^\s#@.,;:!?…\"'“”‘’()\[\]{}|/\\]+)")
# A comma belongs to the separator only: if a tag could hold one too, "#a, #b, #c, ... text" takes minutes to match.
_TAG_RUN = re.compile(r"(?:^|\s)#[^\s#,]+(?:[\s,]*#[^\s#,]+)*[\s,.]*$")
# "AItools": the capitals before a lower-case word are usually an acronym plus that word's first letter
# ("HTMLTips"), except after these.
_CAMEL = re.compile(r"(?:AI|UI|UX|ML|SQL|API|AWS|DSA)(?=[a-z]{3})|[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_URL = re.compile(r"https?://\S+")
# Thai, Japanese and Chinese are written without spaces: about three characters say as much as a word.
_UNSPACED = "\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff"
_UNSPACED_WORD = re.compile(f"[{_UNSPACED}]{{2,3}}")

# Tags that chase reach and say nothing about the post.
_REACH_TAGS = {
    "reel", "reels", "reelsinstagram", "instareels", "reelitfeelit", "reelkarofeelkaro", "reelsvideo", "reelsindia",
    "viral", "viralreels", "viralvideos", "viralpost", "goviral", "fyp", "fypシ", "foryou", "foryoupage", "explore",
    "explorepage", "exploremore", "trending", "trendingreels", "trend", "instagram", "insta", "instagood",
    "instadaily", "instamood", "instalike", "photooftheday", "picoftheday", "love", "like4like", "likeforlikes",
    "relatable", "pov", "follow", "followme", "followforfollow", "f4f", "l4l", "share", "comment", "subscribe",
}
# Names that a capital in the middle would otherwise split ("Java Script" is about something else).
_ONE_WORD = {
    "javascript", "typescript", "github", "gitlab", "devops", "mlops", "postgresql", "mysql", "nosql", "mongodb",
    "graphql", "youtube", "chatgpt", "openai", "linkedin", "whatsapp", "leetcode", "pytorch", "tensorflow",
    "langchain", "langgraph", "fastapi", "wordpress", "stackoverflow", "powerpoint", "iphone", "macos", "vscode",
}
# Words of ordinary talk and of asking for likes: a caption made of these alone describes nothing.
_EMPTY_WORDS = set("""
a about after all also am an and any are as at be been before but by can check come could day did do does dont down
even ever every for from get give go going gonna good got great had has have he her here him his how i if im in into is
it its ive just know let lets like look lot made make many me more most much must my need never new no not now of
off ok on one only or other our out over really right say see she should so some still such take tell than that thats
the their them then there these they thing things this those time to today too try under until up us very wait want
was way we well went were what when where which while who why will with without would yes yet you your youre
amazing awesome below end bio caption click comment comments credit dm double feel follow followers following friend
friends insta instagram link later likes link love part pls pov relatable please post posted profile read reel reels save saved
share shared subscribe swipe tag tap till turn video videos viral watch wow
""".split())


@dataclass
class InstagramPost:
    kind: str  # "Reel", "video" or "post"
    author: Optional[str]
    caption: str
    verified: bool = False
    duration: Optional[int] = None  # seconds
    music: Optional[str] = None
    video_url: Optional[str] = None  # signed, stops working within hours
    partial: bool = False  # from oEmbed, which does not say whether there is a video


def _plain(text: object) -> str:
    """NFKC turns the Unicode "bold" letters captions are styled with back into ordinary ones."""
    return unicodedata.normalize("NFKC", text).strip() if isinstance(text, str) else ""


def parse_embed_page(page: str) -> Optional[InstagramPost]:
    """The post in the embed page's own data, or None when the page carries none (or in a new shape)."""
    found = _CONTEXT.search(page)
    if not found:
        return None
    try:
        media = json.loads(json.loads(f'"{found.group(1)}"'))["gql_data"]["shortcode_media"]
        return _post_from_media(media) if media else None
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None


def _post_from_media(media: dict) -> InstagramPost:
    captions = (media.get("edge_media_to_caption") or {}).get("edges") or []
    owner = media.get("owner") or {}
    song = media.get("clips_music_attribution_info") or {}
    music = " by ".join(p for p in (_plain(song.get("song_name")), _plain(song.get("artist_name"))) if p)
    is_video = bool(media.get("is_video"))
    return InstagramPost(
        kind="Reel" if media.get("product_type") == "clips" else "video" if is_video else "post",
        author=owner.get("username") or None,
        caption=_plain(captions[0]["node"]["text"]) if captions else "",
        verified=bool(owner.get("is_verified")),
        duration=round(media["video_duration"]) if media.get("video_duration") else None,
        music=music or None,
        video_url=media.get("video_url") or None,
    )


def parse_oembed(answer: str) -> Optional[InstagramPost]:
    data = json.loads(answer)
    if not isinstance(data, dict) or not data.get("author_name"):
        return None
    return InstagramPost(kind="post", author=data["author_name"], caption=_plain(data.get("title")), partial=True)


def hashtag_words(tag: str) -> str:
    """'#100DaysOfCode' -> '100 days of code'."""
    tag = tag.strip("#_").replace("_", " ")
    if not tag.isascii():
        return tag.lower()
    words: List[str] = []
    for word in (w.lower() for part in tag.split() for w in _CAMEL.findall(part)):
        if words and words[-1] + word in _ONE_WORD:
            words[-1] += word
        else:
            words.append(word)
    return " ".join(words)


def topics_of(caption: str) -> List[str]:
    topics = []
    for tag in _HASHTAG.findall(caption):
        words = hashtag_words(tag)
        if tag.lower() not in _REACH_TAGS and re.search(r"[^\W\d_]", words) and words not in topics:
            topics.append(words)
    return topics


def prose_of(caption: str) -> str:
    """The caption as sentences: tags inside one become words, the block of tags after it goes to the topics."""
    def inline(match):
        return "" if match.group(1).lower() in _REACH_TAGS else hashtag_words(match.group(1))

    lines = []
    for line in caption.splitlines():
        run = _TAG_RUN.search(line)
        # "Rate limiters explained #SystemDesign" loses its tag; in "Learning #docker" the tag is the sentence.
        if run and (run.group().count("#") > 1 or len(line[:run.start()].split()) not in (1, 2, 3)):
            line = line[:run.start()]
        lines.append(re.sub(r"[ \t]{2,}", " ", _HASHTAG.sub(inline, line)).strip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def post_title(post: InstagramPost) -> str:
    who = f"@{post.author}" if post.author else "Instagram"
    first = next((line for line in prose_of(post.caption).splitlines() if re.search(r"\w{2}", line)), "")
    if not first:
        return f"{post.kind} by {who}" if post.author else f"Instagram {post.kind}"
    title = f"{who}: {first}"
    return title if len(title) <= MAX_TITLE else title[:MAX_TITLE].rsplit(" ", 1)[0].rstrip(" ,.;:-") + "…"


def post_text(post: InstagramPost) -> str:
    """The first line names the post; `enough_to_describe` relies on that."""
    header = f"Instagram {post.kind}" + (f" by @{post.author}" if post.author else "")
    if post.duration:
        header += f" ({post.duration // 60}:{post.duration % 60:02d})"
    topics = topics_of(post.caption)
    parts = [header, prose_of(post.caption), f"Topics: {', '.join(topics)}" if topics else ""]
    return "\n\n".join(p for p in parts if p)


def _meaningful_words(text: str) -> Set[str]:
    text = _URL.sub(" ", text).lower()
    words = [w.strip("'’").replace("'", "").replace("’", "")
             for w in re.split(rf"[^\w'’\u0900-\u0dff]+|[{_UNSPACED}]+", text)] + _UNSPACED_WORD.findall(text)
    return {w for w in words if len(w) > 1 and not w.isdigit() and w not in _EMPTY_WORDS}


def note_says_enough(note: Optional[str]) -> bool:
    return len(_meaningful_words(note or "")) >= MIN_NOTE_WORDS


def enough_to_describe(text: Optional[str], note: Optional[str]) -> bool:
    """Whether a post read by the adapter, or its owner's note, says what it is about. Asked to describe
    "wait for it 😂", a model invents a subject, and the post is then recommended for it."""
    _, _, body = (text or "").partition("\n")
    # "A woman dances in a kitchen" can be written about any video; it does not say why this one was saved.
    said = re.sub(rf"(?m)^(?:Topics:|{VIDEO_SAID}|{VIDEO_ENGLISH}|{VIDEO_TEXT})", " ", body.partition(VIDEO_SEEN)[0])
    return note_says_enough(note) or len(_meaningful_words(said)) >= MIN_POST_WORDS
