import SwiftUI

/// Saves business details whose change needs the unlock. The server is asked first; it names the fields that need the
/// approval, and the owner sees exactly those.
@MainActor @Observable
final class DetailsSender {
    /// What waits for the unlock: the fields as they will be, and the server's fingerprint of exactly them.
    struct Asked: Identifiable {
        let fields: [String]
        let fingerprint: String
        let profile: Profile
        var id: String { fingerprint }
    }

    let doing = Doing()
    var asked: Asked?

    @ObservationIgnored private var wanted: (() async throws -> (Profile, Int))?
    @ObservationIgnored private var saved: () -> Void = {}

    /// `wanted`: the details and the version they are made on.
    func send(
        _ services: Services, _ wanted: @escaping () async throws -> (Profile, Int), saved: @escaping () -> Void
    ) {
        (self.wanted, self.saved) = (wanted, saved)
        send(services, nil)
    }

    private func send(_ services: Services, _ approval: Approval?) {
        guard let wanted else { return }
        var sent: Profile?
        doing.ask({ () async -> Answer<Profile> in
            await services.sync.run(quick: true)  // smaller changes of this phone that still wait go first
            guard let (profile, version) = try? await wanted() else { return .no(Problem(error: "not_saved")) }
            sent = profile
            return await services.online.saveDetails(profile, version: version, approval)
        }, refused: { problem in
            if problem.error == "approval_needed", let fingerprint = problem.fingerprint, let profile = sent {
                self.asked = Asked(fields: problem.fields, fingerprint: fingerprint, profile: profile)
                return true
            }
            self.asked = nil
            return services.openedPage(problem)
        }) { _ in self.saved() }
    }

    func approve(_ services: Services, _ change: Asked) {
        asked = nil
        Task {
            switch await services.keys.approve(Words.unlockDetails, "details", "profile", change.fingerprint) {
            case .yes(let approval): send(services, approval)
            case .cancelled: doing.trouble = Trouble("not_unlocked")
            // The server answers with the page on which this can be approved.
            case .noKey: send(services, .without(change.fingerprint))
            }
        }
    }

    var words: String? {
        switch doing.trouble?.code {
        case nil: nil
        case "no_signal": Words.detailsNoSignal
        case "not_saved": Words.notSavedText
        default: doing.trouble.map(Say.trouble)
        }
    }
}

extension View {
    /// Shows exactly what will be approved, before the unlock.
    func approves(_ sender: DetailsSender) -> some View { modifier(ApproveDetails(sender: sender)) }
}

private struct ApproveDetails: ViewModifier {
    @Bindable var sender: DetailsSender
    @Environment(Services.self) private var services

    func body(content: Content) -> some View {
        content.sheet(item: $sender.asked) { change in
            Sheet(Words.approveDetailsTitle) {
                Text(Words.approveDetailsText)
                Block(edge: Tint.brand) {
                    ForEach(change.fields, id: \.self) { field in
                        switch field {
                        case "legal_name": part(Words.legalName, change.profile.legalName)
                        case "tax_number": part(Words.taxNumber, change.profile.taxNumber)
                        case "payment_words": part(Words.paymentWords, change.profile.paymentWords)
                        default: part(field, "?")
                        }
                    }
                }
                MainButton(Words.approve) { sender.approve(services, change) }
            }
        }
    }

    private func part(_ name: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Soft(name)
            Text(value.or("-")).font(.headline)
        }.accessibilityElement(children: .combine)
    }
}
