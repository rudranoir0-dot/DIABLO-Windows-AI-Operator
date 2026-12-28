"""Voice Interface for DIABLO: Microphone capture + Groq Whisper STT + Windows TTS."""

from __future__ import annotations

import io
import re
import subprocess
import wave
from typing import Any

SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_SECONDS = 0.1
SILENCE_THRESHOLD = 0.015  # Normalized RMS amplitude (0.0 - 1.0)


def check_voice_status(has_groq: bool) -> str:
    """Check whether microphone capture and Groq Whisper STT are ready."""
    lines = ["DIABLO VOICE STATUS"]
    try:
        import sounddevice as sd

        default_in = sd.default.device[0]
        devices = sd.query_devices()
        input_devs = [d for d in devices if d.get("max_input_channels", 0) > 0]
        lines.append(f"Audio backend : sounddevice ready ({len(input_devs)} input device(s))")
        if default_in is not None and default_in >= 0 and default_in < len(devices):
            lines.append(f"Default mic   : {devices[default_in]['name']}")
        elif input_devs:
            lines.append(f"Detected mic  : {input_devs[0]['name']}")
        else:
            lines.append("Default mic   : NONE DETECTED (plug in or enable a microphone)")
    except ImportError:
        lines.append("Audio backend : MISSING (run: pip install sounddevice numpy)")
    except Exception as exc:
        lines.append(f"Audio backend : Error querying devices ({exc})")

    lines.append(
        "STT Engine    : Groq whisper-large-v3-turbo (READY)"
        if has_groq
        else "STT Engine    : UNAVAILABLE (GROQ_API_KEY required in .env)"
    )
    lines.append("TTS Engine    : Windows Native Speech Synthesizer (READY)")
    return "\n".join(lines)


def _record_audio_wav(
    max_seconds: float = 12.0,
    silence_timeout: float = 1.6,
    start_timeout: float = 6.0,
) -> bytes | None:
    """Record from default microphone with auto-stop on silence and return WAV bytes."""
    import numpy as np
    import sounddevice as sd

    chunk_frames = int(SAMPLE_RATE * CHUNK_SECONDS)
    frames: list[Any] = []
    speech_started = False
    elapsed = 0.0
    silence_elapsed = 0.0

    print("\n[MIC] Listening... speak your command now (auto-stops when you pause, Ctrl+C to cancel).")

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32") as stream:
        while elapsed < max_seconds:
            data, _overflowed = stream.read(chunk_frames)
            rms = float(np.sqrt(np.mean(np.square(data))))
            elapsed += CHUNK_SECONDS

            if rms >= SILENCE_THRESHOLD:
                speech_started = True
                silence_elapsed = 0.0
                frames.append(data.copy())
            elif speech_started:
                frames.append(data.copy())
                silence_elapsed += CHUNK_SECONDS
                if silence_elapsed >= silence_timeout:
                    break
            elif elapsed >= start_timeout:
                return None

    if not frames:
        return None

    audio = np.concatenate(frames, axis=0)
    pcm16 = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def listen_and_transcribe(groq_client: Any) -> str | None:
    """Capture voice from microphone and transcribe using Groq whisper-large-v3-turbo."""
    if groq_client is None:
        print("Voice transcription requires GROQ_API_KEY in .env.")
        return None

    try:
        import sounddevice  # noqa: F401
        import numpy  # noqa: F401
    except ImportError:
        print("Voice capture requires 'sounddevice' and 'numpy'. Run: pip install sounddevice numpy")
        return None

    try:
        wav_bytes = _record_audio_wav()
    except KeyboardInterrupt:
        print("\n[MIC] Cancelled.")
        return None
    except Exception as exc:
        print(f"[MIC] Could not access microphone: {exc}")
        return None

    if not wav_bytes:
        print("[MIC] No speech detected.")
        return None

    print("[MIC] Transcribing...")
    try:
        result = groq_client.audio.transcriptions.create(
            model="whisper-large-v3-turbo",
            file=("speech.wav", wav_bytes, "audio/wav"),
            language="en",
            temperature=0.0,
        )
        text = (getattr(result, "text", "") or "").strip()
        return text or None
    except Exception as exc:
        print(f"[VOICE] Transcription failed: {exc}")
        return None


def _clean_for_speech(text: str, max_chars: int = 360) -> str:
    """Clean terminal decorations and shorten long tables so spoken replies sound natural."""
    cleaned = re.sub(r"[=*_`#|~]{2,}", " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cut = cleaned[:max_chars].rsplit(" ", 1)[0]
        cleaned = cut + ". Full details are printed on screen."
    return cleaned


def speak_text(text: str) -> None:
    """Speak a concise response aloud using built-in Windows SpeechSynthesizer (offline)."""
    spoken = _clean_for_speech(text)
    if not spoken:
        return
    # Safely pass text via environment variable so quotes/backticks can never break PowerShell.
    ps_cmd = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate = 1; "
        "$s.Speak($env:DIABLO_SPEECH_TEXT)"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            env={**__import__("os").environ, "DIABLO_SPEECH_TEXT": spoken},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=25,
        )
    except Exception:
        pass
