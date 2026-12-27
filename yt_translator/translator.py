"""Pluggable real-time translation & audio-transcription engines.

Supports three providers with a unified async interface:
- "free": Zero-key built-in translator (Google Translate endpoint + Hong Kong
  colloquial Cantonese 書面語->廣東話口語 converter). Works out of the box.
- "gemini": Google Gemini API (gemini-2.5-flash) for top-tier colloquial Cantonese
  text translation AND single-hop multimodal audio -> Cantonese translation.
- "openai": OpenAI API (gpt-4o-mini + whisper-1) for text and live audio chunks.
"""

from __future__ import annotations

import base64
import json
import os
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import Literal

import httpx

from .cantonese import (
    CantoneseStyle,
    build_llm_audio_prompt,
    build_llm_translation_prompt,
    written_to_colloquial_cantonese,
)

ProviderName = Literal["auto", "free", "gemini", "openai"]


@dataclass(slots=True)
class AudioTranslationResult:
    source_text: str
    translated_text: str
    provider: str


class _LRUCache:
    def __init__(self, maxsize: int = 512) -> None:
        self._maxsize = maxsize
        self._data: OrderedDict[tuple, str] = OrderedDict()

    def get(self, key: tuple) -> str | None:
        val = self._data.get(key)
        if val is not None:
            self._data.move_to_end(key)
        return val

    def set(self, key: tuple, value: str) -> None:
        self._data[key] = value
        self._data.move_to_end(key)
        if len(self._data) > self._maxsize:
            self._data.popitem(last=False)


_TRANSLATION_CACHE = _LRUCache(maxsize=1024)


def resolve_provider(provider: ProviderName = "auto", api_key: str | None = None) -> tuple[str, str | None]:
    """Resolve effective provider name and API key."""
    key = (api_key or "").strip() or None
    if provider == "free":
        return "free", None
    if provider == "gemini":
        effective_key = key or os.getenv("GEMINI_API_KEY")
        if not effective_key:
            raise ValueError("Gemini provider selected, but no Gemini API key was supplied.")
        return "gemini", effective_key
    if provider == "openai":
        effective_key = key or os.getenv("OPENAI_API_KEY")
        if not effective_key:
            raise ValueError("OpenAI provider selected, but no OpenAI API key was supplied.")
        return "openai", effective_key

    # provider == "auto"
    if key:
        if key.startswith("sk-"):
            return "openai", key
        return "gemini", key
    if os.getenv("GEMINI_API_KEY"):
        return "gemini", os.getenv("GEMINI_API_KEY")
    if os.getenv("OPENAI_API_KEY"):
        return "openai", os.getenv("OPENAI_API_KEY")
    return "free", None


async def translate_text_free(
    text: str,
    source_lang: str = "auto",
    style: CantoneseStyle = "colloquial_yue",
    client: httpx.AsyncClient | None = None,
) -> str:
    """Zero-key native Cantonese translation with multi-endpoint fallback.

    Uses Google's native Cantonese target (`tl=yue`) for colloquial Hong Kong Cantonese
    and `tl=zh-TW` for written Chinese, falling back gracefully across endpoints and
    applying the local 書面語->廣東話口語 converter if a fallback returns written Chinese.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return ""

    sl = "auto" if not source_lang or source_lang == "auto" else source_lang.split("-")[0]
    tl = "yue" if style == "colloquial_yue" else "zh-TW"
    headers = {"User-Agent": "Mozilla/5.0"}

    own_client = client is None
    http = client or httpx.AsyncClient(timeout=12.0)
    last_error: Exception | None = None

    try:
        # 1. Primary: clients5.google.com with native Cantonese (tl=yue) or zh-TW
        try:
            resp = await http.get(
                "https://clients5.google.com/translate_a/t",
                params={"client": "dict-chrome-ex", "sl": sl, "tl": tl, "q": cleaned},
                headers=headers,
            )
            resp.raise_for_status()
            payload = resp.json()
            if isinstance(payload, list) and payload:
                first = payload[0]
                if isinstance(first, list) and first:
                    out = str(first[0]).strip()
                else:
                    out = str(first).strip()
                if out:
                    return out
        except Exception as exc:
            last_error = exc

        # 2. Secondary: translate.googleapis.com with tl=yue or tl=zh-TW
        for target_code in ([tl, "zh-TW"] if tl == "yue" else ["zh-TW"]):
            try:
                resp = await http.get(
                    "https://translate.googleapis.com/translate_a/single",
                    params={
                        "client": "gtx",
                        "sl": sl,
                        "tl": target_code,
                        "dt": "t",
                        "q": cleaned,
                    },
                    headers=headers,
                )
                resp.raise_for_status()
                payload = resp.json()
                out = "".join(
                    part[0] for part in (payload[0] or []) if part and part[0]
                ).strip()
                if out:
                    if style == "colloquial_yue" and target_code != "yue":
                        return written_to_colloquial_cantonese(out)
                    return out
            except Exception as exc:
                last_error = exc

        raise RuntimeError(f"Free translation endpoints unavailable: {last_error}")
    finally:
        if own_client:
            await http.aclose()


async def translate_text_gemini(
    text: str,
    api_key: str,
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
    context: list[str] | None = None,
    model: str = "gemini-2.5-flash",
    client: httpx.AsyncClient | None = None,
) -> str:
    """Translate text into authentic Hong Kong Cantonese via Gemini REST API."""
    system_prompt = build_llm_translation_prompt(source_lang=source_lang, style=style, context=context)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {"temperature": 0.25, "maxOutputTokens": 256},
    }

    own_client = client is None
    http = client or httpx.AsyncClient(timeout=18.0)
    try:
        resp = await http.post(url, params={"key": api_key}, json=body)
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        parts = candidates[0]["content"]["parts"] if candidates else []
        out = "".join(p.get("text", "") for p in parts).strip()
        return out.strip('"\'「」')
    finally:
        if own_client:
            await http.aclose()


async def translate_text_openai(
    text: str,
    api_key: str,
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
    context: list[str] | None = None,
    model: str = "gpt-4o-mini",
    client: httpx.AsyncClient | None = None,
) -> str:
    """Translate text into authentic Hong Kong Cantonese via OpenAI Chat Completions."""
    system_prompt = build_llm_translation_prompt(source_lang=source_lang, style=style, context=context)
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    body = {
        "model": model,
        "temperature": 0.25,
        "max_tokens": 256,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
    }

    own_client = client is None
    http = client or httpx.AsyncClient(timeout=18.0)
    try:
        resp = await http.post(url, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()
        out = data["choices"][0]["message"]["content"].strip()
        return out.strip('"\'「」')
    finally:
        if own_client:
            await http.aclose()


async def translate_text(
    text: str,
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
    provider: ProviderName = "auto",
    api_key: str | None = None,
    context: list[str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> tuple[str, str]:
    """Translate text into Cantonese using the configured provider with caching.

    Returns (translated_text, effective_provider).
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return "", "free"

    eff_provider, eff_key = resolve_provider(provider, api_key)
    cache_key = (eff_provider, source_lang, style, cleaned)
    cached = _TRANSLATION_CACHE.get(cache_key)
    if cached is not None:
        return cached, eff_provider

    if eff_provider == "gemini" and eff_key:
        translated = await translate_text_gemini(
            cleaned, eff_key, source_lang=source_lang, style=style, context=context, client=client
        )
    elif eff_provider == "openai" and eff_key:
        translated = await translate_text_openai(
            cleaned, eff_key, source_lang=source_lang, style=style, context=context, client=client
        )
    else:
        translated = await translate_text_free(
            cleaned, source_lang=source_lang, style=style, client=client
        )
        eff_provider = "free"

    if translated:
        _TRANSLATION_CACHE.set(cache_key, translated)
    return translated, eff_provider


def _parse_json_object(raw: str) -> dict:
    """Safely parse a JSON object from an LLM response (handles markdown fences)."""
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


async def transcribe_and_translate_audio(
    audio_bytes: bytes,
    mime_type: str = "audio/webm",
    source_lang: str = "en",
    style: CantoneseStyle = "colloquial_yue",
    provider: ProviderName = "auto",
    api_key: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> AudioTranslationResult:
    """Transcribe and translate a raw audio chunk directly into Cantonese.

    - With Gemini: sends audio directly to gemini-2.5-flash (single-hop speech -> Cantonese!).
    - With OpenAI: transcribes via Whisper (`whisper-1`) then translates via `gpt-4o-mini`.
    - With Free mode: raises a clear informative error explaining that Tab Audio capture
      needs a Gemini/OpenAI key OR users can use Browser Live Speech Recognition (no key!).
    """
    eff_provider, eff_key = resolve_provider(provider, api_key)

    if eff_provider == "gemini" and eff_key:
        prompt = build_llm_audio_prompt(source_lang=source_lang, style=style)
        clean_mime = mime_type.split(";")[0].strip() or "audio/webm"
        b64_audio = base64.b64encode(audio_bytes).decode("ascii")
        url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
        body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": clean_mime, "data": b64_audio}},
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.15,
                "responseMimeType": "application/json",
            },
        }
        own_client = client is None
        http = client or httpx.AsyncClient(timeout=25.0)
        try:
            resp = await http.post(url, params={"key": eff_key}, json=body)
            resp.raise_for_status()
            data = resp.json()
            raw_text = "".join(
                p.get("text", "") for p in data["candidates"][0]["content"]["parts"]
            )
            parsed = _parse_json_object(raw_text)
            return AudioTranslationResult(
                source_text=str(parsed.get("source_text", "")).strip(),
                translated_text=str(parsed.get("translated_text", "")).strip(),
                provider="gemini",
            )
        finally:
            if own_client:
                await http.aclose()

    if eff_provider == "openai" and eff_key:
        ext = "webm" if "webm" in mime_type else ("wav" if "wav" in mime_type else "mp3")
        own_client = client is None
        http = client or httpx.AsyncClient(timeout=25.0)
        try:
            files = {"file": (f"chunk.{ext}", audio_bytes, mime_type.split(";")[0])}
            form = {"model": "whisper-1"}
            if source_lang and source_lang != "auto":
                form["language"] = source_lang.split("-")[0]
            stt_resp = await http.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {eff_key}"},
                data=form,
                files=files,
            )
            stt_resp.raise_for_status()
            source_text = str(stt_resp.json().get("text", "")).strip()
            if not source_text:
                return AudioTranslationResult("", "", "openai")
            translated, _ = await translate_text(
                source_text,
                source_lang=source_lang,
                style=style,
                provider="openai",
                api_key=eff_key,
                client=http,
            )
            return AudioTranslationResult(source_text, translated, "openai")
        finally:
            if own_client:
                await http.aclose()

    raise ValueError(
        "Direct tab-audio transcription requires a Gemini or OpenAI API key in Studio Settings "
        "(or use Live Speech Recognition mode, which works free in Chrome/Edge with no API key)."
    )
