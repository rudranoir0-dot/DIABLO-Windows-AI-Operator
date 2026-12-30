"""Standalone Desktop App Launcher for DIABLO AI.

Starts the local FastAPI UI backend on 127.0.0.1:8765 and opens Diablo AI
in a clean standalone Edge/Chrome --app window (no browser tabs or address bar).
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}"


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


def _open_standalone_window(url: str) -> None:
    """Open URL as a native-looking desktop app window sized for 1366x768+ screens."""
    fresh_url = f"{url}/?v={int(time.time())}"
    browser_candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        shutil.which("msedge") or "",
        shutil.which("chrome") or "",
    ]
    for candidate in browser_candidates:
        if candidate and Path(candidate).is_file():
            try:
                subprocess.Popen(
                    [
                        candidate,
                        f"--app={fresh_url}",
                        "--window-size=1200,690",
                        "--new-window",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                continue
    webbrowser.open(fresh_url)


def main() -> None:
    # If DIABLO UI server is already running, just open a fresh window to it.
    if _port_open(HOST, PORT):
        _open_standalone_window(URL)
        return

    def _wait_and_launch() -> None:
        for _ in range(40):
            if _port_open(HOST, PORT):
                _open_standalone_window(URL)
                return
            time.sleep(0.2)

    threading.Thread(target=_wait_and_launch, daemon=True).start()
    print(f"DIABLO AI Desktop Interface running at {URL} (close this window to stop)")
    uvicorn.run("ui_server:app", host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
