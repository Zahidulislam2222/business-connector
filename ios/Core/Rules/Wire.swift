import Foundation

/// What goes over the wire, as contract/openapi.json says. Fields this app does not know are ignored, because an
/// installed app may be older than the server.
enum Wire {
    static func text(_ value: some Encodable) throws -> String {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        return String(decoding: try encoder.encode(value), as: UTF8.self)
    }

    static func read<T: Decodable>(_ text: String, as type: T.Type = T.self) throws -> T {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(type, from: Data(text.utf8))
    }
}

/// A field that the server wants to see also when it is empty.
@propertyWrapper
struct Null<Value: Codable & Equatable & Sendable>: Codable, Equatable, Sendable {
    var wrappedValue: Value?

    init(wrappedValue: Value?) {
        self.wrappedValue = wrappedValue
    }

    init(from decoder: Decoder) throws {
        let box = try decoder.singleValueContainer()
        wrappedValue = box.decodeNil() ? nil : try box.decode(Value.self)
    }

    func encode(to encoder: Encoder) throws {
        var box = encoder.singleValueContainer()
        if let wrappedValue { try box.encode(wrappedValue) } else { try box.encodeNil() }
    }
}

/// Why the server refused. Something between us and the server can answer too, so every field may be missing.
struct Problem: Decodable, Equatable, Sendable {
    /// `fields` is a list of names for approval_needed and a list of places for check_fields.
    struct Field: Decodable, Equatable, Sendable {
        var field: String

        private enum Key: String, CodingKey { case field }

        init(from decoder: Decoder) throws {
            if let name = try? decoder.singleValueContainer().decode(String.self) {
                field = name
            } else {
                field = try decoder.container(keyedBy: Key.self).decode(String.self, forKey: .field)
            }
        }
    }

    var error = ""
    var message = ""
    var serverTime: Int?
    var fingerprint: String?
    var fields: [String] = []
    var missing: [String] = []
    var page: String?
    var current: Change?
    var reason: String?

    init(error: String = "", message: String = "") {
        self.error = error
        self.message = message
    }

    private enum Key: String, CodingKey {
        case error, message, serverTime, fingerprint, fields, missing, page, current, reason
    }

    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Key.self)
        error = try box.decodeIfPresent(String.self, forKey: .error) ?? ""
        message = try box.decodeIfPresent(String.self, forKey: .message) ?? ""
        serverTime = try box.decodeIfPresent(Int.self, forKey: .serverTime)
        fingerprint = try box.decodeIfPresent(String.self, forKey: .fingerprint)
        fields = try box.decodeIfPresent([Field].self, forKey: .fields)?.map(\.field) ?? []
        missing = try box.decodeIfPresent([String].self, forKey: .missing) ?? []
        page = try box.decodeIfPresent(String.self, forKey: .page)
        current = try box.decodeIfPresent(Change.self, forKey: .current)
        reason = try box.decodeIfPresent(String.self, forKey: .reason)
    }
}

struct Tokens: Codable, Equatable, Sendable {
    var accessToken: String
    var refreshToken: String
    var expiresIn: Int
    var deviceId: String
}

struct Device: Codable, Equatable, Sendable, Identifiable {
    var id: String
    var name: String
    var platform: String
    var createdAt: String
    var lastUsed: String?
    var thisOne: Bool
    var canApprove: Bool
}

struct Me: Codable, Equatable, Sendable {
    var email: String
    var business: String
    var timezone: String
    var device: Device
    var codesLeft: Int
    var hasSecondContact: Bool
    var accountPage: String
    var supportEmail: String
}

struct Devices: Codable, Equatable, Sendable {
    var devices: [Device]
}

struct AiState: Codable, Equatable, Sendable {
    var ready: Bool
    var whyNot: String
    var speechCompany: String
    var writingCompany: String
    var callsToday: Int
    var callsADay: Int
}

struct Config: Codable, Equatable, Sendable {
    var serverTime: String
    var voiceMaxBytes: Int
    var voiceMaxSeconds: Int
    var photoMaxBytes: Int
    var photosPerNote: Int
    var linesMax: Int
    var currencies: [String]
    var uploadsOpen: Bool
    var ai: AiState
    var privacyPage: String
    var helpPage: String
    var removalPage: String
}

struct Profile: Codable, Equatable, Sendable {
    var id: String
    var version = 0
    var legalName = ""
    var tradingName = ""
    var address = ""
    var legalAddress = ""
    var email = ""
    var phone = ""
    var taxLabel = ""
    var taxNumber = ""
    var currency = "GBP"
    var pricesIncludeTax = false
    var paymentWords = ""
    var terms = ""
    var signOff = ""
    var quoteValidDays = 30
    var invoiceDueDays = 14
    var remindQuoteDays = 0
    var remindInvoiceDays = 0
    var messages: [String: String] = [:]
    var customerSource = "own"
    var aiOn = false
    var aiAgreed = false
    var detailsChanged = false
}

/// What only the owner's approval can change.
struct Details: Codable, Equatable, Sendable {
    var legalName: String
    var taxNumber: String
    var paymentWords: String
}

struct ProfileIn: Codable, Equatable, Sendable {
    var legalName: String
    var tradingName: String
    var address: String
    var legalAddress: String
    var email: String
    var phone: String
    var taxLabel: String
    var taxNumber: String
    var currency: String
    var pricesIncludeTax: Bool
    var paymentWords: String
    var terms: String
    var signOff: String
    var quoteValidDays: Int
    var invoiceDueDays: Int
    var remindQuoteDays: Int
    var remindInvoiceDays: Int
    var messages: [String: String]
    var customerSource: String
}

struct Approval: Codable, Equatable, Sendable {
    var fingerprint: String
    var key: String
    var signature: String

    /// Sent when this phone has no approval key. It approves nothing: the server answers with the page to do it on.
    static func without(_ fingerprint: String) -> Approval {
        Approval(fingerprint: fingerprint, key: "00000000-0000-4000-8000-000000000000", signature: "")
    }
}

struct ProfileSave: Codable, Equatable, Sendable {
    var version: Int
    var profile: ProfileIn
    var approval: Approval?
}

struct Customer: Codable, Equatable, Sendable {
    var id: String
    var version = 0
    var name = ""
    var company = ""
    var email = ""
    var phone = ""
    var address = ""
    var notes = ""
}

struct CustomerIn: Codable, Equatable, Sendable {
    var version: Int
    var name: String
    var company: String
    var email: String
    var phone: String
    var address: String
    var notes: String
}

struct TaxRate: Codable, Equatable, Sendable {
    var id: String
    var version = 0
    var name = ""
    var percent = "0"
}

struct TaxRateIn: Codable, Equatable, Sendable {
    var version: Int
    var name: String
    var percent: String
}

struct Price: Codable, Equatable, Sendable {
    var id: String
    var version = 0
    var name = ""
    var unit = Price.each
    var price = 0
    var taxRateId: String?
    var alsoCalled = ""

    /// The unit of what is counted.
    static let each = "each"
}

struct PriceIn: Codable, Equatable, Sendable {
    var version: Int
    var name: String
    var unit: String
    var price: Int
    var taxRateId: String?
    var alsoCalled: String
}

struct Capture: Codable, Equatable, Sendable {
    enum State {
        static let here = "here"  // only on this phone so far; the server never says this
        static let uploading = "uploading"
        static let working = "working"
        static let drafted = "drafted"
        static let kept = "kept"
        static let paused = "paused"
        static let failed = "failed"
    }

    var id: String
    var version = 0
    var state = State.here
    var text = ""
    var recordedAt = ""
    var voiceId: String?
    var photoIds: [String] = []
    var missingFiles: [String] = []
    var customerId: String?
    var heard = ""
    var problem = ""
    var documentId: String?

    var fileIds: [String] { (voiceId.map { [$0] } ?? []) + photoIds }
}

struct CaptureIn: Codable, Equatable, Sendable {
    var text: String
    var recordedAt: String
    var voiceId: String?
    var photoIds: [String]
    var customerId: String?
    var wantsDraft: Bool
}

enum PriceFrom {
    static let list = "list"
    static let typed = "typed"
    static let none = "none"
}

struct Line: Codable, Equatable, Sendable, Identifiable {
    var id: String
    var name = ""
    var unit = ""
    var quantity = "1"
    var priceFrom = PriceFrom.none
    var price: Int?
    var itemId: String?
    var taxRateId: String?
    var taxName = ""
    var taxPercent: String?
    var amount: Int?
    var net: Int?
    var newerPrice: Int?
}

struct LineIn: Codable, Equatable, Sendable {
    var id: String
    var name: String
    var unit: String
    var quantity: String
    var priceFrom: String
    var price: Int?
    var itemId: String?
    var taxRateId: String?
    var takeListPrice: Bool
}

struct DocumentIn: Codable, Equatable, Sendable {
    var version: Int
    var kind: String
    var customerId: String?
    var about: String
    var notes: String
    var days: Int
    var supplyOn: String?
    var lines: [LineIn]
    var captureId: String?
    /// For an invoice draft that a restore lost, so that its quote is not invoiced twice.
    var fromQuoteId: String?
}

struct TaxSum: Codable, Equatable, Sendable {
    var percent: String
    var net: Int
    var tax: Int
}

struct HeardLine: Codable, Equatable, Sendable {
    var line: String
    var said = ""
    var matched = false
    var unsure = false
    var name = ""
    var unit = ""
    var quantity = ""
    var itemId: String?
    var taxRateId: String?
}

struct Heard: Codable, Equatable, Sendable {
    var text = ""
    var customer = ""
    var about = ""
    var lines: [HeardLine] = []
    var doubts: [String] = []
}

struct CustomerWords: Codable, Equatable, Sendable {
    var name = ""
    var company = ""
    var address = ""
    var email = ""
    var phone = ""
}

struct BusinessWords: Codable, Equatable, Sendable {
    var legalName = ""
    var tradingName = ""
    var address = ""
    var legalAddress = ""
    var email = ""
    var phone = ""
    var taxLabel = ""
    var taxNumber = ""
    var paymentWords = ""
    var terms = ""
}

struct Document: Codable, Equatable, Sendable {
    var id: String
    var version = 0
    var kind = Kinds.quote
    var state = States.draft
    var expired = false
    var madeBy = "owner"
    var number: String?
    var customerId: String?
    var customer: CustomerWords?
    var business = BusinessWords()
    var about = ""
    var notes = ""
    var days = 30
    var supplyOn: String?
    var reason = ""
    var currency = "GBP"
    var pricesIncludeTax = false
    var lines: [Line] = []
    var taxes: [TaxSum] = []
    var net = 0
    var tax = 0
    var total = 0
    var complete = true
    var issuedOn: String?
    var dueOn: String?
    var fromQuoteId: String?
    var correctsId: String?
    var correctsNumber: String?
    var captureId: String?
    var heard: Heard?
    var suggestion: Heard?
    var fingerprint = ""
    var missing: [String] = []
    var cannotPrint: [String] = []
    var detailsChanged = false
    var pdfId: String?
    var chasedOn: String?
    var recovered = false
}

struct IssueIn: Codable, Equatable, Sendable {
    var approval: Approval
    var detailsConfirmed: Bool
}

struct Decision: Codable, Equatable, Sendable {
    var approval: Approval
}

struct Refusal: Codable, Equatable, Sendable {
    var fingerprint: String
}

struct NewId: Codable, Equatable, Sendable {
    var id: String
}

struct CreditIn: Codable, Equatable, Sendable {
    var id: String
    var reason: String
}

struct MarkIn: Codable, Equatable, Sendable {
    var key: String
    var mark: String
}

struct MessageIn: Codable, Equatable, Sendable {
    var id: String
    var purpose: String
    var byAi: Bool
    var tone: String
}

struct Switch: Codable, Equatable, Sendable {
    var on: Bool
}

struct Choice: Codable, Equatable, Sendable {
    var apply: Bool
    var approval: Approval?
}

struct Message: Codable, Equatable, Sendable {
    var id: String
    var version = 0
    var documentId = ""
    var purpose = ""
    var state = "writing"
    var text = ""
    var madeBy = "template"
}

struct Change: Codable, Equatable, Sendable {
    var change: Int
    var kind: String
    var id: String
    var removed: Bool
    var profile: Profile?
    var customer: Customer?
    var taxRate: TaxRate?
    var price: Price?
    var document: Document?
    var capture: Capture?
    var message: Message?

    var record: Record? {
        profile.map(Record.profile) ?? customer.map(Record.customer) ?? taxRate.map(Record.taxRate)
            ?? price.map(Record.price) ?? document.map(Record.document) ?? capture.map(Record.capture)
            ?? message.map(Record.message)
    }
}

struct Changes: Codable, Equatable, Sendable {
    var generation: Int
    var reload: Bool
    var cursor: Int
    var more: Bool
    var changes: [Change]
    var restoredCounter: Int?
}

struct ClaudeRequest: Codable, Equatable, Sendable, Identifiable {
    var id: String
    var what: String
    var details: [[String]]
    var state: String
    var waiting: Bool
    var message: String
    var expiresAt: String
    var fingerprint: String
}

struct ClaudeRequests: Codable, Equatable, Sendable {
    var requests: [ClaudeRequest]
}

struct ActivityLine: Codable, Equatable, Sendable, Identifiable {
    var id: Int
    var at: String
    var who: String
    var what: String
    var outcome: String
}

struct ActivityPage: Codable, Equatable, Sendable {
    var lines: [ActivityLine]
    var older: Int?
}

struct NumberState: Codable, Equatable, Sendable {
    var kind: String
    var prefix: String
    var next: Int
    var confirmed: Bool
    var missing: [String]
}

struct RestoreCheck: Codable, Equatable, Sendable, Identifiable {
    var id: String
    var kind: String
    var documentId: String?
    var number: String
    /// What a device holds: accepted, declined, paid or undo. Nil for a document.
    var mark: String?
    var says: String
    /// What the owner signs to take a document back; empty for a mark.
    var fingerprint: String
    var document: LostDocument?
    var cannotPrint: [String]
}

struct RestoreState: Codable, Equatable, Sendable {
    var restoredCounter: Int?
    var checksOpen: Bool
    var numbers: [NumberState]
    var checks: [RestoreCheck]

    var needsOwner: Bool { checksOpen || (restoredCounter != nil && numbers.contains { !$0.confirmed }) }
}

struct LastNumbers: Codable, Equatable, Sendable {
    var quote: Int
    var invoice: Int
    var creditNote: Int
}

struct LostMark: Codable, Equatable, Sendable {
    var documentId: String
    var mark: String
}

struct LostLine: Codable, Equatable, Sendable {
    var name: String
    var unit: String
    var quantity: String
    var price: Int
    var taxName: String
    @Null var taxPercent: String?
}

struct LostDocument: Codable, Equatable, Sendable {
    var id: String
    var kind: String
    var number: String
    var issuedOn: String
    @Null var dueOn: String?
    @Null var supplyOn: String?
    var about: String
    var notes: String
    var days: Int
    var reason: String
    @Null var corrects: String?
    /// So that the quote is not invoiced twice.
    var fromQuoteId: String?
    var currency: String
    var pricesIncludeTax: Bool
    var customer: CustomerWords
    var business: BusinessWords
    var lines: [LostLine]
    var sums: [Int]
}
