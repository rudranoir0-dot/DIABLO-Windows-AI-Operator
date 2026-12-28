"""Safe Windows Disk & Volume Management module for DIABLO.

Provides read-only partition layout inspection, volume merge preflight checks,
Disk Management console launching, and administrator-gated shrink, extend, and
adjacent-volume merge operations with strict OS/data-loss guardrails.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
from typing import Any

PROTECTED_PARTITION_TYPES = {
    "system",
    "reserved",
    "recovery",
    "efi",
    "msr",
}


def is_admin() -> bool:
    """Return True if the current Python process has Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _normalize_drive_letter(drive: str) -> str:
    cleaned = (drive or "").strip().upper().rstrip(":\\/")
    if not re.fullmatch(r"[A-Z]", cleaned):
        raise ValueError(f"Invalid drive letter: '{drive}'. Expected a single letter like 'D' or 'E'.")
    return cleaned


def _format_gb(num_bytes: int | float | None) -> str:
    if not num_bytes or num_bytes <= 0:
        return "0.00 GB"
    return f"{num_bytes / (1024 ** 3):.2f} GB"


def _run_powershell(script: str, timeout: int = 45) -> tuple[int, str, str]:
    result = subprocess.run(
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
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def _query_disk_topology() -> list[dict[str, Any]]:
    """Query Windows disks, partitions, and volumes via Storage PowerShell cmdlets."""
    ps_script = r"""
$disks = @(Get-Disk | Sort-Object Number)
$output = @()
foreach ($d in $disks) {
    $parts = @(Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue | Sort-Object Offset)
    $partList = @()
    foreach ($p in $parts) {
        $vol = $null
        if ($p.DriveLetter) {
            $vol = Get-Volume -DriveLetter $p.DriveLetter -ErrorAction SilentlyContinue
        }
        $partList += [PSCustomObject]@{
            PartitionNumber = [int]$p.PartitionNumber
            DriveLetter     = if ($p.DriveLetter) { [string]$p.DriveLetter } else { "" }
            Offset          = [int64]$p.Offset
            Size            = [int64]$p.Size
            Type            = [string]$p.Type
            IsBoot          = [bool]$p.IsBoot
            IsSystem        = [bool]$p.IsSystem
            FileSystem      = if ($vol) { [string]$vol.FileSystem } else { "" }
            FileSystemLabel = if ($vol) { [string]$vol.FileSystemLabel } else { "" }
            SizeRemaining   = if ($vol) { [int64]$vol.SizeRemaining } else { 0 }
        }
    }
    $output += [PSCustomObject]@{
        Number         = [int]$d.Number
        FriendlyName   = [string]$d.FriendlyName
        PartitionStyle = [string]$d.PartitionStyle
        Size           = [int64]$d.Size
        AllocatedSize  = [int64]$d.AllocatedSize
        LargestFree    = [int64]$d.LargestFreeExtent
        Partitions     = $partList
    }
}
$output | ConvertTo-Json -Depth 5
"""
    code, stdout, stderr = _run_powershell(ps_script)
    if code != 0:
        raise RuntimeError(stderr or f"PowerShell storage query failed (exit {code}).")
    if not stdout:
        return []
    parsed = json.loads(stdout)
    return parsed if isinstance(parsed, list) else [parsed]


def _get_system_drive_letter() -> str:
    sys_drive = os.environ.get("SystemDrive", "C:")
    return sys_drive.strip().upper().rstrip(":\\/") or "C"


def _inspect_drive_contents(drive_letter: str) -> dict[str, Any]:
    """Quickly check whether a mounted drive has visible user files or folders."""
    root = f"{drive_letter}:\\"
    if not os.path.exists(root):
        return {"accessible": False, "item_count": 0, "sample_items": []}

    ignored = {"$recycle.bin", "system volume information", "recovery"}
    items: list[str] = []
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                if entry.name.lower() in ignored:
                    continue
                items.append(entry.name)
                if len(items) >= 25:
                    break
    except OSError as exc:
        return {"accessible": False, "error": str(exc), "item_count": -1, "sample_items": []}

    return {
        "accessible": True,
        "item_count": len(items),
        "has_more": len(items) >= 25,
        "sample_items": items[:10],
    }


def _is_protected_partition(part: dict[str, Any]) -> str | None:
    letter = (part.get("DriveLetter") or "").upper()
    ptype = (part.get("Type") or "").lower()
    sys_drive = _get_system_drive_letter()

    if letter == sys_drive:
        return f"Drive {letter}: is the Windows OS system drive and cannot be deleted or merged."
    if part.get("IsBoot") or part.get("IsSystem"):
        return f"Partition {part.get('PartitionNumber')} is marked Boot/System and is protected."
    if any(token in ptype for token in PROTECTED_PARTITION_TYPES):
        return f"Partition {part.get('PartitionNumber')} ({part.get('Type')}) is a protected system/recovery partition."
    return None


def get_disk_layout() -> str:
    """Return a read-only partition map of all physical disks, gaps, and admin status."""
    try:
        disks = _query_disk_topology()
    except Exception as exc:
        return f"Could not inspect disk layout: {exc}"

    if not disks:
        return "No physical disks were reported by Windows Storage Management."

    lines = [
        "================ DISK & PARTITION LAYOUT ================",
        f"Administrator Privileges : {'YES (Elevated)' if is_admin() else 'NO (Read-only; restart PowerShell as Administrator to modify partitions)'}",
        f"Protected OS Drive       : {_get_system_drive_letter()}:",
    ]

    for disk in disks:
        unalloc_total = max(0, disk["Size"] - disk["AllocatedSize"])
        lines.extend(
            [
                "",
                f"Disk {disk['Number']} — {disk['FriendlyName']} ({disk['PartitionStyle']})",
                f"  Total: {_format_gb(disk['Size'])} | Unallocated: {_format_gb(unalloc_total)} | Largest Free Extent: {_format_gb(disk['LargestFree'])}",
            ]
        )
        parts = disk.get("Partitions") or []
        if not parts:
            lines.append("  (No partitions found)")
            continue

        prev_end = 0
        for p in parts:
            gap = p["Offset"] - prev_end
            if prev_end > 0 and gap >= 16 * 1024 * 1024:
                lines.append(f"  [Unallocated Gap]  {_format_gb(gap)}")

            letter = f"{p['DriveLetter']}:" if p["DriveLetter"] else "(no letter)"
            label = f" '{p['FileSystemLabel']}'" if p["FileSystemLabel"] else ""
            fs = p["FileSystem"] or p["Type"]
            free_str = f" | Free: {_format_gb(p['SizeRemaining'])}" if p["DriveLetter"] else ""
            flags = []
            if p["IsBoot"]:
                flags.append("BOOT")
            if p["IsSystem"]:
                flags.append("SYSTEM")
            flag_str = f" [{', '.join(flags)}]" if flags else ""
            lines.append(
                f"  Part {p['PartitionNumber']:<2} | {letter:<11} | {_format_gb(p['Size']):>10} | {fs}{label}{free_str}{flag_str}"
            )
            prev_end = p["Offset"] + p["Size"]

        tail_gap = disk["Size"] - prev_end
        if tail_gap >= 16 * 1024 * 1024:
            lines.append(f"  [Unallocated Space at End]  {_format_gb(tail_gap)}")

    lines.append("=========================================================")
    return "\n".join(lines)


def _evaluate_merge(keep_drive: str, remove_drive: str) -> dict[str, Any]:
    keep = _normalize_drive_letter(keep_drive)
    remove = _normalize_drive_letter(remove_drive)

    if keep == remove:
        return {"ok": False, "reason": "keep_drive and remove_drive must be different drive letters."}

    disks = _query_disk_topology()
    keep_loc = None
    remove_loc = None

    for d in disks:
        parts = d.get("Partitions") or []
        for idx, p in enumerate(parts):
            letter = (p.get("DriveLetter") or "").upper()
            if letter == keep:
                keep_loc = (d, idx, p)
            elif letter == remove:
                remove_loc = (d, idx, p)

    if not keep_loc:
        return {"ok": False, "reason": f"Drive {keep}: was not found."}
    if not remove_loc:
        return {"ok": False, "reason": f"Drive {remove}: was not found."}

    keep_disk, keep_idx, keep_part = keep_loc
    rem_disk, rem_idx, rem_part = remove_loc

    # Guardrail 1: Never delete protected OS / Boot / System / Recovery partitions
    protection_reason = _is_protected_partition(rem_part)
    if protection_reason:
        return {"ok": False, "reason": protection_reason}

    # Guardrail 2: Must be on the same physical disk
    if keep_disk["Number"] != rem_disk["Number"]:
        return {
            "ok": False,
            "reason": (
                f"Drive {keep}: is on Disk {keep_disk['Number']} while Drive {remove}: is on Disk {rem_disk['Number']}. "
                "Standard Windows volumes cannot be merged across separate physical disks."
            ),
        }

    # Guardrail 3: remove_drive must be immediately to the right of keep_drive
    if rem_idx != keep_idx + 1:
        between_desc = ""
        if rem_idx > keep_idx + 1:
            between = keep_disk["Partitions"][keep_idx + 1 : rem_idx]
            names = [f"Part {b['PartitionNumber']} ({b['DriveLetter'] or b['Type']})" for b in between]
            between_desc = f" Blocking partition(s) between them: {', '.join(names)}."
        return {
            "ok": False,
            "reason": (
                f"Drive {remove}: (Part {rem_part['PartitionNumber']}) is not immediately to the right of "
                f"Drive {keep}: (Part {keep_part['PartitionNumber']}). Windows can only extend a partition into "
                f"contiguous unallocated space immediately to its right.{between_desc}"
            ),
        }

    contents = _inspect_drive_contents(remove)
    used_bytes = max(0, rem_part["Size"] - rem_part["SizeRemaining"])

    return {
        "ok": True,
        "disk_number": keep_disk["Number"],
        "keep_drive": keep,
        "remove_drive": remove,
        "keep_part": keep_part,
        "remove_part": rem_part,
        "remove_used_bytes": used_bytes,
        "remove_contents": contents,
        "estimated_final_bytes": keep_part["Size"] + rem_part["Size"],
    }


def plan_volume_merge(keep_drive: str, remove_drive: str) -> str:
    """Read-only preflight check showing whether two drives can be safely merged in Windows."""
    try:
        plan = _evaluate_merge(keep_drive, remove_drive)
    except Exception as exc:
        return f"Merge preflight check failed: {exc}"

    if not plan["ok"]:
        return f"Cannot merge {keep_drive.upper()}: and {remove_drive.upper()}: — {plan['reason']}"

    keep = plan["keep_drive"]
    rem = plan["remove_drive"]
    contents = plan["remove_contents"]
    has_files = contents.get("item_count", 0) != 0

    lines = [
        f"MERGE PREFLIGHT PLAN: {keep}: + {rem}: (Disk {plan['disk_number']})",
        f"- Keep Volume    : {keep}: ({_format_gb(plan['keep_part']['Size'])}, {plan['keep_part']['FileSystem']})",
        f"- Remove Volume  : {rem}: ({_format_gb(plan['remove_part']['Size'])}, {plan['remove_part']['FileSystem']})",
        f"- Estimated Size : ~{_format_gb(plan['estimated_final_bytes'])} for {keep}: after merge",
        f"- Adjacency      : Verified ({rem}: is immediately to the right of {keep}: on Disk {plan['disk_number']})",
        f"- Admin Status   : {'Elevated (ready)' if is_admin() else 'NOT elevated (must run DIABLO in an Administrator terminal to execute)'}",
    ]

    if has_files:
        sample = ", ".join(contents.get("sample_items", [])) or "(unable to enumerate)"
        lines.extend(
            [
                f"- DATA WARNING   : {rem}: is NOT empty (~{_format_gb(plan['remove_used_bytes'])} used; items found: {sample}).",
                f"  IMPORTANT: Merging deletes partition {rem}: before extending {keep}:. Move or back up all files from {rem}: to {keep}: first!",
            ]
        )
    else:
        lines.append(f"- Volume Status  : {rem}: appears empty (safe to remove and extend into {keep}:).")

    return "\n".join(lines)


def shrink_volume(drive_letter: str, shrink_mb: int) -> str:
    """Non-destructively shrink a volume by shrink_mb megabytes (requires Administrator)."""
    try:
        letter = _normalize_drive_letter(drive_letter)
    except ValueError as exc:
        return str(exc)

    if not isinstance(shrink_mb, int) or shrink_mb < 64:
        return "shrink_mb must be an integer of at least 64 MB."

    if not is_admin():
        return (
            "Administrator privileges are required to shrink a disk partition. "
            "Right-click PowerShell -> 'Run as Administrator', launch DIABLO, and retry."
        )

    ps_script = f"""
$p = Get-Partition -DriveLetter '{letter}' -ErrorAction Stop
$sup = Get-PartitionSupportedSize -DriveLetter '{letter}' -ErrorAction Stop
$target = [int64]$p.Size - ([int64]{shrink_mb} * 1MB)
if ($target -lt $sup.SizeMin) {{
    $maxShrinkMB = [math]::Floor(($p.Size - $sup.SizeMin) / 1MB)
    Write-Error "Cannot shrink {letter}: by {shrink_mb} MB. Maximum safe shrink is $maxShrinkMB MB."
    exit 2
}}
Resize-Partition -DriveLetter '{letter}' -Size $target -ErrorAction Stop
$after = Get-Partition -DriveLetter '{letter}'
Write-Output ("Shrank {letter}: successfully. New size: " + [math]::Round($after.Size / 1GB, 2) + " GB")
"""
    code, stdout, stderr = _run_powershell(ps_script, timeout=120)
    if code != 0:
        return f"Shrink failed: {stderr or stdout}"
    return stdout


def extend_volume(drive_letter: str, extend_mb: int = 0) -> str:
    """Extend a volume into immediately adjacent unallocated space (extend_mb=0 uses maximum available)."""
    try:
        letter = _normalize_drive_letter(drive_letter)
    except ValueError as exc:
        return str(exc)

    if not isinstance(extend_mb, int) or extend_mb < 0:
        return "extend_mb must be 0 (for maximum) or a positive integer."

    if not is_admin():
        return (
            "Administrator privileges are required to extend a disk partition. "
            "Right-click PowerShell -> 'Run as Administrator', launch DIABLO, and retry."
        )

    ps_script = f"""
$p = Get-Partition -DriveLetter '{letter}' -ErrorAction Stop
$sup = Get-PartitionSupportedSize -DriveLetter '{letter}' -ErrorAction Stop
$maxAddMB = [math]::Floor(($sup.SizeMax - $p.Size) / 1MB)
if ($maxAddMB -lt 1) {{
    Write-Error "No contiguous unallocated space is available immediately to the right of {letter}:."
    exit 2
}}
if ({extend_mb} -eq 0) {{
    $target = $sup.SizeMax
}} else {{
    $target = [int64]$p.Size + ([int64]{extend_mb} * 1MB)
    if ($target -gt $sup.SizeMax) {{
        Write-Error "Requested +{extend_mb} MB exceeds available adjacent unallocated space ($maxAddMB MB)."
        exit 2
    }}
}}
Resize-Partition -DriveLetter '{letter}' -Size $target -ErrorAction Stop
$after = Get-Partition -DriveLetter '{letter}'
Write-Output ("Extended {letter}: successfully. New size: " + [math]::Round($after.Size / 1GB, 2) + " GB")
"""
    code, stdout, stderr = _run_powershell(ps_script, timeout=120)
    if code != 0:
        return f"Extend failed: {stderr or stdout}"
    return stdout


def merge_adjacent_volumes(
    keep_drive: str,
    remove_drive: str,
    allow_non_empty: bool = False,
) -> str:
    """Delete remove_drive and extend immediately-left keep_drive into the freed space.

    Hard safety guardrails:
    - Requires Administrator privileges.
    - Blocks OS/Boot/System/Recovery partitions.
    - Requires both volumes on the same disk with remove_drive immediately right of keep_drive.
    - Blocks non-empty remove_drive unless allow_non_empty is explicitly True.
    """
    try:
        plan = _evaluate_merge(keep_drive, remove_drive)
    except Exception as exc:
        return f"Merge validation failed: {exc}"

    if not plan["ok"]:
        return f"Merge blocked: {plan['reason']}"

    keep = plan["keep_drive"]
    rem = plan["remove_drive"]
    has_files = plan["remove_contents"].get("item_count", 0) != 0

    if has_files and not allow_non_empty:
        sample = ", ".join(plan["remove_contents"].get("sample_items", [])) or "files detected"
        return (
            f"SAFETY BLOCK: Drive {rem}: is NOT empty ({sample}). "
            f"Move or back up your files from {rem}: to {keep}: first, or explicitly confirm "
            "deletion of the data on that partition before merging."
        )

    if not is_admin():
        return (
            f"Administrator privileges are required to merge {keep}: and {rem}:. "
            "Close DIABLO, open PowerShell as Administrator, run DIABLO again, and retry."
        )

    ps_script = f"""
Remove-Partition -DriveLetter '{rem}' -Confirm:$false -ErrorAction Stop
Start-Sleep -Seconds 2
$sup = Get-PartitionSupportedSize -DriveLetter '{keep}' -ErrorAction Stop
Resize-Partition -DriveLetter '{keep}' -Size $sup.SizeMax -ErrorAction Stop
$after = Get-Partition -DriveLetter '{keep}'
Write-Output ("Merged {rem}: into {keep}: successfully. New {keep}: size is " + [math]::Round($after.Size / 1GB, 2) + " GB")
"""
    code, stdout, stderr = _run_powershell(ps_script, timeout=180)
    if code != 0:
        return f"Volume merge failed: {stderr or stdout}"
    return stdout + "\n\n" + get_disk_layout()


def open_disk_management() -> str:
    """Launch the built-in Windows Disk Management console (diskmgmt.msc)."""
    try:
        subprocess.Popen(["mmc.exe", "diskmgmt.msc"])
        return "Launched Windows Disk Management (diskmgmt.msc)."
    except Exception as exc:
        return f"Could not open Windows Disk Management: {exc}"
