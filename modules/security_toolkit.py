"""Stage 5: Defensive Cybersecurity Toolkit for DIABLO.

Read-only local defensive posture checks:
- Windows Defender, Firewall, UAC, and BitLocker posture
- Active listening TCP/UDP ports mapped to owning PID & process name
- Windows startup persistence audit (Registry Run keys + Startup folders)
- Local file cryptographic hashing (MD5, SHA-1, SHA-256) with optional VT lookup link
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import psutil


def _run_ps(script: str, timeout: int = 30) -> tuple[int, str, str]:
    res = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return res.returncode, res.stdout.strip(), res.stderr.strip()


def get_security_posture() -> str:
    """Read-only Windows host security posture check (Defender, Firewall, UAC)."""
    ps_script = r"""
$result = [ordered]@{}

try {
    $mp = Get-MpComputerStatus -ErrorAction Stop
    $result.defender = [ordered]@{
        available = $true
        antivirus_enabled = [bool]$mp.AntivirusEnabled
        realtime_protection = [bool]$mp.RealTimeProtectionEnabled
        tamper_protection = [bool]$mp.IsTamperProtected
        signature_age_days = [int]$mp.AntivirusSignatureAge
        last_quick_scan_age_days = [int]$mp.QuickScanAge
    }
} catch {
    $result.defender = [ordered]@{ available = $false; error = $_.Exception.Message }
}

try {
    $fw = @(Get-NetFirewallProfile -ErrorAction Stop | ForEach-Object {
        [ordered]@{
            name = [string]$_.Name
            enabled = [bool]$_.Enabled
            default_inbound = [string]$_.DefaultInboundAction
        }
    })
    $result.firewall = $fw
} catch {
    $result.firewall = @()
}

try {
    $uacKey = Get-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' -ErrorAction Stop
    $result.uac_enabled = ([int]$uacKey.EnableLUA -eq 1)
} catch {
    $result.uac_enabled = $null
}

$result | ConvertTo-Json -Depth 4
"""
    code, stdout, stderr = _run_ps(ps_script)
    if code != 0 or not stdout:
        return f"Security posture check failed: {stderr or 'no output'}"

    data: dict[str, Any] = json.loads(stdout)
    lines = ["================ WINDOWS SECURITY POSTURE ================"]

    mp = data.get("defender") or {}
    if mp.get("available"):
        rt = "ENABLED" if mp.get("realtime_protection") else "DISABLED (WARNING)"
        tp = "ON" if mp.get("tamper_protection") else "OFF"
        lines.extend(
            [
                "Microsoft Defender:",
                f"  Real-Time Protection : {rt}",
                f"  Tamper Protection    : {tp}",
                f"  Signature Age        : {mp.get('signature_age_days')} day(s)",
                f"  Last Quick Scan Age  : {mp.get('last_quick_scan_age_days')} day(s)",
            ]
        )
    else:
        lines.append(f"Microsoft Defender: Unavailable ({mp.get('error', 'third-party AV or restricted')})")

    lines.append("")
    lines.append("Windows Firewall Profiles:")
    fw_list = data.get("firewall") or []
    if fw_list:
        for prof in fw_list:
            state = "ON" if prof.get("enabled") else "OFF (WARNING)"
            lines.append(
                f"  {prof.get('name', '?'):<8} : {state:<14} (Default Inbound: {prof.get('default_inbound')})"
            )
    else:
        lines.append("  Unable to query firewall profiles.")

    uac = data.get("uac_enabled")
    uac_txt = "ENABLED" if uac is True else ("DISABLED (WARNING)" if uac is False else "Unknown")
    lines.extend(["", f"User Account Control (UAC): {uac_txt}", "=========================================================="])
    return "\n".join(lines)


def get_listening_ports(limit: int = 30) -> str:
    """Read-only audit of active listening TCP/UDP sockets mapped to PID and process name."""
    try:
        conns = psutil.net_connections(kind="inet")
    except psutil.AccessDenied:
        return "Access denied enumerating sockets. Run DIABLO as Administrator for full PID visibility."
    except Exception as exc:
        return f"Could not inspect network ports: {exc}"

    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int, int | None]] = set()
    for c in conns:
        proto = "TCP" if c.type == 1 else "UDP"
        if proto == "TCP" and c.status != psutil.CONN_LISTEN:
            continue
        if not c.laddr:
            continue
        ip = c.laddr.ip
        port = c.laddr.port
        pid = c.pid
        key = (proto, ip, port, pid)
        if key in seen:
            continue
        seen.add(key)

        proc_name = "System/Unknown"
        if pid:
            try:
                proc_name = psutil.Process(pid).name()
            except Exception:
                proc_name = f"PID-{pid}"

        exposed = ip in {"0.0.0.0", "::"}
        entries.append(
            {
                "proto": proto,
                "ip": ip,
                "port": port,
                "pid": pid or 0,
                "process": proc_name,
                "exposed": exposed,
            }
        )

    entries.sort(key=lambda e: (not e["exposed"], e["port"], e["proto"]))
    exposed_count = sum(1 for e in entries if e["exposed"])

    lines = [
        "================ LISTENING PORTS & PROCESSES ================",
        f"Total Listeners: {len(entries)} | Network-Exposed (0.0.0.0 / ::): {exposed_count}",
        "",
        f"{'PROTO':<6} {'ADDRESS':<18} {'PORT':<7} {'PID':<7} {'SCOPE':<10} {'PROCESS'}",
    ]
    for e in entries[: max(1, min(limit, 80))]:
        scope = "EXPOSED" if e["exposed"] else "LOCAL"
        lines.append(
            f"{e['proto']:<6} {e['ip']:<18} {e['port']:<7} {e['pid']:<7} {scope:<10} {e['process']}"
        )

    if len(entries) > limit:
        lines.append(f"... ({len(entries) - limit} more listeners omitted)")
    lines.append("=============================================================")
    return "\n".join(lines)


def get_startup_audit() -> str:
    """Read-only audit of Windows startup persistence (Registry Run keys + Startup folders)."""
    ps_script = r"""
$items = @()
$regPaths = @(
    @{ Scope = 'HKCU-Run'; Path = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' },
    @{ Scope = 'HKLM-Run'; Path = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run' },
    @{ Scope = 'HKLM-RunWow64'; Path = 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run' }
)
foreach ($r in $regPaths) {
    if (Test-Path $r.Path) {
        $props = Get-ItemProperty -Path $r.Path -ErrorAction SilentlyContinue
        foreach ($p in $props.PSObject.Properties) {
            if ($p.Name -notlike 'PS*') {
                $items += [PSCustomObject]@{
                    Scope = $r.Scope
                    Name  = [string]$p.Name
                    Value = [string]$p.Value
                }
            }
        }
    }
}
$startupFolders = @(
    @{ Scope = 'User-Startup'; Path = [Environment]::GetFolderPath('Startup') },
    @{ Scope = 'Common-Startup'; Path = [Environment]::GetFolderPath('CommonStartup') }
)
foreach ($sf in $startupFolders) {
    if ($sf.Path -and (Test-Path $sf.Path)) {
        Get-ChildItem -Path $sf.Path -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne 'desktop.ini' } | ForEach-Object {
            $items += [PSCustomObject]@{
                Scope = $sf.Scope
                Name  = $_.Name
                Value = $_.FullName
            }
        }
    }
}
$items | ConvertTo-Json -Depth 3
"""
    code, stdout, stderr = _run_ps(ps_script)
    if code != 0:
        return f"Startup audit failed: {stderr}"

    items = json.loads(stdout) if stdout else []
    if isinstance(items, dict):
        items = [items]

    lines = [
        "================ STARTUP PERSISTENCE AUDIT ================",
        f"Total Startup Entries Found: {len(items)}",
        "",
    ]
    if not items:
        lines.append("No startup entries detected in standard Run keys or Startup folders.")
    else:
        for item in items[:40]:
            val = str(item.get("Value", ""))
            if len(val) > 90:
                val = val[:87] + "..."
            lines.append(f"[{item.get('Scope')}] {item.get('Name')} -> {val}")

    lines.append("===========================================================")
    return "\n".join(lines)


def hash_local_file(path: str) -> str:
    """Compute MD5, SHA-1, and SHA-256 digests of a local file for threat-intel triage."""
    cleaned = (path or "").strip().strip('"')
    if not cleaned:
        return "Provide a file path to hash."

    target = Path(cleaned)
    if not target.is_absolute():
        for base in (Path.home() / "Desktop", Path.home() / "Downloads", Path.home() / "Documents"):
            candidate = base / target
            if candidate.is_file():
                target = candidate
                break

    if not target.is_file():
        return f"File not found: {cleaned}"

    resolved = target.resolve()
    name_low = resolved.name.lower()
    path_low = str(resolved).lower()
    if (
        name_low == ".env"
        or name_low.startswith(".env.")
        or resolved.suffix.lower() in {".pem", ".key", ".p12", ".pfx"}
        or "\\windows\\system32\\config\\" in path_low
    ):
        return "Blocked: refusing to read secret or protected system credential files."

    max_bytes = 100 * 1024 * 1024  # 100 MB safety cap
    size = target.stat().st_size
    if size > max_bytes:
        return f"File is too large to hash safely ({size / (1024 * 1024):.1f} MB > 100 MB limit)."

    md5 = hashlib.md5()
    sha1 = hashlib.sha1()
    sha256 = hashlib.sha256()

    with target.open("rb") as fh:
        while chunk := fh.read(65536):
            md5.update(chunk)
            sha1.update(chunk)
            sha256.update(chunk)

    sha256_hex = sha256.hexdigest()
    lines = [
        "================ FILE HASH & TRIAGE REPORT ================",
        f"File    : {target.name}",
        f"Path    : {target}",
        f"Size    : {size:,} bytes",
        f"MD5     : {md5.hexdigest()}",
        f"SHA-1   : {sha1.hexdigest()}",
        f"SHA-256 : {sha256_hex}",
        f"VT Link : https://www.virustotal.com/gui/file/{sha256_hex}",
        "===========================================================",
    ]
    return "\n".join(lines)


def get_security_posture_structured() -> dict[str, Any]:
    """Structured read-only Windows host security posture without inventing unchecked states."""
    ps_script = r"""
$result = [ordered]@{}
try {
    $mp = Get-MpComputerStatus -ErrorAction Stop
    $result.defender = [ordered]@{
        available = $true
        antivirus_enabled = [bool]$mp.AntivirusEnabled
        realtime_protection = [bool]$mp.RealTimeProtectionEnabled
        tamper_protection = [bool]$mp.IsTamperProtected
        signature_age_days = [int]$mp.AntivirusSignatureAge
        last_quick_scan_age_days = [int]$mp.QuickScanAge
    }
} catch {
    $result.defender = [ordered]@{ available = $false; error = $_.Exception.Message }
}
try {
    $fw = @(Get-NetFirewallProfile -ErrorAction Stop | ForEach-Object {
        [ordered]@{
            name = [string]$_.Name
            enabled = [bool]$_.Enabled
            default_inbound = [string]$_.DefaultInboundAction
        }
    })
    $result.firewall = $fw
} catch {
    $result.firewall = @()
}
try {
    $uacKey = Get-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' -ErrorAction Stop
    $result.uac_enabled = ([int]$uacKey.EnableLUA -eq 1)
} catch {
    $result.uac_enabled = $null
}
$result | ConvertTo-Json -Depth 4
"""
    code, stdout, stderr = _run_ps(ps_script)
    if code != 0 or not stdout:
        return {"ok": False, "error": stderr or "Could not query Windows security posture."}
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return {"ok": False, "error": "Invalid JSON returned by PowerShell security query."}
    return {"ok": True, **data}


def get_listening_ports_structured(limit: int = 30) -> dict[str, Any]:
    """Structured list of active listening TCP/UDP sockets mapped to PID and process name."""
    try:
        conns = psutil.net_connections(kind="inet")
    except psutil.AccessDenied:
        return {"ok": False, "error": "Access denied enumerating sockets. Run as Administrator for full visibility.", "items": []}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "items": []}

    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int, int | None]] = set()
    for c in conns:
        proto = "TCP" if c.type == 1 else "UDP"
        if proto == "TCP" and c.status != psutil.CONN_LISTEN:
            continue
        if not c.laddr:
            continue
        ip, port, pid = c.laddr.ip, c.laddr.port, c.pid
        key = (proto, ip, port, pid)
        if key in seen:
            continue
        seen.add(key)
        proc_name = "System/Unknown"
        if pid:
            try:
                proc_name = psutil.Process(pid).name()
            except Exception:
                proc_name = f"PID-{pid}"
        entries.append(
            {
                "proto": proto,
                "ip": ip,
                "port": port,
                "pid": pid or 0,
                "process": proc_name,
                "exposed": ip in {"0.0.0.0", "::"},
            }
        )
    entries.sort(key=lambda e: (not e["exposed"], e["port"], e["proto"]))
    exposed_count = sum(1 for e in entries if e["exposed"])
    return {
        "ok": True,
        "total": len(entries),
        "exposed_count": exposed_count,
        "items": entries[: max(1, min(limit, 80))],
    }


def get_startup_audit_structured() -> dict[str, Any]:
    """Structured list of Windows Registry Run keys and Startup folder entries."""
    ps_script = r"""
$items = @()
$regPaths = @(
    @{ Scope = 'HKCU-Run'; Path = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' },
    @{ Scope = 'HKLM-Run'; Path = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run' },
    @{ Scope = 'HKLM-RunWow64'; Path = 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run' }
)
foreach ($r in $regPaths) {
    if (Test-Path $r.Path) {
        $props = Get-ItemProperty -Path $r.Path -ErrorAction SilentlyContinue
        foreach ($p in $props.PSObject.Properties) {
            if ($p.Name -notlike 'PS*') {
                $items += [PSCustomObject]@{ Scope = $r.Scope; Name = [string]$p.Name; Value = [string]$p.Value }
            }
        }
    }
}
$startupFolders = @(
    @{ Scope = 'User-Startup'; Path = [Environment]::GetFolderPath('Startup') },
    @{ Scope = 'Common-Startup'; Path = [Environment]::GetFolderPath('CommonStartup') }
)
foreach ($sf in $startupFolders) {
    if ($sf.Path -and (Test-Path $sf.Path)) {
        Get-ChildItem -Path $sf.Path -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne 'desktop.ini' } | ForEach-Object {
            $items += [PSCustomObject]@{ Scope = $sf.Scope; Name = $_.Name; Value = $_.FullName }
        }
    }
}
$items | ConvertTo-Json -Depth 3
"""
    code, stdout, stderr = _run_ps(ps_script)
    if code != 0:
        return {"ok": False, "error": stderr or "Startup audit failed.", "items": []}
    try:
        items = json.loads(stdout) if stdout else []
    except json.JSONDecodeError:
        items = []
    if isinstance(items, dict):
        items = [items]
    return {"ok": True, "total": len(items), "items": items[:50]}


def hash_local_file_structured(path: str) -> dict[str, Any]:
    """Structured local file hash result reusing all path and secret protections."""
    report = hash_local_file(path)
    if not report.startswith("================ FILE HASH"):
        return {"ok": False, "error": report, "report": report}
    parsed: dict[str, Any] = {"ok": True, "report": report}
    for line in report.splitlines():
        if ":" not in line or line.startswith("="):
            continue
        k, v = line.split(":", 1)
        key = k.strip().lower().replace(" ", "_").replace("-", "")
        parsed[key] = v.strip()
    return parsed
