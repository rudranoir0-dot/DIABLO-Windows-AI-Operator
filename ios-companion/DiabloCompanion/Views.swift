import SwiftUI

struct OverviewView: View {
    @EnvironmentObject private var api: DiabloAPIClient

    var body: some View {
        NavigationStack {
            List {
                if let t = api.telemetry {
                    Section("Host Status") {
                        LabeledContent("Device", value: t.hostname)
                        LabeledContent("System", value: t.osLabel)
                        LabeledContent("Uptime", value: t.uptime)
                        LabeledContent("AI Model", value: t.model)
                    }
                    Section("Resources") {
                        metricRow("CPU", percent: t.cpuPercent)
                        metricRow("Memory", percent: t.ramPercent, detail: "\(t.ramUsedGb) / \(t.ramTotalGb) GB")
                        metricRow("Storage (C:)", percent: t.storagePercent, detail: "\(t.storageFreeGb) GB free")
                        LabeledContent("Network", value: "↓ \(t.netRecvMb) MB  ↑ \(t.netSentMb) MB")
                            .monospacedDigit()
                    }
                } else {
                    Section {
                        Text(api.lastError ?? "Pull down to connect to your Windows DIABLO host.")
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("Overview")
            .refreshable { await api.refreshTelemetry() }
            .task { await api.refreshTelemetry() }
        }
    }

    private func metricRow(_ title: String, percent: Int, detail: String? = nil) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(title)
                Spacer()
                Text("\(percent)%")
                    .fontWeight(.semibold)
                    .monospacedDigit()
            }
            ProgressView(value: Double(percent), total: 100)
                .tint(percent >= 88 ? .red : (percent >= 72 ? .orange : .blue))
            if let detail {
                Text(detail).font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
        }
        .padding(.vertical, 2)
    }
}

struct SecurityAlertsView: View {
    @EnvironmentObject private var api: DiabloAPIClient
    @State private var segment = 0

    var body: some View {
        NavigationStack {
            VStack(spacing: 12) {
                Picker("Section", selection: $segment) {
                    Text("Posture").tag(0)
                    Text("Ports").tag(1)
                    Text("Startup").tag(2)
                }
                .pickerStyle(.segmented)
                .padding(.horizontal)

                ScrollView {
                    Text(currentText)
                        .font(.system(.caption, design: .monospaced))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding()
                }
                .background(Color(.secondarySystemGroupedBackground))
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .padding(.horizontal)
            }
            .navigationTitle("Security")
            .toolbar {
                Button("Refresh") { Task { await api.refreshSecurity() } }
            }
            .task { await api.refreshSecurity() }
        }
    }

    private var currentText: String {
        guard let sec = api.security else { return "Loading Windows security status..." }
        switch segment {
        case 1: return sec.ports
        case 2: return sec.startup
        default: return sec.posture
        }
    }
}

struct AssistantView: View {
    @EnvironmentObject private var api: DiabloAPIClient
    @State private var draft = ""

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        ForEach(api.messages) { msg in
                            HStack {
                                if msg.isUser { Spacer() }
                                Text(msg.text)
                                    .padding(11)
                                    .background(msg.isUser ? Color.blue : Color(.secondarySystemGroupedBackground))
                                    .foregroundStyle(msg.isUser ? .white : .primary)
                                    .clipShape(RoundedRectangle(cornerRadius: 12))
                                if !msg.isUser { Spacer() }
                            }
                        }
                        if api.isThinking {
                            HStack(spacing: 8) {
                                ProgressView()
                                Text("Running on Windows host...").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    .padding()
                }

                Divider()
                HStack(spacing: 8) {
                    TextField("Command DIABLO...", text: $draft)
                        .textFieldStyle(.roundedBorder)
                    Button("Send") {
                        let cmd = draft
                        draft = ""
                        Task { await api.sendCommand(cmd) }
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(draft.trimmingCharacters(in: .whitespaces).isEmpty || api.isThinking)
                }
                .padding(12)
            }
            .navigationTitle("Assistant")
        }
    }
}

struct ApprovalSheetView: View {
    @EnvironmentObject private var api: DiabloAPIClient
    let approval: PendingApproval
    @State private var typed = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("Action Requested") {
                    Text(approval.label).font(.headline)
                    Text("Tool: \(approval.toolName)").font(.caption).foregroundStyle(.secondary)
                }
                if let phrase = approval.typedPhrase {
                    Section("Destructive Confirmation") {
                        Text("Type \(phrase) to proceed:").foregroundStyle(.red)
                        TextField(phrase, text: $typed)
                            .autocorrectionDisabled()
                            .textInputAutocapitalization(.characters)
                    }
                }
                Section {
                    Button("Approve Operation") {
                        #if os(iOS)
                        UINotificationFeedbackGenerator().notificationOccurred(.success)
                        #endif
                        Task { await api.decideApproval(id: approval.id, approved: true, typedPhrase: typed) }
                    }
                    .disabled(approval.typedPhrase != nil && typed.trimmingCharacters(in: .whitespaces) != approval.typedPhrase)

                    Button("Deny", role: .destructive) {
                        #if os(iOS)
                        UINotificationFeedbackGenerator().notificationOccurred(.warning)
                        #endif
                        Task { await api.decideApproval(id: approval.id, approved: false) }
                    }
                }
            }
            .navigationTitle("Remote Approval")
        }
    }
}

struct SettingsView: View {
    @EnvironmentObject private var api: DiabloAPIClient

    var body: some View {
        NavigationStack {
            Form {
                Section("Windows Host Connection") {
                    TextField("Host URL (Tailscale / LAN)", text: $api.baseURL)
                        .keyboardType(.URL)
                        .autocorrectionDisabled()
                    SecureField("Device Pairing Token", text: $api.bearerToken)
                }
                Section("Safety Note") {
                    Text("iOS never executes Windows commands locally. All requests run through your authenticated DIABLO Windows engine with approval gates enforced.")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Settings")
        }
    }
}
