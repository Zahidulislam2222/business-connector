/// A record as this device got it, with the number of its change.
struct Held: Equatable {
    /// The number did not arrive yet.
    static let answered = Int.max

    var record: Record
    var change: Int
}

/// What this device sends back after the server was restored from a backup.
enum SendBack: Equatable {
    /// Not there any more: as new.
    case asNew(Record)
    /// There, but older: as a change on the version that the server has now.
    case asChange(Record, base: Int)
    /// There, and changed by another device after the restore. The owner chooses between the two.
    case asConflict(Record)
    /// `mark`: what the owner had said about it, such as "paid". It is offered when the document is back.
    case asLostDocument(Document, mark: String?)
    /// The draft of a credit note. The server makes it again from its invoice.
    case asCredit(Document)
    /// The backup has no mark or another one. "undo" when the owner had taken back the one that the backup still has.
    case asLostMark(Document, mark: String)
    case asAiSwitch(Profile)

    var record: Record {
        switch self {
        case .asNew(let it), .asChange(let it, _), .asConflict(let it): it
        case .asLostDocument(let it, _), .asCredit(let it), .asLostMark(let it, _): .document(it)
        case .asAiSwitch(let it): .profile(it)
        }
    }

    /// First what others point to. An invoice before the credit note that corrects it.
    fileprivate var order: Int {
        switch self {
        case .asLostDocument(let it, _): it.kind == Kinds.creditNote ? 6 : 5
        case .asLostMark: 7
        case .asCredit: 8
        case .asNew(let it), .asChange(let it, _), .asConflict(let it):
            switch it.kind {
            case .taxRate: 0
            case .customer: 1
            case .price: 2
            case .capture: 3
            case .document: 4
            default: 9
            }
        case .asAiSwitch: 9
        }
    }
}

enum Restore {
    private static let marks: Set = [States.accepted, States.declined, States.paid]

    /// Compares the old copy with the new one. A record at or below `restoredCounter` that is missing was removed on
    /// purpose and stays away.
    static func compare(_ old: [Held], _ now: [String: Held], restoredCounter: Int) throws -> [SendBack] {
        var found: [SendBack] = []
        for held in old where held.change > restoredCounter {
            let there = now[held.record.id]?.record
            let newer = (now[held.record.id]?.change ?? 0) > restoredCounter
            func back(_ version: Int) -> SendBack {
                newer ? .asConflict(held.record) : .asChange(held.record, base: version)
            }
            switch held.record {
            case .document(let it):
                if let item = document(it, Document(there), newer, back) { found.append(item) }
            case .customer, .price, .taxRate:
                if let there {
                    if try !there.says(held.record) { found.append(back(there.version)) }
                } else {
                    found.append(.asNew(held.record))
                }
            case .capture:
                if there == nil { found.append(.asNew(held.record)) }
            case .profile(let it):
                guard let there = Profile(there) else { continue }
                if let item = profile(it, there, newer) { found.append(item) }
                if !newer, there.aiOn != it.aiOn { found.append(.asAiSwitch(it)) }
            case .message: break  // quickly written again
            }
        }
        // In order, and what is equal in rank stays as it was.
        return found.enumerated().sorted { ($0.element.order, $0.offset) < ($1.element.order, $1.offset) }
            .map(\.element)
    }

    /// Payment words, tax number and legal name that only this phone still has. They are never sent back without the
    /// owner's approval, but the next invoice would name the old account, so the owner has to hear of it.
    static func lostDetails(_ old: [Held], _ now: [String: Held], restoredCounter: Int) -> Details? {
        guard let held = old.lazy.filter({ $0.change > restoredCounter }).compactMap({ Profile($0.record) }).first,
              let there = Profile(now[held.id]?.record), held.details != there.details else { return nil }
        return held.details
    }

    /// Everything that needs no approval. A change that waits here must not carry the lost details either.
    private static func profile(_ held: Profile, _ there: Profile, _ newer: Bool) -> SendBack? {
        if held.forSaving == there.forSaving { return nil }
        let open = held.with(there.details)
        if newer, open.forSaving != there.forSaving { return .asConflict(.profile(open)) }
        return .asChange(.profile(open), base: there.version)
    }

    private static func document(
        _ held: Document, _ there: Document?, _ newer: Bool, _ back: (Int) -> SendBack
    ) -> SendBack? {
        if held.state == States.draft {
            if held.kind == Kinds.creditNote { return there == nil && held.correctsId != nil ? .asCredit(held) : nil }
            guard let there else { return .asNew(.document(held)) }
            return there.state == States.draft && !held.sameDraft(as: there) ? back(there.version) : nil
        }
        guard let there, there.state != States.draft else { return .asLostDocument(held, mark: mark(of: held)) }
        return lostMark(held, there, newer).map { .asLostMark(held, mark: $0) }
    }

    private static func lostMark(_ held: Document, _ there: Document, _ newer: Bool) -> String? {
        if there.state == States.issued { return mark(of: held) }
        // A mark from after the restore is somebody's new answer.
        if newer || !marks.contains(there.state) { return nil }
        if held.state == States.issued { return "undo" }
        return mark(of: held).flatMap { $0 == there.state ? nil : $0 }
    }

    private static func mark(of held: Document) -> String? {
        if held.state == States.invoiced { return States.accepted }
        return marks.contains(held.state) ? held.state : nil
    }
}

extension LostDocument {
    init(_ document: Document) {
        self.init(
            id: document.id, kind: document.kind, number: document.number ?? "", issuedOn: document.issuedOn ?? "",
            dueOn: document.dueOn, supplyOn: document.supplyOn, about: document.about, notes: document.notes,
            days: document.days, reason: document.reason, corrects: document.correctsNumber,
            fromQuoteId: document.fromQuoteId, currency: document.currency,
            pricesIncludeTax: document.pricesIncludeTax, customer: document.customer ?? CustomerWords(),
            business: document.business,
            lines: document.lines.map {
                LostLine(
                    name: $0.name, unit: $0.unit, quantity: $0.quantity, price: $0.price ?? 0, taxName: $0.taxName,
                    taxPercent: $0.taxPercent)
            },
            sums: [document.net, document.tax, document.total])
    }

    /// The same document as a paper to look at. The sums are the claimed ones; the server checks them again.
    var paper: Document {
        var paper = Document(id: id, kind: kind, state: States.issued)
        paper.number = number
        paper.customer = customer
        paper.business = business
        paper.about = about
        paper.notes = notes
        paper.days = days
        paper.supplyOn = supplyOn
        paper.reason = reason
        paper.currency = currency
        paper.pricesIncludeTax = pricesIncludeTax
        paper.issuedOn = issuedOn
        paper.dueOn = dueOn
        paper.correctsNumber = corrects
        paper.fromQuoteId = fromQuoteId
        paper.lines = lines.enumerated().map { at, line in
            Line(
                id: "\(at)", name: line.name, unit: line.unit, quantity: line.quantity, priceFrom: PriceFrom.typed,
                price: line.price, taxName: line.taxName, taxPercent: line.taxPercent)
        }
        paper = paper.withPreview
        if sums.count == 3 { (paper.net, paper.tax, paper.total) = (sums[0], sums[1], sums[2]) }
        return paper
    }
}
