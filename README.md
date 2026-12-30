# DIABLO — Windows AI Operator

<div align="center">

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Windows-11-0078D6?style=for-the-badge&logo=windows11&logoColor=white)
![AI Core](https://img.shields.io/badge/AI_Core-Groq_%2B_Gemini-9D7BFF?style=for-the-badge)
![Voice](https://img.shields.io/badge/Voice-Whisper_v3_%2B_Neural_TTS-4DE8F4?style=for-the-badge)
![Security](https://img.shields.io/badge/Stage_5-Defensive_Security_Toolkit-E6C27A?style=for-the-badge)
![Tests](https://img.shields.io/badge/Tests-Pytest_Verified-5CE6B0?style=for-the-badge)

**A safety-first, voice-capable Python AI desktop operator for Windows system telemetry, smart file intelligence, deterministic batch organization, and guarded disk management.**

</div>

---

## Architecture

```mermaid
flowchart LR
    U[Voice Mic or CLI Prompt] --> V[Voice Layer: sounddevice + Groq Whisper v3 Turbo]
    U --> C[Direct Fast-Path Slash Commands]
    V --> A[DIABLO Agent Loop: Groq Pool + Gemini Fallback + 429 Backoff + Loop Guard]
    C --> T[Tool Dispatcher & Safety Gate]
    A --> T
    T --> G{Confirmation / Typed Phrase Gate}
    G --> M1[System & Network Monitor]
    G --> M2[Smart File & 3-Layer Document Search]
    G --> M3[Batch Folder Organizer + 1-Click Undo]
    G --> M4[Guarded Disk & Volume Manager]
    G --> M5[Application Manager]
    M1 & M2 & M3 & M4 & M5 --> O[Terminal Output + Optional Windows Native TTS]
```

---

## Key Capabilities

### Desktop App Interface (`launch_ui.py`, `ui_server.py`, `ui/`)
- **Standalone 3-Panel Dark Window:** Pure obsidian-black & royal-violet interface launching in a clean borderless desktop app window (`diablo.bat` or Desktop shortcut; pass `diablo.bat --cli` for classic terminal mode).
- **Live Telemetry Rings:** Auto-refreshing CPU, RAM, and Storage circular gauges (`psutil`).
- **Interactive Controls:** 5 AI Modes (`Diablo AI`, `Security Mode`, `Coding Mode`, `Creative Mode`, `God Mode`), 3×3 Quick Action tiles, inline screenshot preview cards with `Open Folder`, real-time interactive Approve/Deny permission cards, persistent local chat history, and built-in Voice Mic + Neural TTS toggle.

### 1. Hands-Free Neural Voice Interface with Barge-In (`modules/voice.py`)
- **Speech-to-Text (STT):** Captures live microphone audio via `sounddevice` with automatic silence detection and transcribes via **Groq `whisper-large-v3-turbo`**.
- **Lifelike Neural TTS + Instant Barge-In:** Uses free **Microsoft Edge Neural TTS (`edge-tts`)** (`andrew`, `guy`, `aria`, `sonia`, `ryan`) played natively via Windows `winmm` with automatic offline fallback to Windows SAPI. Start speaking (or tap `Space`) mid-sentence to cut DIABLO off instantly — a 0.6s rolling pre-buffer captures your opening words seamlessly just like Gemini Live.
- Supports `/voice`, `/listen` (`/v`), `/voicepick <name>`, `/bargein high|medium|low`, and `/speak on|off`.

### 2. Stage 5 — Defensive Cybersecurity Toolkit (`modules/security_toolkit.py`)
- **Host Security Posture (`/secposture`):** Audits Microsoft Defender real-time/tamper protection & signature age, Windows Firewall profiles (Domain/Private/Public), and UAC status.
- **Listening Ports & Processes (`/ports`):** Maps every active listening TCP/UDP socket to its PID, process name, and exposure scope (`0.0.0.0`/`::` vs `LOCAL`).
- **Startup Persistence Audit (`/startup`):** Inspects `HKCU`/`HKLM` Run registry keys and Startup folders for unauthorized persistence entries.
- **File Hash & Triage (`/hash <path>`):** Computes MD5, SHA-1, and SHA-256 digests locally with a direct VirusTotal lookup URL.

### 3. Stage 3 — Multi-Step Workflows & Persistent Memory (`modules/workflows.py`, `modules/memory.py`)
- **Morning Brief (`/brief`):** Chains System Health + Disk Layout + Security Posture + Top Listening Ports and saves a timestamped Markdown report in `logs/`.
- **Defensive Security Audit (`/secaudit`):** Chains Security Posture + Listening Ports + Startup Persistence Audit and exports a Markdown snapshot.
- **Persistent Memory (`/remember`, `/memory`, `/forget`):** Saves user preferences locally in `logs/memory.json` (git-ignored) and injects them into DIABLO's system prompt across restarts.

### 2. Guarded Windows Disk & Volume Manager (`modules/disk_manager.py`)
- **Read-Only Partition Forensics (`/disks`):** Inspects every physical disk, GPT/MBR partition, offset, unallocated gap, drive letter, free space, and Administrator elevation status.
- **Volume Merge Preflight (`plan_volume_merge`):** Verifies same-disk left-to-right adjacency and warns if the target volume still holds files before any change is allowed.
- **Hard Safety Guardrails:**
  - Permanently blocks deleting/merging the Windows OS (`C:`), Boot, System, EFI, or Recovery partitions.
  - Refuses to merge non-empty drives by default until data is backed up or explicitly confirmed.
  - Requires Administrator elevation plus an exact **typed confirmation phrase** (e.g. `MERGE D+E`) — never just `y/n`.
  - Bounds-checks `shrink_volume` and `extend_volume` against `Get-PartitionSupportedSize`.

### 3. Deterministic Batch Folder Organizer + 1-Click Undo (`modules/folder_organizer.py`)
- **Zero-Hallucination Classification:** Groups loose top-level files in `Desktop`, `Documents`, or `Downloads` by real file extension (`Documents`, `Spreadsheets`, `Presentations`, `Images`, `Media`, `Archives`, `Shortcuts`, `Code`, `Installers`) in a single Python pass — avoiding slow, error-prone LLM per-file loops.
- **Non-Destructive:** Leaves existing subfolders and Office temp lock files (`~$*`) untouched and never overwrites files.
- **1-Click Undo (`/undo`):** Writes a move manifest (`logs/last_organize_manifest.json`) so every moved file can be restored back to its original path anytime.

### 4. Stage 4 — Screen Awareness & Guarded UI Interaction (`modules/screen_awareness.py`)
- **Live Gemini Vision (`/see [question]`):** Captures your desktop in memory (zero temp clutter) and uses `gemini-3.5-flash-lite` to describe open apps, read error messages, or locate UI elements (`find_on_screen`).
- **Screen Telemetry (`/screen`):** Reports screen resolution, active foreground window title, and mouse cursor coordinates.
- **Controlled UI Actions (Human-Approved + Failsafe):** `click_screen`, `type_on_screen`, `press_hotkey`, `scroll_screen`, and `save_screenshot` — every action requires explicit `y/n` approval, checks screen bounds, blocks dangerous hotkeys (`alt+f4`, `ctrl+alt+delete`, `win+l`), and keeps PyAutoGUI's top-left corner abort failsafe active.

### 5. Architect / Dev Co-Pilot & Optional Antigravity CLI Bridge (`modules/architect.py`)
- **Project-Aware Dev Tools (`/projects`, `/test <project>`):** Inspects Git branch/status across your local repos (`diablo`, `Cybersecurity-Portfolio`, `rudranoir0-dot`), reads/searches source code with path-traversal and `.env` protection, and executes project `pytest` suites.
- **Two-Agent Consultation (`/architect <question>`):** Escalates deep debugging, architecture, or cybersecurity design questions to DIABLO's dedicated Senior Architect persona (prefers Gemini, falls back to Groq).
- **Official Antigravity CLI Bridge (`/antigravity <task>`):** Auto-detects `agy` on PATH and delegates tasks with user confirmation when installed (degrades gracefully to the built-in Architect Brain otherwise).

### 5. System Monitor & Application Control (`tools.py`, `modules/applications.py`)
- Live CPU, RAM, OS, uptime, battery, top memory processes, drive capacity, and network adapter telemetry (`/system`, `/processes`, `/storage`, `/network`).
- Start Menu application discovery, launching, running-window inspection, graceful closing, and timed app launch (`open calculator for 5 seconds`).

### 5. Smart File Intelligence & 3-Layer Document Search (`modules/file_intelligence.py`, `modules/document_intelligence.py`, `modules/duplicate_organizer.py`)
- Folder audits, file-type breakdowns, large-file discovery, old-file reports, and SHA-256 duplicate scanning + one-batch quarantine (`organize_duplicates`).
- **3-Layer Document Search:** Searches PDFs, DOCX, XLSX, CSV, TXT, MD, and source files across filename, PDF metadata title, and extracted text content.

### 6. Resilient Multi-Model Agent Core (`agent.py`)
- **Groq Model Pool + Automatic Gemini Fallback:** Discovers available Groq models at startup, retries transient HTTP `429` TPM rate limits with smart backoff, and fails over cleanly to Gemini when needed.
- **Loop & Formatting Protections:** Safe turn-boundary history windowing, duplicate tool-call loop breaker, and Unicode hyphen normalization (`‑` → `-`).

---

## Project Structure

```text
DIABLO-Windows-AI-Operator/
├── agent.py                          # Classic CLI REPL, voice barge-in & approval gate
├── ui_server.py                      # FastAPI desktop UI backend + live telemetry & approvals
├── launch_ui.py                      # Standalone desktop app window launcher (Edge/Chrome --app)
├── ui/                               # 3-panel obsidian-black & royal-violet frontend (HTML/CSS/JS)
├── tools.py                          # Unified tool dispatcher
├── modules/
│   ├── applications.py               # Start Menu discovery & app control
│   ├── architect.py                  # Dev Co-Pilot, pytest runner, Architect Brain & agy bridge
│   ├── disk_manager.py               # Guarded Windows partition layout, resize & merge
│   ├── document_intelligence.py      # Bounded extraction & 3-layer document search
│   ├── duplicate_organizer.py        # SHA-256 batch duplicate quarantine
│   ├── file_intelligence.py          # Storage audits, large/old file & type reports
│   ├── file_manager.py               # Restricted Desktop/Documents/Downloads file ops
│   ├── folder_organizer.py           # Deterministic batch organizer + undo manifest
│   ├── memory.py                     # Local persistent user preference memory
│   ├── screen_awareness.py           # Gemini Vision screen reading & guarded UI controls
│   ├── security_toolkit.py           # Defender/Firewall/UAC, ports, startup & file hashing
│   ├── voice.py                      # Neural edge-tts, 1ms winmm barge-in & Groq Whisper STT
│   └── workflows.py                  # Multi-step Morning Brief & Security Audit workflows
├── tests/
│   └── test_diablo_modules.py        # Offline pytest suite for guardrails & core modules
├── diablo.bat                        # Double-click / CLI Windows launcher
├── pytest.ini
├── requirements.txt
├── .env.example
├── .gitignore
├── PROJECT_HISTORY.md
└── README.md
```

---

## Quick Start

Requires **Windows 11** and **Python 3.11+** (tested on Python 3.13).

```powershell
git clone https://github.com/rudranoir0-dot/DIABLO-Windows-AI-Operator.git
cd DIABLO-Windows-AI-Operator

python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt

Copy-Item .env.example .env
# Add your GROQ_API_KEY and/or GEMINI_API_KEY in .env (never commit .env!)

# Launch the 3-panel Desktop App Window (or double-click diablo.bat):
.\diablo.bat

# Or run classic terminal CLI mode:
.\diablo.bat --cli
```

*(Note: Read-only commands and file operations work in a standard terminal. Open PowerShell as **Administrator** only when executing disk shrink/extend/merge actions.)*

---

## Command Reference

| Category | Command | Description |
|---|---|---|
| **Voice** | `/voice` · `/listen` · `/voicepick andrew` | Hands-free voice, single capture & neural voice switcher |
| **Voice** | `/bargein high\|medium\|low` · `/speak on\|off` | Tune interrupt sensitivity & spoken replies |
| **Vision & UI** | `/screen` · `/see [question]` · `/screenshot` | Window telemetry, live Gemini Vision & saved PNG captures |
| **Dev Co-Pilot** | `/projects` · `/test diablo` | Inspect local Git repos & run project `pytest` suites |
| **Dev Co-Pilot** | `/architect <q>` · `/antigravity <q>` | Consult Senior Architect brain or delegate to `agy` CLI |
| **Security** | `/secposture` · `/ports` · `/startup` · `/hash <file>` | Defender/Firewall/UAC, open ports/PIDs, startup keys & SHA-256 |
| **Workflows** | `/brief` · `/secaudit` | Multi-step Morning Brief & Security Audit (saves Markdown reports) |
| **Memory** | `/remember <note>` · `/memory` · `/forget <id>` | Persist user preferences locally across restarts |
| **Disks** | `/disks` or `/partitions` | Inspect physical disks, partitions, gaps & Admin status |
| **Disks** | `plan merging D and E` | Read-only merge preflight + data safety check |
| **Organizer** | `/preview desktop` | Dry-run preview of loose top-level file grouping |
| **Organizer** | `/organize desktop` | Organize loose files in 1 batch (with confirmation) |
| **Organizer** | `/undo` | Restore all files from the last batch organization |
| **Monitor** | `/system` · `/processes` · `/storage` · `/network` | Live Windows hardware & network telemetry |
| **Files** | `/files desktop` · `/audit all` · `/filetypes all` | Folder listings & file audits |
| **Files** | `/largefiles all 50` · `/oldfiles all 30` · `/duplicates all` | Large, aged, and SHA-256 duplicate file scans |
| **Docs** | `/searchcontent cybersecurity all .pdf` | 3-layer document search across PDFs/Office/code |
| **Docs** | `/readfile "C:\path\to\file.pdf"` | Bounded text extraction from a local document |
| **Engine** | `/status` · `/models` · `/switch groq` · `/switch gemini` · `/switch auto` | Inspect or switch AI providers |

---

## Safety & Design Guardrails

- **Human-in-the-Loop Approvals:** Every state-changing tool (`create_folder`, `create_file`, `move_file`, `copy_file`, `rename_file`, `close_app`, `organize_folder_batch`, `undo_last_organization`, `shrink_volume`, `extend_volume`) requires explicit user approval.
- **Typed Confirmation for Destructive Partition Ops:** `merge_adjacent_volumes` requires typing `MERGE <KEEP>+<REMOVE>` verbatim and refuses to touch OS/Boot/System/Recovery drives.
- **Restricted File Scope:** File tools only operate inside approved user directories (`Desktop`, `Documents`, `Downloads`) and never overwrite existing files.
- **Local-First Secrets:** `.env` and local logs are git-ignored so API keys never leave your machine.

---

## Roadmap

- [x] **Stage 1 — System Monitor:** Live CPU, RAM, process, storage, and network telemetry
- [x] **Stage 2 — Smart File & Document Intelligence:** Audits, duplicates, 3-layer search, and deterministic batch organizer with undo
- [x] **Stage 2.5 — Neural Voice Interface & Guarded Disk Manager:** Free `edge-tts` + instant barge-in, Groq Whisper STT, and safety-gated partition management
- [x] **Stage 3 — Multi-Step Workflows & Persistent Memory:** `/brief` & `/secaudit` automated Markdown reports + local preference memory
- [x] **Stage 4 — Screen Awareness:** Live Gemini Vision screen reading, UI element locator, and approval-gated click/type/hotkey/scroll controls
- [x] **Stage 5 — Defensive Cybersecurity Toolkit:** Defender/Firewall/UAC posture, listening ports/PIDs, startup persistence audit & file hashing

---

## Testing

```powershell
.\venv\Scripts\python.exe -m pytest -v
```
