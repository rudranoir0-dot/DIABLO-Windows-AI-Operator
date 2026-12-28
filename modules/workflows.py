"""Stage 3: Composable Read-Only Multi-Step Workflow Engine for DIABLO."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from modules.disk_manager import get_disk_layout
from modules.security_toolkit import (
    get_listening_ports,
    get_security_posture,
    get_startup_audit,
)

BASE_DIR = Path(__file__).resolve().parents[1]
REPORTS_DIR = BASE_DIR / "logs"


def _save_markdown_brief(prefix: str, title: str, sections: list[tuple[str, str]]) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_file = REPORTS_DIR / f"{prefix}_{stamp}.md"
    lines = [
        f"# {title}",
        "",
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    for heading, body in sections:
        lines.extend([f"## {heading}", "", "```text", body.strip(), "```", ""])
    out_file.write_text("\n".join(lines), encoding="utf-8")
    return out_file


def run_morning_brief(system_report_fn=None, save_report: bool = True) -> str:
    """Run a chained read-only workflow: System Health + Disk Layout + Security Posture + Open Ports."""
    sections: list[tuple[str, str]] = []
    if callable(system_report_fn):
        sections.append(("System Health", str(system_report_fn())))
    sections.append(("Disk & Partition Layout", get_disk_layout()))
    sections.append(("Windows Security Posture", get_security_posture()))
    sections.append(("Top Listening Ports", get_listening_ports(limit=15)))

    saved_line = ""
    if save_report:
        out_path = _save_markdown_brief("diablo_morning_brief", "DIABLO Morning Operator Brief", sections)
        saved_line = f"\nSaved full Markdown brief to: {out_path}"

    preview_blocks = [f"=== {title} ===\n{body}" for title, body in sections]
    return "\n\n".join(preview_blocks) + saved_line


def run_security_audit_workflow(save_report: bool = True) -> str:
    """Run a chained defensive security workflow: Posture + Listening Ports + Startup Persistence."""
    sections = [
        ("Windows Security Posture", get_security_posture()),
        ("Listening Ports & Processes", get_listening_ports(limit=25)),
        ("Startup Persistence Audit", get_startup_audit()),
    ]
    saved_line = ""
    if save_report:
        out_path = _save_markdown_brief("diablo_security_audit", "DIABLO Defensive Security Audit", sections)
        saved_line = f"\nSaved full Markdown security audit to: {out_path}"

    preview_blocks = [f"=== {title} ===\n{body}" for title, body in sections]
    return "\n\n".join(preview_blocks) + saved_line
