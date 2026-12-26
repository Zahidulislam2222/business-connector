import Foundation
import Observation

/// What the screens show, always as it is in the copy on this phone.
@MainActor @Observable
final class Shelf {
    /// Small answers of the server and small choices of the owner.
    struct Small: Equatable, Sendable {
        var business: String?
        var me: Me?
        var config: Config?
        var requests: ClaudeRequests?
        var restore: RestoreState?
        var activity: ActivityPage?
        var devices: Devices?
        var lostDetails: Details?
        var remindersAsked = false

        init(_ work: Work) throws {
            // An answer that an older version kept and this one cannot read is as good as none.
            func kept<T: Decodable>(_ name: String, _ type: T.Type) -> T? { (try? work.value(name, as: type)) ?? nil }
            business = try work.value(Values.business)
            me = kept(Values.me, Me.self)
            config = kept(Values.config, Config.self)
            requests = kept(Values.requests, ClaudeRequests.self)
            restore = kept(Values.restore, RestoreState.self)
            activity = kept(Values.activity, ActivityPage.self)
            devices = kept(Values.devices, Devices.self)
            lostDetails = try work.lostDetails()
            remindersAsked = try work.value(Values.remindersAsked) != nil
        }
    }

    /// Nil only for the blink of an eye after the start.
    private(set) var shown: Shown?
    private(set) var small: Small?
    private(set) var notes: [UnsavedNote]?
    private(set) var entries: [Entry] = []
    private(set) var sync = SyncStatus()
    private(set) var signedIn = false
    private(set) var otherBusiness: String?
    private(set) var notTold: String?

    @ObservationIgnored private var account: Account?

    func follow(_ store: Store, _ sync: Sync, _ vault: Vault, _ account: Account) {
        self.account = account
        keep(store, { try store.shown($0) }) { $0.shown = $1 }
        keep(store, { try Small($0) }) { $0.small = $1 }
        keep(store, { try $0.notes() }) { $0.notes = $1 }
        keep(store, { try $0.entries() }) { $0.entries = $1 }
        keep(sync.status) { $0.sync = $1 }
        keep(vault.secrets) { $0.signedIn = $1.session != nil }
        keep(account.otherBusiness) { $0.otherBusiness = $1 }
        keep(account.notTold) { $0.notTold = $1 }
    }

    private func keep<T: Sendable & Equatable>(
        _ store: Store, _ how: @escaping @Sendable (Work) throws -> T, _ put: @escaping @MainActor (Shelf, T) -> Void
    ) {
        Task { [weak self] in
            while !Task.isCancelled {
                do { for try await value in store.follow(how) { if let self { put(self, value) } else { return } } } catch {
                    try? await Task.sleep(for: .seconds(1))  // such as a locked phone; the last state stays visible
                }
            }
        }
    }

    private func keep<T>(_ current: Current<T>, _ put: @escaping @MainActor (Shelf, T) -> Void) {
        Task { [weak self] in for await value in current.values { if let self { put(self, value) } else { return } } }
    }

    func seenNotTold() { account?.notTold.set(nil) }

    // What several screens ask for

    var profile: Profile? { shown?.profile?.value }
    var currency: String { profile?.currency ?? "GBP" }
    var customers: [Seen<Customer>] { sorted(shown?.customers, \.name) }
    var prices: [Seen<Price>] { sorted(shown?.prices, \.name) }
    var taxRates: [Seen<TaxRate>] { sorted(shown?.taxRates, \.name) }
    var documents: [Seen<Document>] { shown?.documents ?? [] }

    func document(_ id: String?) -> Seen<Document>? { shown?.documents.first { $0.id == id } }
    func customer(_ id: String?) -> Customer? { shown?.customers.first { $0.id == id }?.value }
    func price(_ id: String?) -> Price? { shown?.prices.first { $0.id == id }?.value }
    func capture(_ id: String?) -> Seen<Capture>? { shown?.captures.first { $0.id == id } }

    private func sorted<T>(_ all: [Seen<T>]?, _ name: (T) -> String) -> [Seen<T>] {
        (all ?? []).sorted { name($0.value).localizedCaseInsensitiveCompare(name($1.value)) == .orderedAscending }
    }

    var reminders: [Reminder]? {
        guard let shown, let profile, let today = Day.today else { return nil }
        return Reminder.all(shown.documents.map(\.value), profile, today: today)
    }

    var parked: [Entry] { entries.filter(\.parked) }

    /// What waits for a decision of the owner, in words.
    var needsYou: String? {
        if small?.restore?.needsOwner == true { return Words.needsYouRestore }
        let count = parked.count + (small?.lostDetails == nil ? 0 : 1)
        return count > 0 ? Words.needsYouCount(count) : nil
    }
}

extension Day {
    @MainActor static var today: Day? {
        let now = Calendar(identifier: .gregorian).dateComponents([.year, .month, .day], from: .now)
        return Day(year: now.year ?? 0, month: now.month ?? 0, day: now.day ?? 0)
    }
}
