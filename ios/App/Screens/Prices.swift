import SwiftUI

extension Shelf {
    func prices(_ search: String) -> [Seen<Price>] {
        prices.filter { Say.matches(search, $0.value.name, $0.value.alsoCalled) }
    }

    func rate(_ id: String?) -> TaxRate? { taxRates.first { $0.id == id }?.value }

    /// With one tax rate there is nothing to choose for something new, only to take away.
    var onlyRate: String? { taxRates.count == 1 ? taxRates[0].id : nil }
}

struct Prices: View {
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go
    @Environment(\.dynamicTypeSize) private var size
    @State private var search = ""

    var body: some View {
        let found = shelf.prices(search)
        Page(Words.prices, pull: true) {
            Field(Words.search, $search)
            if found.isEmpty { Empty(search.isBlank ? Words.pricesEmpty : Words.nothingFound) }
            Rows {
                ForEach(found) { seen in
                    let money = Money.written(seen.value.price, shelf.currency)
                    let whole = Say.price(seen.value, shelf.currency)
                    let per = whole.hasPrefix(money) ? String(whole.dropFirst(money.count)).trimmed : whole
                    let below = [
                        size.large ? whole : per, shelf.rate(seen.value.taxRateId).map(Say.rate) ?? Words.noTax,
                        seen.waiting ? Words.savedOnThisPhone : "",
                    ].filter { !$0.isBlank }.joined(separator: ". ")
                    ListRow(seen.value.name, below) { go.to(.price(seen.id)) } end: {
                        if !size.large { Text(money).font(.money).fixedSize() }
                    }
                }
            }
        } bottom: {
            MainButton(Words.addAPrice, icon: "plus") { go.to(.price(nil)) }
        }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) { BandButton(Words.taxRates) { go.to(.taxRates) } }
        }
    }
}

struct PriceScreen: View {
    let id: String?
    @Environment(Shelf.self) private var shelf

    var body: some View {
        let known = shelf.price(id)
        if id != nil, known == nil { GonePage(title: Words.priceItem) } else {
            PricePage(known, rate: known == nil ? shelf.onlyRate : known?.taxRateId)
        }
    }
}

private struct PricePage: View {
    @State private var opened: Price?
    @State private var form: Price
    @State private var amount: String
    @State private var removing = false
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(\.dismiss) private var dismiss

    init(_ known: Price?, rate: String?) {
        _opened = State(initialValue: known)
        _form = State(initialValue: known ?? Price(id: newId(), taxRateId: rate))
        _amount = State(initialValue: known.map { Money.plain($0.price) } ?? "")
    }

    var body: some View {
        let read = Money.read(amount, shelf.currency)
        Page(opened == nil ? Words.addAPrice : Words.priceItem) {
            Field(Words.priceName, $form.name)
            MoneyField(currency: shelf.currency, amount: $amount)
            Field(Words.unit, $form.unit, longest: 20, hint: Words.unitHint)
            RateChoice(chosen: $form.taxRateId)
            Field(Words.alsoCalled, $form.alsoCalled, longest: 300, hint: Words.alsoCalledHint)
        } bottom: {
            MainButton(Words.save) {
                guard let read else { return }
                let price = changed(form) {
                    ($0.name, $0.unit, $0.alsoCalled) = (form.name.trimmed, form.unit.trimmed, form.alsoCalled.trimmed)
                    $0.price = read
                }
                services.act({ try await services.store.save(price, opened: opened) }) { dismiss() }
            }.disabled(form.name.isBlank || form.unit.isBlank || read == nil)
        }
        .toolbar {
            if opened != nil {
                ToolbarItem(placement: .topBarTrailing) { BandButton(Words.remove) { removing = true } }
            }
        }
        .question(Words.removeQuestion(opened?.name ?? ""), Words.removePriceText, yes: Words.remove, asked: $removing) {
            services.act({ try await services.store.remove(.price, form.id) }) { dismiss() }
        }
    }
}

struct MoneyField: View {
    let currency: String
    @Binding var amount: String

    var body: some View {
        let wrong = !amount.isBlank && Money.read(amount, currency) == nil
        Field(
            Words.priceAmount(Money.sign(currency).trimmed), $amount, longest: 16, keyboard: .decimalPad,
            problem: wrong ? Words.amountWrong : nil)
    }
}

struct RateChoice: View {
    @Binding var chosen: String?
    @Environment(Shelf.self) private var shelf

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Heading(Words.tax)
            Choose(Words.noTax, chosen == nil) { chosen = nil }
            ForEach(shelf.taxRates) { rate in Choose(Say.rate(rate.value), chosen == rate.id) { chosen = rate.id } }
            if shelf.taxRates.isEmpty { Soft(Words.taxRatesNone) }
        }
    }
}

struct TaxRates: View {
    @Environment(Shelf.self) private var shelf
    @State private var editing: Seen<TaxRate>?

    var body: some View {
        Page(Words.taxRates) {
            Soft(Words.taxRatesAbout)
            Rows {
                ForEach(shelf.taxRates) { rate in
                    ListRow(Say.rate(rate.value), rate.waiting ? Words.savedOnThisPhone : "") { editing = rate }
                }
            }
        } bottom: {
            MainButton(Words.addATaxRate, icon: "plus") {
                editing = Seen(value: TaxRate(id: newId(), percent: ""), waiting: false, server: nil)
            }
        }
        .sheet(item: $editing) { rate in RateSheet(rate.value, known: shelf.rate(rate.id) != nil) }
    }
}

private struct RateSheet: View {
    @State private var opened: TaxRate
    @State private var form: TaxRate
    @State private var known: Bool
    @Environment(Services.self) private var services
    @Environment(\.dismiss) private var dismiss

    init(_ rate: TaxRate, known: Bool) {
        _opened = State(initialValue: rate)
        _form = State(initialValue: rate)
        _known = State(initialValue: known)
    }

    var body: some View {
        let read = Numbers.percent(form.percent)
        Sheet(known ? Words.taxRate : Words.addATaxRate) {
            Field(Words.taxRateName, $form.name, longest: 40)
            Field(
                Words.percent, $form.percent, longest: 7, keyboard: .decimalPad,
                problem: !form.percent.isBlank && read == nil ? Words.percentWrong : nil)
            MainButton(Words.save) {
                guard let read else { return }
                let rate = changed(form) { ($0.name, $0.percent) = (form.name.trimmed, read) }
                services.act({ try await services.store.save(rate, opened: known ? opened : nil) }) { dismiss() }
            }.disabled(form.name.isBlank || read == nil)
            if known {
                WordButton(Words.remove, bad: true) {
                    services.act({ try await services.store.remove(.taxRate, form.id) }) { dismiss() }
                }
            }
        }
        .presentationDetents([.medium, .large])
    }
}
