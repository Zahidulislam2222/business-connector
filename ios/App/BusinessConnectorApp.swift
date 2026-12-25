import SwiftUI

@main
struct BusinessConnectorApp: App {
    @State private var opened = Result { try Services() }
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            switch opened {
            case .success(let services): Whole(services: services).environment(services).environment(services.shelf)
                .environment(services.go)
            case .failure: CannotOpen { opened = Result { try Services() } }
            }
        }
    }
}

/// The copy cannot be opened, for example because it comes from a newer version. Nothing is emptied.
private struct CannotOpen: View {
    let again: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.medium) {
                Text(Words.cannotOpenTitle).font(.bigTitle).accessibilityAddTraits(.isHeader)
                Text(Words.cannotOpenText)
                MainButton(Words.tryAgain, action: again)
            }.padding(Space.large)
        }
        .background(Tint.bench)
        .modifier(ClockGround())
    }
}

private struct Whole: View {
    let services: Services
    @Environment(\.scenePhase) private var phase
    @Environment(\.colorScheme) private var look
    @State private var started = false

    var body: some View {
        @Bindable var services = services
        AppScreens()
            .tint(Tint.brand)
            .foregroundStyle(Tint.ink)
            .environment(\.look, look)
            .task {
                if started { return }
                started = true
                services.start()
            }
            .task(id: phase == .background) {
                if phase != .background { await services.courier.whileOpen() }
            }
            .onChange(of: phase) { old, new in
                if new == .background { services.leave() }
                if new == .active { Task { await services.reminding.look() } }
            }
            // Another business, or none: nothing of the one before stays on the screen.
            .onChange(of: services.shelf.small?.business) { old, _ in if old != nil { services.go.paths = [:] } }
            .onChange(of: services.reminding.opened, initial: true) {
                if services.reminding.opened { services.go.showReminders() }
                services.reminding.opened = false
            }
            .task(id: Plan(services)) {
                await services.reminding.plan(services.shelf.documents.map(\.value), services.shelf.profile)
            }
            .alert(Words.notSavedTitle, isPresented: $services.notSaved) {
                Button(Words.understood, role: .cancel) {}
            } message: { Text(Words.notSavedText) }
    }

    /// When any of this changes, the coming mornings are planned again.
    private struct Plan: Equatable {
        let documents: [Seen<Document>]
        let profile: Profile?
        let allowed: Bool

        @MainActor init(_ services: Services) {
            documents = services.shelf.documents
            profile = services.shelf.profile
            allowed = services.reminding.allowed
        }
    }
}
