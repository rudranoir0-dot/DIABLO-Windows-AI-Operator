"""FastAPI Desktop UI Backend for DIABLO — Windows AI Operator.

Connects the 3-panel obsidian & royal-violet desktop UI to all 5 stages of DIABLO's
real tools, live psutil telemetry, persistent chats, interactive human-in-the-loop
approval cards, neural voice (edge-tts + Groq Whisper), and Gemini Vision screenshots.
"""

from __future__ import annotations

import collections
import json
import os
import platform
import re
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel, Field

from modules.architect import ask_architect
from modules.memory import get_memory_prompt_block
from modules.screen_awareness import (
    SCREENSHOTS_DIR,
    find_element_on_screen,
    inspect_screen_with_vision,
)
from modules.voice import (
    CURRENT_VOICE_KEY,
    NEURAL_VOICES,
    InteractiveMicRecorder,
    _clean_for_speech,
    _start_audio_playback,
    check_voice_status,
    listen_and_transcribe,
    set_voice_profile,
)
from tools import run_tool

BASE_DIR = Path(__file__).resolve().parent
UI_DIR = BASE_DIR / "ui"
SHOWCASE_DIR = BASE_DIR / "showcase"
CHATS_PATH = BASE_DIR / "logs" / "ui_chats.json"
AUDIT_LOG_PATH = BASE_DIR / "logs" / "audit.jsonl"

load_dotenv(BASE_DIR / ".env")

# Prime non-blocking psutil CPU counter once on startup
psutil.cpu_percent(interval=None)

_SECRET_RE = re.compile(r"(AIza[0-9A-Za-z_\-]{20,}|gsk_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z]{20,})")
_audit_lock = threading.Lock()
_TTL_CACHE: dict[str, tuple[float, Any]] = {}
_cache_lock = threading.Lock()
_TELEMETRY_HISTORY: collections.deque[dict[str, Any]] = collections.deque(maxlen=30)


def _redact_secrets(text: str) -> str:
    return _SECRET_RE.sub("[REDACTED]", str(text or ""))


def _write_audit(event: str, detail: dict[str, Any] | None = None) -> None:
    entry = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "event": event,
        "detail": {k: _redact_secrets(str(v))[:160] for k, v in (detail or {}).items()},
    }
    try:
        with _audit_lock:
            AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with AUDIT_LOG_PATH.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _read_audit(limit: int = 40) -> list[dict[str, Any]]:
    if not AUDIT_LOG_PATH.is_file():
        return []
    try:
        lines = AUDIT_LOG_PATH.read_text(encoding="utf-8").splitlines()[-limit:]
        out = []
        for ln in reversed(lines):
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
        return out
    except OSError:
        return []


def _cached(key: str, ttl_seconds: float, force: bool, loader) -> Any:
    now = time.monotonic()
    if not force:
        with _cache_lock:
            hit = _TTL_CACHE.get(key)
            if hit is not None and (now - hit[0]) < ttl_seconds:
                return hit[1]
    val = loader()
    with _cache_lock:
        _TTL_CACHE[key] = (now, val)
    return val

# ============================================================
# AI CLIENTS & 6-MODEL AUTO-DISCOVERY POOL
# ============================================================

CLIENTS: dict[str, OpenAI] = {}
if os.getenv("GEMINI_API_KEY") and len(os.getenv("GEMINI_API_KEY", "")) >= 20:
    CLIENTS["gemini"] = OpenAI(
        api_key=os.getenv("GEMINI_API_KEY"),
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        timeout=30.0,
        max_retries=0,
    )
if os.getenv("GROQ_API_KEY") and len(os.getenv("GROQ_API_KEY", "")) >= 20:
    CLIENTS["groq"] = OpenAI(
        api_key=os.getenv("GROQ_API_KEY"),
        base_url="https://api.groq.com/openai/v1",
        timeout=30.0,
        max_retries=0,
    )

GEMINI_PRIORITY = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]
GROQ_PRIORITY = [
    "llama-3.3-70b-versatile",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "llama-3.1-8b-instant",
]

GEMINI_MODELS: list[str] = []
GROQ_MODELS: list[str] = []
ACTIVE_ENGINE = "gemini"
ACTIVE_MODEL = "gemini-3.5-flash-lite"
ENGINE_MODE = "auto"


def discover_models() -> None:
    global GEMINI_MODELS, GROQ_MODELS, ACTIVE_ENGINE, ACTIVE_MODEL, ENGINE_MODE
    if "gemini" in CLIENTS:
        try:
            avail = {m.id.removeprefix("models/") for m in CLIENTS["gemini"].models.list().data}
            GEMINI_MODELS = [m for m in GEMINI_PRIORITY if m in avail] or ["gemini-3.5-flash-lite"]
        except Exception:
            GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    if "groq" in CLIENTS:
        try:
            avail = {m.id for m in CLIENTS["groq"].models.list().data}
            GROQ_MODELS = [m for m in GROQ_PRIORITY if m in avail]
        except Exception:
            GROQ_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]

    if GEMINI_MODELS and GROQ_MODELS:
        ENGINE_MODE = "auto"
        ACTIVE_ENGINE = "gemini"
        ACTIVE_MODEL = GEMINI_MODELS[0]
    elif GEMINI_MODELS:
        ENGINE_MODE = "gemini"
        ACTIVE_ENGINE = "gemini"
        ACTIVE_MODEL = GEMINI_MODELS[0]
    elif GROQ_MODELS:
        ENGINE_MODE = "groq"
        ACTIVE_ENGINE = "groq"
        ACTIVE_MODEL = GROQ_MODELS[0]


discover_models()

# ============================================================
# TOOL SCHEMAS & SAFETY GATE
# ============================================================

def _schema(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


_STR = {"type": "string"}

TOOLS = [
    _schema("get_system_report", "Live CPU, RAM, OS, uptime, and battery report.", {}, []),
    _schema("get_process_report", "Top memory-consuming running processes.", {"limit": {"type": "integer"}}, []),
    _schema("get_storage_report", "Storage drives capacity and free space.", {}, []),
    _schema("get_network_report", "Network adapter status and traffic totals.", {}, []),
    _schema("get_disk_layout", "Physical disks, GPT/MBR partitions, gaps, and Admin status.", {}, []),
    _schema("plan_volume_merge", "Read-only preflight safety plan for merging two adjacent drives.", {"keep_drive": _STR, "remove_drive": _STR}, ["keep_drive", "remove_drive"]),
    _schema("shrink_volume", "Non-destructively shrink a Windows volume (Admin + approval).", {"drive_letter": _STR, "shrink_mb": {"type": "integer"}}, ["drive_letter", "shrink_mb"]),
    _schema("extend_volume", "Extend a Windows volume into adjacent unallocated space (Admin + approval).", {"drive_letter": _STR, "extend_mb": {"type": "integer"}}, ["drive_letter", "extend_mb"]),
    _schema("merge_adjacent_volumes", "Delete remove_drive and extend immediately-left keep_drive (Admin + typed confirmation).", {"keep_drive": _STR, "remove_drive": _STR, "allow_non_empty": {"type": "boolean"}}, ["keep_drive", "remove_drive", "allow_non_empty"]),
    _schema("open_disk_management", "Open Windows Disk Management console.", {}, []),
    _schema("get_file_audit_report", "Read-only file audit of desktop, documents, downloads, or all.", {"location": {"type": "string", "enum": ["all", "desktop", "documents", "downloads"]}}, ["location"]),
    _schema("get_large_files_report", "Find large files over min_mb.", {"location": {"type": "string", "enum": ["all", "desktop", "documents", "downloads"]}, "min_mb": {"type": "number"}, "limit": {"type": "integer"}}, ["location"]),
    _schema("find_duplicates", "Find duplicate files using SHA-256.", {"location": _STR}, ["location"]),
    _schema("preview_folder_organization", "Dry-run preview of batch folder organization.", {"location": {"type": "string", "enum": ["desktop", "documents", "downloads"]}}, ["location"]),
    _schema("organize_folder_batch", "Organize loose top-level files in one batch (undoable).", {"location": {"type": "string", "enum": ["desktop", "documents", "downloads"]}}, ["location"]),
    _schema("undo_last_organization", "Undo the last batch folder organization.", {}, []),
    _schema("list_files", "List files in Desktop, Documents, or Downloads.", {"path": _STR}, ["path"]),
    _schema("search_files", "Search filenames recursively.", {"query": _STR, "location": _STR, "extension": _STR, "max_results": {"type": "integer"}}, ["query", "location", "extension", "max_results"]),
    _schema("search_document_content", "3-layer document search across PDFs/Office/text.", {"query": _STR, "location": _STR, "extension": _STR}, ["query", "location", "extension"]),
    _schema("read_document", "Extract bounded text from a local document.", {"path": _STR}, ["path"]),
    _schema("create_folder", "Create a folder in Desktop, Documents, or Downloads.", {"path": _STR}, ["path"]),
    _schema("create_file", "Create a text file without overwriting.", {"path": _STR, "content": _STR}, ["path", "content"]),
    _schema("move_file", "Move a single file or folder.", {"source": _STR, "destination": _STR}, ["source", "destination"]),
    _schema("copy_file", "Copy a file or folder.", {"source": _STR, "destination": _STR}, ["source", "destination"]),
    _schema("rename_file", "Rename a file or folder.", {"source": _STR, "new_name": _STR}, ["source", "new_name"]),
    _schema("list_apps", "Discover installed Start Menu apps.", {"query": _STR}, ["query"]),
    _schema("open_app", "Launch an installed app.", {"name": _STR}, ["name"]),
    _schema("list_running_apps", "Show visible running windows.", {}, []),
    _schema("close_app", "Gracefully close a visible app.", {"name": _STR}, ["name"]),
    _schema("get_security_posture", "Check Windows Defender, Firewall profiles, and UAC status.", {}, []),
    _schema("get_listening_ports", "Audit listening TCP/UDP ports mapped to PID & process.", {"limit": {"type": "integer"}}, []),
    _schema("get_startup_audit", "Audit Windows Registry Run keys and Startup folders.", {}, []),
    _schema("hash_local_file", "Compute MD5, SHA-1, SHA-256 of a local file + VT link.", {"path": _STR}, ["path"]),
    _schema("run_morning_brief", "Run Morning Brief (System + Disks + Security + Ports) and save Markdown.", {"save_report": {"type": "boolean"}}, []),
    _schema("run_security_audit_workflow", "Run full Defensive Security Audit and save Markdown.", {"save_report": {"type": "boolean"}}, []),
    _schema("remember_note", "Save a preference to persistent memory.", {"note": _STR}, ["note"]),
    _schema("recall_memory", "List saved memory notes.", {}, []),
    _schema("forget_note", "Delete a saved memory note.", {"query": _STR}, ["query"]),
    _schema("list_my_projects", "List local code repos (diablo, portfolio, profile) with Git status.", {}, []),
    _schema("inspect_project_code", "Read bounded lines of code inside an approved project.", {"project": _STR, "filepath": _STR, "start_line": {"type": "integer"}, "max_lines": {"type": "integer"}}, ["project", "filepath"]),
    _schema("search_project_code", "Search code inside an approved project.", {"project": _STR, "query": _STR}, ["project", "query"]),
    _schema("run_project_tests", "Run pytest inside an approved project.", {"project": _STR}, ["project"]),
    _schema("ask_architect", "Consult DIABLO's Senior Architect brain for deep code/security advice.", {"question": _STR, "project": _STR, "context_file": _STR}, ["question"]),
    _schema("delegate_to_antigravity", "Delegate a read-only review/task to Antigravity CLI (agy).", {"prompt": _STR, "project": _STR}, ["prompt"]),
    _schema("get_screen_info", "Screen resolution, cursor position, and active window title.", {}, []),
    _schema("inspect_screen", "Capture live screen in memory and inspect with Gemini Vision.", {"question": _STR}, ["question"]),
    _schema("find_on_screen", "Locate approximate (x, y) pixel coordinates of a UI element.", {"target_description": _STR}, ["target_description"]),
    _schema("save_screenshot", "Save a PNG screenshot into logs/screenshots/.", {"filename": _STR}, []),
    _schema("open_folder", "Open a specific approved folder or highlight a saved file in File Explorer.", {"path": _STR}, ["path"]),
    _schema("click_screen", "Click at bounds-checked (x, y) screen coordinates.", {"x": {"type": "integer"}, "y": {"type": "integer"}, "button": _STR, "clicks": {"type": "integer"}}, ["x", "y"]),
    _schema("type_on_screen", "Type text into active window (max 500 chars).", {"text": _STR, "press_enter": {"type": "boolean"}}, ["text"]),
    _schema("press_hotkey", "Press a safe keyboard shortcut like 'ctrl+c' or 'alt+tab'.", {"keys": _STR}, ["keys"]),
    _schema("scroll_screen", "Scroll active window up (+) or down (-).", {"clicks": {"type": "integer"}}, ["clicks"]),
]

CONFIRMATION_REQUIRED = {
    "create_folder": "Create folder",
    "create_file": "Create text file",
    "move_file": "Move file or folder",
    "copy_file": "Copy file or folder",
    "rename_file": "Rename file or folder",
    "close_app": "Close application",
    "organize_folder_batch": "Organize loose top-level files in 1 batch (undoable)",
    "undo_last_organization": "Restore all files from last batch organization",
    "shrink_volume": "Shrink Windows disk volume",
    "extend_volume": "Extend Windows disk volume",
    "merge_adjacent_volumes": "DESTRUCTIVE: Delete right partition and merge into left volume",
    "delegate_to_antigravity": "Delegate task to Antigravity CLI (agy)",
    "save_screenshot": "Save desktop screenshot to logs/screenshots",
    "click_screen": "Click desktop screen coordinates",
    "type_on_screen": "Type text into active window",
    "press_hotkey": "Press keyboard shortcut on desktop",
    "scroll_screen": "Scroll active desktop window",
}

MODE_PROMPTS = {
    "diablo": "You are Diablo AI, Rudra's sharp, capable Windows AI operator. Speak concisely and naturally. Use tools proactively and always report verified tool results.",
    "security": "You are Diablo AI in Defensive Security Mode. Prioritize SOC posture checks, open ports, startup persistence, file hashing, and defensive cybersecurity explanations.",
    "coding": "You are Diablo AI in Coding & Architect Mode. Help Rudra inspect repositories, debug tracebacks, run pytest suites, and design clean software.",
    "creative": "You are Diablo AI in Creative & Strategy Mode. Help Rudra brainstorm UI ideas, portfolio write-ups, scripts, and structured plans clearly.",
    "god": "You are Diablo AI in God Mode (full multi-stage operator). Combine system telemetry, screen vision, file intelligence, security tools, and the Antigravity bridge seamlessly while strictly respecting user approvals.",
}

BASE_RULES = """
RULES:
- Use open_folder (not open_app 'File Explorer') whenever opening a specific folder or revealing a saved screenshot/report.
- For bulk folder organization, run preview_folder_organization first, then organize_folder_batch once.
- For disk merges, always run plan_volume_merge first.
- Keep responses crisp, direct, and easy to scan. Never fabricate tool results.
"""

# ============================================================
# SESSION STATE, APPROVAL QUEUE & AUDIO PLAYER
# ============================================================

_audio_lock = threading.Lock()
_stop_speech_event: threading.Event | None = None
_speech_gen: int = 0
_is_speaking: bool = False
_mic_recorder = InteractiveMicRecorder()


def _stop_current_speech() -> None:
    global _stop_speech_event, _speech_gen, _is_speaking
    with _audio_lock:
        _speech_gen += 1
        _is_speaking = False
        if _stop_speech_event is not None:
            _stop_speech_event.set()


def _speak_async(text: str) -> None:
    global _stop_speech_event, _speech_gen, _is_speaking
    cleaned = _clean_for_speech(text, max_chars=380)
    if not cleaned:
        _stop_current_speech()
        return

    stop_evt = threading.Event()
    with _audio_lock:
        if _stop_speech_event is not None:
            _stop_speech_event.set()
        _speech_gen += 1
        my_gen = _speech_gen
        _stop_speech_event = stop_evt
        # Mark speaking immediately so telemetry never hides the Stop button during synthesis
        _is_speaking = True

    def _worker() -> None:
        global _is_speaking
        player = None
        try:
            time.sleep(0.06)
            if stop_evt.is_set():
                return
            player = _start_audio_playback(cleaned)
            if player is None:
                return
            if stop_evt.is_set():
                player.stop()
                return
            while player.is_playing() and not stop_evt.is_set():
                time.sleep(0.05)
        finally:
            if player is not None:
                # Always stop & close MCI on the SAME OS thread that opened it
                player.stop()
            with _audio_lock:
                if _speech_gen == my_gen:
                    _is_speaking = False

    threading.Thread(target=_worker, daemon=True).start()


def _normalize_hyphens(value: Any) -> Any:
    if isinstance(value, str):
        return re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2212]", "-", value)
    if isinstance(value, dict):
        return {k: _normalize_hyphens(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_hyphens(v) for v in value]
    return value


def _load_chats() -> dict[str, dict[str, Any]]:
    if not CHATS_PATH.is_file():
        return {}
    try:
        data = json.loads(CHATS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_chats(chats: dict[str, dict[str, Any]]) -> None:
    CHATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    CHATS_PATH.write_text(json.dumps(chats, indent=2, ensure_ascii=False), encoding="utf-8")


CHATS: dict[str, dict[str, Any]] = _load_chats()
PENDING_APPROVALS: dict[str, dict[str, Any]] = {}


def _get_or_create_chat(chat_id: str | None) -> dict[str, Any]:
    if chat_id and chat_id in CHATS:
        return CHATS[chat_id]
    new_id = chat_id or uuid.uuid4().hex[:8]
    chat = {
        "id": new_id,
        "title": "New Session",
        "updated_at": datetime.now().strftime("%I:%M %p"),
        "mode": "diablo",
        "ui_messages": [],
        "llm_messages": [],
    }
    CHATS[new_id] = chat
    _save_chats(CHATS)
    return chat


def _execute_direct_tool(name: str, arguments: dict[str, Any]) -> str:
    t0 = time.perf_counter()
    args = _normalize_hyphens(arguments or {})
    if name == "ask_architect":
        out = ask_architect(
            question=args.get("question", ""),
            clients=CLIENTS,
            models={"gemini": GEMINI_MODELS[0] if GEMINI_MODELS else None},
            groq_models=GROQ_MODELS,
            project=args.get("project", ""),
            context_file=args.get("context_file", ""),
        )
    elif name == "inspect_screen":
        out = inspect_screen_with_vision(args.get("question", ""), CLIENTS, GEMINI_MODELS)
    elif name == "find_on_screen":
        out = find_element_on_screen(args.get("target_description", ""), CLIENTS, GEMINI_MODELS)
    else:
        out = str(run_tool(name, args))
    ms = round((time.perf_counter() - t0) * 1000, 1)
    _write_audit("TOOL_EXECUTED", {"tool": name, "duration_ms": ms})
    return _redact_secrets(out)


def _call_llm(llm_messages: list[dict[str, Any]], mode: str) -> Any:
    global ACTIVE_ENGINE, ACTIVE_MODEL
    sys_content = MODE_PROMPTS.get(mode, MODE_PROMPTS["diablo"]) + "\n" + BASE_RULES + get_memory_prompt_block()
    tail = llm_messages[-12:]
    while tail and tail[0].get("role") == "tool":
        tail.pop(0)
    full_messages = [{"role": "system", "content": sys_content}] + tail

    providers = ["gemini", "groq"] if ENGINE_MODE in ("auto", "gemini") else ["groq", "gemini"]
    failures: list[str] = []

    for engine in providers:
        if engine not in CLIENTS:
            continue
        candidates = GEMINI_MODELS if engine == "gemini" else GROQ_MODELS
        for model in candidates:
            req: dict[str, Any] = {
                "model": model,
                "messages": full_messages,
                "tools": TOOLS,
                "tool_choice": "auto",
            }
            if engine == "gemini":
                req.update({"parallel_tool_calls": False, "reasoning_effort": "low", "max_tokens": 900})
            else:
                req.update({"reasoning_effort": "low", "max_completion_tokens": 900})

            try:
                resp = CLIENTS[engine].chat.completions.create(**req)
                ACTIVE_ENGINE = engine
                ACTIVE_MODEL = model
                return resp
            except Exception as exc:
                failures.append(f"{model}: {type(exc).__name__}")
                continue

    raise RuntimeError("All AI models failed: " + " | ".join(failures))


def _extract_attachments(tool_output: str, tool_name: str = "") -> list[dict[str, Any]]:
    """Attach rich interactive cards (screenshots, live telemetry rings, folder cards) to chat replies."""
    cards: list[dict[str, Any]] = []
    shot_match = re.search(r"Saved screenshot \([^)]+\) to:\s*(.+\.png)", tool_output, re.IGNORECASE)
    if shot_match:
        p = Path(shot_match.group(1).strip())
        if p.is_file():
            cards.append(
                {
                    "type": "screenshot",
                    "filename": p.name,
                    "path": str(p),
                    "url": f"/api/screenshots/{p.name}",
                }
            )

    if tool_name in ("get_system_report", "get_storage_report"):
        try:
            cpu = round(psutil.cpu_percent(interval=0.05))
            ram = round(psutil.virtual_memory().percent)
            disk = round(psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").percent)
            cards.append({"type": "telemetry", "cpu": cpu, "ram": ram, "storage": disk})
        except Exception:
            pass

    folder_match = re.search(r"Opened (?:folder in File Explorer|File Explorer highlighting):\s*(.+)", tool_output)
    if folder_match:
        fp = Path(folder_match.group(1).strip())
        cards.append(
            {
                "type": "folder",
                "name": fp.name or str(fp),
                "path": str(fp),
                "subtitle": "Opened in Windows File Explorer",
            }
        )
    return cards


def _handle_fast_slash(user_text: str) -> tuple[bool, str | None, dict[str, Any] | None]:
    """Handle direct slash commands instantaneously without burning LLM tokens."""
    cmd = user_text.strip()
    low = cmd.lower()

    direct_map = {
        "/system": ("get_system_report", {}),
        "/health": ("get_system_report", {}),
        "/processes": ("get_process_report", {"limit": 12}),
        "/storage": ("get_storage_report", {}),
        "/network": ("get_network_report", {}),
        "/disks": ("get_disk_layout", {}),
        "/partitions": ("get_disk_layout", {}),
        "/secposture": ("get_security_posture", {}),
        "/ports": ("get_listening_ports", {"limit": 20}),
        "/startup": ("get_startup_audit", {}),
        "/projects": ("list_my_projects", {}),
        "/screen": ("get_screen_info", {}),
        "/memory": ("recall_memory", {}),
        "/brief": ("run_morning_brief", {"save_report": True}),
        "/secaudit": ("run_security_audit_workflow", {"save_report": True}),
        "/voicestatus": (None, {}),
    }

    if low == "/voicestatus":
        return True, check_voice_status("groq" in CLIENTS), None
    if low in direct_map:
        tname, targs = direct_map[low]
        return True, _execute_direct_tool(tname, targs), None
    if low == "/see" or low.startswith("/see "):
        q = cmd[4:].strip()
        return True, _execute_direct_tool("inspect_screen", {"question": q}), None
    if low.startswith("/preview"):
        parts = low.split()
        loc = parts[1] if len(parts) > 1 else "desktop"
        return True, _execute_direct_tool("preview_folder_organization", {"location": loc}), None
    if low.startswith("/files "):
        folder = cmd[7:].strip().title()
        return True, _execute_direct_tool("list_files", {"path": folder}), None
    if low.startswith("/test "):
        proj = cmd[6:].strip()
        return True, _execute_direct_tool("run_project_tests", {"project": proj}), None
    if low.startswith("/architect "):
        q = cmd[11:].strip()
        return True, _execute_direct_tool("ask_architect", {"question": q}), None
    if low.startswith("/remember "):
        return True, _execute_direct_tool("remember_note", {"note": cmd[10:].strip()}), None
    if low.startswith("/voicepick "):
        return True, set_voice_profile(cmd[11:].strip()), None
    if low == "/screenshot" or low.startswith("/screenshot "):
        fname = cmd[11:].strip()
        return True, None, {"name": "save_screenshot", "arguments": {"filename": fname}}
    if low.startswith("/organize"):
        parts = low.split()
        loc = parts[1] if len(parts) > 1 else "desktop"
        return True, None, {"name": "organize_folder_batch", "arguments": {"location": loc}}
    if low == "/undo":
        return True, None, {"name": "undo_last_organization", "arguments": {}}

    return False, None, None


def _build_approval_preview(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Compute a real, read-only preview of affected files/destinations for an approval card."""
    preview: dict[str, Any] = {"summary": "", "items": []}
    try:
        if tool_name == "organize_folder_batch":
            from modules.folder_organizer import _collect_plan, _resolve_target_dir

            loc = str(args.get("location", "desktop"))
            target_dir = _resolve_target_dir(loc)
            grouped = _collect_plan(target_dir)
            total = sum(len(v) for v in grouped.values())
            preview["summary"] = f"{total} loose file(s) in {target_dir.name} will be grouped into {len(grouped)} folder(s) (undoable)."
            for cat, files in sorted(grouped.items()):
                for f in files[:3]:
                    preview["items"].append({"source": f.name, "destination": f"{target_dir.name}\\{cat}\\{f.name}"})
                if len(files) > 3:
                    preview["items"].append({"source": f"+ {len(files) - 3} more file(s)", "destination": f"{target_dir.name}\\{cat}\\"})
        elif tool_name == "undo_last_organization":
            from modules.folder_organizer import MANIFEST_PATH

            if MANIFEST_PATH.is_file():
                m = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
                moved = m.get("moved") or []
                preview["summary"] = f"Restores {len(moved)} file(s) from the last batch organization."
                for rec in moved[:6]:
                    preview["items"].append({"source": Path(rec.get("to", "")).name, "destination": str(rec.get("from", ""))})
            else:
                preview["summary"] = "No recent batch organization manifest found."
        elif tool_name in {"move_file", "copy_file"}:
            preview["summary"] = f"{'Moves' if tool_name == 'move_file' else 'Copies'} item inside approved directories."
            preview["items"].append({"source": str(args.get("source", "")), "destination": str(args.get("destination", ""))})
        elif tool_name == "rename_file":
            preview["summary"] = "Renames item in place inside approved directories."
            preview["items"].append({"source": str(args.get("source", "")), "destination": str(args.get("new_name", ""))})
        elif tool_name in {"create_folder", "create_file"}:
            preview["summary"] = f"Creates new {'folder' if tool_name == 'create_folder' else 'file'} without overwriting."
            preview["items"].append({"source": "(new)", "destination": str(args.get("path", ""))})
        elif tool_name == "save_screenshot":
            fname = str(args.get("filename") or "").strip() or "screen_<timestamp>.png"
            preview["summary"] = "Captures current display to logs/screenshots/."
            preview["items"].append({"source": "Primary Display", "destination": f"logs\\screenshots\\{fname}"})
        elif tool_name == "close_app":
            preview["summary"] = "Sends a graceful close request (Windows desktop shell is protected)."
            preview["items"].append({"source": str(args.get("name", "")), "destination": "Close window"})
        elif tool_name == "merge_adjacent_volumes":
            preview["summary"] = "DESTRUCTIVE: Deletes right volume and extends left volume (requires typed phrase & Admin)."
            preview["items"].append({"source": f"Delete {args.get('remove_drive', '')}:", "destination": f"Extend {args.get('keep_drive', '')}:"})
    except Exception:
        pass
    return preview


def _run_agent_steps(chat: dict[str, Any], mode: str, speak: bool) -> dict[str, Any]:
    """Run DIABLO tool loop, pausing cleanly if a confirmation-required tool is requested."""
    last_tool_result = ""
    attachments: list[dict[str, Any]] = []
    tool_events: list[dict[str, str]] = []

    for _ in range(6):
        resp = _call_llm(chat["llm_messages"], mode)
        msg = resp.choices[0].message
        chat["llm_messages"].append(msg.model_dump(exclude_none=True))

        if not msg.tool_calls:
            reply = (msg.content or "").strip() or last_tool_result or "Done."
            reply = re.sub(r"\*\*(.*?)\*\*", r"\1", reply)
            now_str = datetime.now().strftime("%I:%M %p")
            chat["ui_messages"].append(
                {
                    "role": "assistant",
                    "content": reply,
                    "time": now_str,
                    "attachments": attachments,
                    "tool_events": tool_events,
                }
            )
            chat["updated_at"] = now_str
            _save_chats(CHATS)
            if speak:
                _speak_async(reply)
            return {
                "chat_id": chat["id"],
                "title": chat["title"],
                "reply": reply,
                "time": now_str,
                "attachments": attachments,
                "tool_events": tool_events,
                "pending_approval": None,
                "model": ACTIVE_MODEL,
                "engine": ACTIVE_ENGINE.upper(),
                "external_ai": True,
            }

        # Process the first tool call (gemini parallel_tool_calls=False; execute sequentially)
        call = msg.tool_calls[0]
        tname = call.function.name
        try:
            targs = _normalize_hyphens(json.loads(call.function.arguments or "{}"))
        except json.JSONDecodeError:
            targs = {}

        if tname in CONFIRMATION_REQUIRED:
            approval_id = uuid.uuid4().hex[:10]
            typed_phrase = None
            if tname == "merge_adjacent_volumes":
                k = str(targs.get("keep_drive", "")).strip().upper().rstrip(":\\/")
                r = str(targs.get("remove_drive", "")).strip().upper().rstrip(":\\/")
                typed_phrase = f"MERGE {k}+{r}"

            PENDING_APPROVALS[approval_id] = {
                "chat_id": chat["id"],
                "mode": mode,
                "speak": speak,
                "tool_call_id": call.id,
                "tool_name": tname,
                "arguments": targs,
                "label": CONFIRMATION_REQUIRED[tname],
                "typed_phrase": typed_phrase,
                "direct_slash": False,
            }
            _save_chats(CHATS)
            return {
                "chat_id": chat["id"],
                "title": chat["title"],
                "reply": None,
                "tool_events": tool_events + [{"name": tname, "status": "awaiting_approval"}],
                "pending_approval": {
                    "id": approval_id,
                    "tool_name": tname,
                    "label": CONFIRMATION_REQUIRED[tname],
                    "arguments": targs,
                    "typed_phrase": typed_phrase,
                    "preview": _build_approval_preview(tname, targs),
                },
                "model": ACTIVE_MODEL,
                "engine": ACTIVE_ENGINE.upper(),
            }

        result = _execute_direct_tool(tname, targs)
        last_tool_result = result
        tool_events.append({"name": tname, "status": "completed"})
        attachments.extend(_extract_attachments(result, tname))
        chat["llm_messages"].append(
            {"role": "tool", "tool_call_id": call.id, "content": result[:2200]}
        )

    fallback = last_tool_result or "Reached step limit for this request."
    now_str = datetime.now().strftime("%I:%M %p")
    chat["ui_messages"].append(
        {"role": "assistant", "content": fallback, "time": now_str, "attachments": attachments, "tool_events": tool_events}
    )
    _save_chats(CHATS)
    return {
        "chat_id": chat["id"],
        "title": chat["title"],
        "reply": fallback,
        "time": now_str,
        "attachments": attachments,
        "tool_events": tool_events,
        "pending_approval": None,
    }


# ============================================================
# FASTAPI APPLICATION & ROUTES
# ============================================================

app = FastAPI(title="DIABLO AI Desktop Interface", version="5.0.0")


@app.exception_handler(Exception)
async def global_json_exception_handler(_request, exc: Exception):
    _write_audit("UNHANDLED_ERROR", {"type": type(exc).__name__})
    return JSONResponse(
        status_code=500,
        content={"detail": f"Server error ({type(exc).__name__}): {_redact_secrets(str(exc))[:240]}"},
    )


_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver"}
_ALLOWED_ORIGINS = {
    "http://127.0.0.1:8765",
    "http://localhost:8765",
    "http://testserver",
}
_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)


@app.middleware("http")
async def security_headers(request, call_next):
    t0 = time.perf_counter()
    host_raw = (request.headers.get("host") or "").split(":", 1)[0].strip().lower()
    if host_raw and host_raw not in _ALLOWED_HOSTS:
        _write_audit("HOST_BLOCKED", {"host": host_raw, "path": request.url.path})
        return JSONResponse({"detail": "Host not permitted."}, status_code=403)

    # Guard mutating endpoints against cross-site CSRF / untrusted origins
    if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
        origin = (request.headers.get("origin") or "").strip().rstrip("/")
        api_token = os.getenv("DIABLO_API_TOKEN", "").strip()
        auth_hdr = (request.headers.get("authorization") or "").strip()
        token_ok = bool(api_token and auth_hdr.startswith("Bearer ") and secrets.compare_digest(auth_hdr[7:], api_token))
        origin_ok = (
            not origin
            or origin in _ALLOWED_ORIGINS
            or re.fullmatch(r"http://(127\.0\.0\.1|localhost):\d{2,5}", origin) is not None
        )
        if not origin_ok and not token_ok:
            _write_audit("ORIGIN_BLOCKED", {"origin": origin, "path": request.url.path})
            return JSONResponse({"detail": "Cross-origin mutation blocked."}, status_code=403)

    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = _CSP_HEADER
    resp.headers["X-Response-Time-Ms"] = f"{(time.perf_counter() - t0) * 1000:.1f}"
    if request.url.path == "/" or request.url.path.startswith("/ui/"):
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp


if UI_DIR.is_dir():
    app.mount("/ui", StaticFiles(directory=str(UI_DIR)), name="ui")
if SHOWCASE_DIR.is_dir():
    app.mount("/showcase", StaticFiles(directory=str(SHOWCASE_DIR), html=True), name="showcase")


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    chat_id: str | None = None
    mode: str = "diablo"
    speak: bool = False


class ApprovalRequest(BaseModel):
    approval_id: str
    approved: bool
    typed_confirmation: str = ""


class VoiceConfigRequest(BaseModel):
    voice_key: str


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    idx = UI_DIR / "index.html"
    if not idx.is_file():
        raise HTTPException(status_code=404, detail="UI assets not found.")
    return FileResponse(idx)


@app.get("/api/telemetry")
def telemetry() -> dict[str, Any]:
    cpu = round(psutil.cpu_percent(interval=None))
    vm = psutil.virtual_memory()
    mem = round(vm.percent)
    try:
        du = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
        disk = round(du.percent)
        disk_free_gb = round(du.free / (1024**3), 1)
        disk_total_gb = round(du.total / (1024**3), 1)
    except Exception:
        disk = 0
        disk_free_gb = 0.0
        disk_total_gb = 0.0
    net = psutil.net_io_counters()
    uptime_sec = max(0, int(time.time() - psutil.boot_time()))
    days, rem = divmod(uptime_sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    batt = None
    try:
        b = psutil.sensors_battery()
        if b is not None:
            batt = {"percent": round(b.percent), "plugged": bool(b.power_plugged)}
    except Exception:
        pass
    sample = {"t": datetime.now().strftime("%H:%M:%S"), "cpu": cpu, "ram": mem}
    _TELEMETRY_HISTORY.append(sample)
    return {
        "status": "ok",
        "cpu_percent": cpu,
        "ram_percent": mem,
        "ram_used_gb": round(vm.used / (1024**3), 1),
        "ram_total_gb": round(vm.total / (1024**3), 1),
        "storage_percent": disk,
        "storage_free_gb": disk_free_gb,
        "storage_total_gb": disk_total_gb,
        "net_recv_mb": round(net.bytes_recv / (1024**2), 1) if net else 0.0,
        "net_sent_mb": round(net.bytes_sent / (1024**2), 1) if net else 0.0,
        "uptime": f"{days}d {hours}h {mins}m",
        "battery": batt,
        "hostname": platform.node(),
        "os_label": f"{platform.system()} {platform.release()}",
        "model": ACTIVE_MODEL,
        "engine": ACTIVE_ENGINE.upper(),
        "mode": ENGINE_MODE.upper(),
        "voice_key": CURRENT_VOICE_KEY,
        "voices": list(NEURAL_VOICES.keys()),
        "speaking": _is_speaking,
        "pending_approvals": len(PENDING_APPROVALS),
        "has_groq": "groq" in CLIENTS,
        "has_gemini": "gemini" in CLIENTS,
        "history": list(_TELEMETRY_HISTORY),
    }


@app.get("/api/chats")
def list_chats() -> list[dict[str, Any]]:
    items = [
        {
            "id": c["id"],
            "title": c["title"],
            "updated_at": c.get("updated_at", ""),
            "mode": c.get("mode", "diablo"),
            "count": len(c.get("ui_messages", [])),
        }
        for c in CHATS.values()
    ]
    return list(reversed(items))


@app.get("/api/chats/{chat_id}")
def get_chat(chat_id: str) -> dict[str, Any]:
    if chat_id not in CHATS:
        raise HTTPException(status_code=404, detail="Chat not found.")
    c = CHATS[chat_id]
    return {"id": c["id"], "title": c["title"], "mode": c["mode"], "messages": c["ui_messages"]}


@app.delete("/api/chats")
def clear_chats() -> dict[str, str]:
    CHATS.clear()
    _save_chats(CHATS)
    return {"status": "cleared"}


@app.post("/api/chat")
def post_chat(req: ChatRequest) -> dict[str, Any]:
    _stop_current_speech()
    chat = _get_or_create_chat(req.chat_id)
    chat["mode"] = req.mode
    now_str = datetime.now().strftime("%I:%M %p")

    if not chat["ui_messages"]:
        chat["title"] = req.message.strip()[:34] + ("..." if len(req.message.strip()) > 34 else "")

    chat["ui_messages"].append({"role": "user", "content": req.message, "time": now_str})
    chat["updated_at"] = now_str

    handled, direct_reply, gated_tool = _handle_fast_slash(req.message)
    if handled:
        if gated_tool is not None:
            approval_id = uuid.uuid4().hex[:10]
            tname = gated_tool["name"]
            targs = gated_tool["arguments"]
            PENDING_APPROVALS[approval_id] = {
                "chat_id": chat["id"],
                "mode": req.mode,
                "speak": req.speak,
                "tool_call_id": None,
                "tool_name": tname,
                "arguments": targs,
                "label": CONFIRMATION_REQUIRED[tname],
                "typed_phrase": None,
                "direct_slash": True,
            }
            _save_chats(CHATS)
            return {
                "chat_id": chat["id"],
                "title": chat["title"],
                "reply": None,
                "pending_approval": {
                    "id": approval_id,
                    "tool_name": tname,
                    "label": CONFIRMATION_REQUIRED[tname],
                    "arguments": targs,
                    "typed_phrase": None,
                    "preview": _build_approval_preview(tname, targs),
                },
                "model": ACTIVE_MODEL,
                "engine": ACTIVE_ENGINE.upper(),
            }

        is_external = req.message.strip().lower().startswith(("/see", "/architect"))
        atts = _extract_attachments(direct_reply or "", "get_system_report" if req.message.strip().lower() in ("/system", "/health", "/storage") else "")
        chat["ui_messages"].append({"role": "assistant", "content": direct_reply, "time": now_str, "attachments": atts, "external_ai": is_external})
        _save_chats(CHATS)
        if req.speak and direct_reply:
            _speak_async(direct_reply)
        return {
            "chat_id": chat["id"],
            "title": chat["title"],
            "reply": direct_reply,
            "time": now_str,
            "attachments": atts,
            "pending_approval": None,
            "model": ACTIVE_MODEL,
            "engine": ACTIVE_ENGINE.upper(),
            "external_ai": is_external,
        }

    chat["llm_messages"].append({"role": "user", "content": req.message})
    try:
        return _run_agent_steps(chat, req.mode, req.speak)
    except Exception as exc:
        err_txt = f"Model error: {exc}"
        chat["ui_messages"].append({"role": "assistant", "content": err_txt, "time": now_str, "attachments": []})
        _save_chats(CHATS)
        return {"chat_id": chat["id"], "title": chat["title"], "reply": err_txt, "time": now_str, "attachments": [], "pending_approval": None}


@app.post("/api/approve")
def post_approve(req: ApprovalRequest) -> dict[str, Any]:
    pending = PENDING_APPROVALS.get(req.approval_id)
    if not pending:
        raise HTTPException(status_code=404, detail="Approval request expired or already handled.")

    tname = pending["tool_name"]
    targs = pending["arguments"]
    now_str = datetime.now().strftime("%I:%M %p")

    if pending["typed_phrase"] and req.approved and req.typed_confirmation.strip() != pending["typed_phrase"]:
        _write_audit("APPROVAL_PHRASE_MISMATCH", {"tool": tname})
        raise HTTPException(
            status_code=400,
            detail=f"Confirmation phrase did not match '{pending['typed_phrase']}'. Please check and try again.",
        )

    PENDING_APPROVALS.pop(req.approval_id, None)
    chat = _get_or_create_chat(pending["chat_id"])

    if not req.approved:
        _write_audit("APPROVAL_DENIED", {"tool": tname})
        result = f"Action cancelled by user ({tname})."
        tool_failed = False
    else:
        _write_audit("APPROVAL_GRANTED", {"tool": tname})
        try:
            result = _execute_direct_tool(tname, targs)
            tool_failed = False
        except Exception as exc:
            result = f"Tool execution error ({tname}): {_redact_secrets(str(exc))}"
            tool_failed = True

    atts = _extract_attachments(result)

    if pending["direct_slash"] or not pending.get("tool_call_id"):
        chat["ui_messages"].append(
            {
                "role": "assistant",
                "content": result,
                "time": now_str,
                "attachments": atts,
                "tool_events": [{"name": tname, "status": "failed" if tool_failed else ("completed" if req.approved else "denied")}],
            }
        )
        _save_chats(CHATS)
        if pending["speak"] and not tool_failed:
            _speak_async(result)
        return {
            "ok": not tool_failed,
            "chat_id": chat["id"],
            "title": chat["title"],
            "reply": result,
            "time": now_str,
            "attachments": atts,
            "tool_events": [{"name": tname, "status": "failed" if tool_failed else ("completed" if req.approved else "denied")}],
            "pending_approval": None,
        }

    chat["llm_messages"].append(
        {"role": "tool", "tool_call_id": pending["tool_call_id"], "content": result[:2200]}
    )
    try:
        out = _run_agent_steps(chat, pending["mode"], pending["speak"])
    except Exception:
        # Tool already ran — return verified tool output instead of a 500 crash
        chat["ui_messages"].append(
            {
                "role": "assistant",
                "content": result,
                "time": now_str,
                "attachments": atts,
                "tool_events": [{"name": tname, "status": "completed" if not tool_failed else "failed"}],
            }
        )
        _save_chats(CHATS)
        return {
            "ok": not tool_failed,
            "chat_id": chat["id"],
            "title": chat["title"],
            "reply": result,
            "time": now_str,
            "attachments": atts,
            "tool_events": [{"name": tname, "status": "completed" if not tool_failed else "failed"}],
            "pending_approval": None,
        }

    if atts:
        out["attachments"] = atts + (out.get("attachments") or [])
        if chat["ui_messages"] and chat["ui_messages"][-1]["role"] == "assistant":
            chat["ui_messages"][-1]["attachments"] = out["attachments"]
            _save_chats(CHATS)
    out["ok"] = not tool_failed
    return out


@app.post("/api/voice/listen")
def api_voice_listen() -> dict[str, Any]:
    _stop_current_speech()
    if "groq" not in CLIENTS:
        raise HTTPException(status_code=400, detail="GROQ_API_KEY required in .env for Whisper voice input.")
    text = listen_and_transcribe(CLIENTS["groq"])
    return {"text": text or ""}


@app.post("/api/voice/start")
def api_voice_start() -> dict[str, Any]:
    _stop_current_speech()
    if "groq" not in CLIENTS:
        raise HTTPException(status_code=400, detail="GROQ_API_KEY required in .env for Whisper voice input.")
    _mic_recorder.start(CLIENTS["groq"])
    return _mic_recorder.snapshot()


@app.get("/api/voice/status")
def api_voice_status() -> dict[str, Any]:
    return _mic_recorder.snapshot()


@app.post("/api/voice/finish")
def api_voice_finish() -> dict[str, Any]:
    return _mic_recorder.stop_and_wait()


@app.post("/api/voice/cancel")
def api_voice_cancel() -> dict[str, Any]:
    return _mic_recorder.cancel()


@app.post("/api/voice/stop")
def api_voice_stop() -> dict[str, str]:
    _stop_current_speech()
    return {"status": "stopped"}


@app.post("/api/voice/profile")
def api_voice_profile(req: VoiceConfigRequest) -> dict[str, str]:
    return {"message": set_voice_profile(req.voice_key), "voice_key": CURRENT_VOICE_KEY}


@app.get("/api/screenshots/{filename}")
def get_screenshot(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = (SCREENSHOTS_DIR / safe_name).resolve()
    if SCREENSHOTS_DIR.resolve() not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="Screenshot not found.")
    return FileResponse(target, media_type="image/png")


class PathRequest(BaseModel):
    path: str


class AppActionRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)


class MemoryNoteRequest(BaseModel):
    note: str = Field(..., min_length=2, max_length=400)


_FILE_ROOTS = {
    "desktop": Path.home() / "Desktop",
    "downloads": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "screenshots": SCREENSHOTS_DIR,
    "portfolio": Path.home() / "Cybersecurity-Portfolio",
}


def _resolve_approved_file_path(raw_path: str) -> Path:
    target = Path(raw_path).resolve()
    if not any(target == r.resolve() or r.resolve() in target.parents for r in _FILE_ROOTS.values()):
        raise HTTPException(status_code=403, detail="Path is outside approved directories.")
    return target


@app.get("/api/files")
def api_browse_files(location: str = "desktop", subpath: str = "", q: str = "", sort: str = "name") -> dict[str, Any]:
    key = location.strip().lower()
    if key not in _FILE_ROOTS:
        raise HTTPException(status_code=400, detail="Unsupported folder location.")
    root_dir = _FILE_ROOTS[key].resolve()
    rel_clean = subpath.strip().strip("/\\")
    target_dir = (root_dir / rel_clean).resolve() if rel_clean else root_dir
    if target_dir != root_dir and root_dir not in target_dir.parents:
        raise HTTPException(status_code=403, detail="Path traversal blocked.")

    breadcrumbs = [{"label": key.title(), "subpath": ""}]
    if target_dir != root_dir:
        parts = target_dir.relative_to(root_dir).parts
        acc: list[str] = []
        for part in parts:
            acc.append(part)
            breadcrumbs.append({"label": part, "subpath": "/".join(acc)})

    if not target_dir.is_dir():
        return {"location": key, "subpath": rel_clean, "path": str(target_dir), "breadcrumbs": breadcrumbs, "items": []}

    q_low = q.strip().lower()
    items: list[dict[str, Any]] = []
    for entry in target_dir.iterdir():
        if entry.name.startswith("~$") or entry.name.lower() in {"desktop.ini", "thumbs.db"}:
            continue
        if q_low and q_low not in entry.name.lower():
            continue
        try:
            st = entry.stat()
            size_bytes = 0 if entry.is_dir() else st.st_size
            mtime = st.st_mtime
        except OSError:
            size_bytes = 0
            mtime = 0.0
        rel_item = str(entry.relative_to(root_dir)).replace("\\", "/")
        items.append(
            {
                "name": entry.name,
                "path": str(entry),
                "subpath": rel_item,
                "is_dir": entry.is_dir(),
                "ext": "" if entry.is_dir() else entry.suffix.lower(),
                "size_bytes": size_bytes,
                "modified_ts": mtime,
                "modified": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else "",
            }
        )

    if sort == "size":
        items.sort(key=lambda x: (not x["is_dir"], -x["size_bytes"], x["name"].lower()))
    elif sort == "modified":
        items.sort(key=lambda x: (not x["is_dir"], -x["modified_ts"], x["name"].lower()))
    else:
        items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))

    return {
        "location": key,
        "subpath": rel_clean,
        "path": str(target_dir),
        "breadcrumbs": breadcrumbs,
        "items": items[:120],
    }


@app.get("/api/files/preview")
def api_file_preview(path: str) -> dict[str, Any]:
    target = _resolve_approved_file_path(path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Item not found.")
    st = target.stat()
    info: dict[str, Any] = {
        "name": target.name,
        "path": str(target),
        "is_dir": target.is_dir(),
        "ext": "" if target.is_dir() else target.suffix.lower(),
        "size_bytes": 0 if target.is_dir() else st.st_size,
        "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "preview_type": "folder" if target.is_dir() else "metadata",
        "text_snippet": "",
        "image_url": "",
    }
    if target.is_dir():
        try:
            count = sum(1 for _ in target.iterdir())
            info["child_count"] = count
        except OSError:
            info["child_count"] = 0
        return info

    name_low = target.name.lower()
    if name_low == ".env" or name_low.startswith(".env.") or target.suffix.lower() in {".pem", ".key"}:
        info["preview_type"] = "protected"
        info["text_snippet"] = "Protected secret file — preview disabled."
        return info

    if target.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"} and st.st_size <= 8 * 1024 * 1024:
        from urllib.parse import quote

        info["preview_type"] = "image"
        info["image_url"] = f"/api/files/image?path={quote(str(target))}"
    elif target.suffix.lower() in {".txt", ".md", ".py", ".js", ".ts", ".json", ".css", ".html", ".csv", ".log", ".yml", ".yaml", ".ini", ".bat", ".ps1"}:
        try:
            raw = target.read_bytes()[:12000].decode("utf-8", errors="replace")
            info["preview_type"] = "text"
            info["text_snippet"] = _redact_secrets(raw)
        except OSError:
            pass
    return info


@app.get("/api/files/image")
def api_file_image(path: str) -> FileResponse:
    target = _resolve_approved_file_path(path)
    if not target.is_file() or target.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
        raise HTTPException(status_code=404, detail="Image not found.")
    return FileResponse(target)


@app.post("/api/files/organize-request")
def api_files_organize_request(req: AppActionRequest) -> dict[str, Any]:
    loc = req.name.strip().lower()
    if loc not in {"desktop", "downloads", "documents"}:
        raise HTTPException(status_code=400, detail="Only Desktop, Downloads, and Documents support batch organization.")
    approval_id = uuid.uuid4().hex[:10]
    args = {"location": loc}
    PENDING_APPROVALS[approval_id] = {
        "chat_id": None,
        "mode": "diablo",
        "speak": False,
        "tool_call_id": None,
        "tool_name": "organize_folder_batch",
        "arguments": args,
        "label": CONFIRMATION_REQUIRED["organize_folder_batch"],
        "typed_phrase": None,
        "direct_slash": True,
    }
    return {
        "pending_approval": {
            "id": approval_id,
            "tool_name": "organize_folder_batch",
            "label": CONFIRMATION_REQUIRED["organize_folder_batch"],
            "arguments": args,
            "typed_phrase": None,
            "preview": _build_approval_preview("organize_folder_batch", args),
        }
    }


@app.post("/api/files/undo-request")
def api_files_undo_request() -> dict[str, Any]:
    approval_id = uuid.uuid4().hex[:10]
    PENDING_APPROVALS[approval_id] = {
        "chat_id": None,
        "mode": "diablo",
        "speak": False,
        "tool_call_id": None,
        "tool_name": "undo_last_organization",
        "arguments": {},
        "label": CONFIRMATION_REQUIRED["undo_last_organization"],
        "typed_phrase": None,
        "direct_slash": True,
    }
    return {
        "pending_approval": {
            "id": approval_id,
            "tool_name": "undo_last_organization",
            "label": CONFIRMATION_REQUIRED["undo_last_organization"],
            "arguments": {},
            "typed_phrase": None,
            "preview": _build_approval_preview("undo_last_organization", {}),
        }
    }


@app.post("/api/open-path")
def api_open_path(req: PathRequest) -> dict[str, str]:
    return {"message": str(run_tool("open_folder", {"path": req.path}))}


@app.get("/api/memory")
def api_list_memory() -> dict[str, Any]:
    from modules.memory import _load_entries

    return {"items": _load_entries()}


@app.post("/api/memory")
def api_add_memory(req: MemoryNoteRequest) -> dict[str, Any]:
    from modules.memory import _load_entries, remember_note

    msg = remember_note(req.note)
    return {"message": msg, "items": _load_entries()}


@app.delete("/api/memory/{item_ref}")
def api_delete_memory(item_ref: str) -> dict[str, Any]:
    from modules.memory import _load_entries, forget_note

    msg = forget_note(item_ref)
    return {"message": msg, "items": _load_entries()}


# ============================================================
# STRUCTURED OPERATIONAL VIEW ENDPOINTS (REAL DATA ONLY)
# ============================================================

@app.get("/api/system/details")
def api_system_details() -> dict[str, Any]:
    procs: list[dict[str, Any]] = []
    for p in psutil.process_iter(["pid", "name", "memory_info", "status"]):
        try:
            info = p.info
            rss = info["memory_info"].rss if info.get("memory_info") else 0
            procs.append(
                {
                    "pid": info.get("pid"),
                    "name": info.get("name") or "Unknown",
                    "ram_mb": round(rss / (1024**2), 1),
                    "status": info.get("status") or "running",
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    procs.sort(key=lambda x: x["ram_mb"], reverse=True)

    drives: list[dict[str, Any]] = []
    seen: set[str] = set()
    for part in psutil.disk_partitions(all=False):
        if part.mountpoint in seen:
            continue
        seen.add(part.mountpoint)
        try:
            u = psutil.disk_usage(part.mountpoint)
            drives.append(
                {
                    "mount": part.mountpoint,
                    "fstype": part.fstype or "NTFS",
                    "total_gb": round(u.total / (1024**3), 1),
                    "used_gb": round(u.used / (1024**3), 1),
                    "free_gb": round(u.free / (1024**3), 1),
                    "percent": round(u.percent, 1),
                }
            )
        except (PermissionError, OSError):
            continue

    adapters: list[dict[str, Any]] = []
    stats = psutil.net_if_stats()
    counters = psutil.net_io_counters(pernic=True) or {}
    for name, st in stats.items():
        c = counters.get(name)
        adapters.append(
            {
                "name": name,
                "up": bool(st.isup),
                "speed_mbps": st.speed,
                "recv_mb": round(c.bytes_recv / (1024**2), 1) if c else 0.0,
                "sent_mb": round(c.bytes_sent / (1024**2), 1) if c else 0.0,
            }
        )

    return {"processes": procs[:18], "drives": drives, "adapters": adapters}


@app.get("/api/security/overview")
def api_security_overview(refresh: bool = False) -> dict[str, Any]:
    from modules.security_toolkit import (
        get_listening_ports_structured,
        get_security_posture_structured,
        get_startup_audit_structured,
    )

    def _fmt_posture(p: dict[str, Any]) -> str:
        if not p.get("ok"):
            return str(p.get("error") or "Security posture unavailable.")
        lines = ["================ WINDOWS SECURITY POSTURE ================"]
        mp = p.get("defender") or {}
        if mp.get("available"):
            lines.extend([
                "Microsoft Defender:",
                f"  Real-Time Protection : {'ENABLED' if mp.get('realtime_protection') else 'DISABLED (WARNING)'}",
                f"  Tamper Protection    : {'ON' if mp.get('tamper_protection') else 'OFF'}",
                f"  Signature Age        : {mp.get('signature_age_days')} day(s)",
                f"  Last Quick Scan Age  : {mp.get('last_quick_scan_age_days')} day(s)",
            ])
        else:
            lines.append(f"Microsoft Defender: Unavailable ({mp.get('error', 'unknown')})")
        lines.append("\nWindows Firewall Profiles:")
        for prof in p.get("firewall") or []:
            st = "ON" if prof.get("enabled") else "OFF (WARNING)"
            lines.append(f"  {prof.get('name', '?'):<8} : {st:<14} (Default Inbound: {prof.get('default_inbound')})")
        uac = p.get("uac_enabled")
        uac_txt = "ENABLED" if uac is True else ("DISABLED (WARNING)" if uac is False else "Unknown")
        lines.extend(["", f"User Account Control (UAC): {uac_txt}", "=========================================================="])
        return "\n".join(lines)

    def _fmt_ports(d: dict[str, Any]) -> str:
        if not d.get("ok"):
            return str(d.get("error") or "Ports unavailable.")
        lines = [
            "================ LISTENING PORTS & PROCESSES ================",
            f"Total Listeners: {d.get('total', 0)} | Network-Exposed (0.0.0.0 / ::): {d.get('exposed_count', 0)}",
            "",
            f"{'PROTO':<6} {'ADDRESS':<18} {'PORT':<7} {'PID':<7} {'SCOPE':<10} PROCESS",
        ]
        for e in d.get("items") or []:
            lines.append(f"{e['proto']:<6} {e['ip']:<18} {e['port']:<7} {e['pid']:<7} {'EXPOSED' if e['exposed'] else 'LOCAL':<10} {e['process']}")
        lines.append("=============================================================")
        return "\n".join(lines)

    def _fmt_startup(d: dict[str, Any]) -> str:
        if not d.get("ok"):
            return str(d.get("error") or "Startup audit unavailable.")
        lines = ["================ STARTUP PERSISTENCE AUDIT ================", f"Total Startup Entries Found: {d.get('total', 0)}", ""]
        for it in d.get("items") or []:
            lines.append(f"[{it.get('Scope')}] {it.get('Name')} -> {it.get('Value')}")
        lines.append("===========================================================")
        return "\n".join(lines)

    def _load() -> dict[str, Any]:
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_posture = pool.submit(get_security_posture_structured)
            f_ports = pool.submit(get_listening_ports_structured, 30)
            f_startup = pool.submit(get_startup_audit_structured)
            sp, spo, sst = f_posture.result(), f_ports.result(), f_startup.result()
            return {
                "posture": _fmt_posture(sp),
                "ports": _fmt_ports(spo),
                "startup": _fmt_startup(sst),
                "structured": {"posture": sp, "ports": spo, "startup": sst},
            }

    return _cached("security_overview", ttl_seconds=30.0, force=refresh, loader=_load)


@app.get("/api/audit-log")
def api_audit_log(limit: int = 40) -> dict[str, Any]:
    return {"entries": _read_audit(max(1, min(limit, 100)))}


@app.post("/api/security/hash")
def api_security_hash(req: PathRequest) -> dict[str, Any]:
    from modules.security_toolkit import hash_local_file_structured

    res = hash_local_file_structured(req.path)
    return {"report": res.get("report", ""), "structured": res}


@app.get("/api/apps")
def api_apps(q: str = "") -> dict[str, Any]:
    from tools import get_shortcuts, get_visible_windows

    running: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for w in get_visible_windows():
        try:
            pname = psutil.Process(w["pid"]).name()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        key = (w["pid"], w["title"])
        if key in seen:
            continue
        seen.add(key)
        running.append({"pid": w["pid"], "title": w["title"], "process": pname})

    ql = q.strip().lower()
    installed = [s["name"] for s in get_shortcuts() if not ql or ql in s["name"].lower()][:60]
    return {"running": running, "installed": installed}


@app.post("/api/apps/open")
def api_apps_open(req: AppActionRequest) -> dict[str, str]:
    return {"message": str(run_tool("open_app", {"name": req.name}))}


@app.post("/api/apps/close-request")
def api_apps_close_request(req: AppActionRequest) -> dict[str, Any]:
    approval_id = uuid.uuid4().hex[:10]
    PENDING_APPROVALS[approval_id] = {
        "chat_id": None,
        "mode": "diablo",
        "speak": False,
        "tool_call_id": None,
        "tool_name": "close_app",
        "arguments": {"name": req.name},
        "label": CONFIRMATION_REQUIRED["close_app"],
        "typed_phrase": None,
        "direct_slash": True,
    }
    return {
        "pending_approval": {
            "id": approval_id,
            "tool_name": "close_app",
            "label": CONFIRMATION_REQUIRED["close_app"],
            "arguments": {"name": req.name},
            "typed_phrase": None,
            "preview": _build_approval_preview("close_app", {"name": req.name}),
        }
    }


@app.get("/api/disks")
def api_disks(refresh: bool = False) -> dict[str, Any]:
    from modules.disk_manager import _query_disk_topology

    def _load() -> dict[str, Any]:
        # Single PowerShell topology query instead of querying twice
        topo = _query_disk_topology() or []
        disks_clean: list[dict[str, Any]] = []
        for d in topo:
            parts = []
            for p in d.get("Partitions") or []:
                letter = (p.get("DriveLetter") or "").strip()
                parts.append(
                    {
                        "letter": f"{letter}:" if letter else "System",
                        "label": p.get("FileSystemLabel") or p.get("Type") or "",
                        "size_gb": round((p.get("Size") or 0) / (1024**3), 1),
                        "free_gb": round((p.get("SizeRemaining") or 0) / (1024**3), 1) if p.get("SizeRemaining") is not None else None,
                        "protected": bool(p.get("IsBoot") or p.get("IsSystem") or letter.upper() == "C"),
                    }
                )
            disks_clean.append(
                {
                    "number": d.get("Number"),
                    "name": d.get("FriendlyName") or f"Disk {d.get('Number')}",
                    "style": d.get("PartitionStyle") or "",
                    "size_gb": round((d.get("Size") or 0) / (1024**3), 1),
                    "partitions": parts,
                }
            )
        return {"disks": disks_clean}

    return _cached("disks_topology", ttl_seconds=30.0, force=refresh, loader=_load)


class MergePlanRequest(BaseModel):
    keep_drive: str = Field(..., min_length=1, max_length=4)
    remove_drive: str = Field(..., min_length=1, max_length=4)


@app.post("/api/disks/plan-merge")
def api_disks_plan_merge(req: MergePlanRequest) -> dict[str, str]:
    return {"plan": str(run_tool("plan_volume_merge", {"keep_drive": req.keep_drive, "remove_drive": req.remove_drive}))}


@app.post("/api/disks/open-mgmt")
def api_disks_open_mgmt() -> dict[str, str]:
    return {"message": str(run_tool("open_disk_management", {}))}


@app.get("/api/screen/info")
def api_screen_info() -> dict[str, Any]:
    info = str(run_tool("get_screen_info", {}))
    shots: list[dict[str, str]] = []
    if SCREENSHOTS_DIR.is_dir():
        for p in sorted(SCREENSHOTS_DIR.glob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True)[:8]:
            shots.append({"filename": p.name, "path": str(p), "url": f"/api/screenshots/{p.name}"})
    return {"info": info, "screenshots": shots}


@app.post("/api/screen/inspect")
def api_screen_inspect(req: PathRequest) -> dict[str, str]:
    return {"analysis": _execute_direct_tool("inspect_screen", {"question": req.path})}


@app.post("/api/files/action")
def api_files_action(req: AppActionRequest) -> dict[str, str]:
    action = req.name.strip().lower()
    if action.startswith("audit:"):
        return {"report": str(run_tool("get_file_audit_report", {"location": action.split(":", 1)[1]}))}
    if action.startswith("large:"):
        return {"report": str(run_tool("get_large_files_report", {"location": action.split(":", 1)[1], "min_mb": 25, "limit": 15}))}
    if action.startswith("dups:"):
        return {"report": str(run_tool("find_duplicates", {"location": action.split(":", 1)[1]}))}
    if action.startswith("preview:"):
        return {"report": str(run_tool("preview_folder_organization", {"location": action.split(":", 1)[1]}))}
    raise HTTPException(status_code=400, detail="Unsupported file action.")
