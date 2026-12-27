"""YouTube URL parsing, transcript fetching, and intelligent cue merging."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import parse_qs, urlparse


@dataclass(slots=True)
class TranscriptCue:
    """A single timed speech segment suitable for real-time dubbing."""

    index: int
    start: float
    duration: float
    text: str

    @property
    def end(self) -> float:
        return round(self.start + self.duration, 3)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "start": round(self.start, 3),
            "duration": round(self.duration, 3),
            "end": self.end,
            "text": self.text,
        }


_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def extract_video_id(url_or_id: str) -> str:
    """Extract an 11-character YouTube video ID from any YouTube URL or raw ID."""
    raw = (url_or_id or "").strip()
    if not raw:
        raise ValueError("Please provide a YouTube URL or 11-character video ID.")

    if _YT_ID_RE.match(raw):
        return raw

    # Prepend scheme if user pasted youtube.com/watch?v=...
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    path_parts = [p for p in parsed.path.split("/") if p]

    candidate = ""
    if host in {"youtu.be", "www.youtu.be"} and path_parts:
        candidate = path_parts[0]
    elif "youtube.com" in host or "youtube-nocookie.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            candidate = qs["v"][0]
        elif len(path_parts) >= 2 and path_parts[0] in {"embed", "shorts", "live", "v"}:
            candidate = path_parts[1]

    if _YT_ID_RE.match(candidate):
        return candidate

    raise ValueError(f"Could not extract a valid YouTube video ID from: {url_or_id!r}")


def _clean_caption_text(text: str) -> str:
    """Clean HTML entities, newlines, and non-speech tags like [Music] from captions."""
    cleaned = html.unescape(text or "")
    cleaned = cleaned.replace("\n", " ").replace("\r", " ")
    # Remove pure bracketed sound cues if they appear alongside speech
    cleaned = re.sub(r"\s*\[[^\]]{1,24}\]\s*", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def merge_transcript_cues(
    raw_cues: Iterable[dict],
    max_duration: float = 7.5,
    max_chars: int = 135,
    pause_threshold: float = 1.1,
) -> list[TranscriptCue]:
    """Merge fragmented YouTube auto-captions into natural spoken dubbing clauses.

    YouTube auto-captions frequently break sentences into 1.5–2.5 second fragments.
    Merging them into natural 3–7.5 second clauses drastically improves Cantonese
    translation quality and voice prosody while keeping tight sync with the video.
    """
    merged: list[TranscriptCue] = []
    buf_texts: list[str] = []
    buf_start: float | None = None
    buf_end: float = 0.0

    def flush() -> None:
        nonlocal buf_texts, buf_start, buf_end
        if buf_start is None or not buf_texts:
            buf_texts = []
            buf_start = None
            return
        combined = " ".join(buf_texts).strip()
        if combined:
            duration = max(0.8, buf_end - buf_start)
            merged.append(
                TranscriptCue(
                    index=len(merged),
                    start=round(buf_start, 3),
                    duration=round(duration, 3),
                    text=combined,
                )
            )
        buf_texts = []
        buf_start = None
        buf_end = 0.0

    for item in raw_cues:
        text = _clean_caption_text(str(item.get("text", "")))
        if not text:
            continue
        start = float(item.get("start", 0.0))
        dur = float(item.get("duration", 2.0))
        end = start + max(dur, 0.3)

        if buf_start is None:
            buf_start = start
            buf_end = end
            buf_texts = [text]
        else:
            gap = start - buf_end
            projected_dur = end - buf_start
            projected_len = sum(len(t) for t in buf_texts) + len(text) + len(buf_texts)

            if gap >= pause_threshold or projected_dur > max_duration or projected_len > max_chars:
                flush()
                buf_start = start
                buf_end = end
                buf_texts = [text]
            else:
                buf_texts.append(text)
                buf_end = max(buf_end, end)

        # Flush naturally on sentence-ending punctuation if buffer is substantial
        joined_now = " ".join(buf_texts)
        if re.search(r"[.!?。！？]$", text) and (len(joined_now) >= 36 or (buf_end - (buf_start or 0.0)) >= 2.8):
            flush()

    flush()
    return merged


def _parse_json3_events(data: dict) -> list[dict]:
    """Convert YouTube timedtext json3 payload into raw {start, duration, text} dicts."""
    raw: list[dict] = []
    for ev in data.get("events") or []:
        segs = ev.get("segs")
        if not segs:
            continue
        text = "".join(str(s.get("utf8", "")) for s in segs).replace("\n", " ").strip()
        if not text:
            continue
        start = float(ev.get("tStartMs", 0)) / 1000.0
        dur = float(ev.get("dDurationMs", 2200)) / 1000.0
        raw.append({"start": start, "duration": max(0.3, dur), "text": text})
    return raw


def _pick_ytdlp_track(
    subtitles: dict,
    auto_captions: dict,
    langs: list[str],
) -> tuple[str, list[dict]] | None:
    """Select the best manual or auto-generated caption track for preferred languages."""
    # Prefer manual subtitles first, then original-language auto-captions (e.g. en-orig), then auto-captions
    for lang in langs:
        if lang in subtitles and subtitles[lang]:
            return lang, subtitles[lang]
        # Prefix match e.g. en -> en-US / en-GB
        for k, tracks in subtitles.items():
            if tracks and (k.lower() == lang.lower() or k.lower().startswith(lang.lower() + "-")):
                return k, tracks

    for lang in langs:
        orig_key = f"{lang}-orig"
        if orig_key in auto_captions and auto_captions[orig_key]:
            return lang, auto_captions[orig_key]
        if lang in auto_captions and auto_captions[lang]:
            return lang, auto_captions[lang]
        for k, tracks in auto_captions.items():
            # Avoid auto-translated tracks like "en-ar" when looking for original English
            if tracks and k.lower().startswith(lang.lower() + "-orig"):
                return lang, tracks

    # Last resort: pick first available manual subtitle, then first original auto-caption
    for k, tracks in subtitles.items():
        if tracks:
            return k, tracks
    for k, tracks in auto_captions.items():
        if tracks and k.endswith("-orig"):
            return k.replace("-orig", ""), tracks
    for k, tracks in auto_captions.items():
        if tracks:
            return k, tracks
    return None


def _download_subtitle_url(ydl, url: str) -> str:
    """Download subtitle payload via yt-dlp urlopen with httpx+certifi fallback."""
    try:
        return ydl.urlopen(url).read().decode("utf-8", errors="replace")
    except Exception:
        import httpx

        resp = httpx.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20.0, follow_redirects=True)
        resp.raise_for_status()
        return resp.text


def _fetch_via_ytdlp(
    video_id: str,
    langs: list[str],
    cookies_browser: str | None = None,
) -> tuple[str, list[dict]] | None:
    """Extract manual or auto-generated YouTube captions via yt-dlp."""
    import json
    import yt_dlp

    url = f"https://www.youtube.com/watch?v={video_id}"
    last_err: Exception | None = None

    # Try TV client first (most resilient without cookies), then yt-dlp default, then fallbacks
    client_attempts: list[list[str] | None] = (
        [None, ["tv"], ["web"]] if cookies_browser else [["tv"], None, ["tv_embedded"], ["android_vr"], ["web"]]
    )

    for client_list in client_attempts:
        opts: dict = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "ignore_no_formats_error": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
        }
        if client_list is not None:
            opts["extractor_args"] = {"youtube": {"player_client": client_list}}
        if cookies_browser and cookies_browser != "none":
            opts["cookiesfrombrowser"] = (cookies_browser,)

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    continue
                subs = info.get("subtitles") or {}
                auto = info.get("automatic_captions") or {}
                picked = _pick_ytdlp_track(subs, auto, langs)
                if not picked:
                    continue
                detected_lang, tracks = picked

                # Prefer json3 for exact millisecond timestamps, fallback to vtt/srt
                json3 = next((t for t in tracks if t.get("ext") == "json3" and t.get("url")), None)
                if json3:
                    body = _download_subtitle_url(ydl, json3["url"])
                    raw_items = _parse_json3_events(json.loads(body))
                    if raw_items:
                        return detected_lang, raw_items

                vtt_or_srt = next(
                    (t for t in tracks if t.get("ext") in {"vtt", "srt"} and t.get("url")),
                    None,
                )
                if vtt_or_srt:
                    body = _download_subtitle_url(ydl, vtt_or_srt["url"])
                    parsed_cues = parse_manual_transcript(body, merge=False)
                    if parsed_cues:
                        raw_items = [
                            {"start": c.start, "duration": c.duration, "text": c.text}
                            for c in parsed_cues
                        ]
                        return detected_lang, raw_items
        except Exception as exc:
            last_err = exc
            continue

    if last_err:
        raise last_err
    return None


def _fetch_via_transcript_api(video_id: str, langs: list[str]) -> tuple[str, list[dict]]:
    """Fetch captions using youtube-transcript-api (supports v1.x and v0.6.x)."""
    from youtube_transcript_api import YouTubeTranscriptApi

    detected_lang = langs[0]
    if hasattr(YouTubeTranscriptApi, "fetch"):
        api = YouTubeTranscriptApi()
        try:
            transcript_list = api.list(video_id)
            chosen = None
            try:
                chosen = transcript_list.find_transcript(langs)
            except Exception:
                for t in transcript_list:
                    chosen = t
                    break
            if chosen is None:
                raise RuntimeError("No captions available for this YouTube video.")
            detected_lang = chosen.language_code
            fetched = chosen.fetch()
        except Exception:
            fetched = api.fetch(video_id, languages=langs)
        raw_items = [
            {
                "text": getattr(s, "text", s["text"] if isinstance(s, dict) else ""),
                "start": getattr(s, "start", s["start"] if isinstance(s, dict) else 0.0),
                "duration": getattr(s, "duration", s["duration"] if isinstance(s, dict) else 2.0),
            }
            for s in fetched
        ]
    else:
        raw_items = YouTubeTranscriptApi.get_transcript(video_id, languages=langs)

    return detected_lang, raw_items


def fetch_youtube_transcript(
    url_or_id: str,
    preferred_languages: list[str] | None = None,
    merge: bool = True,
    cookies_browser: str | None = None,
) -> tuple[str, str, list[TranscriptCue]]:
    """Fetch timed captions for a YouTube video.

    Uses yt-dlp (TV/Default/Web subtitle extraction, with optional browser cookies) as
    primary engine for maximum reliability across manual & auto-generated captions,
    with automatic fallback to youtube-transcript-api.
    Returns (video_id, detected_language, list[TranscriptCue]).
    """
    video_id = extract_video_id(url_or_id)
    default_langs = ["en", "en-US", "en-GB", "en-AU", "en-CA", "zh-HK", "zh-Hant", "zh-TW", "ja", "ko"]
    if preferred_languages:
        expanded: list[str] = []
        for code in preferred_languages:
            expanded.append(code)
            if code == "en":
                expanded.extend(["en-US", "en-GB", "en-AU", "en-CA"])
            elif code == "zh":
                expanded.extend(["zh-Hans", "zh-CN", "zh-Hant", "zh-TW", "zh-HK"])
        langs = list(dict.fromkeys(expanded + default_langs))
    else:
        langs = default_langs

    raw_items: list[dict] = []
    detected_lang = langs[0]
    errors: list[str] = []

    # 1. Primary: yt-dlp subtitle & auto-caption extraction (resilient to bot checks)
    try:
        ytdlp_res = _fetch_via_ytdlp(video_id, langs, cookies_browser=cookies_browser)
        if ytdlp_res:
            detected_lang, raw_items = ytdlp_res
    except Exception as exc:
        errors.append(f"yt-dlp: {type(exc).__name__}: {exc}")

    # 2. Fallback: youtube-transcript-api
    if not raw_items:
        try:
            detected_lang, raw_items = _fetch_via_transcript_api(video_id, langs)
        except Exception as exc:
            errors.append(f"transcript-api: {type(exc).__name__}: {exc}")

    if not raw_items:
        detail = "; ".join(errors) if errors else "No manual or auto-generated captions found on this video."
        raise RuntimeError(detail)

    if merge:
        cues = merge_transcript_cues(raw_items)
    else:
        cues = [
            TranscriptCue(
                index=i,
                start=round(float(item["start"]), 3),
                duration=round(float(item.get("duration", 2.0)), 3),
                text=_clean_caption_text(str(item.get("text", ""))),
            )
            for i, item in enumerate(raw_items)
            if _clean_caption_text(str(item.get("text", "")))
        ]

    if not cues:
        raise RuntimeError("Captions track was empty after cleaning non-speech tags.")

    return video_id, detected_lang, cues


def _parse_timestamp_seconds(ts: str) -> float:
    """Parse HH:MM:SS,mmm / MM:SS.mmm / M:SS into seconds."""
    cleaned = ts.strip().replace(",", ".")
    parts = cleaned.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    return float(parts[0])


def parse_manual_transcript(raw_text: str, merge: bool = True) -> list[TranscriptCue]:
    """Parse SRT, WebVTT, YouTube 'Show transcript' copy-paste, or plain text into timed cues.

    Supported formats:
    1. SRT / WebVTT blocks: `00:00:01,000 --> 00:00:04,500`
    2. YouTube sidebar transcript paste:
       `0:04`
       `Hey everyone, welcome back!`
    3. Inline timestamped lines: `0:04 Hey everyone, welcome back!`
    4. Plain text sentences (auto-paced at ~14 chars/sec for quick dubbing).
    """
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []

    # 1. Detect SRT / WebVTT arrow syntax
    arrow_re = re.compile(
        r"(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)"
    )
    if arrow_re.search(text):
        raw_cues: list[dict] = []
        blocks = re.split(r"\n{2,}", text)
        for block in blocks:
            lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
            ts_idx = next((i for i, ln in enumerate(lines) if arrow_re.search(ln)), None)
            if ts_idx is None:
                continue
            m = arrow_re.search(lines[ts_idx])
            assert m is not None
            start = _parse_timestamp_seconds(m.group(1))
            end = _parse_timestamp_seconds(m.group(2))
            body = " ".join(lines[ts_idx + 1 :])
            body = re.sub(r"<[^>]+>", "", body).strip()
            if body:
                raw_cues.append(
                    {"start": start, "duration": max(0.6, end - start), "text": body}
                )
        if raw_cues:
            return merge_transcript_cues(raw_cues) if merge else [
                TranscriptCue(i, round(c["start"], 3), round(c["duration"], 3), c["text"])
                for i, c in enumerate(raw_cues)
            ]

    # 2. Detect YouTube 'Show transcript' format (standalone M:SS or inline M:SS text)
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    ts_only_re = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)$")
    ts_inline_re = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)\s+(.+)$")

    entries: list[tuple[float, str]] = []
    i = 0
    while i < len(lines):
        m_only = ts_only_re.match(lines[i])
        if m_only:
            t = _parse_timestamp_seconds(m_only.group(1))
            buf: list[str] = []
            i += 1
            while i < len(lines) and not ts_only_re.match(lines[i]) and not ts_inline_re.match(lines[i]):
                buf.append(lines[i])
                i += 1
            if buf:
                entries.append((t, " ".join(buf)))
            continue
        m_in = ts_inline_re.match(lines[i])
        if m_in:
            entries.append((_parse_timestamp_seconds(m_in.group(1)), m_in.group(2)))
        i += 1

    if entries:
        raw_cues = []
        for idx, (t, body) in enumerate(entries):
            next_t = entries[idx + 1][0] if idx + 1 < len(entries) else t + max(2.5, len(body) / 14.0)
            dur = max(0.8, min(10.0, next_t - t))
            raw_cues.append({"start": t, "duration": dur, "text": body})
        return merge_transcript_cues(raw_cues) if merge else [
            TranscriptCue(idx, round(c["start"], 3), round(c["duration"], 3), c["text"])
            for idx, c in enumerate(raw_cues)
        ]

    # 3. Plain text fallback: split into natural spoken lines
    sentences = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+|\n+", text) if s.strip()]
    cursor = 0.0
    cues: list[TranscriptCue] = []
    for idx, sent in enumerate(sentences):
        dur = round(max(2.2, min(8.0, len(sent) / 14.0)), 3)
        cues.append(TranscriptCue(index=idx, start=round(cursor, 3), duration=dur, text=sent))
        cursor += dur + 0.35
    return cues


def get_builtin_demo_transcript(preset: str = "neural-networks") -> tuple[str, str, str, list[TranscriptCue]]:
    """Built-in synced demo presets paired with real educational YouTube videos.

    Returns (video_id, title, language, list[TranscriptCue]).
    """
    if preset == "ai-agents":
        return (
            "aircAruvnKk",
            "3Blue1Brown — But what is a neural network? (Opening Demo)",
            "en",
            [
                TranscriptCue(
                    index=0,
                    start=0.5,
                    duration=4.5,
                    text="This is a three. It is sloppily written and rendered at an extremely low resolution of 28 by 28 pixels.",
                ),
                TranscriptCue(
                    index=1,
                    start=5.5,
                    duration=4.5,
                    text="Yet your brain has no trouble recognizing it as a three, and I want you to pause and appreciate how crazy that is.",
                ),
                TranscriptCue(
                    index=2,
                    start=10.5,
                    duration=5.0,
                    text="Even though the exact pixel values are completely different every time someone writes a three, our visual cortex handles it effortlessly.",
                ),
                TranscriptCue(
                    index=3,
                    start=16.0,
                    duration=5.0,
                    text="But if I told you to write a computer program that takes a grid of 28 by 28 pixels and outputs a single number from zero to nine...",
                ),
                TranscriptCue(
                    index=4,
                    start=21.5,
                    duration=4.8,
                    text="Suddenly, a task that feels laughably easy for a human becomes ridiculously difficult to program by hand.",
                ),
                TranscriptCue(
                    index=5,
                    start=26.8,
                    duration=4.8,
                    text="That is where neural networks come in, inspired by the way neurons connect and fire inside a real brain.",
                ),
            ],
        )

    return (
        "aircAruvnKk",
        "Neural Networks Explained — Real-Time Cantonese Dubbing Demo",
        "en",
        [
            TranscriptCue(
                index=0,
                start=0.5,
                duration=4.2,
                text="Hey everyone, welcome back! Today we are exploring how neural networks actually learn from raw data.",
            ),
            TranscriptCue(
                index=1,
                start=5.0,
                duration=4.8,
                text="Instead of reading stiff written subtitles, this studio translates English speech into natural Hong Kong Cantonese in real time.",
            ),
            TranscriptCue(
                index=2,
                start=10.2,
                duration=4.8,
                text="Notice how the original YouTube audio automatically ducks down whenever the Cantonese voice starts speaking.",
            ),
            TranscriptCue(
                index=3,
                start=15.4,
                duration=4.8,
                text="You can paste any YouTube URL, paste a transcript, or switch to Live Audio mode for live streams.",
            ),
            TranscriptCue(
                index=4,
                start=20.6,
                duration=4.6,
                text="Try clicking any line in the transcript on the right to jump straight there, or switch between HiuGaai and WanLung voices!",
            ),
        ],
    )
