import Foundation

/// The same rule as the server's paperwork/totals.py, for a preview until the server answers. Whole pence only.
/// What counts is always the server's result.
struct Totals: Equatable, Sendable {
    var amounts: [Int?] = []
    var nets: [Int?] = []
    var taxes: [TaxSum] = []
    var net = 0
    var tax = 0
    var total = 0
    var complete = true

    init(_ lines: [Line], pricesIncludeTax: Bool) {
        var sums: [Decimal?: Int] = [:]
        var before: [Decimal?: Int] = [:]
        for line in lines {
            guard let price = line.price, let quantity = Numbers.decimal(line.quantity) else {
                amounts.append(nil)
                nets.append(nil)
                complete = false
                continue
            }
            let amount = (quantity * Decimal(price)).whole
            let rate = line.taxPercent.flatMap(Numbers.decimal)
            let sum = sums[rate, default: 0] + amount
            sums[rate] = sum
            var net = sum
            if pricesIncludeTax, let rate { net = (Decimal(sum) * 100 / (100 + rate)).whole }
            amounts.append(amount)
            nets.append(net - before[rate, default: 0])
            before[rate] = net
        }
        taxes = sums.keys.compactMap(\.self).sorted().map { rate in
            let net = before[rate, default: 0]
            let tax = pricesIncludeTax ? sums[rate, default: 0] - net : (Decimal(net) * rate / 100).whole
            return TaxSum(percent: Numbers.text(rate), net: net, tax: tax)
        }
        net = before.values.reduce(0, +)
        tax = taxes.reduce(0) { $0 + $1.tax }
        total = net + tax
    }
}

extension Document {
    /// The document with sums worked out here. They are shown as "not final".
    var withPreview: Document {
        let sums = Totals(lines, pricesIncludeTax: pricesIncludeTax)
        return changed(self) {
            for at in $0.lines.indices {
                $0.lines[at].amount = sums.amounts[at]
                $0.lines[at].net = sums.nets[at]
            }
            $0.taxes = sums.taxes
            $0.net = sums.net
            $0.tax = sums.tax
            $0.total = sums.total
            $0.complete = sums.complete
        }
    }
}
