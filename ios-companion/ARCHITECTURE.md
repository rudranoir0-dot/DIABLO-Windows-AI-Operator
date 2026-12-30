# DIABLO Companion for iPhone — SwiftUI Architecture

A native iOS companion designed around Apple's iOS Human Interface Guidelines.  
iOS cannot execute Windows APIs directly; every inspection and command runs on the Windows DIABLO engine over an authenticated local/VPN channel.

## Security & Connectivity Model

1. **Private Transport Only:** Connect over Tailscale or local Wi-Fi with TLS (never expose `ui_server.py` directly on the public internet).
2. **Per-Device Bearer Token:** Pair once via QR code; store the token in iOS Keychain (`kSecClassGenericPassword`), never in `UserDefaults`.
3. **Zero Implicit Destructive Actions:** Any approval-gated action (closing apps, saving screenshots, organizing folders, disk operations) opens a native iOS `.sheet` requiring explicit Face ID / tap approval (and typed confirmation for destructive disk merges).

## Navigation & Screens (iOS HIG)

- **Bottom `TabView` (4 focused tabs):**
  1. **Overview (`house`)** — Live CPU, Memory, Storage, Network, Uptime, and host connection status (`List(.insetGrouped)`).
  2. **Security (`shield`)** — Live Defender/Firewall/UAC posture, open ports, startup persistence, and security alert notifications.
  3. **Assistant (`bubble.left.and.bubble.right`)** — Native chat composer, speech input, execution state pills, and inline approval trigger.
  4. **Settings (`gearshape`)** — Paired Windows host URL, connection check, notification preferences, and Light/Dark appearance (follows system by default).
- **Native Sheets (`.sheet`):**
  - **Remote Command Approval (`ApprovalSheetView`)** — Displays action summary, warning banner, typed phrase field for destructive actions, and Haptic feedback (`UINotificationFeedbackGenerator`) on approve/deny.
  - **System Status Detail** — Drill-down for Top Processes and Mounted Drives.

## Accessibility & Native Craft

- Full **Dynamic Type** support using semantic SwiftUI text styles (`.headline`, `.subheadline`, `.caption`, `.monospacedDigit()`).
- Automatic **Light & Dark Mode** via system semantic colors (`.primary`, `.secondary`, `.blue`, `.green`, `.orange`, `.red`, `Color(.systemGroupedBackground)`).
- Touch targets >= 44×44 pt, native pull-to-refresh (`.refreshable`), and subtle haptic feedback only on meaningful confirmation boundaries.

## Source Files Included

- `DiabloCompanion/DiabloCompanionApp.swift` — App entry, `TabView`, and global approval sheet presentation.
- `DiabloCompanion/DiabloAPIClient.swift` — `async/await` REST client talking to DIABLO's FastAPI backend.
- `DiabloCompanion/Views.swift` — Native SwiftUI `OverviewView`, `SecurityAlertsView`, `AssistantView`, `ApprovalSheetView`, and `SettingsView`.
