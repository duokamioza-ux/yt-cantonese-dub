"""Hong Kong Cantonese Neural TTS engine powered by Microsoft Edge TTS.

Generates natural Hong Kong Cantonese speech (MP3) with zero API keys required,
plus LRU audio caching so replays and seeks are instantaneous.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

import edge_tts


@dataclass(frozen=True, slots=True)
class CantoneseVoice:
    id: str
    label: str
    gender: str
    style_note: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "gender": self.gender,
            "style_note": self.style_note,
        }


HK_CANTONESE_VOICES: tuple[CantoneseVoice, ...] = (
    CantoneseVoice(
        id="zh-HK-HiuGaaiNeural",
        label="曉佳 HiuGaai",
        gender="Female",
        style_note="Warm, natural Hong Kong narrator",
    ),
    CantoneseVoice(
        id="zh-HK-WanLungNeural",
        label="雲龍 WanLung",
        gender="Male",
        style_note="Clear, steady Hong Kong male host",
    ),
    CantoneseVoice(
        id="zh-HK-HiuMaanNeural",
        label="曉曼 HiuMaan",
        gender="Female",
        style_note="Bright, conversational Hong Kong voice",
    ),
)

DEFAULT_VOICE = "zh-HK-HiuGaaiNeural"
_VALID_VOICE_IDS = {v.id for v in HK_CANTONESE_VOICES}


class _AudioLRUCache:
    def __init__(self, max_items: int = 256) -> None:
        self._max_items = max_items
        self._store: OrderedDict[tuple[str, str, str], bytes] = OrderedDict()

    def get(self, key: tuple[str, str, str]) -> bytes | None:
        data = self._store.get(key)
        if data is not None:
            self._store.move_to_end(key)
        return data

    def set(self, key: tuple[str, str, str], data: bytes) -> None:
        self._store[key] = data
        self._store.move_to_end(key)
        if len(self._store) > self._max_items:
            self._store.popitem(last=False)


_TTS_CACHE = _AudioLRUCache(max_items=256)


def normalize_rate(rate_multiplier: float) -> str:
    """Convert numeric speed multiplier (e.g. 1.15) into edge-tts rate string ('+15%')."""
    clamped = max(0.7, min(1.5, float(rate_multiplier)))
    pct = int(round((clamped - 1.0) * 100))
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


async def synthesize_cantonese_speech(
    text: str,
    voice: str = DEFAULT_VOICE,
    rate: float = 1.05,
) -> bytes:
    """Synthesize Hong Kong Cantonese speech (audio/mpeg bytes) using Edge Neural TTS."""
    cleaned = (text or "").strip()
    if not cleaned:
        return b""

    chosen_voice = voice if voice in _VALID_VOICE_IDS else DEFAULT_VOICE
    rate_str = normalize_rate(rate)
    cache_key = (chosen_voice, rate_str, cleaned)

    cached = _TTS_CACHE.get(cache_key)
    if cached is not None:
        return cached

    communicator = edge_tts.Communicate(text=cleaned, voice=chosen_voice, rate=rate_str)
    chunks: list[bytes] = []
    async for msg in communicator.stream():
        if msg.get("type") == "audio":
            chunks.append(msg["data"])

    audio_bytes = b"".join(chunks)
    if audio_bytes:
        _TTS_CACHE.set(cache_key, audio_bytes)
    return audio_bytes
