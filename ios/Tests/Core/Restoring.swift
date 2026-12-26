import Foundation
import Testing

#if canImport(BusinessConnectorCore)
@testable import BusinessConnectorCore
#else
@testable import BusinessConnector
#endif

/// The server was put back from a backup while this phone has newer work.
struct RestoringTests {
    private let phone: Phone
    private var server: SmallServer { phone.server }
    private var store: Store { phone.store }
    private var sync: Sync { phone.sync }
    private let anna = Customer(id: "anna", name: "Anna Cole")
    private let tap = Price(id: "tap", version: 1, name: "Tap", price: 10)
    private let line = Line(id: "l", name: "Tap", quantity: "2", priceFrom: PriceFrom.typed, price: 5)
    private let before = Profile(
        id: "business", version: 1, legalName: "Hill Ltd", address: "Old Street", paymentWords: "Old account")
    private var after: Profile {
        changed(before) { ($0.version, $0.address, $0.paymentWords) = (2, "New Street", "New account") }
    }

    init() throws {
        phone = try Phone()
    }

    private struct Backup {
        var rows: [String: SmallServer.Row]
        var counter: Int
    }

    private func backup() -> Backup {
        let state = server.state.value
        return Backup(rows: state.rows, counter: state.counter)
    }

    /// What the server has after a restore: only what was there at the backup.
    private func restore(_ backup: Backup) {
        server.state.change {
            $0.rows = backup.rows
            $0.generation = 2
            $0.counter = backup.counter + 1
            $0.restoredCounter = backup.counter
            $0.calls = []
        }
    }

    private func answer(_ name: String, _ replies: Reply?...) { server.state.change { $0.instead[name] = replies } }

    private func anna(_ version: Int, _ how: (inout Customer) -> Void = { _ in }) -> Customer {
        changed(changed(anna) { $0.version = version }, how)
    }

    private var posts: [String] { server.calls.filter { $0.hasPrefix("POST") } }

    @Test func `after a restore the server gets back only what it lost`() async throws {
        let rate = TaxRate(id: "rate", version: 1, name: "VAT", percent: "20")
        let tap = changed(tap) { $0.taxRateId = "rate" }
        server.put(rate)
        server.put(Customer(id: "removed", version: 1, name: "Removed on purpose"))
        server.put(Document(id: "marked", version: 1, state: States.issued, number: "Q-0001"))
        var backup = backup()
        server.put(anna(1))
        server.put(tap)
        server.put(Document(id: "draft", version: 1, customerId: "anna", lines: [Line(from: tap, rate: rate, id: "l")]))
        server.put(Document(id: "issued", version: 2, state: States.issued, number: "Q-0002", total: 5))
        server.put(Document(id: "marked", version: 2, state: States.accepted, number: "Q-0001"))
        await sync.run()

        backup.rows["removed"] = nil
        restore(backup)
        try await store.save(Customer(id: "new", name: "Made meanwhile"))
        await sync.run()

        #expect(server.find(Customer.self, "anna")?.name == "Anna Cole")
        #expect(server.find(Price.self, "tap")?.price == 10)
        #expect(server.find(Document.self, "draft")?.customerId == "anna")
        #expect(server.find(Customer.self, "new")?.name == "Made meanwhile")
        #expect(server.find(Customer.self, "removed") == nil, "removed on purpose stays removed")
        #expect(try await phone.seen(\.customers, "removed") == nil)
        #expect(posts == ["POST /restore/documents", "POST /restore/marks"])
        #expect(try await store.value(Values.generation) == "2")
        #expect(try await phone.entries() == [])
        let copies = try await store.read { try [$0.rows(copy: 0).isEmpty, $0.rows(copy: 1).isEmpty] }
        #expect(copies.count { !$0 } == 1, "only one copy is left")
    }

    @Test func `an edit that waits while the server is restored is sent as new`() async throws {
        let backup = backup()
        server.put(anna(1))
        await sync.run()
        try await store.save(anna(1) { $0.name = "Newest" })
        restore(backup)
        answer("PUT /customers/anna", problem(500, "our_side"))
        await sync.run()
        phone.later()
        await sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "Newest")
        #expect(try await phone.entries() == [])
    }

    @Test func `the old copy stays in use until the new one is whole`() async throws {
        server.put(anna(1))
        await sync.run()
        server.state.change {
            ($0.generation, $0.pageSize) = (2, 1)
            // The question that finds the restore and the first page are answered, then the signal is gone.
            $0.instead["GET /changes"] = [nil, nil] + Array(repeating: problem(503, "busy"), count: 3)
        }
        await sync.run()
        #expect(try await phone.seen(\.customers, "anna")?.value.name == "Anna Cole")
        #expect(try await store.value(Values.generation) == "1")
        server.state.change { $0.instead = [:] }
        await sync.run()
        #expect(try await store.value(Values.generation) == "2")
        #expect(try await phone.seen(\.customers, "anna")?.value.name == "Anna Cole")
    }

    @Test func `a late phone does not overwrite what was changed after a restore`() async throws {
        let backup = backup()
        server.put(anna(2) { $0.name = "From this phone" })
        await sync.run()
        restore(backup)
        server.put(anna(2) { $0.name = "Changed on the PC" })
        await sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "Changed on the PC")
        let waiting = try #require(try await phone.entries().first)
        #expect(waiting.code == "changed_elsewhere")
        try await store.keepMine(waiting.id)
        await sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "From this phone")
    }

    @Test func `a draft that comes back keeps the prices it had`() async throws {
        server.put(tap)
        let backup = backup()
        server.put(Document(id: "draft", version: 1, lines: [Line(from: tap, rate: nil, id: "l")]))
        await sync.run()
        restore(backup)
        server.put(changed(tap) { ($0.version, $0.price) = (2, 99) })
        await sync.run()
        let back = server.find(Document.self, "draft")?.lines.first
        #expect(back?.priceFrom == PriceFrom.typed)
        #expect(back?.price == 10)
    }

    @Test func `a draft that is kept as a new one keeps the prices it had`() async throws {
        let draft = Document(id: "draft", version: 1, lines: [Line(from: tap, rate: nil, id: "l")])
        server.put(tap)
        server.put(draft)
        await sync.run()
        server.put(draft, removed: true)
        try await store.save(changed(draft) { $0.about = "Mine" })
        await sync.run()
        try await store.keepMine(try await phone.entries().first?.id ?? 0)
        await sync.run()
        let new = server.state.value.rows.values.compactMap { Document($0.record) }.filter { $0.id != "draft" }
        #expect(new.map(\.about) == ["Mine"])
        #expect(new.first?.lines.map(\.priceFrom) == [PriceFrom.typed])
        #expect(new.first?.lines.map(\.price) == [10])
    }

    @Test func `the draft of a credit note comes back after its invoice`() async throws {
        let backup = backup()
        server.put(Document(id: "inv", version: 1, kind: Kinds.invoice, state: States.issued, number: "INV-0001"))
        server.put(Document(id: "note", version: 1, kind: Kinds.creditNote, reason: "Wrong size", correctsId: "inv"))
        await sync.run()
        restore(backup)
        await sync.run()
        #expect(server.calls.contains("POST /documents/inv/credit"))
        let waiting = try #require(try await phone.entries().first)
        #expect(waiting.code == "not_found")  // the owner has not taken the invoice back yet
        #expect(try Wire.read(waiting.body ?? "") == CreditIn(id: "note", reason: "Wrong size"))
        #expect(try await store.find(Document.self, "note")?.reason == "Wrong size")
        try await store.isBack("inv")
        #expect(try await phone.entries().map(\.parked) == [false])
    }

    @Test func `the mark of a lost document is offered when the document is back`() async throws {
        let backup = backup()
        let paid = Document(id: "inv", version: 2, kind: Kinds.invoice, state: States.paid, number: "INV-0001")
        server.put(paid)
        await sync.run()
        restore(backup)
        await sync.run()
        #expect(posts == ["POST /restore/documents"])
        server.put(changed(paid) { $0.state = States.issued })
        await sync.run()
        await sync.run()
        #expect(posts == ["POST /restore/documents", "POST /restore/marks"])
    }

    @Test func `an invoice draft that comes back names the quote it was made from`() async throws {
        let backup = backup()
        server.put(Document(id: "draft", version: 1, kind: Kinds.invoice, lines: [line], fromQuoteId: "quote"))
        await sync.run()
        let now = try #require(try await store.find(Document.self, "draft"))
        #expect(now.forSaving(version: 1, on: now).fromQuoteId == nil, "the server knows it already")
        restore(backup)
        answer("PUT /documents/draft", problem(503, "busy"))
        await sync.run()
        try await store.changeDraft(now) { $0.notes = "Changed while it waited" }
        phone.later()
        await sync.run()
        let back = server.find(Document.self, "draft")
        #expect(back?.fromQuoteId == "quote")
        #expect(back?.notes == "Changed while it waited")
    }

    @Test func `a form that was open during a restore never overwrites the same version number`() async throws {
        let vat = TaxRate(id: "vat", version: 1, name: "VAT", percent: "20")
        let quote = Document(id: "quote", version: 1, lines: [line])
        let first: [any Kept] = [anna(1), tap, vat, quote, before]
        first.forEach { server.put($0) }
        let backup = backup()
        func second(_ word: String, _ number: Int) -> (Customer, Price, TaxRate, Document, Profile) {
            (
                anna(2) { $0.phone = word }, changed(tap) { ($0.version, $0.price) = (2, number) },
                changed(vat) { ($0.version, $0.percent) = (2, word) },
                changed(quote) { ($0.version, $0.lines[0].quantity) = (2, word) },
                changed(before) { ($0.version, $0.remindQuoteDays) = (2, number) }
            )
        }
        let opened = second("4", 11)
        [opened.0 as any Kept, opened.1, opened.2, opened.3, opened.4].forEach { server.put($0) }
        await sync.run()
        let there = second("5", 12)
        let theirs: [any Kept] = [there.0, there.1, there.2, there.3, there.4]
        // The same number as before the restore, with what somebody else wrote after it.
        restore(backup)
        theirs.forEach { server.put($0) }
        await sync.run()
        // What this phone had is offered first. Here the owner takes the server's.
        for entry in try await phone.entries() { try await store.discard(entry.id) }
        #expect(try await phone.entries() == [])

        try await store.save(changed(opened.0) { $0.notes = "Mine" }, opened: opened.0)
        try await store.save(changed(opened.1) { $0.name = "Mine" }, opened: opened.1)
        try await store.save(changed(opened.2) { $0.name = "Mine" }, opened: opened.2)
        try await store.changeDraft(opened.3) { $0.lines[0].quantity = "9" }
        try await store.changeReminders(opened.4, quoteDays: 3, invoiceDays: 1)
        await sync.run()
        #expect(try await phone.entries().map(\.code) == Array(repeating: "changed_elsewhere", count: 5))
        for record in theirs {
            let now = try #require(server.state.value.rows[record.id]).record
            #expect(try now.says(record.record), "\(record.id)")
        }
    }

    @Test func `a form that was open during a restore is saved when nothing changed in it`() async throws {
        server.put(anna(1))
        let backup = backup()
        server.put(anna(2) { $0.phone = "1" })
        await sync.run()
        let opened = try #require(try await store.find(Customer.self, "anna"))
        restore(backup)
        server.put(anna(5) { $0.phone = "1" })  // the same words under another number
        await sync.run()
        try await store.save(changed(opened) { $0.notes = "Mine" }, opened: opened)
        await sync.run()
        #expect(try await phone.entries() == [])
        #expect(server.find(Customer.self, "anna")?.notes == "Mine")
    }

    /// An edit waits here while a backup is put back and somebody else reaches the same version number.
    private func editDuringRestore() async throws {
        server.put(anna(1))
        let backup = backup()
        server.put(anna(2) { $0.phone = "1" })
        await sync.run()
        let opened = try #require(try await store.find(Customer.self, "anna"))
        try await store.save(changed(opened) { $0.notes = "Mine" }, opened: opened)
        #expect(try await phone.entries().map(\.base) == [2])
        restore(backup)
        server.put(anna(2) { $0.phone = "Somebody else's" })
    }

    private func nothingWasOverwritten(_ phone: Phone) async throws {
        let there = server.find(Customer.self, "anna")
        #expect([there?.phone, there?.notes] == ["Somebody else's", ""])
        #expect(try await phone.entries().map(\.code) == ["changed_elsewhere"])
        #expect(try await phone.store.find(Customer.self, "anna")?.notes == "Mine")
        let asked = try #require(server.calls.firstIndex(of: "GET /changes"))
        let sent = try #require(server.calls.firstIndex { $0.hasPrefix("PUT") })
        #expect(asked < sent, "asked before it was sent")
    }

    @Test func `after a sign-in a restore is noticed before anything is sent`() async throws {
        try await store.put(Values.business, "business")
        try await editDuringRestore()
        try phone.vault.change { $0.session = nil }  // the restore ended the sign-in
        await sync.run()
        #expect(server.calls == [])
        try await phone.account.beforeSignIn()
        try phone.vault.change { $0 = signedIn(checked: false) }
        answer("GET /profile", Reply(status: 200, text: try Profile(id: "business", version: 1).record.text()))
        await sync.run()
        try await nothingWasOverwritten(phone)
    }

    @Test func `after a start of the app a restore is noticed before anything is sent`() async throws {
        try await editDuringRestore()
        let phone = try phone.again()
        answer("GET /changes", problem(503, "busy"))
        await phone.sync.run()
        #expect(!server.calls.contains { $0.hasPrefix("PUT") }, "nothing goes out while the question has no answer")
        phone.later()
        await phone.sync.run()
        try await nothingWasOverwritten(phone)
    }

    /// The backup is from before the new address and the new bank account.
    private func restoreOlderDetails(_ waiting: () async throws -> Void = {}) async throws {
        server.put(before)
        let backup = backup()
        server.put(after)
        await sync.run()
        try await waiting()
        restore(backup)
        await sync.run()
    }

    private func lost() async throws -> Details? { try await store.read { try $0.lostDetails() } }

    @Test func `payment words that a restore lost are kept for the owner, and the rest goes back`() async throws {
        try await restoreOlderDetails()
        let now = try #require(server.find(Profile.self, "business"))
        #expect([now.address, now.paymentWords] == ["New Street", "Old account"])
        #expect(try await lost() == after.details)
        #expect(try await store.read { try $0.unsentCount() } == 1, "a sign-out warns about them")
        #expect(try await phone.entries() == [])
        server.put(changed(now) { ($0.version, $0.paymentWords) = (3, "New account") })  // typed again elsewhere
        await sync.run()
        #expect(try await lost() == nil)
        server.put(changed(now) { ($0.version, $0.paymentWords) = (4, "A third account") })
        await sync.run()
        #expect(try await lost() == nil, "a later change has nothing to do with the restore")
    }

    @Test func `a change of the details that waited does not carry the lost ones`() async throws {
        try await restoreOlderDetails {
            let opened = try #require(try await phone.shown().profile).value
            try await store.changeReminders(opened, quoteDays: 4, invoiceDays: 1)
        }
        let now = try #require(server.find(Profile.self, "business"))
        #expect([now.address, now.paymentWords] == ["New Street", "Old account"])
        #expect(now.remindQuoteDays == 4)
        #expect(try await lost() == after.details)
        #expect(try await phone.entries() == [])
    }

    /// What this phone says to the server about one address after the restore.
    private func sent(_ question: String, _ change: () async throws -> Void) async throws -> String {
        let sent = Locked("")
        server.state.change {
            $0.meanwhile[question] = { [store] in
                let entries = try await store.waitingNow()
                sent.change { $0 = entries.first?.body ?? "" }
            }
        }
        try await change()
        #expect(try await phone.entries() == [])
        return sent.value
    }

    @Test func `AI is switched back to what the owner chose last`() async throws {
        server.put(changed(before) { $0.aiOn = true })
        let backup = backup()
        server.put(changed(before) { $0.version = 2 })
        await sync.run()
        restore(backup)
        answer("POST /profile/ai", Reply(status: 200, text: try changed(before) { $0.version = 3 }.record.text()))
        let asked = try await sent("POST /profile/ai") { await sync.run() }
        #expect(asked == #"{"on":false}"#)
    }

    @Test(arguments: [
        ("inv", Kinds.invoice, States.paid, States.issued, "undo"),
        ("quote", Kinds.quote, States.accepted, States.declined, "declined"),
        ("quote", Kinds.quote, States.declined, States.accepted, "accepted"),
    ])
    func `another mark than the backup's is offered to the owner`(
        id: String, kind: String, there: String, here: String, mark: String
    ) async throws {
        server.put(Document(id: id, version: 2, kind: kind, state: there, number: "N-0001"))
        let backup = backup()
        server.put(Document(id: id, version: 3, kind: kind, state: here, number: "N-0001"))
        await sync.run()
        restore(backup)
        let claim = try await sent("POST /restore/marks") { await sync.run() }
        #expect(try Wire.read(claim) == LostMark(documentId: id, mark: mark))
    }

    @Test func `a quote that is joined to its invoice later is no conflict and no second question`() async throws {
        let backup = backup()
        server.put(Document(id: "draft", version: 1, kind: Kinds.invoice, lines: [line], fromQuoteId: "quote"))
        await sync.run()
        restore(backup)
        await sync.run()
        // The server waits for the quote: the first answer names none.
        let alone = changed(try #require(server.find(Document.self, "draft"))) { $0.fromQuoteId = nil }
        server.put(alone)
        await sync.run()
        let opened = try #require(try await store.find(Document.self, "draft"))
        #expect(opened.fromQuoteId == nil)
        server.put(changed(alone) { $0.fromQuoteId = "quote" })  // joined, with the same version
        await sync.run()
        try await store.changeDraft(opened) { $0.notes = "Mine" }  // a sheet that was open meanwhile
        #expect(try await store.find(Document.self, "draft")?.fromQuoteId == "quote")
        await sync.run()
        #expect(try await phone.entries() == [])
        #expect(server.find(Document.self, "draft")?.notes == "Mine")
        #expect(posts == [])
    }
}
