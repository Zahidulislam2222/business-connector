import Foundation

/// The kinds of records of which this phone keeps a copy, as the server names them.
enum Kind: String, CaseIterable, Codable, Sendable {
    case profile, customer
    case taxRate = "tax_rate"
    case price, document, capture, message

    func key(_ id: String) -> String { "\(rawValue):\(id)" }

    func address(_ id: String) -> String {
        switch self {
        case .profile: "/profile"
        case .taxRate: "/tax-rates/\(id)"
        default: "/\(rawValue)s/\(id)"
        }
    }

    func read(_ text: String) throws -> Record {
        switch self {
        case .profile: .profile(try Wire.read(text))
        case .customer: .customer(try Wire.read(text))
        case .taxRate: .taxRate(try Wire.read(text))
        case .price: .price(try Wire.read(text))
        case .document: .document(try Wire.read(text))
        case .capture: .capture(try Wire.read(text))
        case .message: .message(try Wire.read(text))
        }
    }

    /// "customer:<id>" as its two parts.
    static func split(_ record: String) -> (word: String, id: String) {
        let parts = record.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
        return (String(parts[0]), parts.count > 1 ? String(parts[1]) : "")
    }
}

/// A record of which every device keeps a copy.
enum Record: Equatable, Sendable {
    case profile(Profile)
    case customer(Customer)
    case taxRate(TaxRate)
    case price(Price)
    case document(Document)
    case capture(Capture)
    case message(Message)

    private var kept: any Kept {
        switch self {
        case .profile(let it): it
        case .customer(let it): it
        case .taxRate(let it): it
        case .price(let it): it
        case .document(let it): it
        case .capture(let it): it
        case .message(let it): it
        }
    }

    var id: String { kept.id }
    var version: Int { kept.version }
    var kind: Kind { type(of: kept).slot }
    var key: String { kind.key(id) }

    func text() throws -> String { try Wire.text(kept) }

    /// What a save sends. The version is put in when it is really sent.
    func forSaving(on server: Record?) throws -> String {
        switch self {
        case .profile(let it): try Wire.text(ProfileSave(version: 0, profile: it.forSaving))
        case .customer(let it):
            try Wire.text(CustomerIn(
                version: 0, name: it.name, company: it.company, email: it.email, phone: it.phone,
                address: it.address, notes: it.notes))
        case .taxRate(let it): try Wire.text(TaxRateIn(version: 0, name: it.name, percent: it.percent))
        case .price(let it):
            try Wire.text(PriceIn(
                version: 0, name: it.name, unit: it.unit, price: it.price, taxRateId: it.taxRateId,
                alsoCalled: it.alsoCalled))
        case .document(let it): try Wire.text(it.forSaving(version: 0, on: Document(server)))
        case .capture, .message: throw NotSaved()  // a note is sent once and a message never
        }
    }

    struct NotSaved: Error {}

    /// What must be on the server before this can be.
    var needs: Set<String> {
        switch self {
        case .price(let it): Set(it.taxRateId.map { [Kind.taxRate.key($0)] } ?? [])
        case .document(let it):
            Set([it.customerId.map(Kind.customer.key)].compactMap(\.self)
                + it.lines.flatMap { [$0.itemId.map(Kind.price.key), $0.taxRateId.map(Kind.taxRate.key)] }
                .compactMap(\.self))
        default: []
        }
    }

    /// The same content, whatever the versions are.
    func says(_ other: Record) throws -> Bool {
        if case .document(let here) = self, case .document(let there) = other {
            return here.state == there.state && here.sameDraft(as: there)
        }
        guard kind == other.kind else { return false }
        return try forSaving(on: nil) == other.forSaving(on: nil)
    }
}

protocol Kept: Codable, Equatable, Sendable, Identifiable where ID == String {
    static var slot: Kind { get }
    var id: String { get }
    var version: Int { get }
    var record: Record { get }
    init?(_ record: Record?)
}

extension Profile: Kept {
    static var slot: Kind { .profile }
    var record: Record { .profile(self) }

    init?(_ record: Record?) {
        guard case .profile(let it) = record else { return nil }
        self = it
    }
}

extension Customer: Kept {
    static var slot: Kind { .customer }
    var record: Record { .customer(self) }

    init?(_ record: Record?) {
        guard case .customer(let it) = record else { return nil }
        self = it
    }
}

extension TaxRate: Kept {
    static var slot: Kind { .taxRate }
    var record: Record { .taxRate(self) }

    init?(_ record: Record?) {
        guard case .taxRate(let it) = record else { return nil }
        self = it
    }
}

extension Price: Kept {
    static var slot: Kind { .price }
    var record: Record { .price(self) }

    init?(_ record: Record?) {
        guard case .price(let it) = record else { return nil }
        self = it
    }
}

extension Document: Kept {
    static var slot: Kind { .document }
    var record: Record { .document(self) }

    init?(_ record: Record?) {
        guard case .document(let it) = record else { return nil }
        self = it
    }
}

extension Capture: Kept {
    static var slot: Kind { .capture }
    var record: Record { .capture(self) }

    init?(_ record: Record?) {
        guard case .capture(let it) = record else { return nil }
        self = it
    }
}

extension Message: Kept {
    static var slot: Kind { .message }
    var record: Record { .message(self) }

    init?(_ record: Record?) {
        guard case .message(let it) = record else { return nil }
        self = it
    }
}

/// A record as a screen shows it: the owner's own version while it waits, otherwise the server's.
struct Seen<Value: Kept>: Equatable, Sendable, Identifiable {
    var value: Value
    var waiting: Bool
    var server: Value?
    /// Where it stands among the changes; what waits here is the newest.
    var change = Int.max

    var id: String { value.id }
}

/// `value` with some of its fields changed.
func changed<T>(_ value: T, _ change: (inout T) throws -> Void) rethrows -> T {
    var copy = value
    try change(&copy)
    return copy
}

func newId() -> String { UUID().uuidString.lowercased() }
