"""FastAPI server for YuetVoice — Real-Time YouTube Cantonese Voice Translator.

Provides REST, SSE streaming, and WebSocket endpoints over the reusable
`yt_translator` pipeline, plus serves the web studio UI from `./static`.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Literal

try:
    import certifi

    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
except Exception:
    pass

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from yt_translator import (
    DEFAULT_VOICE,
    HK_CANTONESE_VOICES,
    extract_video_id,
    fetch_youtube_transcript,
    get_builtin_demo_transcript,
    parse_manual_transcript,
    process_audio_chunk,
    stream_youtube_cantonese_dub,
    synthesize_cantonese_speech,
    translate_and_synthesize,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="YuetVoice — Real-Time YouTube Cantonese Translator",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _no_cache_static(request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


class TranscriptRequest(BaseModel):
    url: str = Field(..., min_length=1)
    source_lang: str = "en"
    merge: bool = True
    cookies_browser: str | None = None


class ManualTranscriptRequest(BaseModel):
    url: str = ""
    raw_transcript: str = Field(..., min_length=1)
    source_lang: str = "en"
    merge: bool = True


class DubSegmentRequest(BaseModel):
    text: str = Field(..., min_length=1)
    index: int = 0
    start: float = 0.0
    duration: float = 0.0
    source_lang: str = "en"
    style: Literal["colloquial_yue", "written_zh_hk"] = "colloquial_yue"
    voice: str = DEFAULT_VOICE
    rate: float = 1.06
    provider: Literal["auto", "free", "gemini", "openai"] = "auto"
    api_key: str | None = None
    context: list[str] = Field(default_factory=list)
    synthesize_audio: bool = True


class StreamDubRequest(BaseModel):
    url: str = Field(..., min_length=1)
    source_lang: str = "en"
    style: Literal["colloquial_yue", "written_zh_hk"] = "colloquial_yue"
    voice: str = DEFAULT_VOICE
    rate: float = 1.06
    provider: Literal["auto", "free", "gemini", "openai"] = "auto"
    api_key: str | None = None
    start_time: float = 0.0


async def _fetch_youtube_oembed(video_id: str) -> dict:
    """Fetch public YouTube video title & channel metadata via oEmbed (no key needed)."""
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(
                "https://www.youtube.com/oembed",
                params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            )
            if resp.status_code == 200:
                data = resp.json()
                return {
                    "title": data.get("title", ""),
                    "author": data.get("author_name", ""),
                    "thumbnail": data.get("thumbnail_url", ""),
                }
    except Exception:
        pass
    return {"title": "", "author": "", "thumbnail": ""}


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok", "service": "yuetvoice"}


@app.get("/api/config")
async def get_config() -> dict:
    return {
        "voices": [v.to_dict() for v in HK_CANTONESE_VOICES],
        "default_voice": DEFAULT_VOICE,
        "styles": [
            {"id": "colloquial_yue", "label": "廣東話口語 · Colloquial HK"},
            {"id": "written_zh_hk", "label": "書面語 · Standard HK Chinese"},
        ],
        "source_languages": [
            {"id": "en", "label": "English"},
            {"id": "auto", "label": "Auto-detect"},
            {"id": "ja", "label": "Japanese (日本語)"},
            {"id": "ko", "label": "Korean (한국어)"},
            {"id": "zh", "label": "Mandarin (普通話)"},
            {"id": "es", "label": "Spanish"},
            {"id": "fr", "label": "French"},
        ],
        "env_providers": {
            "gemini": bool(os.getenv("GEMINI_API_KEY")),
            "openai": bool(os.getenv("OPENAI_API_KEY")),
        },
    }


@app.post("/api/youtube/transcript")
async def api_youtube_transcript(req: TranscriptRequest) -> dict:
    try:
        video_id = extract_video_id(req.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    meta_task = asyncio.create_task(_fetch_youtube_oembed(video_id))
    preferred = [req.source_lang] if req.source_lang and req.source_lang != "auto" else None

    try:
        cookies = req.cookies_browser if req.cookies_browser and req.cookies_browser != "none" else None
        _, detected_lang, cues = await asyncio.to_thread(
            fetch_youtube_transcript, video_id, preferred, req.merge, cookies
        )
        meta = await meta_task
        return {
            "ok": True,
            "video_id": video_id,
            "title": meta["title"] or f"YouTube Video ({video_id})",
            "author": meta["author"],
            "language": detected_lang,
            "cues": [c.to_dict() for c in cues],
        }
    except Exception as exc:
        meta = await meta_task
        err_name = type(exc).__name__
        err_msg = str(exc)
        print(f"[YuetVoice] Transcript fetch failed for {video_id}: {err_name}: {err_msg}")
        is_blocked = (
            "Blocked" in err_name
            or "RequestBlocked" in err_msg
            or "IpBlocked" in err_msg
            or "Sign in to confirm" in err_msg
            or "blocking requests" in err_msg.lower()
        )
        return {
            "ok": False,
            "video_id": video_id,
            "title": meta["title"] or f"YouTube Video ({video_id})",
            "author": meta["author"],
            "error_code": "ip_blocked" if is_blocked else "no_captions",
            "detail": err_msg[:300],
            "message": (
                "YouTube asked for bot verification / blocked unauthenticated caption fetching on this network. "
                "Click 'Retry with Chrome Cookies' (or Edge/Safari in Settings) to use your logged-in YouTube session, "
                "or paste the transcript / use Live Audio mode."
                if is_blocked
                else f"No captions could be loaded for this video ({err_msg[:180]}). You can retry with browser cookies, paste a transcript, or use Live Audio mode."
            ),
            "cues": [],
        }


@app.post("/api/youtube/parse-transcript")
async def api_parse_transcript(req: ManualTranscriptRequest) -> dict:
    video_id = ""
    meta = {"title": "Custom Transcript Session", "author": ""}
    if req.url.strip():
        try:
            video_id = extract_video_id(req.url)
            meta = await _fetch_youtube_oembed(video_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    cues = parse_manual_transcript(req.raw_transcript, merge=req.merge)
    if not cues:
        raise HTTPException(status_code=400, detail="No valid caption lines were found in the pasted text.")

    return {
        "ok": True,
        "video_id": video_id,
        "title": meta.get("title") or (f"YouTube Video ({video_id})" if video_id else "Custom Transcript"),
        "author": meta.get("author", ""),
        "language": req.source_lang,
        "cues": [c.to_dict() for c in cues],
    }


@app.get("/api/youtube/demo")
async def api_youtube_demo(preset: str = Query("ai-agents")) -> dict:
    video_id, title, lang, cues = get_builtin_demo_transcript(preset=preset)
    return {
        "ok": True,
        "video_id": video_id,
        "title": title,
        "author": "3Blue1Brown · Interactive Demo",
        "language": lang,
        "cues": [c.to_dict() for c in cues],
    }


@app.post("/api/dub/segment")
async def api_dub_segment(req: DubSegmentRequest) -> dict:
    try:
        seg = await translate_and_synthesize(
            req.text,
            index=req.index,
            start=req.start,
            duration=req.duration,
            source_lang=req.source_lang,
            style=req.style,
            voice=req.voice,
            rate=req.rate,
            provider=req.provider,
            api_key=req.api_key,
            context=req.context,
            synthesize_audio=req.synthesize_audio,
        )
        return seg.to_payload(include_audio_b64=req.synthesize_audio)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Upstream translation API returned HTTP {exc.response.status_code}. Check your API key or switch to Free mode.",
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Dubbing failed: {exc}") from exc


@app.post("/api/dub/audio-chunk")
async def api_dub_audio_chunk(
    audio: UploadFile = File(...),
    source_lang: str = Form("en"),
    style: Literal["colloquial_yue", "written_zh_hk"] = Form("colloquial_yue"),
    voice: str = Form(DEFAULT_VOICE),
    rate: float = Form(1.08),
    provider: Literal["auto", "free", "gemini", "openai"] = Form("auto"),
    api_key: str | None = Form(None),
    synthesize_audio: bool = Form(True),
) -> dict:
    raw_bytes = await audio.read()
    if len(raw_bytes) < 400:
        return {
            "source_text": "",
            "cantonese_text": "",
            "audio_base64": "",
            "provider": provider,
            "latency_ms": 0,
        }

    try:
        seg = await process_audio_chunk(
            raw_bytes,
            mime_type=audio.content_type or "audio/webm",
            source_lang=source_lang,
            style=style,
            voice=voice,
            rate=rate,
            provider=provider,
            api_key=api_key,
            synthesize_audio=synthesize_audio,
        )
        return seg.to_payload(include_audio_b64=synthesize_audio)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Audio chunk translation failed: {exc}") from exc


@app.get("/api/tts")
async def api_tts_preview(
    text: str = Query(..., min_length=1, max_length=400),
    voice: str = Query(DEFAULT_VOICE),
    rate: float = Query(1.05),
) -> Response:
    audio_bytes = await synthesize_cantonese_speech(text, voice=voice, rate=rate)
    return Response(content=audio_bytes, media_type="audio/mpeg")


@app.post("/api/dub/stream")
async def api_dub_stream(req: StreamDubRequest) -> StreamingResponse:
    """SSE stream yielding translated & dubbed Cantonese segments in real time."""

    async def event_gen():
        try:
            async for seg in stream_youtube_cantonese_dub(
                req.url,
                source_lang=req.source_lang,
                style=req.style,
                voice=req.voice,
                rate=req.rate,
                provider=req.provider,
                api_key=req.api_key,
                start_time=req.start_time,
            ):
                yield f"data: {json.dumps(seg.to_payload(), ensure_ascii=False)}\n\n"
            yield "event: done\ndata: {}\n\n"
        except Exception as exc:
            yield f"event: error\ndata: {json.dumps({'detail': str(exc)})}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.websocket("/ws/live-audio")
async def ws_live_audio(ws: WebSocket) -> None:
    """Real-time WebSocket for live speech text or captured tab-audio chunks."""
    await ws.accept()
    cfg = {
        "source_lang": "en",
        "style": "colloquial_yue",
        "voice": DEFAULT_VOICE,
        "rate": 1.08,
        "provider": "auto",
        "api_key": None,
        "mime_type": "audio/webm",
        "synthesize_audio": True,
    }
    recent_context: list[str] = []

    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break

            if msg.get("text"):
                data = json.loads(msg["text"])
                kind = data.get("type")
                if kind == "config":
                    for k in cfg:
                        if k in data:
                            cfg[k] = data[k]
                    await ws.send_json({"type": "config_ack", "provider": cfg["provider"]})
                elif kind == "text":
                    utterance = str(data.get("text", "")).strip()
                    if not utterance:
                        continue
                    try:
                        seg = await translate_and_synthesize(
                            utterance,
                            source_lang=cfg["source_lang"],
                            style=cfg["style"],
                            voice=cfg["voice"],
                            rate=float(cfg["rate"]),
                            provider=cfg["provider"],
                            api_key=cfg["api_key"],
                            context=recent_context,
                            synthesize_audio=bool(cfg["synthesize_audio"]),
                        )
                        recent_context = (recent_context + [utterance])[-3:]
                        await ws.send_json({"type": "dub", **seg.to_payload()})
                    except Exception as exc:
                        await ws.send_json({"type": "error", "detail": str(exc)})

            elif msg.get("bytes"):
                raw_audio = msg["bytes"]
                if len(raw_audio) < 400:
                    continue
                try:
                    seg = await process_audio_chunk(
                        raw_audio,
                        mime_type=cfg["mime_type"],
                        source_lang=cfg["source_lang"],
                        style=cfg["style"],
                        voice=cfg["voice"],
                        rate=float(cfg["rate"]),
                        provider=cfg["provider"],
                        api_key=cfg["api_key"],
                        synthesize_audio=bool(cfg["synthesize_audio"]),
                    )
                    if seg.cantonese_text:
                        await ws.send_json({"type": "dub", **seg.to_payload()})
                except Exception as exc:
                    await ws.send_json({"type": "error", "detail": str(exc)})
    except WebSocketDisconnect:
        pass


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "3000"))
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload=False)
