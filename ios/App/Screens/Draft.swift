import SwiftUI

private let linesMost = 100
private let daysMost = 365

struct DraftScreen: View {
    let id: String
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go

    var body: some View {
        let seen = shelf.document(id)
        Group {
            if let seen, seen.value.state == States.draft { DraftPage(seen: seen) } else { GonePage(title: Words.draft) }
        }
        .onChange(of: seen?.value.state, initial: true) { _, state in
            if let state, state != States.draft { go.isIssued(id) }
        }
        .task {
            // Names, prices and what is missing can have changed without a new version of the draft.
            if let seen, !seen.waiting, seen.value.state == States.draft { _ = await services.online.document(id) }
        }
    }
}

private struct DraftPage: View {
    let seen: Seen<Document>
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go
    @Environment(\.dismiss) private var dismiss
    @State private var line: OpenLine?
    @State private var adding = false
    @State private var words: Opened?
    @State private var discarding = false

    /// The draft as it was when a form was opened on it.
    private struct Opened: Identifiable {
        let document: Document
        var id: String { document.id }
    }

    private struct OpenLine: Identifiable {
        let document: Document
        let known: Line?
        var id: String { known?.id ?? "" }
    }

    private var document: Document { seen.value }

    var body: some View {
        // The server copies the lines of a quote or an invoice. Until it did, there is nothing here to change.
        let copying = seen.server == nil && (document.fromQuoteId != nil || document.correctsId != nil)
        let edit = document.can.contains(.edit) && !copying
        let final = !seen.waiting
        let missing = final ? document.missing : document.missingHere
        let parked = shelf.parked.contains { $0.record == document.record.key }
        Page(Say.title(document), gap: 0) {
            Group {
                if parked, let words = shelf.needsYou { NeedsYouBanner(words: words) }
                if copying { Notice(Words.draftCopying, .wait) }
                if document.madeBy == "ai" { MadeByAi(document: document) }
                if document.madeBy == "claude" { Notice(Words.madeByClaude, .wait) }
                if let suggestion = document.suggestion {
                    Suggestion(document: document, suggestion: suggestion) { change(document, $0) }
                }
            }.padding(.bottom, Space.medium)
            // From here to the total it is one paper.
            CustomerChoice(id: document.customerId, enabled: edit, onPaper: true) { chosen in
                change(document) { ($0.customerId, $0.customer) = (chosen, nil) }
            }
            DraftWords(document: document, touch: edit ? { self.words = Opened(document: document) } : nil)
            ForEach(document.lines) { line in lineRow(line, edit) }
            if edit {
                PaperPart {
                    Buttons {
                        SideButton(Words.addFromList, icon: "plus") { adding = true }
                        SideButton(Words.addByHand) { line = OpenLine(document: document, known: nil) }
                    }.disabled(document.lines.count >= shelf.small?.config?.linesMax ?? linesMost)
                }
            }
            Sums(document: document, final: final).padding(.bottom, Space.medium)
            if !missing.isEmpty { Missing(codes: missing, letters: document.cannotPrint) }
        } bottom: {
            MainButton(Words.lookAndIssue) { go.to(.issue(document.id)) }.disabled(copying)
        }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) { BandButton(Words.discard) { discarding = true } }
        }
        .sheet(item: $line) { open in
            LineSheet(open.document, open.known, rate: shelf.onlyRate) { put($0, open.known, on: open.document) }
        }
        .sheet(isPresented: $adding) {
            FromList(currency: document.currency) { price in
                let new = Line(from: price, rate: shelf.rate(price.taxRateId), id: newId())
                change(document) { $0.lines.append(new) }
                adding = false
            }
        }
        .sheet(item: $words) { open in WordsSheet(open.document) { change(open.document, $0) } }
        .question(Words.discardTitle, Words.discardText, yes: Words.discard, asked: $discarding) {
            services.act({ try await services.store.remove(.document, document.id) }) { dismiss() }
        }
    }

    private func change(_ opened: Document, _ how: @escaping @Sendable (inout Document) -> Void) {
        services.act { try await services.store.changeDraft(opened, how) }
    }

    private func put(_ new: Line?, _ known: Line?, on opened: Document) {
        change(opened) { draft in
            guard let new else { return draft.lines.removeAll { $0.id == known?.id } }
            if let at = draft.lines.firstIndex(where: { $0.id == known?.id }) { draft.lines[at] = new } else {
                draft.lines.append(new)
            }
        }
    }

    private func lineRow(_ line: Line, _ edit: Bool) -> some View {
        let heard = document.heard?.lines.first { $0.line == line.id }
        return PaperPart {
            let words = VStack(alignment: .leading, spacing: 4) {
                LineWords(line: line, currency: document.currency)
                LineDoubts(line: line, heard: heard)
            }.frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
            if edit {
                Button { self.line = OpenLine(document: document, known: line) } label: { words }.buttonStyle(.plain)
            } else {
                words
            }
            if let newer = line.newerPrice {
                let money = Money.written(newer, document.currency)
                StateMark(Words.newerPrice(money), .wait)
                if edit {
                    SideButton(Words.newerPriceTake(money)) {
                        change(document) { draft in
                            guard let at = draft.lines.firstIndex(where: { $0.id == line.id }) else { return }
                            (draft.lines[at].price, draft.lines[at].newerPrice) = (newer, nil)
                        }
                    }
                }
            }
        }
    }
}

/// What was heard, matched and unsure. A draft of AI keeps this mark until it is issued.
private struct MadeByAi: View {
    let document: Document
    @Environment(Services.self) private var services
    @State private var open = false
    @State private var said = true

    var body: some View {
        Notice(Words.madeByAi, .wait) {
            ForEach(document.heard?.doubts ?? [], id: \.self) { StateWords($0, .wait) }
            if open, let heard = document.heard {
                Heading(Words.heard)
                Text(heard.text)
                if !heard.customer.isBlank { Soft(Words.heardCustomer(heard.customer)) }
            }
            Buttons {
                if document.heard != nil { SideButton(open ? Words.hideHeard : Words.showHeard) { open.toggle() } }
                if !said {
                    SideButton(Words.draftWasWrong) {
                        services.act({ try await services.store.saidWrong(document) }) { said = true }
                    }
                }
            }
            if said { Soft(Words.draftWasWrongThanks) }
        }
        .task { said = (try? await services.store.value(Values.saidWrong(document.id))) != .some(nil) }
    }
}

/// AI was slower than the owner. Its result is offered and changes nothing by itself.
private struct Suggestion: View {
    let document: Document
    let suggestion: Heard
    let change: (@escaping @Sendable (inout Document) -> Void) -> Void
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var answered = true

    private var mark: String {
        suggestion.lines.isEmpty ? suggestion.text : suggestion.lines.map(\.line).joined(separator: ", ")
    }

    var body: some View {
        Group {
            if !answered {
                Notice(Words.suggestionTitle, .wait) {
                    ForEach(suggestion.lines, id: \.line) { line in
                        Text("\(Say.quantity(line.quantity, line.unit))  \(line.name.or(line.said))")
                    }
                    ForEach(suggestion.doubts, id: \.self) { StateWords($0, .wait) }
                    Buttons {
                        SideButton(Words.suggestionUse, action: use)
                        WordButton(Words.suggestionNo, action: done)
                    }
                }
            }
        }
        .task(id: mark) {
            let kept = try? await services.store.value(Values.suggestion(document.id))
            answered = kept == .some(mark)
        }
    }

    private func use() {
        let prices = Dictionary(shelf.prices.map { ($0.id, $0.value) }) { first, _ in first }
        let rates = Dictionary(shelf.taxRates.map { ($0.id, $0.value) }) { first, _ in first }
        let new = Line.all(from: suggestion, prices: prices, rates: rates)
        let about = suggestion.about
        change { draft in
            let old = Set(draft.lines.map(\.id))
            if draft.about.isBlank { draft.about = about }
            draft.lines += new.filter { !old.contains($0.id) }
        }
        done()
    }

    private func done() {
        services.act({ try await services.store.put(Values.suggestion(document.id), mark) }) { answered = true }
    }
}

private struct DraftWords: View {
    let document: Document
    let touch: (() -> Void)?

    var body: some View {
        PaperPart {
            if let touch { Button(action: touch) { words }.buttonStyle(.plain) } else { words }
        }
    }

    private var words: some View {
        HStack(spacing: Space.medium) {
            VStack(alignment: .leading, spacing: 4) {
                Soft(Words.about)
                Text(document.about.or(Words.aboutEmpty)).font(document.about.isBlank ? .body : .headline)
                if document.kind != Kinds.creditNote {
                    Soft(document.kind == Kinds.quote ? Words.validDays(document.days) : Words.dueDays(document.days))
                }
                if let day = document.supplyOn { Soft(Words.supplyOn(Say.day(day))) }
                if !document.notes.isBlank { Text(document.notes) }
                if !document.reason.isBlank { Text(Words.reasonOf(document.reason)) }
            }
            .multilineTextAlignment(.leading)
            Spacer(minLength: 0)
            if touch != nil { Further() }
        }.contentShape(Rectangle())
    }
}

struct LineWords: View {
    let line: Line
    let currency: String
    @Environment(\.dynamicTypeSize) private var size

    var body: some View {
        let price = line.price.map { " × " + Money.written($0, currency) } ?? ""
        let tax = line.taxPercent.map { Words.rateWords(line.taxName, $0) } ?? Words.noTax
        let amount = line.amount.map { Money.written($0, currency) }
        VStack(alignment: .leading, spacing: 2) {
            if size.large {
                Text(line.name).font(.headline)
                if let amount { Text(amount).font(.headline) }
            } else {
                HStack(alignment: .firstTextBaseline, spacing: Space.medium) {
                    Text(line.name).font(.headline).frame(maxWidth: .infinity, alignment: .leading)
                    if let amount { Text(amount).font(.headline).fixedSize() }
                }
            }
            Soft("\(Say.quantity(line.quantity, line.unit))\(price). \(tax)")
        }
        .multilineTextAlignment(.leading)
        .accessibilityElement(children: .combine)
    }
}

private struct LineDoubts: View {
    let line: Line
    let heard: HeardLine?

    var body: some View {
        if line.price == nil { StateMark(Words.missingLineWithoutPrice, .bad) }
        if let heard {
            if !heard.matched, line.itemId == nil { StateMark(Words.notInList, .wait) }
            if heard.unsure { StateMark(Words.aiNotSure, .wait) }
            if !heard.said.isBlank { Soft(Words.said(heard.said)) }
        }
    }
}

/// The sums of a document. Until the server worked them out, they are only this phone's own.
struct Sums: View {
    let document: Document
    let final: Bool

    var body: some View {
        PaperPart(last: true) {
            TaxSums(document: document)
            Total(amount: Money.written(document.total, document.currency))
            if !final { StateMark(Words.notFinal, .wait) }
        }
    }
}

struct TaxSums: View {
    let document: Document

    var body: some View {
        if !document.taxes.isEmpty {
            Pair(Words.net, Money.written(document.net, document.currency))
            ForEach(document.taxes, id: \.percent) { tax in
                Pair(
                    Words.taxOn(tax.percent, Money.written(tax.net, document.currency)),
                    Money.written(tax.tax, document.currency))
            }
        }
    }
}

struct Missing: View {
    let codes: [String]
    let letters: [String]
    @Environment(Go.self) private var go

    var body: some View {
        Notice(Words.missingTitle, .wait) {
            ForEach(codes, id: \.self) { code in
                Text(code == "letters_not_printable" ? Say.letters(letters) : Say.trouble(code))
            }
            if codes.contains("business_details_missing") || codes.contains("tax_number_missing") {
                SideButton(Words.businessDetails) { go.to(.business) }
            }
            if codes.contains("numbers_not_confirmed") || codes.contains("restore_check_open") {
                SideButton(Words.needsYou) { go.to(.needsYou) }
            }
        }
    }
}

private struct LineSheet: View {
    private let currency: String
    private let known: Line?
    private let done: (Line?) -> Void
    @State private var form: Line
    @State private var amount: String
    @Environment(Shelf.self) private var shelf
    @Environment(\.dismiss) private var dismiss

    init(_ document: Document, _ known: Line?, rate: String?, done: @escaping (Line?) -> Void) {
        (currency, self.known, self.done) = (document.currency, known, done)
        _form = State(initialValue: known ?? Line(id: newId(), taxRateId: rate))
        _amount = State(initialValue: known?.price.map(Money.plain) ?? "")
    }

    var body: some View {
        let count = Numbers.quantity(form.quantity)
        let price = Money.read(amount, currency)
        Sheet(known == nil ? Words.addByHand : Words.line) {
            Field(Words.lineName, $form.name, longest: 300)
            Field(
                Words.quantity, $form.quantity, longest: 11, keyboard: .decimalPad,
                problem: count == nil ? Words.quantityWrong : nil)
            Field(Words.unit, $form.unit, longest: 20, hint: Words.unitHint)
            MoneyField(currency: currency, amount: $amount)
            RateChoice(chosen: $form.taxRateId)
            MainButton(Words.done) {
                guard let count else { return }
                done(finished(count, price))
                dismiss()
            }.disabled(form.name.isBlank || count == nil || (!amount.isBlank && price == nil))
            if known != nil {
                WordButton(Words.removeLine, bad: true) {
                    done(nil)
                    dismiss()
                }
            }
        }
    }

    private func finished(_ count: String, _ price: Int?) -> Line {
        // A price that was not touched stays the one from the list.
        let fromList = known?.priceFrom == PriceFrom.list && price != nil && price == known?.price
        return changed(form) {
            ($0.name, $0.unit, $0.quantity, $0.price) = (form.name.trimmed, form.unit.trimmed, count, price)
            $0.priceFrom = price == nil ? PriceFrom.none : fromList ? PriceFrom.list : PriceFrom.typed
            if !fromList { ($0.itemId, $0.newerPrice) = (nil, nil) }
            // A rate that is not in the list any more stays with the line until the owner chooses another one.
            if known == nil || form.taxRateId != known?.taxRateId {
                let rate = shelf.rate(form.taxRateId)
                ($0.taxName, $0.taxPercent) = (rate?.name ?? "", rate?.percent)
            }
        }
    }
}

private struct FromList: View {
    let currency: String
    let pick: (Price) -> Void
    @Environment(Shelf.self) private var shelf
    @State private var search = ""

    var body: some View {
        let found = shelf.prices(search)
        Sheet(Words.addFromList) {
            Field(Words.search, $search)
            if found.isEmpty { Soft(shelf.prices.isEmpty ? Words.pricesEmpty : Words.nothingFound) }
            Rows {
                ForEach(found) { seen in ListRow(seen.value.name, Say.price(seen.value, currency)) { pick(seen.value) } }
            }
        }
    }
}

private struct WordsSheet: View {
    private let kind: String
    private let done: (@escaping @Sendable (inout Document) -> Void) -> Void
    @State private var about: String
    @State private var notes: String
    @State private var days: String
    @State private var supply: String
    @Environment(\.dismiss) private var dismiss

    init(_ document: Document, done: @escaping (@escaping @Sendable (inout Document) -> Void) -> Void) {
        (kind, self.done) = (document.kind, done)
        _about = State(initialValue: document.about)
        _notes = State(initialValue: document.notes)
        _days = State(initialValue: "\(document.days)")
        let parts = document.supplyOn.flatMap(Day.init)?.parts
        _supply = State(initialValue: parts.map { "\($0.day)/\($0.month)/\($0.year)" } ?? "")
    }

    /// "24/12/2026", with a full year, so that nothing is guessed.
    private var day: Day? {
        let parts = supply.trimmed.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        guard parts.count == 3, parts[2].count == 4, parts.allSatisfy({ $0.allSatisfy(\.isASCII) }), let day = Int(parts[0]),
              let month = Int(parts[1]), let year = Int(parts[2]) else { return nil }
        return Day(year: year, month: month, day: day)
    }

    var body: some View {
        let count = Say.days(days, 0...daysMost)
        let day = day
        Sheet(Words.about) {
            Field(Words.about, $about, longest: 300, hint: Words.aboutEmpty)
            if kind != Kinds.creditNote {
                DaysField(label: kind == Kinds.quote ? Words.validDaysLabel : Words.dueDaysLabel, days: $days, fits: 0...daysMost)
            }
            Field(
                Words.supplyLabel, $supply, longest: 10, keyboard: .numbersAndPunctuation, hint: Words.supplyHint,
                problem: !supply.isBlank && day == nil ? Words.dayWrong : nil)
            Field(Words.documentNotes, $notes, longest: 2000, lines: 3)
            MainButton(Words.done) {
                guard let count else { return }
                let (about, notes, on) = (about.trimmed, notes.trimmed, day?.text)
                done { ($0.about, $0.notes, $0.days, $0.supplyOn) = (about, notes, count, on) }
                dismiss()
            }.disabled(count == nil || (!supply.isBlank && day == nil))
        }
    }
}

extension Say {
    static func days(_ text: String, _ fits: ClosedRange<Int>) -> Int? {
        guard let count = Int(text.trimmed), fits.contains(count) else { return nil }
        return count
    }
}

struct DaysField: View {
    let label: String
    @Binding var days: String
    let fits: ClosedRange<Int>

    var body: some View {
        Field(
            label, $days, longest: 3, keyboard: .numberPad, problem: Say.days(days, fits) == nil ? Words.daysWrong : nil)
    }
}
