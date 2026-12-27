"""Automated tests for YuetVoice Cantonese translation pipeline & FastAPI endpoints."""

from __future__ import annotations

import asyncio
import pytest
from fastapi.testclient import TestClient

from server import app
from yt_translator import (
    extract_video_id,
    merge_transcript_cues,
    parse_manual_transcript,
    translate_and_synthesize,
    written_to_colloquial_cantonese,
)


def test_extract_video_id_variants():
    assert extract_video_id("https://www.youtube.com/watch?v=aircAruvnKk") == "aircAruvnKk"
    assert extract_video_id("https://youtu.be/aircAruvnKk?t=12") == "aircAruvnKk"
    assert extract_video_id("https://youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_video_id("youtube.com/embed/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_video_id("aircAruvnKk") == "aircAruvnKk"

    with pytest.raises(ValueError):
        extract_video_id("https://example.com/not-youtube")


def test_merge_transcript_cues():
    raw = [
        {"start": 0.0, "duration": 1.4, "text": "Hey everyone,"},
        {"start": 1.4, "duration": 1.8, "text": "welcome back to the channel!"},
        {"start": 5.5, "duration": 2.0, "text": "[Music] Today we build Cantonese dubbing."},
    ]
    merged = merge_transcript_cues(raw)
    assert len(merged) == 2
    assert merged[0].text == "Hey everyone, welcome back to the channel!"
    assert merged[0].start == 0.0
    assert merged[1].text == "Today we build Cantonese dubbing."
    assert merged[1].start == 5.5


def test_parse_manual_transcript_formats():
    yt_paste = """
    0:01
    Hey everyone, welcome back!
    0:05
    Today we are testing Cantonese dubbing.
    """
    cues_yt = parse_manual_transcript(yt_paste, merge=False)
    assert len(cues_yt) == 2
    assert cues_yt[0].start == 1.0
    assert cues_yt[1].start == 5.0

    srt_text = """1
00:00:01,000 --> 00:00:04,200
Hello world!

2
00:00:05,000 --> 00:00:08,500
This is a Cantonese dub test.
"""
    cues_srt = parse_manual_transcript(srt_text, merge=False)
    assert len(cues_srt) == 2
    assert cues_srt[0].duration == pytest.approx(3.2, abs=0.05)


def test_written_to_colloquial_cantonese():
    out = written_to_colloquial_cantonese("我們為什麼不知道這個軟體的目的是什麼？")
    assert "我哋" in out
    assert "點解" in out
    assert "唔知" in out
    assert "呢個" in out
    assert "軟件" in out
    assert "目的" in out  # Protected compound preserved!
    assert "乜嘢" in out


def test_live_translate_and_synthesize_end_to_end():
    seg = asyncio.run(
        translate_and_synthesize(
            "Hey everyone, welcome back! Why is Cantonese so expressive?",
            source_lang="en",
            style="colloquial_yue",
            provider="free",
        )
    )
    assert seg.provider == "free"
    assert len(seg.cantonese_text) > 4
    assert len(seg.audio_bytes) > 4000
    assert seg.audio_mime == "audio/mpeg"


def test_fastapi_endpoints():
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_cfg = client.get("/api/config")
    assert r_cfg.status_code == 200
    assert len(r_cfg.json()["voices"]) == 3

    r_demo = client.get("/api/youtube/demo")
    assert r_demo.status_code == 200
    demo = r_demo.json()
    assert demo["ok"] is True
    assert len(demo["cues"]) >= 5

    r_dub = client.post(
        "/api/dub/segment",
        json={
            "text": "Today we are building a real-time Cantonese voice translator.",
            "source_lang": "en",
            "style": "colloquial_yue",
            "provider": "free",
        },
    )
    assert r_dub.status_code == 200
    dub = r_dub.json()
    assert dub["cantonese_text"]
    assert len(dub["audio_base64"]) > 2000

    r_yt = client.post(
        "/api/youtube/transcript",
        json={"url": "https://www.youtube.com/watch?v=aircAruvnKk", "source_lang": "en", "merge": True},
    )
    assert r_yt.status_code == 200
    yt_data = r_yt.json()
    assert yt_data["ok"] is True
    assert len(yt_data["cues"]) > 50

    # WebSocket live speech text streaming
    with client.websocket_connect("/ws/live-audio") as ws:
        ws.send_json({"type": "config", "provider": "free", "style": "colloquial_yue"})
        ack = ws.receive_json()
        assert ack["type"] == "config_ack"

        ws.send_json({"type": "text", "text": "Good morning everyone, let's get started!"})
        resp = ws.receive_json()
        assert resp["type"] == "dub"
        assert resp["cantonese_text"]
        assert len(resp["audio_base64"]) > 2000
