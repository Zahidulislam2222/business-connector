import Foundation

extension Document {
    /// A draft as it is sent. `server` is the server's copy: a list line whose price differs from it means that the
    /// owner took the newer list price.
    func forSaving(version: Int, on server: Document?) -> DocumentIn {
        let before = Dictionary(server?.lines.map { ($0.id, $0) } ?? []) { first, _ in first }
        return DocumentIn(
            version: version, kind: kind, customerId: customerId, about: about, notes: notes, days: days,
            supplyOn: supplyOn,
            lines: lines.map { line in
                let old = before[line.id]
                return LineIn(
                    id: line.id, name: line.name, unit: line.unit, quantity: line.quantity,
                    priceFrom: line.priceFrom, price: line.priceFrom == PriceFrom.typed ? line.price : nil,
                    itemId: line.itemId, taxRateId: line.taxRateId,
                    takeListPrice: line.priceFrom == PriceFrom.list && old?.priceFrom == PriceFrom.list
                        && old?.itemId == line.itemId && old?.price != line.price)
            },
            captureId: captureId,
            fromQuoteId: server == nil && kind == Kinds.invoice ? fromQuoteId : nil)
    }

    /// The same words in both, prices included.
    func sameDraft(as other: Document) -> Bool {
        customerId == other.customerId && about == other.about && notes == other.notes && days == other.days
            && supplyOn == other.supplyOn && lines.map(\.id) == other.lines.map(\.id)
            && lines.map(\.choice) == other.lines.map(\.choice)
    }

    /// Puts a change that was made on `opened` into what is here `now`. Nil when another device changed the same thing
    /// meanwhile, or when the draft is gone or issued: then the owner chooses between two versions. One line is one
    /// thing, because a quantity belongs to its price.
    static func merge(opened: Document, wanted: Document, now: Document?) -> Document? {
        guard let now, now.state == States.draft else { return nil }
        var clear = true
        func pick<T: Equatable>(_ before: T, _ mine: T, _ theirs: T) -> T {
            if mine == before { return theirs }
            if theirs != before, theirs != mine { clear = false }
            return mine
        }
        func byId(_ document: Document) -> [String: Line] {
            Dictionary(document.lines.map { ($0.id, $0) }) { first, _ in first }
        }
        let (before, mine, theirs) = (byId(opened), byId(wanted), byId(now))
        var merged = now
        merged.lines = (now.lines + wanted.lines.filter { theirs[$0.id] == nil }).compactMap { line in
            let (own, other) = (mine[line.id], theirs[line.id])
            let takesOwn = pick(before[line.id]?.choice, own?.choice, other?.choice) == own?.choice
            return takesOwn && own?.choice != other?.choice ? own : other
        }
        merged.customerId = pick(opened.customerId, wanted.customerId, now.customerId)
        if merged.customerId != now.customerId { merged.customer = nil }
        merged.about = pick(opened.about, wanted.about, now.about)
        merged.notes = pick(opened.notes, wanted.notes, now.notes)
        merged.days = pick(opened.days, wanted.days, now.days)
        merged.supplyOn = pick(opened.supplyOn, wanted.supplyOn, now.supplyOn)
        return clear ? merged : nil
    }

    /// For a draft that is new to the server, or whose line is. The server takes today's price for a line from the
    /// list, but the owner saw this one, so it goes as a typed price.
    func withKeptPrices(_ server: Document?) -> Document {
        let there = Dictionary(server?.lines.map { ($0.id, $0) } ?? []) { first, _ in first }
        return changed(self) {
            for (at, line) in lines.enumerated() where line.priceFrom == PriceFrom.list && line.price != nil {
                if let old = there[line.id], old.priceFrom == PriceFrom.list, old.itemId == line.itemId,
                   old.price == line.price { continue }
                $0.lines[at].priceFrom = PriceFrom.typed
                $0.lines[at].itemId = nil
                $0.lines[at].newerPrice = nil
            }
        }
    }

    /// What this phone can tell about a draft before the server says it: the same codes as `missing`.
    var missingHere: [String] {
        (lines.isEmpty ? ["no_lines"] : []) + (lines.contains { $0.price == nil } ? ["line_without_price"] : [])
            + (customerId == nil ? ["no_customer"] : [])
    }

    /// A new document that takes its usual values from the business details.
    init(new kind: String, for profile: Profile?) {
        self.init(id: newId(), kind: kind)
        days = (kind == Kinds.quote ? profile?.quoteValidDays : profile?.invoiceDueDays) ?? days
        currency = profile?.currency ?? currency
        pricesIncludeTax = profile?.pricesIncludeTax ?? false
    }
}

extension Line {
    /// What the owner decides about a line. Sums, names of taxes and hints follow from it.
    fileprivate struct Choice: Equatable {
        var name, unit, quantity, priceFrom: String
        var price: Int?
        var itemId, taxRateId: String?
    }

    fileprivate var choice: Choice {
        Choice(
            name: name, unit: unit, quantity: quantity, priceFrom: priceFrom, price: price, itemId: itemId,
            taxRateId: taxRateId)
    }

    private static let unitMost = 20

    /// A line from the price list, at the price this phone knows. The server looks the price up again.
    init(from item: Price, rate: TaxRate?, id: String) {
        self.init(
            id: id, name: item.name, unit: String(item.unit.prefix(Self.unitMost)), priceFrom: PriceFrom.list,
            price: item.price, itemId: item.id, taxRateId: rate?.id, taxName: rate?.name ?? "",
            taxPercent: rate?.percent)
    }

    /// The AI's late result as lines of the owner's own draft. Prices come from the list or are still to be typed.
    static func all(from suggestion: Heard, prices: [String: Price], rates: [String: TaxRate]) -> [Line] {
        suggestion.lines.map { heard in
            let item = heard.itemId.flatMap { prices[$0] }
            let rate = (heard.taxRateId ?? item?.taxRateId).flatMap { rates[$0] }
            return Line(
                id: heard.line, name: heard.name.or(item?.name ?? heard.said), unit: heard.unit.or(item?.unit ?? ""),
                quantity: heard.quantity.or("1"), priceFrom: item == nil ? PriceFrom.none : PriceFrom.list,
                price: item?.price, itemId: item?.id, taxRateId: rate?.id, taxName: rate?.name ?? "",
                taxPercent: rate?.percent)
        }
    }
}

extension Profile {
    var forSaving: ProfileIn {
        ProfileIn(
            legalName: legalName, tradingName: tradingName, address: address, legalAddress: legalAddress,
            email: email, phone: phone, taxLabel: taxLabel, taxNumber: taxNumber, currency: currency,
            pricesIncludeTax: pricesIncludeTax, paymentWords: paymentWords, terms: terms, signOff: signOff,
            quoteValidDays: quoteValidDays, invoiceDueDays: invoiceDueDays, remindQuoteDays: remindQuoteDays,
            remindInvoiceDays: remindInvoiceDays, messages: messages, customerSource: customerSource)
    }

    /// These say who is paid and who asks for it, so the server wants the owner's approval for a change.
    var details: Details {
        get { Details(legalName: legalName, taxNumber: taxNumber, paymentWords: paymentWords) }
        set { (legalName, taxNumber, paymentWords) = (newValue.legalName, newValue.taxNumber, newValue.paymentWords) }
    }

    func with(_ details: Details) -> Profile {
        var copy = self
        copy.details = details
        return copy
    }
}
