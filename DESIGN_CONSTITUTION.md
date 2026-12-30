# DIABLO — Desktop Design Constitution

This document governs all UI and interaction decisions for DIABLO on Windows.

1. **Windows-Native, Apple-Inspired Craft:** Bring Apple's restraint, clarity, typography discipline, and micro-interaction precision into a genuine Windows desktop application—never imitate macOS traffic lights or fight Windows window controls.
2. **Central Design Tokens (`ui/tokens.css`):** All colors, spacing (4pt/8pt grid), radii, Windows-first typography (`Segoe UI Variable`), icon sizes, shadows, and motion timings live in `ui/tokens.css`.
3. **Real Telemetry Only:** Never display simulated metrics or mark unchecked security settings safe. Live CPU/RAM trends come strictly from real `psutil` readings.
4. **Trust & Transparency:** Preserve all approval workflows, typed destructive confirmations, OS partition locks, and audit logs. Clearly indicate when data stays local vs. when prompts or screen captures are sent to an external AI provider.
5. **Graceful Failure:** Every screen handles loading, empty, error (plain language + Retry + expandable Technical Details), and backend disconnected states without duplicate errors.
6. **Responsive & Accessible:** Support small/snapped windows (`<= 760px` compact icon rail), normal laptop displays, maximized ultrawide screens, Dark & Light themes, keyboard shortcuts (`Alt+1`–`Alt+9`, `Esc`, Arrow tabs), modal focus traps, and `prefers-reduced-motion`.
