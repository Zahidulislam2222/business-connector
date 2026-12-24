import Testing

#if canImport(BusinessConnectorCore)
@testable import BusinessConnectorCore
#else
@testable import BusinessConnector
#endif

struct RestoreTests {
    private let anna = Customer(id: "anna", version: 2, name: "Anna Cole")
    private let quote = Document(id: "q", version: 3, state: States.issued, number: "Q-0001", total: 5)
    private let own = Profile(
        id: "b", version: 2, legalName: "Hill Ltd", address: "New Street", taxNumber: "GB1", paymentWords: "New account")

    /// `now`: what the server has after the restore; `since`: it was changed after it.
    private func compare(_ held: any Kept, _ change: Int, _ now: (any Kept)..., since: Bool = false) throws -> [SendBack] {
        let there = Dictionary(now.map { ($0.id, Held(record: $0.record, change: since ? 11 : 5)) }) { first, _ in first }
        return try Restore.compare([Held(record: held.record, change: change)], there, restoredCounter: 10)
    }

    private func quote(_ state: String) -> Document { changed(quote) { $0.state = state } }

    @Test func `what the backup had and is missing now was removed on purpose`() throws {
        #expect(try compare(anna, 10) == [])
        #expect(try compare(quote, 9) == [])
    }

    @Test func `later records come back as new, later changes as changes`() throws {
        #expect(try compare(anna, 11) == [.asNew(anna.record)])
        #expect(try compare(anna, Held.answered) == [.asNew(anna.record)])
        let older = changed(anna) { ($0.version, $0.name) = (1, "A") }
        #expect(try compare(anna, 11, older) == [.asChange(anna.record, base: 1)])
        #expect(try compare(anna, 11, changed(anna) { $0.version = 1 }) == [])
    }

    @Test func `what another device changed after the restore is never overwritten`() throws {
        #expect(try compare(anna, 12, changed(anna) { $0.name = "A" }, since: true) == [.asConflict(anna.record)])
        let draft = Document(id: "d", version: 2, about: "Tap")
        #expect(try compare(draft, 12, changed(draft) { $0.about = "Pipe" }, since: true) == [.asConflict(draft.record)])
        #expect(try compare(anna, 12, anna, since: true) == [])
    }

    @Test func `issued documents and marks go to the owner's check`() throws {
        #expect(try compare(quote, 11) == [.asLostDocument(quote, mark: nil)])
        let draft = changed(quote) { ($0.state, $0.number) = (States.draft, nil) }
        #expect(try compare(quote, 11, draft) == [.asLostDocument(quote, mark: nil)])
        let (accepted, invoiced) = (quote(States.accepted), quote(States.invoiced))
        #expect(try compare(accepted, 11, quote) == [.asLostMark(accepted, mark: "accepted")])
        #expect(try compare(invoiced, 11, quote) == [.asLostMark(invoiced, mark: "accepted")])
        #expect(try compare(quote, 11, quote) == [])
    }

    @Test func `a mark that was taken back is taken back again, but not somebody's new one`() throws {
        for marked in [States.accepted, States.declined, States.paid].map(quote(_:)) {
            #expect(try compare(quote, 11, marked) == [.asLostMark(quote, mark: "undo")])
            #expect(try compare(quote, 9, marked) == [], "in the backup too")
            #expect(try compare(quote, 12, marked, since: true) == [], "marked after the restore")
        }
        #expect(try compare(quote, 11, quote(States.invoiced)) == [])
    }

    @Test func `another answer to a quote than the backup's goes to the owner`() throws {
        let cases = [
            (States.declined, States.accepted, "declined"), (States.accepted, States.declined, "accepted"),
            (States.invoiced, States.declined, "accepted"),
        ]
        for (held, there, mark) in cases {
            #expect(try compare(quote(held), 11, quote(there)) == [.asLostMark(quote(held), mark: mark)])
            #expect(try compare(quote(held), 9, quote(there)) == [], "in the backup too")
            #expect(try compare(quote(held), 12, quote(there), since: true) == [], "answered since")
        }
        for same in [States.accepted, States.declined] {
            #expect(try compare(quote(same), 11, quote(same)) == [])
        }
        #expect(try compare(quote(States.invoiced), 11, quote(States.accepted)) == [], "the same answer")
    }

    @Test func `business details go back by themselves, except what needs the approval`() throws {
        let there = changed(own) { ($0.version, $0.address, $0.paymentWords) = (1, "Old Street", "Old account") }
        let open = changed(own) { $0.paymentWords = "Old account" }
        #expect(try compare(own, 11, there) == [.asChange(open.record, base: 1)])
        #expect(try compare(own, 12, there, since: true) == [.asConflict(open.record)])
        #expect(try compare(own, 9, there) == [])
        #expect(try compare(own, 11, changed(own) { $0.version = 1 }) == [])
        let switched = changed(own) { $0.aiOn = true }
        #expect(try compare(switched, 11, own) == [.asAiSwitch(switched)])
    }

    @Test func `lost payment words, tax number and legal name are found`() {
        func lost(_ there: Profile, _ change: Int = 11) -> Details? {
            Restore.lostDetails(
                [Held(record: own.record, change: change)], ["b": Held(record: there.record, change: 5)],
                restoredCounter: 10)
        }
        for there in [
            changed(own) { $0.paymentWords = "Old" }, changed(own) { $0.taxNumber = "GB0" }, changed(own) { $0.legalName = "Hill" },
        ] {
            #expect(lost(there) == own.details)
            #expect(lost(there, 10) == nil, "older than the backup")
        }
        #expect(lost(changed(own) { $0.address = "Old" }) == nil)
    }

    @Test func `drafts come back as drafts`() throws {
        let draft = Document(id: "d", version: 2, about: "Tap")
        #expect(try compare(draft, 11) == [.asNew(draft.record)])
        #expect(try compare(draft, 11, changed(draft) { ($0.version, $0.about) = (1, "") }) == [.asChange(draft.record, base: 1)])
        #expect(try compare(draft, 11, changed(draft) { $0.version = 1 }) == [])
    }

    @Test func `a newer list price in a draft is a change too`() throws {
        let line = Line(id: "l", name: "Tap", priceFrom: PriceFrom.list, price: 9900, itemId: "p")
        let draft = Document(id: "d", version: 2, lines: [line])
        let older = Document(id: "d", version: 1, lines: [changed(line) { $0.price = 8950 }])
        #expect(try compare(draft, 11, older) == [.asChange(draft.record, base: 1)])
    }

    @Test func `the draft of a credit note is made again from its invoice`() throws {
        let note = Document(id: "c", version: 1, kind: Kinds.creditNote, reason: "Wrong size", correctsId: "i")
        #expect(try compare(note, 11) == [.asCredit(note)])
        #expect(try compare(note, 11, note) == [])
        #expect(try compare(note, 9) == [], "removed on purpose")
    }

    @Test func `a lost document keeps its mark and the quote it was made from`() throws {
        let paid = Document(
            id: "i", version: 3, kind: Kinds.invoice, state: States.paid, number: "INV-0001", fromQuoteId: "q")
        #expect(try compare(paid, 11) == [.asLostDocument(paid, mark: States.paid)])
        #expect(LostDocument(paid).fromQuoteId == "q")
        #expect(LostDocument(paid).paper.fromQuoteId == "q")
    }

    @Test func `an invoice goes before the credit note that corrects it`() throws {
        let note = Document(
            id: "c", version: 1, kind: Kinds.creditNote, state: States.issued, number: "CN-0001",
            correctsNumber: "INV-0001")
        let invoice = Document(id: "i", version: 1, kind: Kinds.invoice, state: States.credited, number: "INV-0001")
        let held = [
            Held(record: note.record, change: 12), Held(record: invoice.record, change: 11),
            Held(record: anna.record, change: 13),
        ]
        #expect(try Restore.compare(held, [:], restoredCounter: 10).map(\.record.id) == ["anna", "i", "c"])
        #expect(LostDocument(note).corrects == "INV-0001")
    }

    @Test func `the paper of a lost document shows everything that was handed back`() {
        let whole = changed(quote) {
            $0.about = "New tap"
            $0.notes = "Ring"
            $0.customer = CustomerWords(name: "Anna", company: "Cole Ltd", address: "9 High Street")
            $0.business = BusinessWords(legalName: "Hill Ltd", taxNumber: "GB1")
            $0.lines = [
                Line(
                    id: "a", name: "Tap", unit: "each", quantity: "2", priceFrom: PriceFrom.typed, price: 8950,
                    taxName: "VAT", taxPercent: "20"),
            ]
            $0.issuedOn = "2026-12-20"
        }.withPreview
        let lost = LostDocument(whole)
        #expect(LostDocument(lost.paper) == lost)
        #expect(lost.paper.lines[0].amount == 17900)
        #expect(lost.paper.taxes == [TaxSum(percent: "20", net: 17900, tax: 3580)])
    }
}
