import Foundation

/// How amounts are written and read. An amount is a whole number of the smallest unit, never a decimal.
enum Money {
    private static let signs = ["GBP": "£", "EUR": "€", "USD": "$", "BDT": "৳"]
    static let most = 10_000_000_000

    static func sign(_ currency: String) -> String { signs[currency] ?? "\(currency) " }

    static func written(_ amount: Int, _ currency: String) -> String {
        let size = amount.magnitude
        var whole = String(size / 100)
        var at = whole.count - 3
        while at > 0 {
            whole.insert(",", at: whole.index(whole.startIndex, offsetBy: at))
            at -= 3
        }
        return (amount < 0 ? "-" : "") + sign(currency) + whole + "." + pence(size % 100)
    }

    /// What the owner typed. Nil: not an amount, or one that could mean two things. See contract/rules/typed.json.
    static func read(_ text: String, _ currency: String) -> Int? {
        var plain = text.trimmed
        let sign = sign(currency).trimmed
        if plain.hasPrefix(sign) { plain = String(plain.dropFirst(sign.count)).trimmed }
        guard let value = Numbers.read(plain, places: 2, commaGroups: true) else { return nil }
        let amount = value * 100
        return amount <= Decimal(most) ? amount.whole : nil
    }

    /// For a field that can be edited: "89.50".
    static func plain(_ amount: Int) -> String { "\(amount / 100).\(pence((amount % 100).magnitude))" }

    private static func pence(_ rest: UInt) -> String { rest < 10 ? "0\(rest)" : "\(rest)" }
}

/// Quantities and percentages: decimal text, never floating point.
enum Numbers {
    private static let places = 3

    static func quantity(_ text: String) -> String? {
        guard let value = read(text.trimmed, places: places, commaGroups: false), value > 0, value <= 100_000 else {
            return nil
        }
        return self.text(value)
    }

    static func percent(_ text: String) -> String? {
        var plain = text.trimmed
        if plain.hasSuffix("%") { plain = String(plain.dropLast()).trimmed }
        guard let value = read(plain, places: places, commaGroups: false), value <= 100 else { return nil }
        return self.text(value)
    }

    /// The rule of contract/rules/typed.json. `commaGroups`: a comma before three digits groups by three, as in an
    /// amount of money. Elsewhere it could mean two things, so it is refused and never guessed.
    static func read(_ text: String, places: Int, commaGroups: Bool) -> Decimal? {
        let signs = Array(text.utf8)
        let point = signs.lastIndex(of: UInt8(ascii: "."))
        let comma = signs.lastIndex(of: UInt8(ascii: ","))
        let single = signs.count { $0 == UInt8(ascii: ".") || $0 == UInt8(ascii: ",") } == 1
        let at: Int?
        if let point, let comma {
            at = max(point, comma)
        } else if let comma {
            if !single || (commaGroups && isInThrees(signs)) {
                at = nil
            } else if signs.count - comma - 1 == 3, signs.first != UInt8(ascii: "0") {
                return nil
            } else {
                at = comma
            }
        } else {
            at = point
        }
        let before = at.map { Array(signs[..<$0]) } ?? signs
        let after = at.map { Array(signs[($0 + 1)...]) }
        var whole = before
        if before.isEmpty, at != nil {
            whole = [UInt8(ascii: "0")]
        } else if isInThrees(before), at.map({ !before.contains(signs[$0]) }) ?? true {
            whole = before.filter(isDigit)
        }
        guard (1...9).contains(whole.count), whole.allSatisfy(isDigit) else { return nil }
        if let after { guard (1...places).contains(after.count), after.allSatisfy(isDigit) else { return nil } }
        return decimal(String(decoding: whole + (after.map { [UInt8(ascii: ".")] + $0 } ?? []), as: UTF8.self))
    }

    static func decimal(_ text: String) -> Decimal? {
        Decimal(string: text, locale: Locale(identifier: "en_US_POSIX"))
    }

    static func text(_ value: Decimal) -> String { "\(value)" }

    private static func isDigit(_ sign: UInt8) -> Bool { (UInt8(ascii: "0")...UInt8(ascii: "9")).contains(sign) }

    /// "1,234,567" or "1.234.567": one to three digits, then groups of three behind the same sign.
    private static func isInThrees(_ signs: [UInt8]) -> Bool {
        guard let mark = signs.first(where: { !isDigit($0) }), mark == UInt8(ascii: ".") || mark == UInt8(ascii: ",")
        else { return false }
        let groups = signs.split(separator: mark, omittingEmptySubsequences: false)
        guard let first = groups.first, (1...3).contains(first.count), first.first != UInt8(ascii: "0") else {
            return false
        }
        return first.allSatisfy(isDigit) && groups.dropFirst().allSatisfy { $0.count == 3 && $0.allSatisfy(isDigit) }
    }
}

extension Decimal {
    /// Rounded to a whole number, a half away from zero.
    var rounded: Decimal {
        var from = self
        var to = Decimal()
        NSDecimalRound(&to, &from, 0, .plain)
        return to
    }

    var whole: Int { NSDecimalNumber(decimal: rounded).intValue }
}

extension String {
    var trimmed: String { trimmingCharacters(in: .whitespacesAndNewlines) }
    var isBlank: Bool { trimmed.isEmpty }
    var firstLine: String { split(separator: "\n", maxSplits: 1, omittingEmptySubsequences: false).first.map(String.init) ?? "" }

    func or(_ other: @autoclosure () -> String) -> String { isBlank ? other() : self }
}
