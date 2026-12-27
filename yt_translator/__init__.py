"""Real-time YouTube Voice Translator (English -> Colloquial Hong Kong Cantonese)."""

from .cantonese import CantoneseStyle, written_to_colloquial_cantonese
from .pipeline import (
    DubSegment,
    process_audio_chunk,
    stream_youtube_cantonese_dub,
    translate_and_synthesize,
)
from .transcript import (
    TranscriptCue,
    extract_video_id,
    fetch_youtube_transcript,
    get_builtin_demo_transcript,
    merge_transcript_cues,
    parse_manual_transcript,
)
from .translator import ProviderName, translate_text
from .tts import DEFAULT_VOICE, HK_CANTONESE_VOICES, synthesize_cantonese_speech

__all__ = [
    "CantoneseStyle",
    "DEFAULT_VOICE",
    "DubSegment",
    "HK_CANTONESE_VOICES",
    "ProviderName",
    "TranscriptCue",
    "extract_video_id",
    "fetch_youtube_transcript",
    "get_builtin_demo_transcript",
    "merge_transcript_cues",
    "parse_manual_transcript",
    "process_audio_chunk",
    "stream_youtube_cantonese_dub",
    "synthesize_cantonese_speech",
    "translate_and_synthesize",
    "translate_text",
    "written_to_colloquial_cantonese",
]
