"""Deterministic batch folder organizer with dry-run preview and 1-click undo."""

from __future__ import annotations

import json
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
MANIFEST_PATH = BASE_DIR / "logs" / "last_organize_manifest.json"

APPROVED_LOCATIONS = {
    "desktop": Path.home() / "Desktop",
    "documents": Path.home() / "Documents",
    "downloads": Path.home() / "Downloads",
}

EXTENSION_CATEGORIES = {
    "Documents": {".pdf", ".docx", ".doc", ".rtf", ".odt", ".txt", ".md"},
    "Spreadsheets": {".xlsx", ".xls", ".xlsm", ".csv", ".ods"},
    "Presentations": {".pptx", ".ppt", ".odp"},
    "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico"},
    "Media": {".mp3", ".wav", ".flac", ".m4a", ".mp4", ".mkv", ".avi", ".mov"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Shortcuts": {".lnk", ".url"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml", ".ps1", ".sh", ".sql"},
    "Installers": {".exe", ".msi"},
}

SKIP_FILENAMES = {"desktop.ini", "thumbs.db", ".ds_store"}


def _classify_extension(ext: str) -> str:
    ext_lower = ext.lower()
    for category, extensions in EXTENSION_CATEGORIES.items():
        if ext_lower in extensions:
            return category
    return "Other"


def _resolve_target_dir(location: str) -> Path:
    key = (location or "").strip().lower()
    if key not in APPROVED_LOCATIONS:
        raise ValueError("Location must be 'desktop', 'documents', or 'downloads'.")
    target = APPROVED_LOCATIONS[key]
    if not target.is_dir():
        raise FileNotFoundError(f"Folder not found: {target}")
    return target


def _collect_plan(target_dir: Path) -> dict[str, list[Path]]:
    """Scan ONLY top-level loose files; never touch subfolders or Office temp lock files."""
    grouped: dict[str, list[Path]] = defaultdict(list)
    for item in sorted(target_dir.iterdir(), key=lambda p: p.name.lower()):
        if not item.is_file():
            continue
        low = item.name.lower()
        if low in SKIP_FILENAMES or item.name.startswith("~$"):
            continue
        category = _classify_extension(item.suffix)
        grouped[category].append(item)
    return dict(grouped)


def _unique_destination(dest_dir: Path, filename: str) -> Path:
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while True:
        alt = dest_dir / f"{stem}_{counter}{suffix}"
        if not alt.exists():
            return alt
        counter += 1


def preview_folder_organization(location: str = "desktop") -> str:
    """Read-only preview of how loose top-level files will be grouped by type."""
    try:
        target_dir = _resolve_target_dir(location)
    except Exception as exc:
        return str(exc)

    grouped = _collect_plan(target_dir)
    if not grouped:
        return f"No loose top-level files found in {target_dir.name}. Everything is already organized."

    total = sum(len(files) for files in grouped.values())
    lines = [
        f"ORGANIZATION PREVIEW FOR {target_dir.name.upper()} (DRY RUN — NO FILES MOVED)",
        f"Loose top-level files to organize: {total} (existing subfolders and ~$ temp files are untouched)",
        "",
    ]
    for category, files in sorted(grouped.items()):
        sample = ", ".join(f.name for f in files[:4])
        more = f" (+{len(files) - 4} more)" if len(files) > 4 else ""
        lines.append(f"- {category} ({len(files)} files): {sample}{more}")

    lines.append("")
    lines.append(f"Say 'organize {location.lower()}' or run '/organize {location.lower()}' to apply this in one batch (undoable via /undo).")
    return "\n".join(lines)


def organize_folder_batch(location: str = "desktop") -> str:
    """Deterministically organize loose top-level files into category subfolders and save an undo manifest."""
    try:
        target_dir = _resolve_target_dir(location)
    except Exception as exc:
        return str(exc)

    grouped = _collect_plan(target_dir)
    if not grouped:
        return f"No loose top-level files to move in {target_dir.name}."

    moved_records: list[dict[str, str]] = []
    created_dirs: list[str] = []
    errors: list[str] = []

    for category, files in sorted(grouped.items()):
        dest_dir = target_dir / category
        if not dest_dir.exists():
            dest_dir.mkdir(parents=True, exist_ok=True)
            created_dirs.append(str(dest_dir))

        for src_file in files:
            dest_file = _unique_destination(dest_dir, src_file.name)
            try:
                shutil.move(str(src_file), str(dest_file))
                moved_records.append({"from": str(src_file), "to": str(dest_file)})
            except Exception as exc:
                errors.append(f"{src_file.name}: {exc}")

    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        json.dumps(
            {
                "timestamp": datetime.now().isoformat(),
                "location": location.lower(),
                "target_dir": str(target_dir),
                "created_dirs": created_dirs,
                "moves": moved_records,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    lines = [
        f"Organized {target_dir.name} in one batch.",
        f"Moved: {len(moved_records)} file(s) across {len(grouped)} categories.",
        "Undo log saved. Run /undo anytime to move every file back.",
    ]
    if errors:
        lines.append(f"Skipped {len(errors)} locked/error file(s):")
        lines.extend(f"- {err}" for err in errors[:5])
    return "\n".join(lines)


def undo_last_organization() -> str:
    """Restore all files moved by the most recent batch organization."""
    if not MANIFEST_PATH.is_file():
        return "No previous batch organization found to undo."

    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    moves = data.get("moves") or []
    if not moves:
        return "Last organization manifest contains no moves."

    restored = 0
    errors: list[str] = []

    for entry in reversed(moves):
        current = Path(entry["to"])
        original = Path(entry["from"])
        if not current.exists():
            errors.append(f"Missing: {current.name}")
            continue
        dest = original if not original.exists() else _unique_destination(original.parent, original.name)
        try:
            shutil.move(str(current), str(dest))
            restored += 1
        except Exception as exc:
            errors.append(f"{current.name}: {exc}")

    # Clean up empty category directories created during that run
    for dir_str in data.get("created_dirs") or []:
        d = Path(dir_str)
        if d.is_dir() and not any(d.iterdir()):
            try:
                d.rmdir()
            except OSError:
                pass

    MANIFEST_PATH.unlink(missing_ok=True)
    msg = f"Undo complete: restored {restored} file(s) back to {data.get('location', 'original folder')}."
    if errors:
        msg += f" ({len(errors)} item(s) could not be restored: " + "; ".join(errors[:3]) + ")"
    return msg
