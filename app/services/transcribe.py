"""Server-side speech transcription fallback.

Processes MediaRecorder audio blobs in memory (never written to disk) when a
browser lacks Web Speech API support or when its browser speech engine is
blocked/silent. Works with zero keys by returning an explicit unsupported
status so the client keeps the local audio player and typing fallback.
"""

from __future__ import annotations

import io
import os
import struct
import wave

import httpx


def _resolve_provider() -> tuple[str, str, str, str] | None:
    """Return (provider_name, url, api_key, model) or None if unconfigured."""
    custom_url = os.environ.get("WRONGWAY_ASR_URL", "").strip()
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    custom_key = os.environ.get("WRONGWAY_ASR_KEY", "").strip() or groq_key or openai_key
    custom_model = os.environ.get("WRONGWAY_ASR_MODEL", "").strip()

    if custom_url:
        return (
            "custom_asr",
            custom_url,
            custom_key,
            custom_model or "whisper-large-v3-turbo",
        )
    if groq_key:
        return (
            "groq_whisper",
            "https://api.groq.com/openai/v1/audio/transcriptions",
            groq_key,
            custom_model or "whisper-large-v3",
        )
    if openai_key:
        return (
            "openai_whisper",
            "https://api.openai.com/v1/audio/transcriptions",
            openai_key,
            custom_model or "whisper-1",
        )
    return None


def asr_configured() -> bool:
    """True when a remote Whisper/ASR endpoint or API key is configured."""
    return _resolve_provider() is not None


def _short_lang(language: str) -> str:
    code = (language or "en-IN").split("-", 1)[0].strip().lower()
    return code if len(code) == 2 and code.isalpha() else "en"


def _is_silent_wav(audio_bytes: bytes) -> bool:
    """Return True if a PCM WAV payload contains near-zero silence."""
    if not audio_bytes.startswith(b"RIFF") or b"WAVE" not in audio_bytes[:16]:
        return False
    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as w:
            if w.getsampwidth() != 2:
                return False
            frames = w.readframes(min(w.getnframes(), 160000))
        if len(frames) < 4:
            return True
        samples = struct.unpack(f"<{len(frames) // 2}h", frames[: (len(frames) // 2) * 2])
        return max(abs(s) for s in samples) < 128
    except (wave.Error, struct.error, EOFError):
        return False


def transcribe_audio(
    audio_bytes: bytes,
    *,
    filename: str = "voice.webm",
    content_type: str = "audio/webm",
    language: str = "en-IN",
) -> dict:
    """Transcribe raw uploaded audio bytes in memory using configured ASR."""
    if not audio_bytes:
        return {
            "supported": False,
            "text": "",
            "method": "none",
            "language": language,
            "note": "Empty audio clip received.",
        }

    provider = _resolve_provider()
    if provider is None:
        return {
            "supported": False,
            "text": "",
            "method": "none",
            "language": language,
            "note": (
                "No server transcription key configured (set GROQ_API_KEY, OPENAI_API_KEY, "
                "or WRONGWAY_ASR_URL). Local audio draft is kept for playback."
            ),
        }

    provider_name, url, api_key, model = provider
    if _is_silent_wav(audio_bytes):
        return {
            "supported": True,
            "text": "",
            "method": "server_asr",
            "provider": provider_name,
            "language": language,
            "note": "Silent audio clip ignored.",
        }

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    form_data = {"model": model, "language": _short_lang(language)}
    if _short_lang(language) == "en":
        # Short Indian-English incident phrases are easy for a general ASR
        # model to hallucinate over. Bias recognition toward the app's domain
        # while explicitly asking for literal transcription.
        form_data["prompt"] = (
            "Transcribe the audio exactly as spoken. It is a short Indian English "
            "road safety report. Common phrases include wrong way, wrong side, "
            "two bikes, motorcycle, car, auto, near MG Road, Silk Board, "
            "Indiranagar, Koramangala, HSR Layout, Hebbal, or Whitefield. "
            "Do not add words that are not audible."
        )
    if provider_name in {"groq_whisper", "openai_whisper"}:
        form_data["response_format"] = "verbose_json"
    if provider_name == "groq_whisper":
        # Accuracy matters more than the small latency saving for a reviewed
        # incident report. Groq recommends temperature 0 for transcription.
        form_data["temperature"] = "0"
    files = {"file": (filename or "voice.webm", audio_bytes, content_type or "audio/webm")}

    try:
        response = httpx.post(url, headers=headers, data=form_data, files=files, timeout=25.0)
        response.raise_for_status()
        payload = response.json()
        segments = payload.get("segments")
        if isinstance(segments, list) and segments:
            kept = [
                str(seg.get("text") or "").strip()
                for seg in segments
                if float(seg.get("no_speech_prob", 0.0)) <= 0.65
                and float(seg.get("avg_logprob", 0.0)) > -1.3
            ]
            text = " ".join(part for part in kept if part).strip()
        else:
            text = str(payload.get("text") or "").strip()
        return {
            "supported": True,
            "text": text,
            "method": "server_asr",
            "provider": provider_name,
            "language": language,
        }
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "supported": False,
            "text": "",
            "method": "error",
            "provider": provider_name,
            "language": language,
            "note": f"Server transcription request failed ({exc.__class__.__name__}).",
        }
