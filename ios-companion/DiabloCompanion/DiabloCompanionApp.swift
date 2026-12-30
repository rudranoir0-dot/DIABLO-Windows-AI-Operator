import SwiftUI

@main
struct DiabloCompanionApp: App {
    @StateObject private var api = DiabloAPIClient()

    var body: some Scene {
        WindowGroup {
            TabView {
                OverviewView()
                    .tabItem { Label("Overview", systemImage: "gauge.with.dots.needle.33percent") }

                SecurityAlertsView()
                    .tabItem { Label("Security", systemImage: "checkmark.shield") }

                AssistantView()
                    .tabItem { Label("Assistant", systemImage: "bubble.left.and.text.bubble.right") }

                SettingsView()
                    .tabItem { Label("Settings", systemImage: "gearshape") }
            }
            .environmentObject(api)
            .sheet(item: $api.pendingApproval) { approval in
                ApprovalSheetView(approval: approval)
                    .environmentObject(api)
                    .presentationDetents([.medium, .large])
            }
        }
    }
}
