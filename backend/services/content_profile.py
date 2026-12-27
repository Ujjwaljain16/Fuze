"""
Content profile: Gemini's structured understanding of what a saved item is and what
it is useful for. Stored in content_analysis and embedded as a 'profile' row in
content_chunks so retrieval can match an intent against what an item is *for*, not
only against the words it contains.

There is no heuristic fallback: if the model doesn't return a valid profile the
caller records a failed (retryable) analysis.
"""

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.logging_config import get_logger
from scrapers.instagram import STRATEGY as INSTAGRAM, VIDEO_SAID, enough_to_describe, note_says_enough
from utils.prompt_data import DATA_RULE, data_block

logger = get_logger(__name__)

PROFILE_VERSION = "profile-v1"
MAX_INPUT_CHARS = 12000
TRANSCRIPT_PARTS = 8

CONTENT_TYPES = [
    "tutorial", "guide", "reference", "documentation", "article", "opinion", "news",
    "research", "video", "course", "tool", "repository", "discussion", "other",
]
LEVELS = ["beginner", "intermediate", "advanced", "mixed"]

_PROMPT = """You are building a personal knowledge base. Describe this saved item so it can be matched
to what its owner is trying to do later. Be specific to THIS item; do not pad.

{data_rule}
{source_rule}
{item}

Return a JSON object with exactly these keys:
{keys}
If the content is empty or unreadable, base the profile on the title, URL and note, and say so in the summary."""

PROFILE_KEYS = f"""- "summary": 2-3 sentences on what this item is and what it covers.
- "teaches_or_solves": 1-5 short phrases, each a concrete thing a reader learns or a problem it helps solve.
- "key_concepts": 3-8 key concepts or topics, most important first.
- "use_when": one sentence describing the situation or goal in which someone would want this item.
- "audience_level": one of {", ".join(LEVELS)}.
- "content_type": one of {", ".join(CONTENT_TYPES)}.
- "technologies": named languages, frameworks, libraries, tools or services actually discussed; [] if none."""


_SOCIAL_POST_RULE = """
This is a social media post. All that is known is the text below: its caption and hashtags and, when given, what is
said and shown in its video. Describe only what that and the owner's note support. Never guess what is demonstrated
or taught.
"""


def can_describe(content) -> bool:
    """Whether there is anything to base a profile on: a page with text always; a social post, or a page that
    could not be read, only when its caption or the owner's note says what it is about."""
    if content.strategy_used == INSTAGRAM and content.extracted_text:
        return enough_to_describe(content.extracted_text, content.notes)
    return bool(content.extracted_text) or note_says_enough(content.notes)


def _excerpt(text: str) -> str:
    """What fits in the prompt: the start of a page, but parts from all over a long transcript, whose start is small talk."""
    said = text.find(VIDEO_SAID)
    if len(text) <= MAX_INPUT_CHARS or said < 0:
        return text[:MAX_INPUT_CHARS]
    description, speech = text[:said][:MAX_INPUT_CHARS // 3], text[said:]
    size = (MAX_INPUT_CHARS - len(description)) // TRANSCRIPT_PARTS
    if len(speech) <= size * TRANSCRIPT_PARTS:
        return description + speech
    starts = ((len(speech) - size) * i // (TRANSCRIPT_PARTS - 1) for i in range(TRANSCRIPT_PARTS))
    return description + '\n[...]\n'.join(speech[start:start + size] for start in starts)


def build_prompt(title: str, url: str, notes: str, text: str, social_post: bool = False) -> str:
    item = (f"Title: {(title or '').strip() or '(none)'}\n"
            f"URL: {(url or '').strip() or '(none)'}\n"
            f"Owner's note: {(notes or '').strip() or '(none)'}\n"
            f"Content (may be truncated):\n{_excerpt(text or '')}")
    return _PROMPT.format(
        data_rule=DATA_RULE,
        source_rule=_SOCIAL_POST_RULE if social_post else "",
        item=data_block(item),
        keys=PROFILE_KEYS,
    )


def _str_list(value, max_items: int) -> List[str]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, str) and item.strip():
            out.append(item.strip()[:200])
    return out[:max_items]


def parse_profile(raw: Any) -> Optional[Dict[str, Any]]:
    """Validate model output. Returns None unless the essential fields are present."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None
    if not isinstance(raw, dict):
        return None

    summary = raw.get("summary")
    use_when = raw.get("use_when")
    concepts = _str_list(raw.get("key_concepts"), 8)
    if not (isinstance(summary, str) and summary.strip() and isinstance(use_when, str) and use_when.strip() and concepts):
        return None

    level = str(raw.get("audience_level", "")).strip().lower()
    ctype = str(raw.get("content_type", "")).strip().lower()
    return {
        "summary": summary.strip()[:1200],
        "teaches_or_solves": _str_list(raw.get("teaches_or_solves"), 5),
        "key_concepts": concepts,
        "use_when": use_when.strip()[:500],
        "audience_level": level if level in LEVELS else "mixed",
        "content_type": ctype if ctype in CONTENT_TYPES else "other",
        "technologies": _str_list(raw.get("technologies"), 15),
    }


def generate_profile(analyzer, title: str, url: str, notes: str, text: str,
                     social_post: bool = False) -> Optional[Dict[str, Any]]:
    raw = analyzer.generate_json(build_prompt(title, url, notes, text, social_post))
    profile = parse_profile(raw)
    if profile is None:
        logger.warning("content_profile_invalid_or_missing", extra={"title": (title or "")[:80]})
    return profile


def profile_text(title: str, profile: Dict[str, Any]) -> str:
    """The text that gets embedded for the profile row: what the item is and when it helps."""
    parts = [
        (title or "").strip(),
        profile["summary"],
        f"Useful when: {profile['use_when']}",
    ]
    if profile.get("teaches_or_solves"):
        parts.append("Covers: " + "; ".join(profile["teaches_or_solves"]))
    parts.append("Key concepts: " + ", ".join(profile["key_concepts"]))
    return "\n".join(p for p in parts if p)


def analysis_payload(profile: Dict[str, Any], model_name: Optional[str]) -> Dict[str, Any]:
    """analysis_data JSON. Keeps the legacy keys other readers still use alongside the new ones."""
    return {
        **profile,
        "difficulty": profile["audience_level"],
        "basic_summary": profile["summary"],
        "profile_version": PROFILE_VERSION,
        "model": model_name if isinstance(model_name, str) else None,
    }


def store_profile(session, content, profile: Dict[str, Any], model_name: Optional[str]):
    """Insert or overwrite the content_analysis row for this item."""
    from models import ContentAnalysis

    payload = analysis_payload(profile, model_name)
    row = session.query(ContentAnalysis).filter_by(content_id=content.id).first()
    if row is None:
        row = ContentAnalysis(content_id=content.id, analysis_data=payload)
        session.add(row)
    row.analysis_data = payload
    row.key_concepts = ", ".join(profile["key_concepts"])
    row.content_type = profile["content_type"]
    row.difficulty_level = profile["audience_level"]
    row.technology_tags = ", ".join(profile["technologies"])
    return row


def reuse_profile(session, content) -> bool:
    """Take the profile of a bookmark that would have produced the same prompt, instead of asking Gemini again.

    Only when title, address and text are the same and neither owner wrote a note: the profile then describes
    nothing that this bookmark's owner doesn't have. Returns whether one was found."""
    from sqlalchemy import func
    from models import ContentAnalysis, SavedContent

    if not content.content_hash or (content.notes or "").strip():
        return False
    data = (session.query(ContentAnalysis.analysis_data)
            .join(SavedContent, SavedContent.id == ContentAnalysis.content_id)
            .filter(SavedContent.content_hash == content.content_hash, SavedContent.id != content.id,
                    SavedContent.analysis_status == 'SUCCESS', func.coalesce(SavedContent.notes, '') == '',
                    SavedContent.url == content.url, SavedContent.title == content.title,
                    SavedContent.extracted_text == content.extracted_text,
                    SavedContent.strategy_used == content.strategy_used)
            .limit(1).scalar())
    if not data or data.get("profile_version") != PROFILE_VERSION:
        return False
    return _describe_with(session, content, data)


def use_video_profile(session, content) -> bool:
    """Take the profile that came with the reading of the video, so that a video costs one Gemini request, not two.
    Not when the owner wrote a note: Gemini has not seen it, and it often says what the video is wanted for."""
    from models import BookmarkMetadata
    meta = session.get(BookmarkMetadata, content.id)
    data = meta.jsonb_payload.get("video_profile") if meta else None
    if not data or (content.notes or "").strip():
        return False
    return _describe_with(session, content, data)


def _describe_with(session, content, data: Dict[str, Any]) -> bool:
    profile = parse_profile(data)
    if profile is None:
        return False
    store_profile(session, content, profile, data.get("model"))
    index_profile_chunk(session, content.id, content.user_id, content.title or "", profile)
    content.analysis_status = 'SUCCESS'
    content.analyzed_at = datetime.utcnow()
    return True


def remove_profile(session, content_id: int) -> None:
    from sqlalchemy import text
    from models import ContentAnalysis
    session.query(ContentAnalysis).filter_by(content_id=content_id).delete()
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("DELETE FROM content_chunks WHERE content_id = :id AND kind = 'profile'"), {"id": content_id})


def index_profile_chunk(session, content_id: int, user_id: int, title: str, profile: Dict[str, Any]) -> None:
    """Embed the profile and store it as the item's 'profile' row in content_chunks (Postgres only)."""
    if session.get_bind().dialect.name != "postgresql":
        return
    from sqlalchemy import text
    from services.hybrid_search import _vec_literal
    from utils.embedding_utils import active_embedding_model_name, get_embedding

    body = profile_text(title, profile)
    vec = get_embedding(body)
    session.execute(text("DELETE FROM content_chunks WHERE content_id = :id AND kind = 'profile'"), {"id": content_id})
    session.execute(text(
        "INSERT INTO content_chunks (content_id, user_id, kind, chunk_index, text, embedding, embedding_model) "
        "VALUES (:cid, :uid, 'profile', 0, :text, CAST(:emb AS halfvec), :model)"
    ), {"cid": content_id, "uid": user_id, "text": body, "emb": _vec_literal(vec),
        "model": active_embedding_model_name()})
