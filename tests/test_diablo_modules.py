"""Offline unit tests for DIABLO's safety-critical modules."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from modules import architect, disk_manager, folder_organizer, memory, screen_awareness, security_toolkit, voice


def test_disk_manager_rejects_invalid_and_protected_drives(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_topology = [
        {
            "Number": 0,
            "FriendlyName": "FakeOS",
            "PartitionStyle": "GPT",
            "Size": 100 * 1024**3,
            "AllocatedSize": 100 * 1024**3,
            "LargestFree": 0,
            "Partitions": [
                {
                    "PartitionNumber": 1,
                    "DriveLetter": "C",
                    "Offset": 0,
                    "Size": 100 * 1024**3,
                    "Type": "Basic",
                    "IsBoot": True,
                    "IsSystem": True,
                    "FileSystem": "NTFS",
                    "FileSystemLabel": "OS",
                    "SizeRemaining": 20 * 1024**3,
                }
            ],
        },
        {
            "Number": 1,
            "FriendlyName": "FakeData",
            "PartitionStyle": "GPT",
            "Size": 600 * 1024**3,
            "AllocatedSize": 600 * 1024**3,
            "LargestFree": 0,
            "Partitions": [
                {
                    "PartitionNumber": 1,
                    "DriveLetter": "D",
                    "Offset": 0,
                    "Size": 200 * 1024**3,
                    "Type": "Basic",
                    "IsBoot": False,
                    "IsSystem": False,
                    "FileSystem": "NTFS",
                    "FileSystemLabel": "Data1",
                    "SizeRemaining": 150 * 1024**3,
                },
                {
                    "PartitionNumber": 2,
                    "DriveLetter": "E",
                    "Offset": 200 * 1024**3,
                    "Size": 200 * 1024**3,
                    "Type": "Basic",
                    "IsBoot": False,
                    "IsSystem": False,
                    "FileSystem": "NTFS",
                    "FileSystemLabel": "Data2",
                    "SizeRemaining": 200 * 1024**3,
                },
                {
                    "PartitionNumber": 3,
                    "DriveLetter": "F",
                    "Offset": 400 * 1024**3,
                    "Size": 200 * 1024**3,
                    "Type": "Basic",
                    "IsBoot": False,
                    "IsSystem": False,
                    "FileSystem": "NTFS",
                    "FileSystemLabel": "Data3",
                    "SizeRemaining": 200 * 1024**3,
                },
            ],
        },
    ]
    monkeypatch.setattr(disk_manager, "_query_disk_topology", lambda: fake_topology)
    monkeypatch.setattr(disk_manager, "_inspect_drive_contents", lambda _d: {"accessible": True, "item_count": 0, "sample_items": []})

    # Never allow deleting C:
    os_block = disk_manager.plan_volume_merge("D", "C")
    assert "cannot be deleted or merged" in os_block.lower()

    # Non-adjacent D and F must be blocked because E sits between them
    non_adj = disk_manager.plan_volume_merge("D", "F")
    assert "not immediately to the right" in non_adj.lower()

    # Adjacent D and E succeeds preflight
    ok_plan = disk_manager.plan_volume_merge("D", "E")
    assert "MERGE PREFLIGHT PLAN: D: + E:" in ok_plan
    assert "Verified" in ok_plan


def test_batch_folder_organizer_and_undo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_desktop = tmp_path / "Desktop"
    fake_desktop.mkdir()
    (fake_desktop / "report.pdf").write_text("pdf", encoding="utf-8")
    (fake_desktop / "budget.xlsx").write_text("xlsx", encoding="utf-8")
    (fake_desktop / "photo.png").write_text("png", encoding="utf-8")
    (fake_desktop / "~$temp.docx").write_text("lock", encoding="utf-8")
    sub = fake_desktop / "ExistingFolder"
    sub.mkdir()
    (sub / "stay.txt").write_text("keep", encoding="utf-8")

    monkeypatch.setitem(folder_organizer.APPROVED_LOCATIONS, "desktop", fake_desktop)
    monkeypatch.setattr(folder_organizer, "MANIFEST_PATH", tmp_path / "manifest.json")

    preview = folder_organizer.preview_folder_organization("desktop")
    assert "Loose top-level files to organize: 3" in preview

    result = folder_organizer.organize_folder_batch("desktop")
    assert "Moved: 3 file(s)" in result
    assert (fake_desktop / "Documents" / "report.pdf").is_file()
    assert (fake_desktop / "Spreadsheets" / "budget.xlsx").is_file()
    assert (fake_desktop / "Images" / "photo.png").is_file()
    # Temp lock file and existing subfolder must remain untouched
    assert (fake_desktop / "~$temp.docx").is_file()
    assert (sub / "stay.txt").is_file()

    undo_res = folder_organizer.undo_last_organization()
    assert "restored 3 file(s)" in undo_res
    assert (fake_desktop / "report.pdf").is_file()
    assert (fake_desktop / "budget.xlsx").is_file()
    assert (fake_desktop / "photo.png").is_file()
    assert not (fake_desktop / "Documents").exists()


def test_security_toolkit_hash_local_file(tmp_path: Path) -> None:
    sample = tmp_path / "artifact.bin"
    payload = b"diablo-defensive-test-payload"
    sample.write_bytes(payload)
    expected_sha256 = hashlib.sha256(payload).hexdigest()

    report = security_toolkit.hash_local_file(str(sample))
    assert expected_sha256 in report
    assert "virustotal.com/gui/file/" in report

    missing = security_toolkit.hash_local_file(str(tmp_path / "missing.bin"))
    assert "File not found" in missing


def test_persistent_memory_crud(tmp_path: Path) -> None:
    mem_file = tmp_path / "memory.json"
    assert "Remembered:" in memory.remember_note("Use D drive for new projects", memory_path=mem_file)
    assert "Already remembered:" in memory.remember_note("Use D drive for new projects", memory_path=mem_file)
    assert "Use D drive for new projects" in memory.recall_memory(memory_path=mem_file)
    assert "REMEMBERED USER PREFERENCES" in memory.get_memory_prompt_block(memory_path=mem_file)
    assert "Forgot:" in memory.forget_note("1", memory_path=mem_file)
    assert "No saved memory notes" in memory.recall_memory(memory_path=mem_file)


def test_voice_presets_and_speech_cleaner() -> None:
    assert "HIGH" in voice.set_barge_in_sensitivity("high")
    assert "Use:" in voice.set_barge_in_sensitivity("invalid")
    assert "andrew" in voice.set_voice_profile("andrew")
    assert "Unknown voice" in voice.set_voice_profile("nonexistent")

    cleaned = voice._clean_for_speech("==== Header ==== Check https://example.com/a/b/c now!", max_chars=80)
    assert "====" not in cleaned
    assert "a link" in cleaned


def test_architect_security_guardrails_and_antigravity_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "demo_repo"
    repo.mkdir()
    (repo / "main.py").write_text("print('hello diablo')\n", encoding="utf-8")
    (repo / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")

    monkeypatch.setitem(architect.APPROVED_PROJECTS, "demo", repo)

    # Reading normal source works
    code = architect.inspect_project_code("demo", "main.py")
    assert "hello diablo" in code

    # Path traversal is blocked
    traversal = architect.inspect_project_code("demo", "..\\..\\Windows\\System32\\drivers\\etc\\hosts")
    assert "Path traversal blocked" in traversal

    # Reading secret .env is blocked
    env_block = architect.inspect_project_code("demo", ".env")
    assert "Blocked: reading secret .env" in env_block

    # Missing agy CLI degrades gracefully without crashing
    monkeypatch.setattr(architect, "_find_agy_binary", lambda: None)
    fb = architect.delegate_to_antigravity("build project 06", project="demo")
    assert "not installed on PATH" in fb


def test_screen_awareness_guardrails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(screen_awareness.pyautogui, "size", lambda: (1920, 1080))
    monkeypatch.setattr(screen_awareness.pyautogui, "position", lambda: (400, 300))

    info = screen_awareness.get_screen_info()
    assert "1920 x 1080" in info
    assert "FAILSAFE" in info.upper()

    # Out-of-bounds click rejected before calling PyAutoGUI
    oob = screen_awareness.click_screen(5000, 100)
    assert "outside" in oob.lower()

    # Dangerous hotkeys blocked
    blocked = screen_awareness.press_hotkey("alt+f4")
    assert "Safety block" in blocked
    blocked_cad = screen_awareness.press_hotkey("ctrl+alt+delete")
    assert "Safety block" in blocked_cad

    # Oversized text blocked
    too_long = screen_awareness.type_on_screen("a" * 501)
    assert "Safety limit" in too_long


def test_desktop_ui_server_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    import ui_server

    monkeypatch.setattr(ui_server, "CHATS_PATH", tmp_path / "ui_chats.json")
    ui_server.CHATS.clear()
    client = TestClient(ui_server.app)

    idx = client.get("/")
    assert idx.status_code == 200
    assert "DIABLO" in idx.text

    tel = client.get("/api/telemetry")
    assert tel.status_code == 200
    body = tel.json()
    assert body["status"] == "ok"
    assert 0 <= body["cpu_percent"] <= 100
    assert 0 <= body["ram_percent"] <= 100
    assert isinstance(body.get("history"), list) and len(body["history"]) >= 1

    # Gated slash command returns interactive approval card instead of executing blindly
    chat_res = client.post("/api/chat", json={"message": "/screenshot", "mode": "diablo", "speak": False})
    assert chat_res.status_code == 200
    pending = chat_res.json()["pending_approval"]
    assert pending is not None
    assert pending["tool_name"] == "save_screenshot"

    # Denying cancels cleanly
    deny_res = client.post("/api/approve", json={"approval_id": pending["id"], "approved": False})
    assert deny_res.status_code == 200
    assert "cancelled" in deny_res.json()["reply"].lower()

    # Screenshot path traversal blocked
    trav = client.get("/api/screenshots/..%2Fagent.py")
    assert trav.status_code == 404

    # Files browser endpoint works and blocks unsupported locations
    files_res = client.get("/api/files?location=desktop")
    assert files_res.status_code == 200
    assert "items" in files_res.json()
    bad_loc = client.get("/api/files?location=system32")
    assert bad_loc.status_code == 400

    # Inline telemetry widget attached on /system slash command
    sys_res = client.post("/api/chat", json={"message": "/system", "mode": "diablo", "speak": False})
    assert sys_res.status_code == 200
    atts = sys_res.json().get("attachments") or []
    assert any(a["type"] == "telemetry" for a in atts)

    # Voice cancel endpoint & speech stop state reset cleanly
    cancel_res = client.post("/api/voice/cancel")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["recording"] is False
    assert cancel_res.json()["done"] is True

    ui_server._is_speaking = True
    stop_res = client.post("/api/voice/stop")
    assert stop_res.status_code == 200
    assert ui_server._is_speaking is False

    # Operational views endpoints return real structured payloads
    sys_det = client.get("/api/system/details")
    assert sys_det.status_code == 200
    assert "processes" in sys_det.json() and "drives" in sys_det.json()

    apps_res = client.get("/api/apps")
    assert apps_res.status_code == 200
    assert "running" in apps_res.json() and "installed" in apps_res.json()

    scr_res = client.get("/api/screen/info")
    assert scr_res.status_code == 200
    assert "info" in scr_res.json()


def test_close_app_never_closes_windows_shell_host(monkeypatch: pytest.MonkeyPatch) -> None:
    import tools

    fake_windows = [
        {"hwnd": 101, "pid": 4000, "title": "Program Manager", "class_name": "Progman"},
        {"hwnd": 102, "pid": 4000, "title": "Downloads", "class_name": "CabinetWClass"},
    ]
    posted: list[int] = []

    class FakeProc:
        def __init__(self, _pid: int) -> None:
            pass

        def name(self) -> str:
            return "explorer.exe"

    class FakeUser32:
        def PostMessageW(self, hwnd: int, _msg: int, _w: int, _l: int) -> int:
            posted.append(hwnd)
            return 1

    monkeypatch.setattr(tools, "get_visible_windows", lambda: fake_windows)
    monkeypatch.setattr(tools.psutil, "Process", FakeProc)
    monkeypatch.setattr(tools.ctypes.windll, "user32", FakeUser32())

    msg = tools.close_app("explorer")
    assert "Closed 1 File Explorer" in msg
    assert posted == [102]


def test_security_hardening_csp_origin_host_audit_and_secret_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    import ui_server

    monkeypatch.setattr(ui_server, "AUDIT_LOG_PATH", tmp_path / "audit.jsonl")
    client = TestClient(ui_server.app)

    # Strict CSP and response timing headers present
    r = client.get("/")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers.get("content-security-policy", "")
    assert "x-response-time-ms" in r.headers

    # Cross-origin CSRF mutation blocked
    csrf = client.post(
        "/api/memory",
        json={"note": "evil injection"},
        headers={"Origin": "https://evil.example"},
    )
    assert csrf.status_code == 403

    # Untrusted Host (DNS rebinding) blocked
    rebind = client.get("/api/telemetry", headers={"Host": "evil.attacker.com:8765"})
    assert rebind.status_code == 403

    # Secret .env hashing blocked
    fake_env = tmp_path / ".env"
    fake_env.write_text("GEMINI_API_KEY=AIzaSyTestSecretKey123456789012345\n", encoding="utf-8")
    blocked = security_toolkit.hash_local_file(str(fake_env))
    assert "Blocked:" in blocked

    # Audit log captures blocked security events
    audit = client.get("/api/audit-log")
    assert audit.status_code == 200
    events = [e["event"] for e in audit.json()["entries"]]
    assert "ORIGIN_BLOCKED" in events
    assert "HOST_BLOCKED" in events


def test_approval_resilience_and_file_intelligence_breadcrumbs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    import ui_server

    monkeypatch.setattr(ui_server, "CHATS_PATH", tmp_path / "chats.json")
    monkeypatch.setattr(ui_server, "AUDIT_LOG_PATH", tmp_path / "audit.jsonl")
    fake_desktop = tmp_path / "Desktop"
    sub = fake_desktop / "SubFolder"
    sub.mkdir(parents=True)
    sample = sub / "notes.txt"
    sample.write_text("hello diablo preview", encoding="utf-8")
    monkeypatch.setitem(ui_server._FILE_ROOTS, "desktop", fake_desktop)

    client = TestClient(ui_server.app)

    # Breadcrumbs, sorting, and subfolder browsing
    sub_res = client.get("/api/files?location=desktop&subpath=SubFolder&sort=size")
    assert sub_res.status_code == 200
    body = sub_res.json()
    assert len(body["breadcrumbs"]) == 2
    assert body["items"][0]["name"] == "notes.txt"

    # Path traversal rejected
    trav = client.get("/api/files?location=desktop&subpath=../../Windows")
    assert trav.status_code == 403

    # File preview returns text snippet cleanly
    prev = client.get(f"/api/files/preview?path={sample}")
    assert prev.status_code == 200
    assert prev.json()["preview_type"] == "text"
    assert "hello diablo preview" in prev.json()["text_snippet"]

    # Organize request includes preview & approval error returns clean JSON (never 500 plain text)
    org = client.post("/api/files/organize-request", json={"name": "desktop"})
    assert org.status_code == 200
    pending = org.json()["pending_approval"]
    assert "preview" in pending

    # Expired approval returns clean JSON 404
    missing = client.post("/api/approve", json={"approval_id": "nonexistent", "approved": True})
    assert missing.status_code == 404
    assert "detail" in missing.json()

    # Approval execution gracefully returns tool output even if follow-up LLM fails
    ui_server.PENDING_APPROVALS["test123"] = {
        "chat_id": "c1",
        "mode": "diablo",
        "speak": False,
        "tool_call_id": "call_1",
        "tool_name": "save_screenshot",
        "arguments": {},
        "label": "Save desktop screenshot",
        "typed_phrase": None,
        "direct_slash": False,
    }
    monkeypatch.setattr(ui_server, "_execute_direct_tool", lambda _n, _a: "Saved screenshot OK")
    monkeypatch.setattr(ui_server, "_run_agent_steps", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("LLM rate limit")))
    res = client.post("/api/approve", json={"approval_id": "test123", "approved": True})
    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert "Saved screenshot OK" in res.json()["reply"]







