"""Stage 4: Controlled Screen Awareness & Guarded Desktop UI Interaction for DIABLO.

Capabilities:
- Read-only screen/window telemetry (resolution, active window title, mouse coordinates)
- Gemini Vision screen reading (describe screen, read errors, locate UI elements)
- Controlled, confirmation-gated UI actions (click, type, hotkey, scroll, save screenshot)
  protected by PyAutoGUI top-left failsafe, coordinate bounds checks, and hotkey safety rules.
"""

from __future__ import annotations

import base64
import ctypes
import io
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pyautogui

# Safety: moving mouse to top-left corner (0, 0) aborts any PyAutoGUI action immediately.
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.15

BASE_DIR = Path(__file__).resolve().parents[1]
SCREENSHOTS_DIR = BASE_DIR / "logs" / "screenshots"

ALLOWED_KEYS = {
    "ctrl", "alt", "shift", "win", "tab", "enter", "esc", "escape", "space",
    "backspace", "delete", "up", "down", "left", "right", "home", "end",
    "pageup", "pagedown", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8",
    "f9", "f10", "f11", "f12",
    *{chr(c) for c in range(ord("a"), ord("z") + 1)},
    *{str(d) for d in range(10)},
}

BLOCKED_HOTKEYS = {
    ("ctrl", "alt", "delete"),
    ("win", "l"),
    ("alt", "f4"),
}


def _get_active_window_title() -> str:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "(none)"
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return "(untitled window)"
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip() or "(untitled window)"
    except Exception:
        return "(unavailable)"


def get_screen_info() -> str:
    """Read-only report of screen resolution, current mouse coordinates, and active window."""
    width, height = pyautogui.size()
    mx, my = pyautogui.position()
    title = _get_active_window_title()
    return "\n".join(
        [
            "================ SCREEN AWARENESS STATUS ================",
            f"Screen Resolution : {width} x {height}",
            f"Mouse Cursor      : ({mx}, {my})",
            f"Active Window     : {title}",
            "PyAutoGUI Failsafe: ENABLED (move mouse to top-left corner 0,0 to abort)",
            "=========================================================",
        ]
    )


def _grab_screenshot():
    from PIL import ImageGrab

    return ImageGrab.grab(all_screens=False)


def _capture_jpeg_base64(max_width: int = 1280) -> tuple[str, int, int]:
    """Capture screen in memory and return (base64_jpeg, orig_width, orig_height)."""
    img = _grab_screenshot()
    orig_w, orig_h = img.size
    if orig_w > max_width:
        scale = max_width / float(orig_w)
        img = img.resize((max_width, int(orig_h * scale)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=78)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return b64, orig_w, orig_h


def save_screenshot(filename: str = "") -> str:
    """Save a PNG screenshot cleanly into logs/screenshots/."""
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^A-Za-z0-9._-]", "_", (filename or "").strip())
    if not safe_stem:
        safe_stem = f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    elif not safe_stem.lower().endswith(".png"):
        safe_stem += ".png"

    out_path = SCREENSHOTS_DIR / Path(safe_stem).name
    img = _grab_screenshot()
    img.save(str(out_path))
    return f"Saved screenshot ({img.size[0]}x{img.size[1]}) to: {out_path}"


def open_folder(path: str) -> str:
    """Open an approved folder or highlight a specific file directly in Windows File Explorer."""
    import subprocess

    raw = (path or "").strip().strip('"')
    aliases = {
        "screenshots": SCREENSHOTS_DIR,
        "logs": BASE_DIR / "logs",
        "diablo": BASE_DIR,
        "desktop": Path.home() / "Desktop",
        "documents": Path.home() / "Documents",
        "downloads": Path.home() / "Downloads",
        "portfolio": Path.home() / "Cybersecurity-Portfolio",
    }

    target = aliases.get(raw.lower())
    if target is None:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = (BASE_DIR / raw).resolve()
        else:
            candidate = candidate.resolve()
        target = candidate

    approved_roots = [
        (Path.home() / "Desktop").resolve(),
        (Path.home() / "Documents").resolve(),
        (Path.home() / "Downloads").resolve(),
        (Path.home() / "Cybersecurity-Portfolio").resolve(),
        BASE_DIR.resolve(),
    ]
    if not any(target == root or root in target.parents for root in approved_roots):
        return f"Blocked: '{target}' is outside approved user/project folders."

    if not target.exists():
        return f"Path not found: {target}"

    if target.is_file():
        subprocess.Popen(["explorer.exe", f"/select,{target}"])
        return f"Opened File Explorer highlighting: {target}"

    subprocess.Popen(["explorer.exe", str(target)])
    return f"Opened folder in File Explorer: {target}"


def inspect_screen_with_vision(
    question: str,
    clients: dict[str, Any],
    gemini_models: list[str],
) -> str:
    """Capture the live desktop screen in memory and analyze it with Gemini Vision."""
    if "gemini" not in clients:
        return "Screen vision requires GEMINI_API_KEY in .env."

    prompt = (question or "").strip() or (
        "Describe what is currently visible on this Windows desktop screen, "
        "including the active app, any error messages, and key content in 3 concise sentences."
    )

    try:
        b64_img, orig_w, orig_h = _capture_jpeg_base64()
    except Exception as exc:
        return f"Could not capture screen: {exc}"

    candidates = list(gemini_models) if gemini_models else ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    errors: list[str] = []

    for model_name in candidates:
        try:
            resp = clients["gemini"].chat.completions.create(
                model=model_name,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            f"You are DIABLO's Screen Awareness Vision module. Screen resolution is {orig_w}x{orig_h}. "
                            "Be accurate, concise, and read any visible text/errors clearly. "
                            "Never fabricate text that is not visible in the image."
                        ),
                    },
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"},
                            },
                        ],
                    },
                ],
                max_tokens=500,
            )
            answer = (resp.choices[0].message.content or "").strip()
            if answer:
                return f"[SCREEN VISION // {orig_w}x{orig_h} // {model_name}]\n{answer}"
        except Exception as exc:
            errors.append(f"{model_name}: {type(exc).__name__}")

    return "Screen vision failed across Gemini models (" + "; ".join(errors) + ")."


def find_element_on_screen(
    target_description: str,
    clients: dict[str, Any],
    gemini_models: list[str],
) -> str:
    """Ask Gemini Vision to estimate pixel coordinates (x, y) for a visible UI element."""
    cleaned = (target_description or "").strip()
    if not cleaned:
        return "Describe which UI button, icon, or input you want to locate."

    width, height = pyautogui.size()
    vision_prompt = (
        f"Find the UI element '{cleaned}' on this {width}x{height} screen. "
        "Respond ONLY with JSON in this exact format: "
        '{"found": true, "x": 123, "y": 456, "label": "short description"} '
        'or {"found": false, "reason": "why not visible"}. '
        f"Coordinates must be integers within 0..{width - 1} for x and 0..{height - 1} for y."
    )
    raw = inspect_screen_with_vision(vision_prompt, clients, gemini_models)
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return raw
    try:
        parsed = json.loads(match.group(0))
        if not parsed.get("found"):
            return f"Could not locate '{cleaned}' on screen: {parsed.get('reason', 'not visible')}"
        x = max(0, min(width - 1, int(parsed["x"])))
        y = max(0, min(height - 1, int(parsed["y"])))
        return f"Located '{parsed.get('label', cleaned)}' at approximate pixel coordinates ({x}, {y}) on {width}x{height} screen."
    except Exception:
        return raw


def click_screen(x: int, y: int, button: str = "left", clicks: int = 1) -> str:
    """Bounds-checked mouse click on the desktop (requires user approval)."""
    width, height = pyautogui.size()
    if not isinstance(x, int) or not isinstance(y, int):
        return "Coordinates x and y must be integers."
    if not (0 <= x < width and 0 <= y < height):
        return f"Coordinates ({x}, {y}) are outside the {width}x{height} screen bounds."
    if button not in ("left", "right", "middle"):
        return "button must be 'left', 'right', or 'middle'."
    clicks = max(1, min(int(clicks), 2))

    pyautogui.click(x=x, y=y, button=button, clicks=clicks)
    return f"Clicked {button} button ({clicks}x) at ({x}, {y})."


def type_on_screen(text: str, press_enter: bool = False) -> str:
    """Type bounded text into the currently focused window (requires user approval)."""
    if not text:
        return "Text to type cannot be empty."
    if len(text) > 500:
        return "Safety limit: text length exceeds 500 characters."

    pyautogui.write(text, interval=0.02)
    if press_enter:
        pyautogui.press("enter")
    return f"Typed {len(text)} character(s) into active window ({_get_active_window_title()})."


def press_hotkey(keys: str) -> str:
    """Press a safe validated keyboard shortcut like 'ctrl+c' or 'alt+tab' (requires approval)."""
    parts = [k.strip().lower() for k in re.split(r"[+\s,]+", keys or "") if k.strip()]
    if not parts or len(parts) > 3:
        return "Provide 1 to 3 keys separated by '+' (e.g. 'ctrl+c', 'alt+tab', 'win+d')."

    invalid = [k for k in parts if k not in ALLOWED_KEYS]
    if invalid:
        return f"Unsupported key name(s): {', '.join(invalid)}"

    if tuple(parts) in BLOCKED_HOTKEYS:
        return f"Safety block: hotkey '{'+'.join(parts)}' is blocked to prevent accidental app closure or system lockout."

    if len(parts) == 1:
        pyautogui.press(parts[0])
    else:
        pyautogui.hotkey(*parts)
    return f"Pressed hotkey: {'+'.join(parts)}"


def scroll_screen(clicks: int) -> str:
    """Scroll the active window vertically (+ up, - down; clamped to -10..10)."""
    if not isinstance(clicks, int) or clicks == 0:
        return "clicks must be a non-zero integer (+ to scroll up, - to scroll down)."
    clamped = max(-10, min(10, clicks))
    pyautogui.scroll(clamped * 120)
    direction = "up" if clamped > 0 else "down"
    return f"Scrolled {direction} by {abs(clamped)} step(s)."
