"""Architect / Dev Co-Pilot Brain & Optional Official Antigravity CLI (agy) Bridge for DIABLO.

Allows DIABLO to:
- Inspect your local portfolio & DIABLO repositories (git status, code reading, code search)
- Run pytest suites across your projects safely
- Escalate complex coding/architecture/cybersecurity questions to a dedicated Architect LLM
- Delegate tasks directly to the official Google Antigravity CLI (`agy`) when installed on PATH
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

APPROVED_PROJECTS: dict[str, Path] = {
    "diablo": Path.home() / "Desktop" / "desktop" / "WindowsAI",
    "windowsai": Path.home() / "Desktop" / "desktop" / "WindowsAI",
    "portfolio": Path.home() / "Cybersecurity-Portfolio",
    "cybersecurity-portfolio": Path.home() / "Cybersecurity-Portfolio",
    "profile": Path.home() / "rudranoir0-dot",
    "rudranoir0-dot": Path.home() / "rudranoir0-dot",
}

CANONICAL_PROJECTS: list[tuple[str, Path]] = [
    ("diablo", Path.home() / "Desktop" / "desktop" / "WindowsAI"),
    ("portfolio", Path.home() / "Cybersecurity-Portfolio"),
    ("profile", Path.home() / "rudranoir0-dot"),
]

CODE_EXTENSIONS = {".py", ".js", ".ts", ".html", ".css", ".md", ".json", ".yml", ".yaml", ".bat", ".sh"}
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules"}

ARCHITECT_SYSTEM_PROMPT = """You are the Senior Software & Cybersecurity Architect advising DIABLO (Windows AI Operator) and its creator RudraNoir.
Speak clearly, directly, and practically like a sharp peer engineer:
- Give concrete root-cause analysis, architecture recommendations, or code fixes.
- Reference exact filenames and functions when code context is supplied.
- Keep answers crisp and easy to understand (especially when read aloud in Voice Mode).
- Stay strictly defensive and ethical on cybersecurity topics.
- Never use decorative Markdown tables unless genuinely needed."""


def _resolve_project(project_name: str) -> Path:
    key = (project_name or "").strip().lower()
    if key in APPROVED_PROJECTS:
        path = APPROVED_PROJECTS[key]
        if path.is_dir():
            return path
        raise FileNotFoundError(f"Registered project folder not found on disk: {path}")

    # Allow referencing subfolders inside Cybersecurity-Portfolio (e.g. '03-Packet-Analyzer')
    portfolio_root = Path.home() / "Cybersecurity-Portfolio"
    if portfolio_root.is_dir() and key:
        for child in portfolio_root.iterdir():
            if child.is_dir() and (child.name.lower() == key or key in child.name.lower()):
                return child

    available = ", ".join(name for name, _ in CANONICAL_PROJECTS)
    raise ValueError(f"Unknown project '{project_name}'. Available projects: {available} (or any subfolder in portfolio).")


def _safe_resolve_inside(root: Path, rel_path: str) -> Path:
    cleaned = (rel_path or "").strip().lstrip("\\/")
    if not cleaned:
        raise ValueError("Provide a relative file path inside the project.")
    resolved = (root / cleaned).resolve()
    root_resolved = root.resolve()
    if root_resolved != resolved and root_resolved not in resolved.parents:
        raise ValueError("Path traversal blocked: requested file is outside the approved project folder.")
    return resolved


def _git_quick_info(repo_dir: Path) -> str:
    if not (repo_dir / ".git").exists():
        return "not a git repo"
    try:
        branch = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip() or "?"
        commit = subprocess.run(
            ["git", "-C", str(repo_dir), "log", "-1", "--oneline"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip() or "no commits"
        dirty = subprocess.run(
            ["git", "-C", str(repo_dir), "status", "-s"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        state = "clean" if not dirty else f"{len(dirty.splitlines())} modified/untracked"
        return f"branch={branch} | {state} | latest: {commit}"
    except Exception:
        return "git info unavailable"


def _find_agy_binary() -> str | None:
    found = shutil.which("agy")
    if found:
        return found
    default_win = Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe"
    if default_win.is_file():
        return str(default_win)
    return None


def list_my_projects() -> str:
    """List RudraNoir's approved local code repositories with live Git branch and commit status."""
    lines = ["================ REGISTERED CODE PROJECTS ================"]
    for alias, path in CANONICAL_PROJECTS:
        if path.is_dir():
            lines.append(f"- {alias:<10} : {path}")
            lines.append(f"  Git        : {_git_quick_info(path)}")
            if alias == "portfolio":
                subs = sorted(p.name for p in path.iterdir() if p.is_dir() and not p.name.startswith("."))
                if subs:
                    lines.append(f"  Modules    : {', '.join(subs)}")
        else:
            lines.append(f"- {alias:<10} : (not found at {path})")

    agy_path = _find_agy_binary()
    lines.extend(
        [
            "",
            f"Antigravity CLI (agy): {'CONNECTED (' + agy_path + ')' if agy_path else 'Not installed (using built-in Architect Brain)'}",
            "==========================================================",
        ]
    )
    return "\n".join(lines)


def inspect_project_code(project: str, filepath: str, start_line: int = 1, max_lines: int = 120) -> str:
    """Safely read bounded lines from a source file inside an approved project repository."""
    try:
        root = _resolve_project(project)
        target = _safe_resolve_inside(root, filepath)
    except Exception as exc:
        return str(exc)

    if not target.is_file():
        return f"File not found: {filepath} inside {root.name}"
    if target.name.lower().startswith(".env") and target.name.lower() != ".env.example":
        return "Blocked: reading secret .env files is not allowed."

    start = max(1, int(start_line))
    limit = max(1, min(int(max_lines), 200))
    all_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    slice_lines = all_lines[start - 1 : start - 1 + limit]

    header = f"FILE: {root.name}/{filepath} (lines {start}-{start + len(slice_lines) - 1} of {len(all_lines)})"
    numbered = [f"{i:>4}: {line}" for i, line in enumerate(slice_lines, start=start)]
    return header + "\n" + "\n".join(numbered)


def search_project_code(project: str, query: str, max_hits: int = 25) -> str:
    """Search code and documentation files inside an approved project folder."""
    cleaned = (query or "").strip()
    if len(cleaned) < 2:
        return "Provide a search term of at least 2 characters."
    try:
        root = _resolve_project(project)
    except Exception as exc:
        return str(exc)

    q_low = cleaned.lower()
    hits: list[str] = []

    for path in root.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.suffix.lower() not in CODE_EXTENSIONS:
            continue
        if path.name.lower().startswith(".env") and path.name.lower() != ".env.example":
            continue
        try:
            text_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines, start=1):
            if q_low in line.lower():
                hits.append(f"{rel}:{line_no}: {line.strip()[:120]}")
                if len(hits) >= max_hits:
                    break
        if len(hits) >= max_hits:
            break

    if not hits:
        return f"No matches for '{cleaned}' in {root.name}."
    return f"Matches for '{cleaned}' in {root.name} ({len(hits)} shown):\n" + "\n".join(hits)


def run_project_tests(project: str) -> str:
    """Run pytest inside an approved project (e.g. 'diablo', '02-Phishing-Email-Analyzer', '03-Packet-Analyzer')."""
    try:
        root = _resolve_project(project)
    except Exception as exc:
        return str(exc)

    py_candidates = [
        root / ".venv" / "Scripts" / "python.exe",
        root / "venv" / "Scripts" / "python.exe",
    ]
    python_exe = next((str(p) for p in py_candidates if p.is_file()), "python")

    try:
        proc = subprocess.run(
            [python_exe, "-m", "pytest", "-v"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return f"Tests in {root.name} timed out after 60s."
    except Exception as exc:
        return f"Could not run pytest in {root.name}: {exc}"

    output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    status = "PASSED" if proc.returncode == 0 else f"FAILED (exit {proc.returncode})"
    return f"PYTEST [{root.name}] — {status}\n{output.strip()[-1800:]}"


def ask_architect(
    question: str,
    clients: dict[str, Any],
    models: dict[str, Any],
    groq_models: list[str],
    project: str = "",
    context_file: str = "",
) -> str:
    """Escalate a coding, debugging, or security architecture question to DIABLO's Architect Brain."""
    cleaned_q = (question or "").strip()
    if not cleaned_q:
        return "Provide a question for the Architect Brain."

    context_blocks: list[str] = []
    if project:
        try:
            root = _resolve_project(project)
            context_blocks.append(f"Project: {root.name} ({_git_quick_info(root)})")
            if context_file:
                context_blocks.append(inspect_project_code(project, context_file, start_line=1, max_lines=140))
        except Exception as exc:
            context_blocks.append(f"Note: {exc}")

    user_content = cleaned_q
    if context_blocks:
        user_content = "\n\n".join(context_blocks) + "\n\nQuestion:\n" + cleaned_q

    # Prefer Gemini for deep architecture reasoning; fall back to Groq model pool
    attempts: list[tuple[str, str]] = []
    if "gemini" in clients and models.get("gemini"):
        attempts.append(("gemini", models["gemini"]))
    for m in groq_models:
        attempts.append(("groq", m))

    errors: list[str] = []
    for provider, model_name in attempts:
        try:
            resp = clients[provider].chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": ARCHITECT_SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                max_completion_tokens=900 if provider == "groq" else None,
                max_tokens=900 if provider == "gemini" else None,
            )
            answer = (resp.choices[0].message.content or "").strip()
            if answer:
                return f"[ARCHITECT // {provider.upper()}:{model_name}]\n{answer}"
        except Exception as exc:
            errors.append(f"{provider}/{model_name}: {type(exc).__name__}")

    return "Architect Brain unavailable right now (" + "; ".join(errors) + ")."


def delegate_to_antigravity(prompt: str, project: str = "diablo", mode: str = "plan") -> str:
    """Delegate a coding or review question to the official Google Antigravity CLI (`agy`).

    Defaults to `--mode plan` (read-only workspace inspection) so non-interactive `--print`
    reviews never stall on shell-command permission prompts.
    """
    cleaned = (prompt or "").strip()
    if not cleaned:
        return "Provide a prompt to send to Antigravity."

    agy_bin = _find_agy_binary()
    if not agy_bin:
        return (
            "The official Antigravity CLI ('agy') is not installed on PATH yet. "
            "Install it from https://antigravity.google to enable direct Antigravity handoff — "
            "or use /architect <your question> right now to talk to DIABLO's built-in Architect Brain."
        )

    try:
        cwd = _resolve_project(project)
    except Exception:
        cwd = Path.home() / "Desktop" / "desktop" / "WindowsAI"

    safe_mode = mode if mode in {"plan", "accept-edits"} else "plan"
    cmd = [
        agy_bin,
        "--print",
        cleaned,
        "--mode",
        safe_mode,
        "--add-dir",
        str(cwd),
        "--print-timeout",
        "90s",
    ]

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=100,
        )
        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        combined = stdout or stderr
        if proc.returncode != 0 and ("login" in combined.lower() or "auth" in combined.lower()):
            return (
                "Antigravity CLI needs sign-in first. Open PowerShell and run: agy login\n"
                f"Details: {combined[:500]}"
            )
        # Strip markdown file:// links so spoken replies sound clean and natural
        import re
        pretty = re.sub(r"\[([^\]]+)\]\(file:///[^)]+\)", r"\1", combined)
        return f"[ANTIGRAVITY // {cwd.name}]\n{pretty[-2000:] or '(completed with no output)'}"
    except subprocess.TimeoutExpired:
        return "Antigravity task exceeded the 90-second wait window."
    except Exception as exc:
        return f"Could not invoke Antigravity CLI: {exc}"
