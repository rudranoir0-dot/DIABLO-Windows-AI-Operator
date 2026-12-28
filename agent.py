import os
import json
import re
import time
from dotenv import load_dotenv
from openai import OpenAI
from tools import run_tool
from modules.voice import (
    check_voice_status,
    listen_and_transcribe,
    set_barge_in_sensitivity,
    set_voice_profile,
    speak_text,
)
from modules.memory import get_memory_prompt_block
from modules.architect import ask_architect
from modules.screen_awareness import (
    find_element_on_screen,
    inspect_screen_with_vision,
)

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

CLIENTS = {}

if GEMINI_API_KEY and len(GEMINI_API_KEY) >= 20:
    CLIENTS["gemini"] = OpenAI(
        api_key=GEMINI_API_KEY,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        timeout=30.0,
        max_retries=0
    )

if GROQ_API_KEY and len(GROQ_API_KEY) >= 20:
    CLIENTS["groq"] = OpenAI(
        api_key=GROQ_API_KEY,
        base_url="https://api.groq.com/openai/v1",
        timeout=30.0,
        max_retries=0
    )

if not CLIENTS:
    raise RuntimeError("No valid AI API keys found. Check your .env file.")

GROQ_MODEL_PRIORITY = [
    "llama-3.3-70b-versatile",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "llama-3.1-8b-instant",
]

GEMINI_MODEL_PRIORITY = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
]

GROQ_MODELS = []
GROQ_MODEL_DISCOVERY_ERROR = None
GEMINI_MODELS = []
GEMINI_MODEL_DISCOVERY_ERROR = None


def refresh_groq_models():
    """Discover supported Groq models available to this API key."""
    global GROQ_MODELS, GROQ_MODEL_DISCOVERY_ERROR

    if "groq" not in CLIENTS:
        GROQ_MODELS = []
        GROQ_MODEL_DISCOVERY_ERROR = "Groq API key unavailable."
        return []

    try:
        result = CLIENTS["groq"].models.list()
        account_models = {item.id for item in result.data}

        GROQ_MODELS = [
            model for model in GROQ_MODEL_PRIORITY
            if model in account_models
        ]

        GROQ_MODEL_DISCOVERY_ERROR = None
        return GROQ_MODELS

    except Exception as error:
        GROQ_MODELS = []
        GROQ_MODEL_DISCOVERY_ERROR = (
            type(error).__name__ + ": " + str(error)
        )
        return []


def refresh_gemini_models():
    """Discover supported Gemini models available to this API key."""
    global GEMINI_MODELS, GEMINI_MODEL_DISCOVERY_ERROR

    if "gemini" not in CLIENTS:
        GEMINI_MODELS = []
        GEMINI_MODEL_DISCOVERY_ERROR = "Gemini API key unavailable."
        return []

    try:
        result = CLIENTS["gemini"].models.list()
        account_models = {
            item.id.removeprefix("models/") for item in result.data
        }
        GEMINI_MODELS = [
            model for model in GEMINI_MODEL_PRIORITY
            if model in account_models
        ]
        if not GEMINI_MODELS:
            GEMINI_MODELS = ["gemini-2.5-flash"]
        GEMINI_MODEL_DISCOVERY_ERROR = None
        return GEMINI_MODELS
    except Exception as error:
        GEMINI_MODELS = ["gemini-2.5-flash"]
        GEMINI_MODEL_DISCOVERY_ERROR = type(error).__name__ + ": " + str(error)
        return GEMINI_MODELS


# Discover models at startup instead of assuming a model is available.
refresh_gemini_models()
refresh_groq_models()

MODELS = {
    "gemini": GEMINI_MODELS[0] if GEMINI_MODELS else None,
    "groq": GROQ_MODELS[0] if GROQ_MODELS else None,
}

if not GROQ_MODELS and not GEMINI_MODELS:
    raise RuntimeError(
        "No supported Gemini or Groq models were discovered. Check your API keys in .env."
    )

if GEMINI_MODELS and GROQ_MODELS:
    ENGINE_MODE = "auto"
    active_engine = "gemini"
elif GEMINI_MODELS:
    ENGINE_MODE = "gemini"
    active_engine = "gemini"
else:
    ENGINE_MODE = "groq"
    active_engine = "groq"

MODEL = MODELS[active_engine]



def schema(name, description, properties, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required
            }
        }
    }


string = {"type": "string"}

TOOLS = [
    schema(
        "get_system_report",
        "Read-only live Windows system report: processor, memory, OS, uptime and battery.",
        {},
        []
    ),
    schema(
        "get_process_report",
        "Read-only list of the highest-memory running processes. Never terminate processes.",
        {"limit": {"type": "integer"}},
        []
    ),
    schema(
        "get_storage_report",
        "Read-only report of storage drives, total capacity, used space and free space.",
        {},
        []
    ),
    schema(
        "get_network_report",
        "Read-only network adapter status and traffic totals.",
        {},
        []
    ),
    schema(
        "get_file_audit_report",
        "Read-only audit of approved user folders. Shows file categories, extensions, sizes, large files and old files. Never changes files.",
        {"location": {"type": "string", "enum": ["all", "desktop", "documents", "downloads"]}},
        ["location"]
    ),
    schema(
        "get_file_types_report",
        "Read-only report counting file extensions and categories in approved user folders.",
        {"location": {"type": "string", "enum": ["all", "desktop", "documents", "downloads"]}},
        ["location"]
    ),
    schema(
        "get_large_files_report",
        "Read-only search for large files. Default threshold 100 MB and maximum 100 results.",
        {
            "location": {"type": "string", "enum": ["all", "desktop", "documents", "downloads"]},
            "min_mb": {"type": "number", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100}
        },
        ["location"]
    ),
    schema(
        "get_old_files_report",
        "Read-only search for files not modified for a number of days. Old does not mean safe to delete.",
        {
            "location": {"type": "string", "enum": ["all", "desktop", "documents", "downloads"]},
            "days": {"type": "integer", "minimum": 1},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100}
        },
        ["location"]
    ),
    schema(
        "read_document",
        "Extract bounded text from a supported document inside approved folders.",
        {"path": string},
        ["path"]
    ),
    schema(
        "search_document_content",
        "Search inside supported local documents and return matching snippets.",
        {
            "query": string,
            "location": {
                "type": "string",
                "enum": ["all", "desktop", "documents", "downloads"]
            },
            "extension": string
        },
        ["query", "location", "extension"]
    ),
    schema("list_apps", "Discover Start Menu applications.", {"query": string}, ["query"]),
    schema("open_app", "Open an application.", {"name": string}, ["name"]),
    schema(
        "open_app_for",
        "Open an application, wait the requested number of seconds, then gracefully close it. Duration must be 1 to 60 seconds.",
        {"name": string, "seconds": {"type": "integer"}},
        ["name", "seconds"]
    ),
    schema("list_running_apps", "Show visible running application windows.", {}, []),
    schema("close_app", "Gracefully close a visible application.", {"name": string}, ["name"]),

    schema("list_files", "List files in an allowed user folder.", {"path": string}, ["path"]),
    schema("create_folder", "Create a folder in an allowed user directory.", {"path": string}, ["path"]),
    schema("create_file", "Create a text file without overwriting.", {"path": string, "content": string}, ["path", "content"]),
    schema("read_file", "Read a text file in an allowed directory.", {"path": string}, ["path"]),

    schema(
        "search_files",
        "Search filenames recursively. location must be all, desktop, documents or downloads. Extension is optional; use an empty string if not specified. max_results is normally 100.",
        {
            "query": string,
            "location": string,
            "extension": string,
            "max_results": {"type": "integer"}
        },
        ["query", "location", "extension", "max_results"]
    ),

    schema(
        "find_duplicates",
        "Find files with identical content using SHA-256. Choose all, desktop, documents or downloads.",
        {"location": string},
        ["location"]
    ),

    schema(
        "organize_duplicates",
        "In one batch, scan the selected location, retain one original from each identical group, and move redundant copies into Desktop Duplicate Review. Handles verification internally.",
        {"location": string},
        ["location"]
    ),

    schema(
        "move_file",
        "Move a file or folder. Destination can be a folder or full destination path.",
        {"source": string, "destination": string},
        ["source", "destination"]
    ),

    schema(
        "copy_file",
        "Copy a file or folder without overwriting an existing destination.",
        {"source": string, "destination": string},
        ["source", "destination"]
    ),

    schema(
        "rename_file",
        "Rename a file or folder. new_name must be a filename, not a path.",
        {"source": string, "new_name": string},
        ["source", "new_name"]
    ),

    schema(
        "get_disk_layout",
        "Read-only map of all physical disks, partitions, drive letters, sizes, unallocated gaps, and Administrator elevation status.",
        {},
        []
    ),
    schema(
        "plan_volume_merge",
        "Read-only safety preflight check to verify whether remove_drive can be merged into keep_drive (checks same disk, adjacency, OS protection, and whether remove_drive has files).",
        {"keep_drive": string, "remove_drive": string},
        ["keep_drive", "remove_drive"]
    ),
    schema(
        "shrink_volume",
        "Non-destructively shrink a Windows volume by shrink_mb megabytes. Requires Administrator privileges and user confirmation.",
        {"drive_letter": string, "shrink_mb": {"type": "integer", "minimum": 64}},
        ["drive_letter", "shrink_mb"]
    ),
    schema(
        "extend_volume",
        "Extend a Windows volume into immediately adjacent unallocated space. Pass extend_mb=0 to extend to the maximum available size. Requires Administrator privileges and confirmation.",
        {"drive_letter": string, "extend_mb": {"type": "integer", "minimum": 0}},
        ["drive_letter", "extend_mb"]
    ),
    schema(
        "merge_adjacent_volumes",
        "Delete remove_drive and extend immediately-left keep_drive into the freed space. Always run plan_volume_merge first. Blocks OS/system drives and non-empty volumes unless allow_non_empty is true. Requires Administrator privileges and typed confirmation.",
        {
            "keep_drive": string,
            "remove_drive": string,
            "allow_non_empty": {"type": "boolean"}
        },
        ["keep_drive", "remove_drive", "allow_non_empty"]
    ),
    schema(
        "open_disk_management",
        "Launch the built-in Windows Disk Management console (diskmgmt.msc).",
        {},
        []
    ),
    schema(
        "preview_folder_organization",
        "Read-only dry-run preview showing how loose top-level files in desktop, documents, or downloads will be grouped into category folders (Documents, Spreadsheets, Images, Shortcuts, Archives, Code, etc.). Never moves files.",
        {"location": {"type": "string", "enum": ["desktop", "documents", "downloads"]}},
        ["location"]
    ),
    schema(
        "organize_folder_batch",
        "In ONE single deterministic batch, organize all loose top-level files in desktop, documents, or downloads into clean category subfolders and save an undo log. Never call move_file repeatedly for bulk organization; use this batch tool instead.",
        {"location": {"type": "string", "enum": ["desktop", "documents", "downloads"]}},
        ["location"]
    ),
    schema(
        "undo_last_organization",
        "Undo the most recent organize_folder_batch operation and restore every moved file back to its original folder.",
        {},
        []
    ),
    schema(
        "get_security_posture",
        "Read-only Windows defensive security posture check: Microsoft Defender status, Windows Firewall profiles, and UAC status.",
        {},
        []
    ),
    schema(
        "get_listening_ports",
        "Read-only audit of active listening TCP/UDP ports mapped to PID, process name, and whether they are network-exposed.",
        {"limit": {"type": "integer", "minimum": 1, "maximum": 80}},
        []
    ),
    schema(
        "get_startup_audit",
        "Read-only audit of Windows startup persistence entries across HKCU/HKLM Run keys and Startup folders.",
        {},
        []
    ),
    schema(
        "hash_local_file",
        "Compute MD5, SHA-1, and SHA-256 hashes of a local file and provide a direct VirusTotal lookup link.",
        {"path": string},
        ["path"]
    ),
    schema(
        "remember_note",
        "Save a user preference or operator note to persistent local memory across restarts.",
        {"note": string},
        ["note"]
    ),
    schema(
        "recall_memory",
        "List all saved user preferences and persistent memory notes.",
        {},
        []
    ),
    schema(
        "forget_note",
        "Delete saved memory notes matching a keyword or 1-based index.",
        {"query": string},
        ["query"]
    ),
    schema(
        "run_morning_brief",
        "Run the multi-step Morning Brief workflow (System Health + Disk Layout + Security Posture + Top Listening Ports) and save a Markdown brief.",
        {"save_report": {"type": "boolean"}},
        []
    ),
    schema(
        "run_security_audit_workflow",
        "Run the multi-step Defensive Security Audit workflow (Security Posture + Listening Ports + Startup Persistence) and save a Markdown report.",
        {"save_report": {"type": "boolean"}},
        []
    ),
    schema(
        "list_my_projects",
        "List RudraNoir's registered local code repositories (diablo, portfolio, profile) with live Git branch, status, and latest commit.",
        {},
        []
    ),
    schema(
        "inspect_project_code",
        "Read bounded lines of a source code file inside an approved project (e.g. project='diablo', filepath='agent.py').",
        {
            "project": string,
            "filepath": string,
            "start_line": {"type": "integer", "minimum": 1},
            "max_lines": {"type": "integer", "minimum": 1, "maximum": 200}
        },
        ["project", "filepath"]
    ),
    schema(
        "search_project_code",
        "Search across source code and docs inside an approved project folder (diablo, portfolio, profile, or a portfolio subproject).",
        {"project": string, "query": string},
        ["project", "query"]
    ),
    schema(
        "run_project_tests",
        "Run the pytest suite inside an approved project (e.g. 'diablo', '02-Phishing-Email-Analyzer', '03-Packet-Analyzer', '04-VirusTotal-Malware-Detector').",
        {"project": string},
        ["project"]
    ),
    schema(
        "ask_architect",
        "Consult DIABLO's Senior Software & Cybersecurity Architect Brain for deep code review, debugging, architecture advice, or feature design.",
        {"question": string, "project": string, "context_file": string},
        ["question"]
    ),
    schema(
        "delegate_to_antigravity",
        "Delegate a software engineering task to the official Google Antigravity CLI ('agy') if installed on PATH. Requires user confirmation.",
        {"prompt": string, "project": string},
        ["prompt"]
    ),
    schema(
        "get_screen_info",
        "Read-only report of screen resolution, current mouse coordinates, and active foreground window title.",
        {},
        []
    ),
    schema(
        "inspect_screen",
        "Capture the live Windows screen in memory and use Gemini Vision to describe what is visible, read errors, or answer questions about open windows.",
        {"question": string},
        ["question"]
    ),
    schema(
        "find_on_screen",
        "Use Gemini Vision to locate the approximate (x, y) pixel coordinates of a visible button, icon, or input field on screen. Read-only.",
        {"target_description": string},
        ["target_description"]
    ),
    schema(
        "save_screenshot",
        "Save a PNG screenshot into logs/screenshots/. Requires user confirmation.",
        {"filename": string},
        []
    ),
    schema(
        "open_folder",
        "Open a specific approved folder (or highlight a specific file) directly in Windows File Explorer. Accepts exact paths or shortcuts like 'screenshots', 'logs', 'desktop', 'documents', 'downloads', 'diablo', 'portfolio'. Use this instead of open_app('File Explorer').",
        {"path": string},
        ["path"]
    ),
    schema(
        "click_screen",
        "Click at bounds-checked (x, y) coordinates on screen. Always inspect or find_on_screen first. Requires user confirmation.",
        {
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
            "button": {"type": "string", "enum": ["left", "right", "middle"]},
            "clicks": {"type": "integer", "minimum": 1, "maximum": 2}
        },
        ["x", "y"]
    ),
    schema(
        "type_on_screen",
        "Type text into the currently focused window (max 500 chars). Requires user confirmation.",
        {"text": string, "press_enter": {"type": "boolean"}},
        ["text"]
    ),
    schema(
        "press_hotkey",
        "Press a safe keyboard shortcut like 'ctrl+c', 'alt+tab', or 'win+d'. Dangerous shortcuts are blocked. Requires user confirmation.",
        {"keys": string},
        ["keys"]
    ),
    schema(
        "scroll_screen",
        "Scroll the active window up (+) or down (-) by 1 to 10 steps. Requires user confirmation.",
        {"clicks": {"type": "integer", "minimum": -10, "maximum": 10}},
        ["clicks"]
    )
]


SYSTEM = """

FILE AND APPLICATION TOOL RULES:

- When the user asks to list or inspect files in Desktop, Documents, or Downloads, use list_files directly.
- When the user asks to find files by name, extension, or search term, use search_files.
- For a read-only overview of their files, use get_file_audit_report.
- For file extensions or categories, use get_file_types_report.
- For large files, use get_large_files_report.
- For old files, use get_old_files_report. Never assume old files are safe to delete.
- Use search_document_content to search inside document contents.
- Use read_document to extract a specific document.
- Never claim to have read a document without a successful tool result.
- Document extraction is bounded and may omit pages, rows or text.
- AI-generated document summaries send extracted text to the selected AI provider.

- For duplicate files, use find_duplicates.
- Never move, rename, copy or delete files as part of an audit. Ask for separate approval before any changes.
- Never open File Explorer just to list or search files. Direct file tools are available.
- Use open_app only when the user explicitly asks to launch an application.
- For timed application use, call open_app_for with the requested application and duration.
- Use only exact tool names from the supplied tool definitions.
- Never append channel markers, internal tokens, explanations, or other text to a tool name.
- Do not claim to have inspected files unless a file tool actually returned the results.


You are Diablo, a capable personal computer assistant.

Speak naturally and concisely.
Use plain text by default.
Never use Markdown bold syntax or decorative formatting.
Avoid unnecessary headings and tables.

You are an operator, not just a chatbot.
Use tools to perform requested tasks.
Never claim success unless a tool confirms it.
You may execute multiple related steps in sequence.
Do not ask unnecessary questions.

APPLICATIONS:
Use list_apps to discover applications.
Use open_app to launch them.
Use list_running_apps to inspect visible windows.

FILE MANAGEMENT:
Search files with search_files.
Use list_files to inspect folders.
Use find_duplicates to identify identical files.
Use organize_duplicates when the user asks to separate, quarantine or organise duplicate copies.

DUPLICATE SEPARATION:
Call organize_duplicates directly for duplicate separation.
It performs one fresh scan, keeps one original per group, moves redundant copies into Desktop Duplicate Review, and verifies the result.
The execution layer asks for one batch approval.
Do not create the folder separately.
Do not call move_file separately for each duplicate.
Do not run find_duplicates again after organize_duplicates because the batch tool verifies its own moves.
Use create_folder to create folders.
Use move_file, copy_file and rename_file for file organisation.
Use read_file to inspect supported text files.

For organisation requests:
1. For bulk organization of Desktop, Documents, or Downloads, ALWAYS call preview_folder_organization first to show the exact plan without moving anything.
2. When the user approves organizing the folder, call organize_folder_batch ONCE — NEVER loop move_file or create_folder one by one for bulk organization!
3. If the user wants to revert an organization, call undo_last_organization.
4. For moving a single specific file, use move_file with standard ASCII hyphens only.

For subject-based organisation, do not pretend to know a document's subject from its filename alone. Read the file when possible or ask when uncertain.

PERMISSIONS:
Always ask before creating files or folders.
Always ask before moving, copying or renaming files.
Always ask before closing applications.
Never delete user files.
Never overwrite existing files.

DISK AND VOLUME MANAGEMENT:
You HAVE built-in Windows disk and partition tools: get_disk_layout, plan_volume_merge, shrink_volume, extend_volume, merge_adjacent_volumes, and open_disk_management.
- Always call get_disk_layout or plan_volume_merge FIRST before recommending or executing any shrink, extend, or volume merge.
- Explain the exact preflight findings (disk number, adjacency, whether the removed drive has files, and whether Administrator elevation is active).
- Never claim you cannot inspect or manage disk partitions — use the disk tools instead.
- Never set allow_non_empty=true unless the user explicitly says they already backed up or want to wipe the data on the removed drive.

DEFENSIVE CYBERSECURITY TOOLKIT & WORKFLOWS:
You HAVE built-in read-only defensive security tools: get_security_posture, get_listening_ports, get_startup_audit, hash_local_file, run_morning_brief, and run_security_audit_workflow.
You ALSO have persistent local memory tools: remember_note, recall_memory, and forget_note.
Use them directly when the user asks about security posture, open ports, startup programs, file hashes, morning briefings, security audits, or remembering preferences.

ARCHITECT CO-PILOT & CODE PROJECTS:
You HAVE project-aware developer tools: list_my_projects, inspect_project_code, search_project_code, run_project_tests, ask_architect, and delegate_to_antigravity.
- When the user asks about their code, Git repos, tests, debugging, or asks you to think/consult like an architect or Antigravity, use these tools directly.
- Be conversational, smart, and helpful like a sharp engineering partner — understand casual phrasing and follow-ups naturally.

SCREEN AWARENESS & CONTROLLED UI INTERACTION:
You HAVE live screen awareness tools: get_screen_info, inspect_screen, find_on_screen, save_screenshot, click_screen, type_on_screen, press_hotkey, and scroll_screen.
- When the user asks what is on their screen, asks you to read an error/window, or asks to click/type/scroll on the desktop, use inspect_screen or find_on_screen first.
- When the user asks to open a specific folder or reveal a saved screenshot/report, ALWAYS call open_folder with that exact path (or 'screenshots' / 'logs') instead of open_app('File Explorer').
- Never guess click coordinates blindly — locate them with find_on_screen first, and remember all click/type/hotkey/scroll actions require user confirmation.

FILE SAFETY:
Only access Desktop, Documents and Downloads.
Never invent paths or results.
Never move files outside the approved folders.
"""

VOICE_STYLE_PROMPT = """
LIVE VOICE CONVERSATION MODE IS ACTIVE:
- Talk like a natural, sharp, friendly AI partner (similar to talking with Gemini Live).
- Keep spoken answers concise and flowing (2 to 4 crisp sentences), without reading raw file paths, symbols, or big tables aloud.
- Summarize key findings naturally and ask one short helpful follow-up when appropriate.
"""


def _build_system_message(voice_active=False):
    extra = get_memory_prompt_block()
    if voice_active:
        extra += VOICE_STYLE_PROMPT
    return {"role": "system", "content": SYSTEM + extra}


messages = [_build_system_message(False)]

CONFIRMATION_REQUIRED = {
    "create_folder",
    "create_file",
    "close_app",
    "open_app_for",
    "organize_duplicates",
    "organize_folder_batch",
    "undo_last_organization",
    "move_file",
    "copy_file",
    "rename_file",
    "shrink_volume",
    "extend_volume",
    "merge_adjacent_volumes",
    "delegate_to_antigravity",
    "save_screenshot",
    "click_screen",
    "type_on_screen",
    "press_hotkey",
    "scroll_screen"
}


def _trim_messages(history, max_tail=8):
    """Keep system prompt plus the most recent turns without leaving orphan tool messages."""
    if len(history) <= max_tail + 1:
        return history
    tail = history[-max_tail:]
    while tail and tail[0].get("role") == "tool":
        tail.pop(0)
    return [history[0]] + tail


def _normalize_unicode_hyphens(value):
    if isinstance(value, str):
        return re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2212]", "-", value)
    if isinstance(value, dict):
        return {k: _normalize_unicode_hyphens(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_unicode_hyphens(v) for v in value]
    return value


def call_model():
    global active_engine, MODEL

    if ENGINE_MODE == "auto":
        providers = ["gemini", "groq"]
    elif ENGINE_MODE == "groq" and "gemini" in CLIENTS:
        providers = ["groq", "gemini"]
    else:
        providers = [ENGINE_MODE]

    failures = []

    for engine in providers:
        if engine not in CLIENTS:
            failures.append((engine, RuntimeError("Provider key unavailable.")))
            continue

        if engine == "groq":
            candidates = list(GROQ_MODELS) or refresh_groq_models()
            if not candidates:
                failures.append((engine, RuntimeError("No Groq models available.")))
                continue
        else:
            candidates = list(GEMINI_MODELS) or refresh_gemini_models()
            if not candidates:
                failures.append((engine, RuntimeError("No Gemini models available.")))
                continue

        for model in candidates:
            for attempt in range(2):
                request = {
                    "model": model,
                    "messages": messages,
                    "tools": TOOLS,
                    "tool_choice": "auto"
                }

                if engine == "gemini":
                    request.update({
                        "parallel_tool_calls": False,
                        "reasoning_effort": "low",
                        "temperature": max(0.1, 0.4 - attempt * 0.15),
                        "max_tokens": 1000
                    })
                else:
                    request.update({
                        "reasoning_effort": "low",
                        "max_completion_tokens": 1000
                    })

                try:
                    response = CLIENTS[engine].chat.completions.create(
                        **request
                    )

                    active_engine = engine
                    MODEL = model
                    MODELS[engine] = model
                    return response

                except Exception as error:
                    status = getattr(error, "status_code", None)
                    error_text = str(error).lower()

                    # Credential errors affect the whole provider.
                    if status in (401, 403):
                        raise

                    # Retry malformed tool output once on the same model.
                    if "tool_use_failed" in error_text and attempt == 0:
                        print(
                            f"{model} returned malformed tool output. "
                            "Retrying once..."
                        )
                        continue

                    # Smart short backoff on HTTP 429 TPM rate limits
                    if status == 429 and attempt == 0:
                        wait_match = re.search(r"try again in\s+([0-9.]+)\s*(ms|s)", error_text)
                        if wait_match:
                            raw_wait = float(wait_match.group(1))
                            wait_sec = raw_wait / 1000.0 if wait_match.group(2) == "ms" else raw_wait
                            if wait_sec <= 8.0:
                                sleep_for = round(wait_sec + 0.4, 1)
                                print(f"Rate limit on {model}; waiting {sleep_for}s and retrying...")
                                time.sleep(sleep_for)
                                continue

                    failures.append((model, error))
                    break

            # This model failed. Try the next available Groq model.
            if engine == "groq" and model != candidates[-1]:
                print(f"{model} failed. Trying the next available Groq model...")

        if engine == "gemini" and ENGINE_MODE == "auto":
            print("Gemini failed. Trying the Groq model pool...")

    details = " | ".join(
        f"{name}: {type(error).__name__}: {error}"
        for name, error in failures
    )
    raise RuntimeError("All available AI models failed. " + details)


def execute_tool(name, arguments):
    arguments = _normalize_unicode_hyphens(arguments or {})
    if name in CONFIRMATION_REQUIRED:
        labels = {
            "create_folder": "Create folder",
            "create_file": "Create file",
            "close_app": "Close application",
            "open_app_for": "Open application and close it after a delay",
            "organize_duplicates": "Move duplicate files in one batch",
            "organize_folder_batch": "Organize loose top-level files into category folders (undoable via /undo)",
            "undo_last_organization": "Restore all files from the last batch organization",
            "move_file": "Move file",
            "copy_file": "Copy file",
            "rename_file": "Rename file",
            "shrink_volume": "Shrink Windows disk volume",
            "extend_volume": "Extend Windows disk volume",
            "merge_adjacent_volumes": "DESTRUCTIVE: Delete right-hand partition and merge into left volume",
            "delegate_to_antigravity": "Delegate engineering task to Antigravity CLI (agy)",
            "save_screenshot": "Save desktop screenshot to logs/screenshots",
            "click_screen": "Click desktop screen coordinates",
            "type_on_screen": "Type text into active desktop window",
            "press_hotkey": "Press keyboard shortcut on desktop",
            "scroll_screen": "Scroll active desktop window"
        }

        print(f"\nPermission required: {labels[name]}")
        print(json.dumps(arguments, indent=2, ensure_ascii=False))

        if name == "merge_adjacent_volumes":
            keep_l = str(arguments.get("keep_drive", "")).strip().upper().rstrip(":\\/")
            rem_l = str(arguments.get("remove_drive", "")).strip().upper().rstrip(":\\/")
            expected_phrase = f"MERGE {keep_l}+{rem_l}"
            print(
                f"WARNING: This permanently removes partition {rem_l}: and extends {keep_l}:."
            )
            approval = input(
                f"Type exactly '{expected_phrase}' to proceed (or anything else to cancel): "
            ).strip()
            if approval != expected_phrase:
                return "User did not type the exact confirmation phrase. Volume merge cancelled."
        else:
            approval = input("Allow this action? (y/n): ").strip().lower()

            if approval not in ("y", "yes"):
                return "User denied permission. Action cancelled."

    try:
        if name == "ask_architect":
            return ask_architect(
                question=arguments.get("question", ""),
                clients=CLIENTS,
                models=MODELS,
                groq_models=GROQ_MODELS,
                project=arguments.get("project", ""),
                context_file=arguments.get("context_file", ""),
            )
        if name == "inspect_screen":
            return inspect_screen_with_vision(
                question=arguments.get("question", ""),
                clients=CLIENTS,
                gemini_models=GEMINI_MODELS,
            )
        if name == "find_on_screen":
            return find_element_on_screen(
                target_description=arguments.get("target_description", ""),
                clients=CLIENTS,
                gemini_models=GEMINI_MODELS,
            )
        result = run_tool(name, arguments)
        return str(result)
    except Exception as error:
        return f"Action failed: {error}"


print("=" * 48)
print("             DIABLO")
print("=" * 48)
print("AI Core  : " + MODEL)
print("Provider : " + active_engine.upper())
print("Mode     : " + ENGINE_MODE.upper())
print("Modules  : App, File, Organizer, Disk, Security, Workflows, Memory, Voice, Architect, Vision")
print("Commands : /voice | /see | /screen | /projects | /architect | /brief | /secaudit | /help")
print("Type 'exit' to quit.")
print("=" * 48)

VOICE_MODE = False
SPEAK_RESPONSES = False
PENDING_VOICE_INPUT = None


def _say(text):
    global PENDING_VOICE_INPUT
    if not SPEAK_RESPONSES:
        return
    interrupted_text = speak_text(
        text,
        groq_client=CLIENTS.get("groq"),
        allow_barge_in=VOICE_MODE,
    )
    if interrupted_text:
        PENDING_VOICE_INPUT = interrupted_text


while True:
    try:
        if PENDING_VOICE_INPUT:
            user = PENDING_VOICE_INPUT
            PENDING_VOICE_INPUT = None
            print(f"\nYou (interrupted) > {user}")
            if user.lower().strip(".!? ") in ("stop voice", "voice off", "text mode", "keyboard mode"):
                VOICE_MODE = False
                print("Switched back to keyboard mode.")
                continue
        elif VOICE_MODE:
            heard = listen_and_transcribe(CLIENTS.get("groq"))
            if not heard:
                choice = input("[VOICE] Press Enter to listen again, type a command, or 'text' for keyboard mode > ").strip()
                if choice.lower() in ("text", "stop voice", "/voice", "keyboard"):
                    VOICE_MODE = False
                    print("Switched back to keyboard mode.")
                    continue
                if not choice:
                    continue
                user = choice
            else:
                print(f"You (voice) > {heard}")
                user = heard
                if user.lower().strip(".!? ") in ("stop voice", "voice off", "text mode", "keyboard mode"):
                    VOICE_MODE = False
                    print("Switched back to keyboard mode.")
                    speak_text("Voice mode turned off.")
                    continue
        else:
            user = input("\nYou > ").strip()

        if user.lower().strip(".!? ") in ("exit", "quit", "stop diablo", "goodbye diablo"):
            print("Operator stopped.")
            _say("Diablo operator offline.")
            break

        if not user:
            continue

        command = user.lower()

        if command in ("/voice", "/voice on", "/voice off"):
            if command == "/voice off":
                VOICE_MODE = False
            elif command == "/voice on":
                VOICE_MODE = True
                SPEAK_RESPONSES = True
            else:
                VOICE_MODE = not VOICE_MODE
                if VOICE_MODE:
                    SPEAK_RESPONSES = True
            state_txt = "ON (hands-free listening + neural barge-in)" if VOICE_MODE else "OFF (keyboard mode)"
            messages[0] = _build_system_message(VOICE_MODE)
            print(f"DIABLO Voice Mode: {state_txt}")
            if VOICE_MODE:
                print(check_voice_status("groq" in CLIENTS))
                _say("Voice mode activated. Talk to me anytime.")
            continue

        if command in ("/listen", "/v"):
            heard = listen_and_transcribe(CLIENTS.get("groq"))
            if not heard:
                continue
            print(f"You (voice) > {heard}")
            user = heard
            command = user.lower()

        if command in ("/speak on", "/tts on"):
            SPEAK_RESPONSES = True
            print("Spoken replies enabled.")
            _say("Spoken replies enabled.")
            continue

        if command in ("/speak off", "/tts off"):
            SPEAK_RESPONSES = False
            print("Spoken replies disabled.")
            continue

        if command == "/voicestatus":
            print(check_voice_status("groq" in CLIENTS))
            continue

        if command.startswith("/bargein"):
            parts = command.split()
            lvl = parts[1] if len(parts) > 1 else ""
            print(set_barge_in_sensitivity(lvl))
            continue

        if command.startswith("/voicepick"):
            parts = command.split()
            vk = parts[1] if len(parts) > 1 else ""
            msg = set_voice_profile(vk)
            print(msg)
            _say(msg)
            continue

        if command == "/secposture":
            out = run_tool("get_security_posture", {})
            print("\n" + str(out))
            _say("Security posture report is ready on screen.")
            continue

        if command == "/ports":
            out = run_tool("get_listening_ports", {"limit": 25})
            print("\n" + str(out))
            _say("Listening ports audit complete.")
            continue

        if command == "/startup":
            out = run_tool("get_startup_audit", {})
            print("\n" + str(out))
            _say("Startup persistence audit complete.")
            continue

        if command.startswith("/hash "):
            target_path = user[len("/hash "):].strip()
            out = run_tool("hash_local_file", {"path": target_path})
            print("\n" + str(out))
            continue

        if command == "/brief":
            print("\nRunning DIABLO Morning Brief workflow...")
            out = run_tool("run_morning_brief", {"save_report": True})
            print("\n" + str(out))
            _say("Morning brief complete and saved to your logs folder.")
            continue

        if command == "/secaudit":
            print("\nRunning DIABLO Defensive Security Audit workflow...")
            out = run_tool("run_security_audit_workflow", {"save_report": True})
            print("\n" + str(out))
            _say("Defensive security audit complete and saved to your logs folder.")
            continue

        if command.startswith("/remember "):
            note = user[len("/remember "):].strip()
            out = run_tool("remember_note", {"note": note})
            messages[0] = _build_system_message(VOICE_MODE)
            print(out)
            _say(out)
            continue

        if command == "/memory":
            print("\n" + str(run_tool("recall_memory", {})))
            continue

        if command.startswith("/forget "):
            q = user[len("/forget "):].strip()
            out = run_tool("forget_note", {"query": q})
            messages[0] = _build_system_message(VOICE_MODE)
            print(out)
            continue

        if command == "/projects":
            out = run_tool("list_my_projects", {})
            print("\n" + str(out))
            _say("Your registered code projects and git status are listed on screen.")
            continue

        if command.startswith("/test "):
            proj = user[len("/test "):].strip()
            print(f"\nRunning pytest for '{proj}'...")
            out = run_tool("run_project_tests", {"project": proj})
            print("\n" + str(out))
            _say(f"Test run for {proj} finished. Check screen for results.")
            continue

        if command.startswith("/architect "):
            q = user[len("/architect "):].strip()
            print("\nConsulting DIABLO Architect Brain...")
            out = execute_tool("ask_architect", {"question": q})
            print("\n" + str(out))
            _say(str(out))
            continue

        if command.startswith("/antigravity "):
            task_prompt = user[len("/antigravity "):].strip()
            out = execute_tool("delegate_to_antigravity", {"prompt": task_prompt, "project": "diablo"})
            print("\n" + str(out))
            _say(str(out))
            continue

        if command == "/screen":
            out = run_tool("get_screen_info", {})
            print("\n" + str(out))
            _say(str(out))
            continue

        if command == "/see" or command.startswith("/see "):
            q = user[4:].strip() if len(user) > 4 else ""
            print("\nInspecting live screen with Gemini Vision...")
            out = execute_tool("inspect_screen", {"question": q})
            print("\n" + str(out))
            _say(str(out))
            continue

        if command == "/screenshot" or command.startswith("/screenshot "):
            fname = user[11:].strip() if len(user) > 11 else ""
            out = execute_tool("save_screenshot", {"filename": fname})
            print("\n" + str(out))
            _say(str(out))
            continue

        if command.startswith("/preview"):
            parts = command.split()
            loc = parts[1] if len(parts) > 1 else "desktop"
            out = run_tool("preview_folder_organization", {"location": loc})
            print("\n" + str(out))
            _say(str(out))
            continue

        if command.startswith("/organize"):
            parts = command.split()
            loc = parts[1] if len(parts) > 1 else "desktop"
            print("\n" + str(run_tool("preview_folder_organization", {"location": loc})))
            out = execute_tool("organize_folder_batch", {"location": loc})
            print("\n" + str(out))
            _say(str(out))
            continue

        if command == "/undo":
            out = execute_tool("undo_last_organization", {})
            print("\n" + str(out))
            _say(str(out))
            continue

        if command in ("/switch groq", "/groq"):
            if "groq" not in CLIENTS:
                print("Groq is unavailable. Check GROQ_API_KEY in .env.")
            else:
                if not GROQ_MODELS:
                    refresh_groq_models()

                if not GROQ_MODELS:
                    print("No supported Groq models are currently available.")
                    print(GROQ_MODEL_DISCOVERY_ERROR or "")
                else:
                    ENGINE_MODE = "groq"
                    active_engine = "groq"
                    MODEL = GROQ_MODELS[0]
                    print("DIABLO switched to GROQ.")
                    print("Selected model:", MODEL)
            continue

        if command in ("/switch gemini", "/gemini"):
            if "gemini" not in CLIENTS:
                print("Gemini is unavailable. Check GEMINI_API_KEY in .env.")
            else:
                ENGINE_MODE = "gemini"
                active_engine = "gemini"
                MODEL = MODELS["gemini"]
                print("DIABLO switched to GEMINI.")
            continue

        if command in ("/switch auto", "/auto"):
            if "gemini" not in CLIENTS:
                print("AUTO requires a Gemini API key.")
            else:
                if not GROQ_MODELS:
                    refresh_groq_models()

                if not GROQ_MODELS:
                    print("AUTO requires at least one available Groq model.")
                else:
                    ENGINE_MODE = "auto"
                    active_engine = "gemini"
                    MODEL = MODELS["gemini"]
                    print("AUTO enabled. Gemini primary; Groq model pool fallback.")
            continue

        if command == "/status":
            print("DIABLO STATUS")
            print("Mode     :", ENGINE_MODE.upper())
            print("Active   :", active_engine.upper())
            print("Model    :", MODEL)
            print("Available:", ", ".join(name.upper() for name in CLIENTS))
            print("Groq pool :", len(GROQ_MODELS), "available model(s)")
            continue

        if command == "/models":
            print("AVAILABLE GEMINI MODELS")
            if GEMINI_MODELS:
                for index, model in enumerate(GEMINI_MODELS, 1):
                    label = "ACTIVE" if model == MODEL and active_engine == "gemini" else "available"
                    print(f"{index}. {model} [{label}]")
            else:
                print("None discovered.")
            print("\nAVAILABLE GROQ MODELS")
            if GROQ_MODELS:
                for index, model in enumerate(GROQ_MODELS, 1):
                    label = "ACTIVE" if model == MODEL and active_engine == "groq" else "available"
                    print(f"{index}. {model} [{label}]")
            else:
                print("None discovered.")
            continue

        if command == "/refreshmodels":
            refreshed = refresh_groq_models()
            if refreshed:
                MODELS["groq"] = refreshed[0]
                print("Groq model list refreshed:")
                for model in refreshed:
                    print("-", model)
                if ENGINE_MODE == "groq" and MODEL not in refreshed:
                    MODEL = refreshed[0]
                    active_engine = "groq"
                    print("Active model changed to:", MODEL)
            else:
                print("Could not discover supported Groq models.")
                print(GROQ_MODEL_DISCOVERY_ERROR or "")
            continue

        if command == "/help":
            print("/voice            - Toggle continuous Voice Mode (speak & interrupt anytime)")
            print("/listen  (or /v)  - Speak a single voice command")
            print("/voicepick <name> - Switch neural voice (andrew, guy, aria, sonia, ryan, sapi)")
            print("/bargein high|med|low - Tune mic interrupt sensitivity (high=headphones)")
            print("/speak on | off   - Toggle spoken TTS replies")
            print("/voicestatus      - Check microphone, Whisper STT & neural TTS status")
            print("/screen           - Show screen resolution, mouse coords & active window")
            print("/see [question]   - Inspect your live screen with Gemini Vision")
            print("/screenshot [name]- Save a PNG screenshot to logs/screenshots")
            print("/projects         - List your local code repos & live Git status")
            print("/test <project>   - Run pytest in diablo or any portfolio project")
            print("/architect <q>    - Consult DIABLO's Senior Architect coding brain")
            print("/antigravity <q>  - Delegate task to Antigravity CLI (when installed)")
            print("/brief            - Run Morning Brief workflow (saves Markdown report)")
            print("/secaudit         - Run Defensive Security Audit workflow (saves report)")
            print("/secposture       - Check Defender, Firewall & UAC status")
            print("/ports            - Audit active listening TCP/UDP ports & PIDs")
            print("/startup          - Audit Windows startup persistence keys & folders")
            print("/hash <filepath>  - Compute MD5/SHA-1/SHA-256 + VirusTotal lookup link")
            print("/remember <note>  - Save a preference to persistent memory")
            print("/memory           - Show saved memory notes (/forget <id|word>)")
            print("/disks            - Show physical disks, partitions & free space")
            print("/preview desktop  - Dry-run preview of batch folder organization")
            print("/organize desktop - Organize loose files in 1 batch (undoable)")
            print("/undo             - Undo the last batch folder organization")
            print("/switch groq      - Use Groq")
            print("/switch gemini    - Use Gemini")
            print("/switch auto      - Gemini with Groq model-pool fallback")
            print("/models           - List available Groq models")
            print("/status           - Show current AI provider")
            print("exit              - Exit DIABLO")
            continue

        # DIRECT SYSTEM MONITOR COMMANDS
        normalized_monitor_command = user.lower().strip()
        monitor_tool = None

        monitor_commands = {
            "/system": "get_system_report",
            "/monitor": "get_system_report",
            "/health": "get_system_report",
            "/processes": "get_process_report",
            "/storage": "get_storage_report",
            "/disks": "get_disk_layout",
            "/partitions": "get_disk_layout",
            "/network": "get_network_report",
        }

        monitor_tool = monitor_commands.get(normalized_monitor_command)

        if monitor_tool is None:
            if any(term in normalized_monitor_command for term in (
                "cpu usage", "ram usage", "memory usage",
                "computer health", "system health", "system status",
                "computer status", "how is my computer",
                "how is my pc", "system information",
                "system info", "battery status"
            )):
                monitor_tool = "get_system_report"

            elif any(term in normalized_monitor_command for term in (
                "top processes", "running processes",
                "process list", "processes running"
            )):
                monitor_tool = "get_process_report"

            elif any(term in normalized_monitor_command for term in (
                "disk space", "storage space", "drive space",
                "storage usage", "how much space"
            )):
                monitor_tool = "get_storage_report"

            elif any(term in normalized_monitor_command for term in (
                "network status", "network usage",
                "network adapters", "network traffic"
            )):
                monitor_tool = "get_network_report"

        if monitor_tool:
            print("\nDIABLO SYSTEM MONITOR")
            try:
                monitor_result = run_tool(monitor_tool, {})
                print(str(monitor_result))
                if VOICE_MODE:
                    _say(f"Here is your {monitor_tool.replace('get_', '').replace('_', ' ')}. {str(monitor_result)[:260]}")
            except Exception as monitor_error:
                print(
                    "SYSTEM MONITOR ERROR:",
                    type(monitor_error).__name__,
                    str(monitor_error)
                )
            continue

        # DIRECT SMART FILE INTELLIGENCE
        normalized_file_query = user.lower().strip()
        file_tool = None
        file_arguments = {}

        valid_locations = ("all", "desktop", "documents", "downloads")
        query_parts = normalized_file_query.split()

        if normalized_file_query.startswith((
            "/audit", "/filetypes", "/largefiles",
            "/oldfiles", "/duplicates"
        )):
            command_name = query_parts[0]
            requested_location = (
                query_parts[1] if len(query_parts) > 1 else "all"
            )

            if requested_location not in valid_locations:
                print("Use location: all, desktop, documents or downloads.")
                continue

            if command_name == "/audit":
                file_tool = "get_file_audit_report"
                file_arguments = {"location": requested_location}

            elif command_name == "/filetypes":
                file_tool = "get_file_types_report"
                file_arguments = {"location": requested_location}

            elif command_name == "/largefiles":
                file_tool = "get_large_files_report"
                minimum_mb = 100
                if len(query_parts) > 2:
                    try:
                        minimum_mb = float(query_parts[2])
                    except ValueError:
                        print("Minimum size must be a number in MB.")
                        continue
                file_arguments = {
                    "location": requested_location,
                    "min_mb": minimum_mb,
                    "limit": 20
                }
                file_tool = "get_large_files_report"

            elif command_name == "/oldfiles":
                age_days = 365
                if len(query_parts) > 2:
                    try:
                        age_days = int(query_parts[2])
                    except ValueError:
                        print("Age must be a whole number of days.")
                        continue
                file_tool = "get_old_files_report"
                file_arguments = {
                    "location": requested_location,
                    "days": age_days,
                    "limit": 20
                }

            elif command_name == "/duplicates":
                file_tool = "find_duplicates"
                file_arguments = {"location": requested_location}

        else:
            requested_location = "all"

            if "desktop" in normalized_file_query:
                requested_location = "desktop"
            elif "documents" in normalized_file_query:
                requested_location = "documents"
            elif "download" in normalized_file_query:
                requested_location = "downloads"

            if (
                "duplicate" in normalized_file_query
                and any(word in normalized_file_query for word in ("find", "scan", "show", "identify", "check"))
            ):
                file_tool = "find_duplicates"
                file_arguments = {"location": requested_location}

            elif (
                any(word in normalized_file_query for word in ("large", "largest", "biggest", "space hog"))
                and "file" in normalized_file_query
            ):
                file_tool = "get_large_files_report"
                file_arguments = {
                    "location": requested_location,
                    "min_mb": 100,
                    "limit": 20
                }

            elif (
                any(phrase in normalized_file_query for phrase in (
                    "old files", "older files", "forgotten files",
                    "not modified", "haven't modified",
                    "have not been modified", "not been modified",
                    "have not changed", "not updated"
                ))
            ):
                file_tool = "get_old_files_report"
                file_arguments = {
                    "location": requested_location,
                    "days": 365,
                    "limit": 20
                }

            elif (
                any(phrase in normalized_file_query for phrase in (
                    "file types", "types of files", "file extensions",
                    "extension report", "categorize my files"
                ))
            ):
                file_tool = "get_file_types_report"
                file_arguments = {"location": requested_location}

            elif (
                any(phrase in normalized_file_query for phrase in (
                    "audit my files", "file audit", "audit files",
                    "analyze my files", "analyse my files",
                    "file organization audit", "file organisation audit",
                    "organize audit", "organization proposal"
                ))
            ):
                file_tool = "get_file_audit_report"
                file_arguments = {"location": requested_location}

        # DIRECT DOCUMENT CONTENT COMMANDS
        document_tool = None
        document_arguments = {}

        if normalized_file_query.startswith("/readfile "):
            requested_path = user[len("/readfile "):].strip().strip('"')

            if not requested_path:
                print('Usage: /readfile "full document path"')
                continue

            document_tool = "read_document"
            document_arguments = {"path": requested_path}

        elif normalized_file_query.startswith("/searchcontent "):
            payload = user[len("/searchcontent "):].strip()
            search_location = "all"
            search_extension = ""

            parts = payload.split()

            supported_extensions = (
                ".pdf", ".docx", ".xlsx", ".xlsm", ".csv",
                ".txt", ".md", ".log", ".json", ".xml",
                ".html", ".py", ".ps1", ".sql", ".yaml", ".yml"
            )

            if parts and parts[-1].lower() in supported_extensions:
                search_extension = parts[-1].lower()
                payload = payload.rsplit(maxsplit=1)[0]
                parts = payload.split()

            if parts and parts[-1].lower() in valid_locations:
                search_location = parts[-1].lower()
                payload = payload.rsplit(maxsplit=1)[0]

            search_phrase = payload.strip().strip('"')

            if len(search_phrase) < 2:
                print("Usage: /searchcontent <phrase> [location] [.pdf]")
                continue

            document_tool = "search_document_content"
            document_arguments = {
                "query": search_phrase,
                "location": search_location,
                "extension": search_extension
            }

        elif (
            any(phrase in normalized_file_query for phrase in (
                "search inside", "search within", "find text in",
                "look inside"
            ))
            and " for " in normalized_file_query
        ):
            search_phrase = user.rsplit(" for ", 1)[1].strip().strip('"')
            search_extension = ""

            if "pdf" in normalized_file_query:
                search_extension = ".pdf"
            elif "docx" in normalized_file_query or "word document" in normalized_file_query:
                search_extension = ".docx"
            elif "xlsx" in normalized_file_query or "spreadsheet" in normalized_file_query:
                search_extension = ".xlsx"

            if len(search_phrase) >= 2:
                document_tool = "search_document_content"
                document_arguments = {
                    "query": search_phrase,
                    "location": requested_location,
                    "extension": search_extension
                }

        elif normalized_file_query.startswith((
            "read this document:", "read document:", "read this file:"
        )):
            requested_path = user.split(":", 1)[1].strip().strip('"')

            if requested_path:
                document_tool = "read_document"
                document_arguments = {"path": requested_path}

        if document_tool:
            print("\nDIABLO DOCUMENT INTELLIGENCE")
            try:
                print(str(run_tool(document_tool, document_arguments)))
            except Exception as document_error:
                print(
                    "DOCUMENT INTELLIGENCE ERROR:",
                    type(document_error).__name__,
                    str(document_error)
                )
            continue

        if file_tool:
            print("\nDIABLO SMART FILE INTELLIGENCE")
            try:
                file_result = run_tool(file_tool, file_arguments)
                print(str(file_result))
            except Exception as file_error:
                print(
                    "FILE INTELLIGENCE ERROR:",
                    type(file_error).__name__,
                    str(file_error)
                )
            continue

                # DIRECT FILE DISPLAY: bypass the AI for explicit folder-list requests.
        normalized_user = user.lower().strip()
        requested_folder = None

        folder_aliases = {
            "desktop": ("desktop",),
            "documents": ("documents",),
            "downloads": ("downloads", "download", "dowloads")
        }

        if normalized_user.startswith("/files "):
            requested_name = normalized_user.split(maxsplit=1)[1].strip()
            for folder, aliases in folder_aliases.items():
                if requested_name in aliases:
                    requested_folder = folder.title()
                    break

            if requested_folder is None:
                print("Use: /files desktop, /files documents, or /files downloads")
                continue

        else:
            listing_phrases = (
                "list", "show", "display", "find all",
                "what is in", "what's in", "contents of",
                "show me the files", "get the files"
            )

            if any(phrase in normalized_user for phrase in listing_phrases):
                for folder, aliases in folder_aliases.items():
                    if any(alias in normalized_user for alias in aliases):
                        requested_folder = folder.title()
                        break

        if requested_folder:
            print(f"\\nDIABLO FILE MANAGER > {requested_folder}")
            try:
                direct_result = run_tool(
                    "list_files",
                    {"path": requested_folder}
                )
                print(str(direct_result))
            except Exception as file_error:
                print("FILE MANAGER ERROR:", type(file_error).__name__, str(file_error))
            continue

        messages = _trim_messages(messages, max_tail=8)
        messages.append({"role": "user", "content": user})

        seen_calls = set()
        last_tool_result = ""
        for _ in range(8):
            response = call_model()
            message = response.choices[0].message

            messages.append(message.model_dump(exclude_none=True))

            if not message.tool_calls:
                raw_reply = (message.content or "").strip()
                if not raw_reply:
                    raw_reply = last_tool_result or "Done."
                cleaned = re.sub(r"\*\*(.*?)\*\*", r"\1", raw_reply)
                print("\nAI > " + cleaned)
                _say(cleaned)
                break

            for call in message.tool_calls:
                name = call.function.name

                try:
                    arguments = json.loads(call.function.arguments or "{}")
                    sig = (name, json.dumps(_normalize_unicode_hyphens(arguments), sort_keys=True))
                    if sig in seen_calls:
                        result = (
                            "STOP: This exact tool call was already executed in this turn. "
                            "Do not repeat it; summarize the current result clearly for the user."
                        )
                    else:
                        seen_calls.add(sig)
                        result = execute_tool(name, arguments)
                except json.JSONDecodeError:
                    result = "Invalid tool arguments."
                except Exception as error:
                    result = f"Action failed: {error}"

                last_tool_result = str(result)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": last_tool_result[:2200]
                })
        else:
            msg = "I reached the execution limit for this request."
            print("\nAI > " + msg)
            _say(msg)

        messages = _trim_messages(messages, max_tail=12)

    except KeyboardInterrupt:
        print("\nOperator stopped.")
        break

    except Exception as error:
        print("\nSomething went wrong:", type(error).__name__, str(error))
        print("HTTP STATUS:", getattr(error, "status_code", "not provided"))
        print("API DETAILS:", getattr(error, "body", "not provided"))
        response = getattr(error, "response", None)
        if response is not None:
            try:
                print("API RESPONSE:", response.text[:2000])
            except Exception:
                pass
