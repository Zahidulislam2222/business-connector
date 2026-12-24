import Foundation
import Testing

/// The app and its parts without screens are the same files, but not the same module.
#if canImport(BusinessConnectorCore)
@testable import BusinessConnectorCore
#else
@testable import BusinessConnector
#endif

/// The cases of contract/rules, which the server and the other apps pass too.
struct SharedCases {
    private func read<T: Decodable>(_ name: String) throws -> T {
        let place = URL(filePath: #filePath).appending(path: "../../../../contract/rules/\(name)").standardized
        return try Wire.read(String(contentsOf: place, encoding: .utf8))
    }

    private struct Cases<Case: Decodable>: Decodable {
        var cases: [Case]
    }

    private func cases<Case: Decodable>(_ name: String, _: Case.Type) throws -> [Case] {
        let all: Cases<Case> = try read(name)
        #expect(!all.cases.isEmpty)
        return all.cases
    }

    private struct SumCase: Decodable {
        struct SumLine: Decodable {
            var quantity: String
            var price: Int?
            var taxPercent: String?
        }

        struct Sums: Decodable {
            var amounts: [Int?]
            var nets: [Int?]
            var taxes: [TaxSum]
            var net: Int
            var tax: Int
            var total: Int
            var complete: Bool
        }

        var name: String
        var pricesIncludeTax: Bool
        var lines: [SumLine]
        var result: Sums
    }

    @Test func `sums and tax`() throws {
        for each in try cases("totals.json", SumCase.self) {
            let lines = each.lines.map {
                Line(id: "", quantity: $0.quantity, price: $0.price, taxPercent: $0.taxPercent)
            }
            let got = Totals(lines, pricesIncludeTax: each.pricesIncludeTax)
            #expect(got.amounts == each.result.amounts, "\(each.name)")
            #expect(got.nets == each.result.nets, "\(each.name)")
            #expect(got.taxes == each.result.taxes, "\(each.name)")
            #expect(got.net == each.result.net, "\(each.name)")
            #expect(got.tax == each.result.tax, "\(each.name)")
            #expect(got.total == each.result.total, "\(each.name)")
            #expect(got.complete == each.result.complete, "\(each.name)")
        }
    }

    private struct MoneyCase: Decodable {
        var amount: Int
        var currency: String
        var written: String
    }

    @Test func `written amounts`() throws {
        for each in try cases("money.json", MoneyCase.self) {
            #expect(Money.written(each.amount, each.currency) == each.written)
            #expect(Money.read(each.written, each.currency) == each.amount)
        }
    }

    private struct TypedCase: Decodable {
        var field: String
        var typed: String
        var currency: String?
        var read: String?

        enum Key: String, CodingKey { case field, typed, currency, read }

        init(from decoder: Decoder) throws {
            let box = try decoder.container(keyedBy: Key.self)
            field = try box.decode(String.self, forKey: .field)
            typed = try box.decode(String.self, forKey: .typed)
            currency = try box.decodeIfPresent(String.self, forKey: .currency)
            read = try (try? box.decodeIfPresent(Int.self, forKey: .read)).flatMap { $0.map(String.init) }
                ?? box.decodeIfPresent(String.self, forKey: .read)
        }
    }

    @Test func `typed numbers are read or refused, never guessed`() throws {
        for each in try cases("typed.json", TypedCase.self) {
            let got: String?
            switch each.field {
            case "money": got = Money.read(each.typed, each.currency ?? "").map(String.init)
            case "quantity": got = Numbers.quantity(each.typed)
            case "percent": got = Numbers.percent(each.typed)
            default:
                Issue.record("a kind of field that this app does not know: \(each.field)")
                continue
            }
            #expect(got == each.read, "\(each.field) \"\(each.typed)\"")
        }
    }

    private struct StateCase: Decodable {
        var kind: String
        var state: String
        var can: Set<String>
    }

    @Test func `what can be done with a document`() throws {
        for each in try cases("states.json", StateCase.self) {
            let can = Document(id: "", kind: each.kind, state: each.state).can
            #expect(Set(can.map(\.rawValue)) == each.can, "\(each)")
        }
        #expect(Document(id: "", state: "something new").can.isEmpty)
    }

    private struct ToneCase: Decodable {
        var kind: String
        var state: String
        var expired: Bool
        var tone: String
    }

    @Test func `the color of a state`() throws {
        let names: [Tone: String] = [.good: "good", .wait: "waiting", .plain: "plain", .bad: "bad"]
        for each in try cases("tones.json", ToneCase.self) {
            let document = Document(id: "", kind: each.kind, state: each.state, expired: each.expired)
            #expect(names[document.tone] == each.tone, "\(each)")
        }
    }

    private struct ApprovalCase: Decodable {
        var command: String
        var target: String
        var fingerprint: String
        var commandId: String
        var text: String
    }

    @Test func `text that the approval key signs`() throws {
        for each in try cases("approval.json", ApprovalCase.self) {
            let got = approvalText(
                command: each.command, target: each.target, fingerprint: each.fingerprint, key: each.commandId)
            #expect(got == each.text)
        }
    }

    private struct Contract: Decodable {
        struct Parts: Decodable { var schemas: [String: Shape] }
        struct Shape: Decodable {
            struct Anything: Decodable {}
            var properties: [String: Anything]?
            var required: [String]?
        }

        var components: Parts
    }

    /// Empty fields are not written, so the names come from the types themselves.
    private func names(_ value: Any) -> Set<String> {
        Set(Mirror(reflecting: value).children.compactMap(\.label).map { label in
            let name = label.hasPrefix("_") ? String(label.dropFirst()) : label
            return name.reduce(into: "") { $0 += $1.isUppercase ? "_" + $1.lowercased() : String($1) }
        })
    }

    @Test func `every kind of answer of the contract can be read`() throws {
        let place = URL(filePath: #filePath).appending(path: "../../../../contract/openapi.json").standardized
        // Without the usual change of names, because the names are what is compared.
        let shapes = try JSONDecoder().decode(Contract.self, from: Data(contentsOf: place)).components.schemas
        let line = Line(id: "l")
        let draft = Document(id: "a", lines: [line]).forSaving(version: 0, on: nil)
        let ours: [String: Any] = [
            "DocumentOut": Document(id: "a"), "LineOut": line, "CaptureOut": Capture(id: "a"),
            "CustomerOut": Customer(id: "a"), "PriceOut": Price(id: "a"), "TaxRateOut": TaxRate(id: "a"),
            "MessageOut": Message(id: "a"), "ProfileOut": Profile(id: "a"), "HeardLine": HeardLine(line: "a"),
            "LostDocument": LostDocument(Document(id: "a")), "DocumentIn": draft, "LineIn": draft.lines[0],
            "ProfileIn": Profile(id: "a").forSaving,
        ]
        for (name, value) in ours {
            #expect(names(value) == Set(shapes[name]?.properties?.keys.map(\.self) ?? []), "\(name)")
        }
    }

    @Test func `what must be named also when empty is written as null`() throws {
        var lost = LostDocument(Document(id: "a"))
        lost.lines = [LostLine(name: "", unit: "", quantity: "1", price: 1, taxName: "", taxPercent: nil)]
        let text = try Wire.text(lost)
        for name in ["due_on", "supply_on", "corrects", "tax_percent"] { #expect(text.contains("\"\(name)\":null")) }
        #expect(!text.contains("from_quote_id"))
        #expect(try Wire.read(text, as: LostDocument.self) == lost)
    }

    @Test func `a refusal with either kind of field list is read`() throws {
        let names: Problem = try Wire.read(#"{"error":"approval_needed","fields":["legal_name"],"fingerprint":"f"}"#)
        #expect(names.fields == ["legal_name"])
        let places: Problem = try Wire.read(#"{"error":"check_fields","fields":[{"field":"name","problem":"x"}]}"#)
        #expect(places.fields == ["name"])
        #expect(try Wire.read("{}", as: Problem.self) == Problem())
    }
}

struct MoneyTests {
    @Test func `amounts as people type them`() {
        let good = [
            "89.5": 8950, "£1,250": 125_000, "89,50": 8950, " 7 ": 700, ".5": 50, "0": 0, "1,234,567.89": 123_456_789,
        ]
        for (typed, amount) in good { #expect(Money.read(typed, "GBP") == amount, "\(typed)") }
        for bad in ["", "-5", "1.234", "five", "1.2.3", "£", "1e5", "9999999999", "1,23,4", "1.234.567", "0,125",
                    "1,234.567", "1234,567", "1٫5", "٣"] {
            #expect(Money.read(bad, "GBP") == nil, "\(bad)")
        }
        #expect(Money.plain(8905) == "89.05")
        #expect(Money.written(-123_400, "GBP") == "-£1,234.00")
    }

    @Test func `quantities and percentages keep to the server's limits`() {
        #expect(Numbers.quantity("1,5") == "1.5")
        #expect(Numbers.quantity("0.125") == "0.125")
        #expect(Numbers.quantity("100,000.0") == "100000")
        #expect(Numbers.quantity("2.00") == "2")
        for bad in ["0", "-1", "100001", "0.1234", "a", "", "100,000", ",125", "."] {
            #expect(Numbers.quantity(bad) == nil, "\(bad)")
        }
        #expect(Numbers.percent("20%") == "20")
        #expect(Numbers.percent("0") == "0")
        #expect(Numbers.percent("17.50") == "17.5")
        #expect(Numbers.percent("101") == nil)
    }
}

struct DayTests {
    @Test func `days are counted as the calendar does`() {
        #expect(Day("1970-01-01")?.count == 0)
        #expect(Day("2026-12-24")?.count == 20_811)
        #expect(Day("2028-02-29")?.plus(1).text == "2028-03-01")
        for bad in ["2027-02-29", "2026-13-01", "2026-00-10", "2026-04-31", "", "2026-1", "a-b-c"] {
            #expect(Day(bad) == nil, "\(bad)")
        }
        for count in stride(from: -100_000, through: 200_000, by: 37) {
            #expect(Day(Day(count: count).text) == Day(count: count))
        }
    }
}

struct DraftTests {
    private let rate = TaxRate(id: "r", version: 1, name: "VAT", percent: "20")
    private let tap = Price(id: "p", version: 1, name: "Kitchen tap", unit: "each", price: 8950, taxRateId: "r")
    private var draft: Document { Document(id: "d", version: 1, lines: [Line(from: tap, rate: rate, id: "l")]) }

    private func everyLine(_ document: Document, _ how: (inout Line) -> Void) -> Document {
        changed(document) { for at in $0.lines.indices { how(&$0.lines[at]) } }
    }

    @Test func `a list price is never sent, and a taken newer price is said`() {
        let line = draft.forSaving(version: 1, on: draft).lines[0]
        #expect(line.price == nil)
        #expect(!line.takeListPrice)
        let taken = everyLine(draft) { $0.price = 9500 }
        #expect(taken.forSaving(version: 1, on: draft).lines[0].takeListPrice)
        let typed = everyLine(draft) { ($0.price, $0.priceFrom) = (7, PriceFrom.typed) }
        #expect(typed.forSaving(version: 1, on: draft).lines[0].price == 7)
    }

    @Test func `changes of different things come together`() throws {
        let opened = changed(draft) {
            $0.lines.append(Line(id: "m", name: "Work"))
            $0.about = "Tap"
        }
        let wanted = changed(opened) {
            $0.lines[1].quantity = "3"
            $0.lines.append(Line(id: "n", name: "New"))
            $0.notes = "Mine"
        }
        let now = changed(opened) {
            $0.version = 2
            $0.about = "Theirs"
            $0.lines[0].quantity = "2"
            $0.lines[0].amount = 1
            $0.lines.append(Line(id: "o", name: "Other"))
        }
        let merged = try #require(Document.merge(opened: opened, wanted: wanted, now: now))
        #expect(merged.version == 2)
        #expect([merged.about, merged.notes] == ["Theirs", "Mine"])
        #expect(merged.lines.map { "\($0.id)\($0.quantity)" } == ["l2", "m3", "o1", "n1"])
        let without = changed(opened) { $0.lines.removeFirst() }
        #expect(Document.merge(opened: opened, wanted: without, now: changed(opened) { $0.version = 2 })?.lines.map(\.id) == ["m"])
    }

    @Test func `two changes of the same thing never come together`() {
        func quantity(_ text: String) -> Document { changed(everyLine(draft) { $0.quantity = text }) { $0.version = 2 } }
        func notes(_ text: String) -> Document { changed(draft) { $0.notes = text } }
        let empty = changed(draft) { $0.lines = [] }
        #expect(Document.merge(opened: draft, wanted: quantity("2"), now: quantity("3")) == nil)
        #expect(
            Document.merge(opened: draft, wanted: quantity("2"), now: everyLine(draft) { $0.price = 9 }) == nil,
            "the quantity belongs to the price")
        #expect(Document.merge(opened: draft, wanted: quantity("2"), now: empty) == nil, "removed there")
        #expect(Document.merge(opened: draft, wanted: empty, now: quantity("2")) == nil, "removed here")
        #expect(Document.merge(opened: draft, wanted: notes("a"), now: notes("b")) == nil)
        #expect(Document.merge(opened: draft, wanted: notes("a"), now: changed(draft) { $0.state = States.issued }) == nil)
        #expect(Document.merge(opened: draft, wanted: notes("a"), now: nil) == nil)
        #expect(
            Document.merge(opened: draft, wanted: quantity("2"), now: quantity("2"))?.lines.map(\.quantity) == ["2"],
            "the same change on both")
    }

    @Test func `a line that is new to the server goes with the price it had`() {
        let sent = draft.withKeptPrices(nil).forSaving(version: 0, on: nil).lines[0]
        #expect(sent.priceFrom == PriceFrom.typed)
        #expect(sent.price == 8950)
        #expect(sent.itemId == nil)
        #expect(draft.withKeptPrices(draft) == draft, "the server keeps this one by itself")
        #expect(draft.withKeptPrices(everyLine(draft) { $0.price = 7000 }).lines[0].priceFrom == PriceFrom.typed)
    }

    @Test func `the preview uses the same rule`() {
        let seen = draft.withPreview
        #expect(seen.total == 10740)
        #expect(seen.complete)
        #expect(seen.missingHere == ["no_customer"])
    }

    @Test func `a late suggestion becomes lines without invented prices`() {
        let heard = Heard(lines: [
            HeardLine(
                line: "1", said: "two taps", matched: true, name: "Kitchen tap", unit: "each", quantity: "2",
                itemId: "p", taxRateId: "r"),
            HeardLine(line: "2", said: "one old pipe", unsure: true, name: "Take away old pipe", quantity: "1"),
        ])
        let lines = Line.all(from: heard, prices: ["p": tap], rates: ["r": rate])
        #expect(lines[0].price == 8950)
        #expect(lines[0].taxPercent == "20")
        #expect(lines[1].priceFrom == PriceFrom.none)
        #expect(lines[1].price == nil)
    }

    @Test func `reminders rest after a message and end with the quote`() throws {
        let profile = Profile(id: "b", version: 1, remindQuoteDays: 5, remindInvoiceDays: 1)
        let today = try #require(Day("2026-12-23"))
        let quote = Document(id: "q", state: States.issued, issuedOn: "2026-12-18", dueOn: "2027-01-17")
        let invoice = Document(
            id: "i", kind: Kinds.invoice, state: States.issued, issuedOn: "2026-12-01", dueOn: "2026-12-22")
        func found(_ documents: Document..., own: Profile? = nil) -> [String] {
            Reminder.all(documents, own ?? profile, today: today).map { "\($0.id)\($0.days)" }
        }
        #expect(found(quote, invoice) == ["i1", "q5"])
        #expect(found(changed(quote) { $0.issuedOn = "2026-12-19" }, changed(invoice) { $0.dueOn = "2026-12-23" }) == [])
        #expect(found(changed(quote) { $0.chasedOn = "2026-12-20" }) == [])
        #expect(found(changed(quote) { $0.chasedOn = "2026-12-18" }) == ["q5"])
        #expect(found(changed(quote) { $0.dueOn = "2026-12-22" }, changed(quote) { $0.state = States.accepted }) == [])
        #expect(found(quote, invoice, own: Profile(id: "b")) == [])
    }

    @Test func `a recording that stops in the middle of a frame keeps the frames before it`() throws {
        // 44,100 Hz, mono, AAC-LC, with three frames of 20 bytes of sound; the last one is cut.
        let frame = Data([0xFF, 0xF1, 0x50, 0x40, 27 >> 3, (27 & 7) << 5, 0]) + Data(count: 20)
        let sound = try #require(Adts(frame + frame + frame.prefix(15)))
        #expect(sound.sampleRate == 44100)
        #expect(sound.channels == 1)
        #expect(sound.frames == [7..<27, 34..<54])
        #expect(sound.config == Data([0x12, 0x08]))
        #expect(Adts(Data(count: 40)) == nil)
        #expect(Adts(Data()) == nil)
    }
}

struct MomentTests {
    @Test func `a moment is read with and without parts of a second, in every zone`() {
        #expect(Moment.seconds("1970-01-01T00:00:00Z") == 0)
        #expect(Moment.seconds("2026-12-24T10:15:30.123456+00:00") == 1_798_107_330)
        #expect(Moment.seconds("2026-12-24T16:15:30+06:00") == 1_798_107_330)
        #expect(Moment.seconds("2026-12-24T05:15:30-05:00") == 1_798_107_330)
        for wrong in ["", "2026-12-24", "2026-12-24T10", "2026-13-24T10:15:30Z", "2026-12-24T25:15:30Z"] {
            #expect(Moment.seconds(wrong) == nil)
        }
    }
}
