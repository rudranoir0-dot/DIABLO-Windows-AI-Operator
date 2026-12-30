import Foundation
import SwiftUI

struct TelemetrySnapshot: Decodable {
    let status: String
    let cpuPercent: Int
    let ramPercent: Int
    let ramUsedGb: Double
    let ramTotalGb: Double
    let storagePercent: Int
    let storageFreeGb: Double
    let storageTotalGb: Double
    let netRecvMb: Double
    let netSentMb: Double
    let uptime: String
    let hostname: String
    let osLabel: String
    let model: String

    enum CodingKeys: String, CodingKey {
        case status, uptime, hostname, model
        case cpuPercent = "cpu_percent"
        case ramPercent = "ram_percent"
        case ramUsedGb = "ram_used_gb"
        case ramTotalGb = "ram_total_gb"
        case storagePercent = "storage_percent"
        case storageFreeGb = "storage_free_gb"
        case storageTotalGb = "storage_total_gb"
        case netRecvMb = "net_recv_mb"
        case netSentMb = "net_sent_mb"
        case osLabel = "os_label"
    }
}

struct SecurityOverview: Decodable {
    let posture: String
    let ports: String
    let startup: String
}

struct PendingApproval: Decodable, Identifiable {
    let id: String
    let toolName: String
    let label: String
    let typedPhrase: String?

    enum CodingKeys: String, CodingKey {
        case id, label
        case toolName = "tool_name"
        case typedPhrase = "typed_phrase"
    }
}

struct ChatReply: Decodable {
    let chatId: String?
    let reply: String?
    let pendingApproval: PendingApproval?

    enum CodingKeys: String, CodingKey {
        case reply
        case chatId = "chat_id"
        case pendingApproval = "pending_approval"
    }
}

struct ChatMessageItem: Identifiable {
    let id = UUID()
    let isUser: Bool
    let text: String
}

@MainActor
final class DiabloAPIClient: ObservableObject {
    @Published var baseURL: String = "http://100.64.0.10:8765"
    @Published var bearerToken: String = ""
    @Published var telemetry: TelemetrySnapshot?
    @Published var security: SecurityOverview?
    @Published var messages: [ChatMessageItem] = []
    @Published var pendingApproval: PendingApproval?
    @Published var isThinking: Bool = false
    @Published var lastError: String?

    private var chatId: String?

    private func authorizedRequest(path: String, method: String = "GET", body: Data? = nil) throws -> URLRequest {
        guard let url = URL(string: baseURL.trimmingCharacters(in: .whitespacesAndNewlines) + path) else {
            throw URLError(.badURL)
        }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.timeoutInterval = 30
        if !bearerToken.isEmpty {
            req.setValue("Bearer \(bearerToken)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = body
        }
        return req
    }

    func refreshTelemetry() async {
        do {
            let req = try authorizedRequest(path: "/api/telemetry")
            let (data, _) = try await URLSession.shared.data(for: req)
            telemetry = try JSONDecoder().decode(TelemetrySnapshot.self, from: data)
            lastError = nil
        } catch {
            lastError = error.localizedDescription
        }
    }

    func refreshSecurity() async {
        do {
            let req = try authorizedRequest(path: "/api/security/overview")
            let (data, _) = try await URLSession.shared.data(for: req)
            security = try JSONDecoder().decode(SecurityOverview.self, from: data)
            lastError = nil
        } catch {
            lastError = error.localizedDescription
        }
    }

    func sendCommand(_ text: String) async {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        messages.append(ChatMessageItem(isUser: true, text: trimmed))
        isThinking = true
        defer { isThinking = false }

        do {
            let payload: [String: Any] = ["message": trimmed, "chat_id": chatId as Any, "mode": "diablo", "speak": false]
            let body = try JSONSerialization.data(withJSONObject: payload)
            let req = try authorizedRequest(path: "/api/chat", method: "POST", body: body)
            let (data, _) = try await URLSession.shared.data(for: req)
            let res = try JSONDecoder().decode(ChatReply.self, from: data)
            chatId = res.chatId ?? chatId
            if let approval = res.pendingApproval {
                pendingApproval = approval
            } else if let reply = res.reply {
                messages.append(ChatMessageItem(isUser: false, text: reply))
            }
        } catch {
            messages.append(ChatMessageItem(isUser: false, text: "Connection error: \(error.localizedDescription)"))
        }
    }

    func decideApproval(id: String, approved: Bool, typedPhrase: String = "") async {
        do {
            let payload: [String: Any] = [
                "approval_id": id,
                "approved": approved,
                "typed_confirmation": typedPhrase,
            ]
            let body = try JSONSerialization.data(withJSONObject: payload)
            let req = try authorizedRequest(path: "/api/approve", method: "POST", body: body)
            let (data, _) = try await URLSession.shared.data(for: req)
            let res = try JSONDecoder().decode(ChatReply.self, from: data)
            pendingApproval = nil
            if let reply = res.reply {
                messages.append(ChatMessageItem(isUser: false, text: reply))
            }
        } catch {
            lastError = error.localizedDescription
        }
    }
}
