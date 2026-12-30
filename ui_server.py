"""FastAPI Desktop UI Backend for DIABLO — Windows AI Operator.

Connects the 3-panel obsidian & royal-violet desktop UI to all 5 stages of DIABLO's
real tools, live psutil telemetry, persistent chats, interactive human-in-the-loop
approval cards, neural voice (edge-tts + Groq Whisper), and Gemini Vision screenshots.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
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
CHATS_PATH = BASE_DIR / "logs" / "ui_chats.json"

load_dotenv(BASE_DIR / ".env")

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
    args = _normalize_hyphens(arguments or {})
    if name == "ask_architect":
        return ask_architect(
            question=args.get("question", ""),
            clients=CLIENTS,
            models={"gemini": GEMINI_MODELS[0] if GEMINI_MODELS else None},
            groq_models=GROQ_MODELS,
            project=args.get("project", ""),
            context_file=args.get("context_file", ""),
        )
    if name == "inspect_screen":
        return inspect_screen_with_vision(args.get("question", ""), CLIENTS, GEMINI_MODELS)
    if name == "find_on_screen":
        return find_element_on_screen(args.get("target_description", ""), CLIENTS, GEMINI_MODELS)
    return str(run_tool(name, args))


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


def _run_agent_steps(chat: dict[str, Any], mode: str, speak: bool) -> dict[str, Any]:
    """Run DIABLO tool loop, pausing cleanly if a confirmation-required tool is requested."""
    last_tool_result = ""
    attachments: list[dict[str, str]] = []

    for _ in range(6):
        resp = _call_llm(chat["llm_messages"], mode)
        msg = resp.choices[0].message
        chat["llm_messages"].append(msg.model_dump(exclude_none=True))

        if not msg.tool_calls:
            reply = (msg.content or "").strip() or last_tool_result or "Done."
            reply = re.sub(r"\*\*(.*?)\*\*", r"\1", reply)
            now_str = datetime.now().strftime("%I:%M %p")
            chat["ui_messages"].append(
                {"role": "assistant", "content": reply, "time": now_str, "attachments": attachments}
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
                "pending_approval": None,
                "model": ACTIVE_MODEL,
                "engine": ACTIVE_ENGINE.upper(),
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
                "pending_approval": {
                    "id": approval_id,
                    "tool_name": tname,
                    "label": CONFIRMATION_REQUIRED[tname],
                    "arguments": targs,
                    "typed_phrase": typed_phrase,
                },
                "model": ACTIVE_MODEL,
                "engine": ACTIVE_ENGINE.upper(),
            }

        result = _execute_direct_tool(tname, targs)
        last_tool_result = result
        attachments.extend(_extract_attachments(result, tname))
        chat["llm_messages"].append(
            {"role": "tool", "tool_call_id": call.id, "content": result[:2200]}
        )

    fallback = last_tool_result or "Reached step limit for this request."
    now_str = datetime.now().strftime("%I:%M %p")
    chat["ui_messages"].append({"role": "assistant", "content": fallback, "time": now_str, "attachments": attachments})
    _save_chats(CHATS)
    return {"chat_id": chat["id"], "title": chat["title"], "reply": fallback, "time": now_str, "attachments": attachments, "pending_approval": None}


# ============================================================
# FASTAPI APPLICATION & ROUTES
# ============================================================

app = FastAPI(title="DIABLO AI Desktop Interface", version="5.0.0")


@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path == "/" or request.url.path.startswith("/ui/"):
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp


if UI_DIR.is_dir():
    app.mount("/ui", StaticFiles(directory=str(UI_DIR)), name="ui")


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
    cpu = round(psutil.cpu_percent(interval=0.1))
    mem = round(psutil.virtual_memory().percent)
    try:
        disk = round(psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").percent)
    except Exception:
        disk = 0
    return {
        "status": "ok",
        "cpu_percent": cpu,
        "ram_percent": mem,
        "storage_percent": disk,
        "model": ACTIVE_MODEL,
        "engine": ACTIVE_ENGINE.upper(),
        "mode": ENGINE_MODE.upper(),
        "voice_key": CURRENT_VOICE_KEY,
        "voices": list(NEURAL_VOICES.keys()),
        "speaking": _is_speaking,
        "has_groq": "groq" in CLIENTS,
        "has_gemini": "gemini" in CLIENTS,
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
                },
                "model": ACTIVE_MODEL,
                "engine": ACTIVE_ENGINE.upper(),
            }

        atts = _extract_attachments(direct_reply or "", "get_system_report" if req.message.strip().lower() in ("/system", "/health", "/storage") else "")
        chat["ui_messages"].append({"role": "assistant", "content": direct_reply, "time": now_str, "attachments": atts})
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
            "engine": ACTIVE_ENGINE,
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
    pending = PENDING_APPROVALS.pop(req.approval_id, None)
    if not pending:
        raise HTTPException(status_code=404, detail="Approval request expired or already handled.")

    chat = _get_or_create_chat(pending["chat_id"])
    tname = pending["tool_name"]
    targs = pending["arguments"]
    now_str = datetime.now().strftime("%I:%M %p")

    if not req.approved:
        result = f"Action cancelled by user ({tname})."
    elif pending["typed_phrase"] and req.typed_confirmation.strip() != pending["typed_phrase"]:
        result = f"Cancelled: confirmation phrase did not match '{pending['typed_phrase']}'."
    else:
        result = _execute_direct_tool(tname, targs)

    atts = _extract_attachments(result)

    if pending["direct_slash"]:
        chat["ui_messages"].append({"role": "assistant", "content": result, "time": now_str, "attachments": atts})
        _save_chats(CHATS)
        if pending["speak"]:
            _speak_async(result)
        return {
            "chat_id": chat["id"],
            "title": chat["title"],
            "reply": result,
            "time": now_str,
            "attachments": atts,
            "pending_approval": None,
        }

    chat["llm_messages"].append(
        {"role": "tool", "tool_call_id": pending["tool_call_id"], "content": result[:2200]}
    )
    out = _run_agent_steps(chat, pending["mode"], pending["speak"])
    if atts:
        out["attachments"] = atts + (out.get("attachments") or [])
        if chat["ui_messages"] and chat["ui_messages"][-1]["role"] == "assistant":
            chat["ui_messages"][-1]["attachments"] = out["attachments"]
            _save_chats(CHATS)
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


class MemoryNoteRequest(BaseModel):
    note: str = Field(..., min_length=2, max_length=400)


@app.get("/api/files")
def api_browse_files(location: str = "desktop", q: str = "") -> dict[str, Any]:
    roots = {
        "desktop": Path.home() / "Desktop",
        "downloads": Path.home() / "Downloads",
        "documents": Path.home() / "Documents",
        "screenshots": SCREENSHOTS_DIR,
        "portfolio": Path.home() / "Cybersecurity-Portfolio",
    }
    key = location.strip().lower()
    if key not in roots:
        raise HTTPException(status_code=400, detail="Unsupported folder location.")
    target_dir = roots[key]
    if not target_dir.is_dir():
        return {"location": key, "path": str(target_dir), "items": []}

    q_low = q.strip().lower()
    items: list[dict[str, Any]] = []
    for entry in sorted(target_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if entry.name.startswith("~$") or entry.name.lower() in {"desktop.ini", "thumbs.db"}:
            continue
        if q_low and q_low not in entry.name.lower():
            continue
        try:
            st = entry.stat()
            size_bytes = 0 if entry.is_dir() else st.st_size
        except OSError:
            size_bytes = 0
        items.append(
            {
                "name": entry.name,
                "path": str(entry),
                "is_dir": entry.is_dir(),
                "ext": "" if entry.is_dir() else entry.suffix.lower(),
                "size_bytes": size_bytes,
            }
        )
        if len(items) >= 80:
            break
    return {"location": key, "path": str(target_dir), "items": items}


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
