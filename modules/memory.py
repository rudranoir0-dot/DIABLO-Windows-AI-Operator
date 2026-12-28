"""Local persistent memory for DIABLO user preferences and operator notes."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_MEMORY_PATH = BASE_DIR / "logs" / "memory.json"
MAX_MEMORY_ITEMS = 40


def _load_entries(memory_path: Path = DEFAULT_MEMORY_PATH) -> list[dict[str, str]]:
    if not memory_path.is_file():
        return []
    try:
        data = json.loads(memory_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_entries(entries: list[dict[str, str]], memory_path: Path = DEFAULT_MEMORY_PATH) -> None:
    memory_path.parent.mkdir(parents=True, exist_ok=True)
    memory_path.write_text(
        json.dumps(entries[-MAX_MEMORY_ITEMS:], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def remember_note(note: str, memory_path: Path = DEFAULT_MEMORY_PATH) -> str:
    """Persist a user preference or fact locally across DIABLO restarts."""
    cleaned = " ".join((note or "").split()).strip()
    if len(cleaned) < 2:
        return "Provide a note to remember (e.g., /remember I prefer Groq and D drive for projects)."

    entries = _load_entries(memory_path)
    if any(e.get("note", "").lower() == cleaned.lower() for e in entries):
        return f"Already remembered: {cleaned}"

    entries.append({"saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "note": cleaned})
    _save_entries(entries, memory_path)
    return f"Remembered: {cleaned}"


def recall_memory(memory_path: Path = DEFAULT_MEMORY_PATH) -> str:
    """List all saved operator notes and user preferences."""
    entries = _load_entries(memory_path)
    if not entries:
        return "No saved memory notes yet. Use /remember <note> to save preferences."

    lines = [f"DIABLO PERSISTENT MEMORY ({len(entries)} item(s))"]
    for idx, entry in enumerate(entries, start=1):
        lines.append(f"{idx}. [{entry.get('saved_at', '')}] {entry.get('note', '')}")
    return "\n".join(lines)


def forget_note(query: str, memory_path: Path = DEFAULT_MEMORY_PATH) -> str:
    """Remove saved notes matching a keyword or 1-based index."""
    cleaned = (query or "").strip()
    if not cleaned:
        return "Provide an index number or keyword to forget."

    entries = _load_entries(memory_path)
    if not entries:
        return "Memory is already empty."

    if cleaned.isdigit():
        idx = int(cleaned) - 1
        if 0 <= idx < len(entries):
            removed = entries.pop(idx)
            _save_entries(entries, memory_path)
            return f"Forgot: {removed.get('note')}"
        return f"Invalid memory index: {cleaned}"

    q_low = cleaned.lower()
    kept = [e for e in entries if q_low not in e.get("note", "").lower()]
    removed_count = len(entries) - len(kept)
    if removed_count == 0:
        return f"No memory notes matched '{cleaned}'."

    _save_entries(kept, memory_path)
    return f"Forgot {removed_count} matching memory note(s)."


def get_memory_prompt_block(memory_path: Path = DEFAULT_MEMORY_PATH) -> str:
    """Return a concise system-prompt block of remembered user preferences."""
    entries = _load_entries(memory_path)
    if not entries:
        return ""
    bullets = "\n".join(f"- {e['note']}" for e in entries[-15:] if e.get("note"))
    return f"\nREMEMBERED USER PREFERENCES:\n{bullets}\n"
