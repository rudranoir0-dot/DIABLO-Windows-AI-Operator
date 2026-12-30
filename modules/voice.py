"""Voice Interface for DIABLO: Neural edge-tts + 1ms winmm Barge-In + Groq Whisper STT + SAPI fallback."""

from __future__ import annotations

import asyncio
import collections
import ctypes
import io
import os
import re
import subprocess
import tempfile
import time
import uuid
import wave
from pathlib import Path
from typing import Any

try:
    import msvcrt
except ImportError:
    msvcrt = None

SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_SECONDS = 0.1
SILENCE_THRESHOLD = 0.015

BARGE_IN_PRESETS = {
    "high": (0.028, 1.55),    # Best for headphones / earbuds
    "medium": (0.045, 1.85),  # Balanced default
    "low": (0.075, 2.30),     # Loud laptop speakers
}

NEURAL_VOICES = {
    "andrew": "en-US-AndrewNeural",  # Warm, calm, natural male (JARVIS vibe)
    "guy": "en-US-GuyNeural",        # Crisp, articulate male
    "aria": "en-US-AriaNeural",      # Natural expressive female
    "sonia": "en-GB-SoniaNeural",    # Refined British female
    "ryan": "en-GB-RyanNeural",      # Refined British male
    "sapi": "sapi",                  # Force offline Windows SAPI
}

CURRENT_SENSITIVITY = "medium"
CURRENT_VOICE_KEY = "andrew"


def set_barge_in_sensitivity(level: str) -> str:
    global CURRENT_SENSITIVITY
    key = (level or "").strip().lower()
    if key not in BARGE_IN_PRESETS:
        return "Use: /bargein high (headphones), /bargein medium (default), or /bargein low (loud speakers)."
    CURRENT_SENSITIVITY = key
    return f"Voice barge-in sensitivity set to: {CURRENT_SENSITIVITY.upper()}"


def set_voice_profile(voice_key: str) -> str:
    global CURRENT_VOICE_KEY
    key = (voice_key or "").strip().lower()
    if key not in NEURAL_VOICES:
        opts = ", ".join(NEURAL_VOICES.keys())
        return f"Unknown voice '{voice_key}'. Available: {opts}"
    CURRENT_VOICE_KEY = key
    return f"DIABLO voice set to: {key} ({NEURAL_VOICES[key]})"


def check_voice_status(has_groq: bool) -> str:
    """Check microphone, sounddevice, Groq Whisper STT, and neural edge-tts readiness."""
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
            lines.append("Default mic   : NONE DETECTED")
    except ImportError:
        lines.append("Audio backend : MISSING (pip install sounddevice numpy)")
    except Exception as exc:
        lines.append(f"Audio backend : Error ({exc})")

    lines.append(
        "STT Engine    : Groq whisper-large-v3-turbo (READY)"
        if has_groq
        else "STT Engine    : UNAVAILABLE (GROQ_API_KEY required in .env)"
    )

    try:
        import edge_tts  # noqa: F401

        tts_mode = f"Neural edge-tts ({NEURAL_VOICES[CURRENT_VOICE_KEY]}) + SAPI fallback"
    except ImportError:
        tts_mode = "Offline Windows SAPI (install edge-tts for neural voice)"

    lines.append(f"TTS + BargeIn : {tts_mode} [{CURRENT_SENSITIVITY.upper()} sensitivity]")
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
) -> bytes | None:
    import numpy as np
    import sounddevice as sd

    chunk_frames = int(SAMPLE_RATE * CHUNK_SECONDS)
    frames: list[Any] = []
    ambient_samples: list[float] = []
    speech_started = False
    elapsed = 0.0
    silence_elapsed = 0.0

    print("\n[MIC] Listening... speak now (auto-stops when you pause, Ctrl+C to cancel).")

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32") as stream:
        while elapsed < max_seconds:
            data, _overflowed = stream.read(chunk_frames)
            rms = float(np.sqrt(np.mean(np.square(data))))
            elapsed += CHUNK_SECONDS

            # Calibrate ambient room floor over the first 0.3s
            if len(ambient_samples) < 3:
                ambient_samples.append(rms)
                frames.append(data.copy())
                continue

            noise_floor = float(np.median(ambient_samples))
            speech_thresh = max(0.018, noise_floor * 1.85)
            silence_thresh = max(0.014, noise_floor * 1.35)

            if rms >= speech_thresh:
                speech_started = True
                silence_elapsed = 0.0
                frames.append(data.copy())
            elif speech_started:
                frames.append(data.copy())
                if rms < silence_thresh:
                    silence_elapsed += CHUNK_SECONDS
                    if silence_elapsed >= silence_timeout:
                        break
                else:
                    silence_elapsed = 0.0
            elif elapsed >= start_timeout:
                break

    if not frames:
        return None
    return _frames_to_wav_bytes(frames)


class InteractiveMicRecorder:
    """Non-blocking background mic recorder with adaptive silence stop AND manual tap-to-stop."""

    def __init__(self) -> None:
        self._stop_event = None
        self._cancel_event = None
        self._thread = None
        self.recording: bool = False
        self.done: bool = False
        self.level: float = 0.0
        self.text: str = ""
        self.error: str = ""

    def start(self, groq_client: Any, max_seconds: float = 15.0) -> None:
        import threading

        if self.recording:
            return
        self._stop_event = threading.Event()
        self._cancel_event = threading.Event()
        self.recording = True
        self.done = False
        self.level = 0.0
        self.text = ""
        self.error = ""

        def _worker() -> None:
            try:
                import numpy as np
                import sounddevice as sd

                chunk_frames = int(SAMPLE_RATE * CHUNK_SECONDS)
                frames: list[Any] = []
                ambient: list[float] = []
                speech_started = False
                elapsed = 0.0
                silence_elapsed = 0.0

                with sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32") as stream:
                    while elapsed < max_seconds and not self._stop_event.is_set():
                        data, _overflowed = stream.read(chunk_frames)
                        rms = float(np.sqrt(np.mean(np.square(data))))
                        self.level = min(1.0, rms * 10.0)
                        frames.append(data.copy())
                        elapsed += CHUNK_SECONDS

                        if len(ambient) < 3:
                            ambient.append(rms)
                            continue

                        noise_floor = float(np.median(ambient))
                        speech_thresh = max(0.018, noise_floor * 1.85)
                        silence_thresh = max(0.014, noise_floor * 1.35)

                        if rms >= speech_thresh:
                            speech_started = True
                            silence_elapsed = 0.0
                        elif speech_started:
                            if rms < silence_thresh:
                                silence_elapsed += CHUNK_SECONDS
                                if silence_elapsed >= 1.3:
                                    break
                            else:
                                silence_elapsed = 0.0
                        elif elapsed >= 6.5:
                            break

                self.recording = False
                if self._cancel_event.is_set():
                    self.text = ""
                    return
                if frames and len(frames) >= 4:
                    wav_bytes = _frames_to_wav_bytes(frames)
                    heard = _transcribe_wav(groq_client, wav_bytes)
                    self.text = heard or ""
            except Exception as exc:
                self.error = str(exc)
            finally:
                self.recording = False
                self.done = True

        self._thread = threading.Thread(target=_worker, daemon=True)
        self._thread.start()

    def cancel(self) -> dict[str, Any]:
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._stop_event is not None:
            self._stop_event.set()
        self.recording = False
        self.done = True
        self.text = ""
        return self.snapshot()

    def stop_and_wait(self, timeout: float = 12.0) -> dict[str, Any]:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        return {
            "recording": self.recording,
            "done": self.done,
            "level": round(self.level, 3),
            "text": self.text,
            "error": self.error,
        }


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


def _clean_for_speech(text: str, max_chars: int = 400) -> str:
    cleaned = re.sub(r"[=*_`#|~]{2,}", " ", text)
    cleaned = re.sub(r"https?://\S+", "a link", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cut = cleaned[:max_chars].rsplit(" ", 1)[0]
        cleaned = cut + ". Full details are on screen."
    return cleaned


class _AudioPlayer:
    """Unified playback handle supporting instant-stop Windows MCI (MP3) or SAPI fallback."""

    def __init__(self, mode: str, handle: Any, temp_file: Path | None = None) -> None:
        self.mode = mode  # "mci" or "sapi"
        self.handle = handle
        self.temp_file = temp_file

    def is_playing(self) -> bool:
        if self.mode == "mci":
            buf = ctypes.create_unicode_buffer(64)
            ctypes.windll.winmm.mciSendStringW(f"status {self.handle} mode", buf, 64, 0)
            return buf.value.strip().lower() == "playing"
        return self.handle is not None and self.handle.poll() is None

    def stop(self) -> None:
        if self.mode == "mci":
            try:
                ctypes.windll.winmm.mciSendStringW(f"stop {self.handle}", None, 0, 0)
                ctypes.windll.winmm.mciSendStringW(f"close {self.handle}", None, 0, 0)
            except Exception:
                pass
        elif self.handle is not None and self.handle.poll() is None:
            try:
                self.handle.terminate()
                self.handle.wait(timeout=1.5)
            except Exception:
                try:
                    self.handle.kill()
                except Exception:
                    pass
        if self.temp_file is not None:
            try:
                self.temp_file.unlink(missing_ok=True)
            except OSError:
                pass


def _synthesize_edge_tts(spoken_text: str, voice_name: str) -> Path | None:
    try:
        import edge_tts
    except ImportError:
        return None

    out_path = Path(tempfile.gettempdir()) / f"diablo_tts_{uuid.uuid4().hex[:8]}.mp3"

    async def _run() -> None:
        comm = edge_tts.Communicate(spoken_text, voice=voice_name, rate="+6%")
        await comm.save(str(out_path))

    try:
        asyncio.run(_run())
        if out_path.is_file() and out_path.stat().st_size > 200:
            return out_path
    except Exception:
        out_path.unlink(missing_ok=True)
    return None


def _start_audio_playback(spoken_text: str) -> _AudioPlayer | None:
    voice_name = NEURAL_VOICES.get(CURRENT_VOICE_KEY, "en-US-AndrewNeural")
    if voice_name != "sapi":
        mp3_path = _synthesize_edge_tts(spoken_text, voice_name)
        if mp3_path is not None:
            alias = f"diablo_{uuid.uuid4().hex[:6]}"
            err = ctypes.windll.winmm.mciSendStringW(
                f'open "{mp3_path}" type mpegvideo alias {alias}', None, 0, 0
            )
            if err == 0:
                play_err = ctypes.windll.winmm.mciSendStringW(f"play {alias}", None, 0, 0)
                if play_err == 0:
                    return _AudioPlayer("mci", alias, temp_file=mp3_path)
                ctypes.windll.winmm.mciSendStringW(f"close {alias}", None, 0, 0)
            mp3_path.unlink(missing_ok=True)

    # Automatic offline fallback to Windows SAPI
    ps_cmd = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate = 1; "
        "$s.Speak($env:DIABLO_SPEECH_TEXT)"
    )
    try:
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            env={**os.environ, "DIABLO_SPEECH_TEXT": spoken_text},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return _AudioPlayer("sapi", proc)
    except Exception:
        return None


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
    """Speak response with neural edge-tts (or SAPI fallback) and instant Gemini-style barge-in."""
    spoken = _clean_for_speech(text)
    if not spoken:
        return None

    player = _start_audio_playback(spoken)
    if player is None:
        return None

    if not allow_barge_in or groq_client is None:
        try:
            while player.is_playing():
                if _key_interrupt_pressed():
                    player.stop()
                    print("[VOICE] Speech stopped.")
                    break
                time.sleep(0.08)
        except KeyboardInterrupt:
            pass
        finally:
            player.stop()
        return None

    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        while player.is_playing():
            time.sleep(0.1)
        player.stop()
        return None

    min_rms, echo_mult = BARGE_IN_PRESETS.get(CURRENT_SENSITIVITY, BARGE_IN_PRESETS["medium"])
    chunk_frames = int(SAMPLE_RATE * CHUNK_SECONDS)
    pre_buffer: collections.deque[Any] = collections.deque(maxlen=6)
    echo_samples: list[float] = []
    calibration_chunks = 5
    loud_streak = 0
    interrupted = False
    key_interrupted = False

    print("[VOICE] Speaking... (talk anytime or press Space to interrupt)")

    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="float32") as stream:
            chunk_idx = 0
            while player.is_playing():
                if _key_interrupt_pressed():
                    key_interrupted = True
                    player.stop()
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
                    if loud_streak >= 3:
                        interrupted = True
                        player.stop()
                        break
                else:
                    loud_streak = 0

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
        return None
    except Exception:
        return None
    finally:
        player.stop()

    if key_interrupted:
        print("\n[MIC] Interrupted — listening to you...")
        return listen_and_transcribe(groq_client)

    return None
