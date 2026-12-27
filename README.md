# 粵聲 YuetVoice — Real-Time YouTube Cantonese Voice Translator

A real-time YouTube-to-Cantonese (廣東話口語) voice dubbing web app and reusable Python translation library. Works out of the box with **zero API keys** (native Cantonese translation + Microsoft Edge Hong Kong Cantonese neural voices), with optional plug-in support for **Google Gemini** (`gemini-2.5-flash`) and **OpenAI** (`gpt-4o-mini` + `whisper-1`).

## Features

- **YouTube Dub Studio**: Paste any YouTube URL (or paste YouTube's transcript / `.srt` / `.vtt`, or try the synced demo) for real-time Cantonese voice dubbing synchronized with the YouTube player.
- **Natural Colloquial Hong Kong Cantonese (廣東話口語)**: Uses authentic spoken Hong Kong Cantonese (係、唔、嘅、咗、點解、睇片) with an option to toggle to Standard Written HK Chinese (書面語).
- **Hong Kong Neural Voices**: `zh-HK-HiuGaaiNeural` (曉佳), `zh-HK-WanLungNeural` (雲龍), `zh-HK-HiuMaanNeural` (曉曼), plus offline Browser `zh-HK` SpeechSynthesis fallback.
- **Smart Auto-Ducking & Pace Fitting**: Automatically lowers YouTube's original audio volume while Cantonese dubbing is speaking and smoothly restores it during pauses; auto-fits playback rate so dubs stay in sync.
- **Live Audio Mode**:
  - **Free Live Speech Recognition**: Zero-key continuous speech-to-Cantonese dubbing over WebSocket.
  - **Capture YouTube Tab Audio**: Share any YouTube tab's audio with rolling chunk transcription via Gemini Multimodal or OpenAI Whisper.
- **Export Cantonese `.SRT`**: Download bilingual Cantonese + English subtitles in one click.

## Quick Start

```bash
cd yt-cantonese-dub
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python server.py
```

Open `http://localhost:3000` in your browser (or set `PORT=<port> python server.py` to use any custom port).

## Using the Reusable Python Functions

```python
import asyncio
from yt_translator import translate_and_synthesize, stream_youtube_cantonese_dub

async def main():
    # 1. Translate & synthesize a single utterance into Hong Kong Cantonese MP3 audio
    seg = await translate_and_synthesize(
        "Hey everyone, welcome back! Why does this work so well?",
        source_lang="en",
        style="colloquial_yue",
        voice="zh-HK-HiuGaaiNeural",
        provider="auto",  # uses free native Cantonese by default, or GEMINI_API_KEY / OPENAI_API_KEY
    )
    print(seg.cantonese_text)
    with open("dub.mp3", "wb") as f:
        f.write(seg.audio_bytes)

    # 2. Stream real-time Cantonese dub segments for any YouTube URL (with lookahead prefetching)
    async for seg in stream_youtube_cantonese_dub("https://www.youtube.com/watch?v=aircAruvnKk"):
        print(f"[{seg.start:.1f}s] {seg.cantonese_text} ({len(seg.audio_bytes)} bytes)")

asyncio.run(main())
```
