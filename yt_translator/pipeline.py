"""Reusable real-time YouTube-to-Cantonese voice translation pipeline.

Can be imported directly in Python scripts or called via the FastAPI server:

    import asyncio
    from yt_translator import stream_youtube_cantonese_dub, translate_and_synthesize

    async def main():
        # 1. Translate + dub a single live utterance
        seg = await translate_and_synthesize("Hey everyone, welcome back to the channel!")
        print(seg.cantonese_text, len(seg.audio_bytes), "bytes")

        # 2. Stream real-time Cantonese dub segments for any YouTube URL
        async for seg in stream_youtube_cantonese_dub("https://youtu.be/dQw4w9WgXcQ"):
            print(f"[{seg.start:.1f}s] {seg.source_text} -> {seg.cantonese_text}")
"""

from __future__ import annotations

import asyncio
import base64
import time
from dataclasses import dataclass
from typing import AsyncIterator

import httpx

from .cantonese import CantoneseStyle
from .transcript import TranscriptCue, fetch_youtube_transcript
from .translator import ProviderName, transcribe_and_translate_audio, translate_text
from .tts import DEFAULT_VOICE, synthesize_cantonese_speech


@dataclass(slots=True)
class DubSegment:
    """A single translated and voice-synthesized Cantonese dubbing segment."""

    index: int
    start: float
    duration: float
    source_text: str
    cantonese_text: str
    audio_bytes: bytes
    audio_mime: str = "audio/mpeg"
    provider: str = "free"
    voice: str = DEFAULT_VOICE
    latency_ms: int = 0

    def to_payload(self, include_audio_b64: bool = True) -> dict:
        data = {
            "index": self.index,
            "start": round(self.start, 3),
            "duration": round(self.duration, 3),
            "end": round(self.start + self.duration, 3),
            "source_text": self.source_text,
            "cantonese_text": self.cantonese_text,
            "audio_mime": self.audio_mime,
            "provider": self.provider,
            "voice": self.voice,
            "latency_ms": self.latency_ms,
        }
        if include_audio_b64:
            data["audio_base64"] = (
                base64.b64encode(self.audio_bytes).decode("ascii") if self.audio_bytes else ""
            )
        return data


async def translate_and_synthesize(
    text: str,
    *,
    index: int = 0,
    start: float = 0.0,
    duration: float = 0.0,
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
    voice: str = DEFAULT_VOICE,
    rate: float = 1.05,
    provider: ProviderName = "auto",
    api_key: str | None = None,
    context: list[str] | None = None,
    synthesize_audio: bool = True,
    client: httpx.AsyncClient | None = None,
) -> DubSegment:
    """Real-time function: translate one speech segment to Cantonese and synthesize HK voice."""
    t0 = time.perf_counter()
    cantonese_text, eff_provider = await translate_text(
        text,
        source_lang=source_lang,
        style=style,
        provider=provider,
        api_key=api_key,
        context=context,
        client=client,
    )

    audio_bytes = b""
    if synthesize_audio and cantonese_text:
        audio_bytes = await synthesize_cantonese_speech(cantonese_text, voice=voice, rate=rate)

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return DubSegment(
        index=index,
        start=start,
        duration=duration,
        source_text=text,
        cantonese_text=cantonese_text,
        audio_bytes=audio_bytes,
        provider=eff_provider,
        voice=voice,
        latency_ms=elapsed_ms,
    )


async def process_audio_chunk(
    audio_bytes: bytes,
    *,
    mime_type: str = "audio/webm",
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
    voice: str = DEFAULT_VOICE,
    rate: float = 1.08,
    provider: ProviderName = "auto",
    api_key: str | None = None,
    synthesize_audio: bool = True,
) -> DubSegment:
    """Real-time speech-to-speech function: raw audio chunk -> transcript -> Cantonese -> HK voice."""
    t0 = time.perf_counter()
    result = await transcribe_and_translate_audio(
        audio_bytes,
        mime_type=mime_type,
        source_lang=source_lang,
        style=style,
        provider=provider,
        api_key=api_key,
    )

    dub_audio = b""
    if synthesize_audio and result.translated_text:
        dub_audio = await synthesize_cantonese_speech(
            result.translated_text, voice=voice, rate=rate
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return DubSegment(
        index=0,
        start=0.0,
        duration=0.0,
        source_text=result.source_text,
        cantonese_text=result.translated_text,
        audio_bytes=dub_audio,
        provider=result.provider,
        voice=voice,
        latency_ms=elapsed_ms,
    )


async def stream_youtube_cantonese_dub(
    youtube_url: str,
    *,
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
    voice: str = DEFAULT_VOICE,
    rate: float = 1.05,
    provider: ProviderName = "auto",
    api_key: str | None = None,
    start_time: float = 0.0,
    lookahead: int = 3,
    synthesize_audio: bool = True,
) -> AsyncIterator[DubSegment]:
    """Stream real-time Cantonese dubbed segments for a YouTube video URL.

    Uses bounded concurrent lookahead prefetching so upcoming lines are translated
    and synthesized before playback reaches them.
    """
    preferred = [source_lang] if source_lang and source_lang != "auto" else None
    _, detected_lang, cues = await asyncio.to_thread(fetch_youtube_transcript, youtube_url, preferred)

    active_cues: list[TranscriptCue] = [c for c in cues if c.end >= start_time]
    if not active_cues:
        return

    async with httpx.AsyncClient(timeout=20.0) as client:
        inflight: list[asyncio.Task[DubSegment]] = []
        recent_context: list[str] = []

        def launch(cue: TranscriptCue, ctx: list[str]) -> asyncio.Task[DubSegment]:
            return asyncio.create_task(
                translate_and_synthesize(
                    cue.text,
                    index=cue.index,
                    start=cue.start,
                    duration=cue.duration,
                    source_lang=detected_lang,
                    style=style,
                    voice=voice,
                    rate=rate,
                    provider=provider,
                    api_key=api_key,
                    context=ctx,
                    synthesize_audio=synthesize_audio,
                    client=client,
                )
            )

        cue_iter = iter(active_cues)
        # Prime lookahead window
        for _ in range(max(1, lookahead)):
            nxt = next(cue_iter, None)
            if nxt is None:
                break
            inflight.append(launch(nxt, list(recent_context)))
            recent_context = (recent_context + [nxt.text])[-3:]

        while inflight:
            segment = await inflight.pop(0)
            nxt = next(cue_iter, None)
            if nxt is not None:
                inflight.append(launch(nxt, list(recent_context)))
                recent_context = (recent_context + [nxt.text])[-3:]
            yield segment
