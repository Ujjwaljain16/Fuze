# Reels: from a shared link to something Fuze can recommend

Status: **built** (2026-12-26), P2 to P4 in a different way than planned (see §4); not yet checked from the Space. Narrows [PLAN.md](PLAN.md) (on the `v2` branch) to the one route
that is free, needs no login and fits the Hugging Face Space: reading a public Reel's embed page from the server.

## 1. The goal is recommendations, not a caption

Fuze recommends a bookmark when its text matches what the user is working on. Today a shared Reel is a bare URL, so
it never matches anything. Getting "the caption" is only useful if it becomes the two things the engine actually
ranks with:

| What the engine uses | Where it comes from | What a Reel must supply |
|---|---|---|
| **Passages**: the saved text, split into ~200-word chunks and embedded (`utils/chunking.py`) | `saved_content.extracted_text` | A clean, labelled text body built from everything we know about the Reel |
| **Profile row**: one LLM call returns `summary`, `teaches_or_solves`, `key_concepts`, `use_when`, `audience_level`, `content_type` (`services/content_profile.py`); it is embedded as its own row and is what matches a project's intent | title + URL + user note + text | Enough real content for the profile to describe the Reel *without inventing it* |
| Title, notes, author | the bookmark | A readable title instead of "Instagram" |

A Reel's caption is short, so for Reels the **profile row will carry most of the matching**. Two rules follow:

1. Give the profile everything real we have (caption, hashtags as words, author, the user's own note, later the
   transcript and on-screen text), labelled, so it can tell a Docker tutorial from a meme.
2. When there is almost nothing (a caption like "wait for it 😂 #fyp" and no note), **do not** ask the LLM for a
   profile: it would invent one, and an invented "Useful when: learning Kubernetes" then gets recommended to real
   projects. Mark the Reel as thin and ask the user for a line of note instead (§5).

## 2. What we can get, verified

One plain GET, no login, no cookies, no browser:

```
GET https://www.instagram.com/p/{shortcode}/embed/captioned/
User-Agent: FuzeBot/1.0 (+<site>; personal link saver)      honest, and NOT a desktop-browser UA
```

The page embeds a `contextJSON` string; inside it `gql_data.shortcode_media` holds the full caption
(`edge_media_to_caption`), `owner.username`, `owner.is_verified`, `display_url`/`thumbnail_src`, `is_video`,
`video_duration`, `product_type` (`clips` = Reel), music attribution, and sometimes `video_url`.

- **Checked here on 2026-12-22** (home IP, India): the `@instagram` Reel `Chunk8-jurw` returned the full 373-character
  caption, author and `product_type: clips` with `FuzeBot/1.0`; the same URL with a Chrome UA returned a 470 KB
  JavaScript shell with no data. A desktop-browser UA is exactly what not to send.
- **From the research report** (not re-checked here): text fields on 10/10 public posts; `video_url` on 4/8 Reels,
  all 3 with original audio; `/api/v1/oembed/?url=…` gives the same full caption as JSON (fallback); a missing post
  returns `EmbedBrokenMedia` (embed) / `404 No Media Match` (oEmbed); `?__a=1`, the official Graph oEmbed and the
  Basic Display API are dead or empty for this use.
- **Unknown, and the biggest risk:** whether Instagram answers the same way to the Space's data-centre IP. Settled
  by the first real share after P1 is deployed (§6).
- The Android share sheet's exact payload (`title` / `text` / `url`) is unverified: P0 logs it.

What we cannot get from the server: private Reels, age-restricted ones, accounts with embeds turned off. For those,
and if the Space is ever blocked, the phone route in P4 applies.

## 3. Turning a Reel into recommendable text

The Instagram reader (a source adapter, like `linkedin` in `scrapers/source_adapters.py`) returns a
`SourceContent`. Source-adapter text has no minimum word count (the 30-word rule applies only to HTML
extraction), so a short caption is still a successful read.

**Title:** `@author: <first line of the caption>`, cut at a word boundary (~90 chars); `Reel by @author` if the
caption is empty. Never "Instagram".

**Body** (`text`), labelled sections, only those that exist:

```
Instagram Reel by @author (verified) · 0:42
Caption:
<full caption, NFKC-normalised as for LinkedIn, hashtags and mentions removed from the prose>
Topics: learn docker, docker compose, devops                   ← from hashtags, see below
Mentions: @someone
Audio: original audio | "Song" by Artist
On-screen text:                                                  ← P3
<deduplicated OCR lines>
Transcript:                                                      ← P2
<speech>
```

The labels matter: the profile prompt and the cross-encoder see *what kind* of text each part is, and the passage
shown as "why" stays readable.

**Hashtags as words:** split camel case and digits (`#LearnDocker` → "learn docker", `#100DaysOfCode` → "100 days of
code"), lower-case, dedupe, and drop reach-bait tags that say nothing about the content (`#reels`, `#viral`, `#fyp`,
`#foryou`, `#explore`, `#trending`, `#instagood`, `#reelsinstagram`… a short list in code, with a test).

**Structured fields** go to `bookmark_metadata.jsonb_payload` (already exists), not new columns: shortcode, author,
verified, hashtags (raw), duration, music, `video_url_present`, fetch outcome, fetched_at. Nothing here needs a
migration in P0/P1.

**Profile prompt:** add one line of context when the source is a Reel, e.g. "This is a short social video; only the
caption, hashtags[, transcript, on-screen text] below are known. Describe only what they support." and force
`content_type: "video"`.

**Thin-content guard:** count meaningful words in caption + topics + note (stop-words and dropped hashtags excluded).
Below a threshold (start at 12, tune on the eval set): store the text and passages, skip the profile, set a
`thin` flag, and show "Add a line about why you saved this" on the bookmark. Adding a note re-runs the profile.

## 4. Phases

Build on `main` (the `v2` branch is far behind). Each phase: a GitHub issue, regression tests that fail without the
change, small commits, CI green, then deploy.

| Phase | What | Done when |
|---|---|---|
| **P0 Capture** | Canonical Reel URL: drop `igsh` and every query parameter, accept `instagram.com` / `www.` / `m.`, and `/reel/`, `/reels/`, `/p/`, `/tv/`, `/<user>/reel/`, all stored as `https://www.instagram.com/reel/<shortcode>/`. Dedupe on it. Log the share sheet's raw `title`/`text`/`url` once per share (no user data beyond that). | Sharing one Reel in any of those forms gives one bookmark and one job; the logged payload settles what Android sends |
| **P1 Read and describe** | Instagram adapter (embed page, oEmbed fallback), behind `INSTAGRAM_PUBLIC_FETCH_ENABLED` (on by default, as LinkedIn); one request at a time with a gap; cached by shortcode, never refetched; outcomes `ok` / `gone` (private, deleted, embeds off) / `blocked` (no `contextJSON`, 429, login redirect). Body, title, hashtag words, metadata, profile hint and thin guard from §3. UI: a "Reel" label, the thin prompt, and "couldn't read: paste the caption" for `gone`/`blocked`. | A public Reel shared from the phone shows author, caption and topics, gets a profile, and appears in recommendations for a matching project; a meme Reel does not; `gone` and `blocked` are told apart in the logs |
| **P1 check from the Space** | Deploy, share 3-5 real Reels, read the Space logs | We know whether the Space's IP is served; if not, P4 becomes the main route |
| **P2 Speech** (only if `video_url` arrives often enough on real saves, see §6) | In the same job: download `video_url` at once (it expires), size and duration caps (e.g. 50 MB, 3 min), faster-whisper `base` int8 on CPU with VAD, `condition_on_previous_text=False`, drop the result if language confidence < 0.5 or all segments are no-speech (music Reels otherwise produce invented sentences), job timeout ~120 s. Bake the model into the image. Re-run passages and profile with the transcript. | Talking Reels are findable by what is said in them; music-only Reels add no transcript |
| **P3 On-screen text** | RapidOCR on a frame every 2 s, keep lines with confidence > 0.8, dedupe | Overlay-text Reels ("3 git commands you need") get those lines in the body |
| **P4 Phone fallback** | PWA share target accepts a video file (`files` in `share_target`); a shared video attaches to the user's latest Reel without video, or asks once; same P2/P3 pipeline. iOS: a documented Apple Shortcut that POSTs the URL. | A Reel the server can't read (or a blocked Space) can still be transcribed from a file the user saved with Instagram's own Download |

**What P0 and P1 do differently from the table above:**

- The link is stored as it was shared, and duplicates are found by the post's code. The extension looks bookmarks up
  by their exact address, which a rewritten one would break. YouTube links (`youtu.be`, Shorts, `?si=`) are matched
  the same way.
- A page with no `contextJSON` but with `EmbedBrokenMedia` is a missing post (checked 2026-12-26), not a refusal.
- The thin-post threshold is 3 meaningful words, not 12: "How to negotiate your first salary" has 3. A note needs 2.
- Music and mentions are not put in the text: they say little about the subject.
- The share sheet's payload is not logged. The share page now shows the shared words as an editable note.
- A post that was read is not fetched again when it is shared again: it may be deleted by then, and the failed fetch
  would mark a good bookmark as unreadable.
- The content type is left to the model, so a Reel that teaches something can be a tutorial.
- The daily format check from GitHub Actions is not built: it would test another data centre's address. The
  `instagram_read` outcomes on the Space come first.

**How P2, P3 and P4 were built instead:**

- **One Gemini call reads the video** (speech and on-screen text together) in place of faster-whisper and RapidOCR. No
  model is added to the image, no CPU minutes are spent on the Space, and it understands languages Whisper `base` is
  weak in. Checked on 2026-12-26 with two real Reels and a made tutorial clip: the clip's 33 spoken words and all
  three on-screen texts came back exactly, in 2 to 10 seconds. Once in three runs a song line was returned as speech.
  Not measured: Hindi speech, and noisy real tutorials.
- **It runs after the caption is stored and before anything is indexed**, so a slow video can't cost the caption and a
  Reel is indexed and described once. If the key is out of quota, the reconciler reads the video once there is quota
  again.
- **P4 is a file picker in the bookmark list**, not a share target for files. That needs the service worker to catch a
  POST, and would break plain link sharing wherever the worker is not running. The picker also works on iOS.

## 5. How we will know it works

A small labelled set from real saves (about 30 Reels): coding and tooling tutorials, explainers, recipes, travel,
motivational/meme, music-only, private or deleted. For each, a note of which project (if any) it should be
recommended for.

| Measure | Target |
|---|---|
| Read rate from the Space (`ok` / all public) | ≥ 90%; below that, switch the default route to P4 |
| `video_url` rate on real saves | decides whether P2 is worth building (go if ≥ 40% of the useful Reels) |
| Profile faithful to the evidence (by hand) | no invented topics on the set; thin Reels get no profile |
| Recommended for the right project | the useful Reels appear in the top 10 for their project; meme and music-only Reels do not appear for any project |
| Duplicates | re-sharing creates no new bookmark or job |
| Cost | one GET per Reel; P2 adds ≤ 2 min of CPU per talking Reel |

Operations: a weekly count of outcomes (`ok` / `gone` / `blocked`) and of field rates (caption, `video_url`,
transcript) in the logs. A format check runs daily from GitHub Actions against one stable public Reel (Fuze has no
RQ scheduler, by design for the Redis budget); it alerts if `contextJSON` disappears. It checks the format, not the
Space's IP; the outcome counts cover that.

## 6. Risks and rules

- **Space IP blocked:** unknown until P1 is deployed. Fallback is P4. Never answer a block with proxies, browser
  impersonation or retries: back off for hours on 429.
- **Format change:** the canary and the `blocked` count catch it; the oEmbed fallback keeps captions while the
  parser is fixed.
- **robots.txt and terms:** the fetch goes against instagram.com's robots.txt. As with LinkedIn it is a deliberate,
  documented, switchable exception, limited to Reels the user shared, one request each, logged out. Never log in
  on the server, never use cookies or burner accounts.
- **Hugging Face:** plain, low-rate HTTPS GETs with an honest User-Agent only. No headless browser, no TLS
  impersonation libraries, no yt-dlp on the Space.
- **Privacy:** captions and transcripts stay in the user's own library; nothing is republished.
- **Not doing:** paid scraping APIs, the official Meta oEmbed (its terms forbid indexing and it no longer returns
  the caption), logged-in tools (instaloader, gallery-dl with cookies), desktop-only extension capture as the main
  route (Reels are saved from the phone).

## 7. Decisions for the owner

1. `INSTAGRAM_PUBLIC_FETCH_ENABLED` on by default, like LinkedIn? (Assumed yes.)
2. Thin-content threshold: start at 12 meaningful words and tune on the eval set?
3. P2 model: `base` (≈150 MB, faster) first, `small` (≈460 MB, more accurate) only if `base` misses on real Reels?
