"""Voice Interface for DIABLO: Interruptible Gemini-Live-style Barge-In + Groq Whisper STT + Windows TTS."""

from __future__ import annotations

import collections
import io
import os
import re
import subprocess
import time
import wave
from typing import Any

try:
    import msvcrt
except ImportError:
    msvcrt = None

SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_SECONDS = 0.1
SILENCE_THRESHOLD = 0.015  # Normal quiet-room listening threshold

# Barge-in presets: (minimum absolute RMS, multiplier over speaker echo floor)
BARGE_IN_PRESETS = {
    "high": (0.028, 1.55),    # Best for headphones / earbuds (instant feather-touch interrupt)
    "medium": (0.045, 1.85),  # Balanced default for headphones or moderate speakers
    "low": (0.075, 2.30),     # Best for loud laptop speakers
}

CURRENT_SENSITIVITY = "medium"


def set_barge_in_sensitivity(level: str) -> str:
    global CURRENT_SENSITIVITY
    key = (level or "").strip().lower()
    if key not in BARGE_IN_PRESETS:
        return "Use: /bargein high (headphones), /bargein medium (default), or /bargein low (loud speakers)."
    CURRENT_SENSITIVITY = key
    return f"Voice barge-in sensitivity set to: {CURRENT_SENSITIVITY.upper()}"


def check_voice_status(has_groq: bool) -> str:
    """Check whether microphone capture, barge-in, and Groq Whisper STT are ready."""
    lines = ["DIABLO VOICE STATUS"]
    try:
        import sounddevice as sd

        default_in = sd.default.device[0]
        devices = sd.query_devices()
        input_devs = [d for d in devices if d.get("max_input_channels", 0) > 0]
        lines.append(f"Audio backend : sounddevice ready ({len(input_devs)} input device(s))")
        if default_in is not None and 0 <= default_in < len(devices):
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
    lines.append(f"TTS + BargeIn : Windows Native TTS with live mic interrupt ({CURRENT_SENSITIVITY.upper()} sensitivity)")
    return "\n".join(lines)


def _frames_to_wav_bytes(frames: list[Any]) -> bytes:
    import numpy as np

    audio = np.concatenate(frames, axis=0)
    pcm16 = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _transcribe_wav(groq_client: Any, wav_bytes: bytes) -> str | None:
    if groq_client is None or not wav_bytes:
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


def _record_audio_wav(
    max_seconds: float = 12.0,
    silence_timeout: float = 1.4,
    start_timeout: float = 6.0,
    initial_frames: list[Any] | None = None,
) -> bytes | None:
    """Record from default microphone with auto-stop on silence and return WAV bytes."""
    import numpy as np
    import sounddevice as sd

    chunk_frames = int(SAMPLE_RATE * CHUNK_SECONDS)
    frames: list[Any] = list(initial_frames) if initial_frames else []
    speech_started = bool(initial_frames)
    elapsed = 0.0
    silence_elapsed = 0.0

    if not initial_frames:
        print("\n[MIC] Listening... speak now (auto-stops when you pause, Ctrl+C to cancel).")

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
    return _frames_to_wav_bytes(frames)


def listen_and_transcribe(groq_client: Any) -> str | None:
    """Capture voice from microphone and transcribe using Groq whisper-large-v3-turbo."""
    if groq_client is None:
        print("Voice transcription requires GROQ_API_KEY in .env.")
        return None

    try:
        import numpy  # noqa: F401
        import sounddevice  # noqa: F401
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

    return _transcribe_wav(groq_client, wav_bytes)


def _clean_for_speech(text: str, max_chars: int = 380) -> str:
    """Clean terminal decorations and shorten long tables so spoken replies sound natural."""
    cleaned = re.sub(r"[=*_`#|~]{2,}", " ", text)
    cleaned = re.sub(r"https?://\S+", "a link", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cut = cleaned[:max_chars].rsplit(" ", 1)[0]
        cleaned = cut + ". Full details are on screen."
    return cleaned


def _start_tts_process(spoken_text: str) -> subprocess.Popen:
    ps_cmd = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate = 1; "
        "$s.Speak($env:DIABLO_SPEECH_TEXT)"
    )
    return subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
        env={**os.environ, "DIABLO_SPEECH_TEXT": spoken_text},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _stop_process(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=1.5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _key_interrupt_pressed() -> bool:
    if msvcrt is None:
        return False
    triggered = False
    while msvcrt.kbhit():
        ch = msvcrt.getwch()
        if ch in (" ", "\r", "\n"):
            triggered = True
    return triggered


def speak_text(
    text: str,
    groq_client: Any = None,
    allow_barge_in: bool = False,
) -> str | None:
    """Speak response aloud. When allow_barge_in=True, speaking or pressing Space/Enter
    immediately stops DIABLO mid-sentence and returns your transcribed interruption!
    """
    spoken = _clean_for_speech(text)
    if not spoken:
        return None

    try:
        proc = _start_tts_process(spoken)
    except Exception:
        return None

    if not allow_barge_in or groq_client is None:
        try:
            while proc.poll() is None:
                if _key_interrupt_pressed():
                    _stop_process(proc)
                    print("[VOICE] Speech stopped.")
                    break
                time.sleep(0.08)
        except KeyboardInterrupt:
            _stop_process(proc)
        return None

    # Live Gemini-style Barge-In monitoring while TTS plays
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        proc.wait()
        return None

    min_rms, echo_mult = BARGE_IN_PRESETS.get(CURRENT_SENSITIVITY, BARGE_IN_PRESETS["medium"])
    chunk_frames = int(SAMPLE_RATE * CHUNK_SECONDS)
    pre_buffer: collections.deque[Any] = collections.deque(maxlen=6)  # 0.6s rolling buffer
    echo_samples: list[float] = []
    calibration_chunks = 5  # First 0.5s measures speaker bleed into mic
    loud_streak = 0
    interrupted = False
    key_interrupted = False

    print("[VOICE] Speaking... (talk anytime or press Space to interrupt)")

    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32") as stream:
            chunk_idx = 0
            while proc.poll() is None:
                if _key_interrupt_pressed():
                    key_interrupted = True
                    _stop_process(proc)
                    break

                data, _overflowed = stream.read(chunk_frames)
                rms = float(np.sqrt(np.mean(np.square(data))))
                pre_buffer.append(data.copy())
                chunk_idx += 1

                if chunk_idx <= calibration_chunks:
                    echo_samples.append(rms)
                    continue

                echo_floor = max(echo_samples) if echo_samples else 0.0
                trigger_rms = max(min_rms, echo_floor * echo_mult)

                if rms >= trigger_rms:
                    loud_streak += 1
                    if loud_streak >= 3:  # 0.3s of real speech interrupts cleanly
                        interrupted = True
                        _stop_process(proc)
                        break
                else:
                    loud_streak = 0

            # Seamlessly continue recording in the SAME open audio stream if voice-interrupted!
            if interrupted:
                print("\n[MIC] Interrupted — listening to you...")
                frames = list(pre_buffer)
                silence_elapsed = 0.0
                rec_elapsed = 0.0
                while rec_elapsed < 12.0:
                    data, _overflowed = stream.read(chunk_frames)
                    rms = float(np.sqrt(np.mean(np.square(data))))
                    frames.append(data.copy())
                    rec_elapsed += CHUNK_SECONDS
                    if rms < SILENCE_THRESHOLD:
                        silence_elapsed += CHUNK_SECONDS
                        if silence_elapsed >= 1.4:
                            break
                    else:
                        silence_elapsed = 0.0
                wav_bytes = _frames_to_wav_bytes(frames)
                return _transcribe_wav(groq_client, wav_bytes)

    except KeyboardInterrupt:
        _stop_process(proc)
        return None
    except Exception:
        _stop_process(proc)
        return None

    if key_interrupted:
        print("\n[MIC] Interrupted — listening to you...")
        return listen_and_transcribe(groq_client)

    return None
