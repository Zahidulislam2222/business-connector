import Testing

#if canImport(BusinessConnectorCore)
@testable import BusinessConnectorCore
#else
@testable import BusinessConnector
#endif

struct OutboxTests {
    private struct E: Waiting, Equatable {
        var record: String
        var op = Op.save
        var creates = false
        var needs: Set<String> = []
        var after: Set<String> = []
        var parked = false
        var maybeArrived = false
        var notBefore = 0
        var code = ""
    }

    /// Where an edit goes, in one word.
    private func place(_ entries: [E]) -> String {
        switch Outbox.place(for: entries) {
        case .into(_, let again): again ? "again" : "into"
        case .atTheEnd: "end"
        }
    }

    @Test func `in order, and a parked entry holds back only its own record`() {
        let parked = E(record: "customer:1", parked: true)
        let second = E(record: "customer:1")
        let other = E(record: "customer:2")
        #expect(Outbox.next([parked, second, other], now: 0) == other)
        #expect(Outbox.next([second, other], now: 0) == second)
        #expect(Outbox.next([parked, second], now: 0) == nil)
    }

    @Test func `a paused entry lets others go and comes back`() {
        let paused = E(record: "price:1", notBefore: 100)
        let other = E(record: "price:2")
        #expect(Outbox.next([paused, other], now: 50) == other)
        #expect(Outbox.next([paused, other], now: 100) == paused)
        #expect(Outbox.nextTime([paused, E(record: "price:3", parked: true)]) == 100)
        #expect(Outbox.nextTime([E(record: "price:3", parked: true)]) == nil)
    }

    @Test func `files and new customers go before what names them, also when they were added later`() {
        let note = E(record: "capture:1", creates: true, needs: ["file:1", "customer:9"])
        let file = E(record: "file:1", op: Op.file, creates: true)
        #expect(Outbox.next([note, file], now: 0) == file)
        #expect(Outbox.next([note], now: 0) == note)
        // A change of a customer that the server already has holds nobody back.
        #expect(Outbox.next([note, E(record: "customer:9", parked: true)], now: 0) == note)
        #expect(Outbox.next([note, changed(file) { $0.parked = true }], now: 0) == nil)
    }

    @Test func `an invoice waits for the mark on its quote`() {
        let mark = E(record: "document:q", op: Op.mark)
        let invoice = E(record: "document:i", op: Op.other, creates: true, after: ["document:q"])
        #expect(Outbox.next([mark, invoice], now: 0) == mark)
        #expect(Outbox.next([changed(mark) { $0.parked = true }, invoice], now: 0) == nil)
        #expect(Outbox.next([invoice, mark], now: 0) == invoice)
    }

    @Test func `each answer is saved, later or for the owner`() {
        func at(_ status: Int?, _ code: String = "", _ op: String = Op.save) -> Outcome {
            Outbox.outcome(status: status, code: code, op: op)
        }
        #expect(at(200) == .saved)
        #expect(at(nil) == .later(everything: true, maybeArrived: true))
        #expect(at(429, "too_many_requests") == .later(everything: true, maybeArrived: false))
        #expect(at(503, "uploads_paused") == .later(everything: false, maybeArrived: false))
        #expect(at(500, "our_side") == .later(everything: false, maybeArrived: true))
        #expect(at(503, "too_slow", Op.file) == .later(everything: false, maybeArrived: true))
        #expect(at(409, "changed_elsewhere") == .needsOwner("changed_elsewhere"))
        #expect(at(410, "removed_elsewhere") == .needsOwner("removed_elsewhere"))
        #expect(at(422, "check_fields") == .needsOwner("check_fields"))
        #expect(at(418) == .needsOwner("http_418"))
        #expect(at(404, "not_found", Op.remove) == .saved)
        #expect(at(409, "in_use", Op.remove) == .needsOwner("in_use"))
    }

    @Test func `pauses grow and stop growing`() {
        #expect((0...2).map(Outbox.pause) == [5_000, 10_000, 20_000])
        #expect(Outbox.pause(50) == 900_000)
    }

    @Test func `a newer edit replaces a waiting one, but never one that may have arrived`() {
        let waiting = E(record: "customer:1", creates: true)
        #expect(place([waiting]) == "into")
        #expect(place([changed(waiting) { $0.maybeArrived = true }]) == "end")
        #expect(place([]) == "end")
        #expect(place([E(record: "document:1", op: Op.mark)]) == "end")
    }

    @Test func `new content gives a refused entry a new chance, but not one with two versions`() {
        #expect(place([E(record: "price:1", parked: true, code: "check_fields")]) == "again")
        #expect(place([E(record: "price:1", parked: true, code: "changed_elsewhere")]) == "into")
    }

    @Test func `what waits behind a parked or paused entry does not ask for another look`() {
        let parked = E(record: "customer:1", creates: true, parked: true)
        let draft = E(record: "document:1", needs: ["customer:1"])
        #expect(Outbox.nextTime([parked, draft]) == nil)
        #expect(Outbox.nextTime([changed(parked) { ($0.parked, $0.notBefore) = (false, 70) }, draft]) == 70)
        #expect(Outbox.nextTime([parked, draft, E(record: "customer:2")]) == 0)
        #expect(Outbox.nextTime([E]()) == nil)
        let circle = [
            E(record: "customer:3", creates: true, needs: ["customer:4"]),
            E(record: "customer:4", creates: true, needs: ["customer:3"]),
        ]
        #expect(Outbox.nextTime(circle) == nil, "no end without a circle check")
    }

    @Test func `the newest edit takes the place of a refused one`() {
        let refused = E(record: "document:1", parked: true)
        let newer = E(record: "document:1", code: "newer")
        #expect(Outbox.newer(than: refused, behind: [E(record: "document:1"), newer]) == newer)
        #expect(Outbox.newer(than: refused, behind: []) == nil)
        #expect(Outbox.newer(than: refused, behind: [newer, E(record: "document:1", op: Op.mark)]) == nil)
        #expect(Outbox.newer(than: changed(refused) { $0.op = Op.other }, behind: [newer]) == nil)
    }

    @Test func `removing what never left the phone sends nothing`() {
        let create = E(record: "customer:1", creates: true)
        #expect(!Outbox.removal([create]).send)
        #expect(Outbox.removal([changed(create) { $0.maybeArrived = true }]).send)
        #expect(Outbox.removal([E]()).send)
        #expect(Outbox.removal([changed(create) { $0.parked = true }]).send, "the first answer may be lost")
        #expect(Outbox.removal([E(record: "customer:1")]).drop == [E(record: "customer:1")])
    }
}
