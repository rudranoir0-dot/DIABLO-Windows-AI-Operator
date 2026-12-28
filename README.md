# DIABLO — Windows AI Operator

<div align="center">

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Windows-11-0078D6?style=for-the-badge&logo=windows11&logoColor=white)
![AI Core](https://img.shields.io/badge/AI_Core-Groq_%2B_Gemini-9D7BFF?style=for-the-badge)
![Voice](https://img.shields.io/badge/Voice-Whisper_v3_Turbo_%2B_TTS-4DE8F4?style=for-the-badge)
![Safety](https://img.shields.io/badge/Execution-Human--in--the--Loop-5CE6B0?style=for-the-badge)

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

### 1. Hands-Free Voice Interface (`modules/voice.py`)
- **Speech-to-Text (STT):** Captures live microphone audio via `sounddevice` with automatic silence detection and transcribes via **Groq `whisper-large-v3-turbo`**.
- **Text-to-Speech (TTS):** Speaks concise summaries aloud using Windows' native offline `System.Speech.Synthesis` engine (no external TTS keys required).
- Supports continuous hands-free mode (`/voice`), single voice commands (`/listen` / `/v`), and toggleable spoken replies (`/speak on` / `/speak off`).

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

### 4. System Monitor & Application Control (`tools.py`, `modules/applications.py`)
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
├── agent.py                          # Main REPL, voice loop, model failover & approval gate
├── tools.py                          # Unified tool dispatcher
├── modules/
│   ├── applications.py               # Start Menu discovery & app control
│   ├── disk_manager.py               # Guarded Windows partition layout, resize & merge
│   ├── document_intelligence.py      # Bounded extraction & 3-layer document search
│   ├── duplicate_organizer.py        # SHA-256 batch duplicate quarantine
│   ├── file_intelligence.py          # Storage audits, large/old file & type reports
│   ├── file_manager.py               # Restricted Desktop/Documents/Downloads file ops
│   ├── folder_organizer.py           # Deterministic batch organizer + undo manifest
│   └── voice.py                      # Mic capture, Groq Whisper STT & Windows TTS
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

.\venv\Scripts\python.exe agent.py
```

*(Note: Read-only commands and file operations work in a standard terminal. Open PowerShell as **Administrator** only when executing disk shrink/extend/merge actions.)*

---

## Command Reference

| Category | Command | Description |
|---|---|---|
| **Voice** | `/voice` | Toggle hands-free Voice Mode (speak & hear replies) |
| **Voice** | `/listen` or `/v` | Speak a single voice command |
| **Voice** | `/speak on` / `/speak off` | Toggle offline Windows TTS replies |
| **Voice** | `/voicestatus` | Check microphone, `sounddevice`, Whisper & TTS status |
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
- [x] **Stage 2.5 — Voice Interface & Guarded Disk Manager:** Groq Whisper STT, Windows TTS, and safety-gated partition management
- [ ] **Stage 3 — Multi-Step Workflow Engine:** Composable task pipelines with checkpointing
- [ ] **Stage 4 — Screen Awareness:** Controlled desktop UI inspection and interaction
- [ ] **Stage 5 — Defensive Cybersecurity Toolkit:** Local security posture & log diagnostics
