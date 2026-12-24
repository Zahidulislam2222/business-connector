/// A day of the calendar without a time, as the server writes it: "2026-12-24".
struct Day: Comparable, Hashable, Sendable {
    /// Days since 1 January 1970.
    let count: Int

    init(count: Int) {
        self.count = count
    }

    init?(year: Int, month: Int, day: Int) {
        guard (1...9999).contains(year), (1...12).contains(month), day >= 1 else { return nil }
        let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)
        let longest = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
        guard day <= longest else { return nil }
        // The year begins in March here, so that the leap day is its last one.
        let y = month <= 2 ? year - 1 : year
        let era = y / 400
        let ofEra = y - era * 400
        let ofYear = (153 * (month > 2 ? month - 3 : month + 9) + 2) / 5 + day - 1
        count = era * 146_097 + ofEra * 365 + ofEra / 4 - ofEra / 100 + ofYear - 719_468
    }

    init?(_ text: String) {
        let parts = text.split(separator: "-", omittingEmptySubsequences: false).map { Int($0) }
        guard parts.count == 3, let year = parts[0], let month = parts[1], let day = parts[2] else { return nil }
        self.init(year: year, month: month, day: day)
    }

    var parts: (year: Int, month: Int, day: Int) {
        let z = count + 719_468
        let era = z / 146_097
        let ofEra = z - era * 146_097
        let yearOfEra = (ofEra - ofEra / 1460 + ofEra / 36524 - ofEra / 146_096) / 365
        let ofYear = ofEra - (365 * yearOfEra + yearOfEra / 4 - yearOfEra / 100)
        let shifted = (5 * ofYear + 2) / 153
        let month = shifted < 10 ? shifted + 3 : shifted - 9
        return (yearOfEra + era * 400 + (month <= 2 ? 1 : 0), month, ofYear - (153 * shifted + 2) / 5 + 1)
    }

    var text: String {
        func two(_ number: Int) -> String { number < 10 ? "0\(number)" : "\(number)" }
        let year = String(parts.year)
        return String(repeating: "0", count: 4 - year.count) + year + "-\(two(parts.month))-\(two(parts.day))"
    }

    func plus(_ days: Int) -> Day { Day(count: count + days) }

    static func < (one: Day, other: Day) -> Bool { one.count < other.count }
}

enum Moment {
    /// Seconds since 1970 for "2026-12-24T10:15:00.123456+00:00", as the server and this phone write a moment.
    static func seconds(_ text: String) -> Int? {
        let halves = text.split(separator: "T", omittingEmptySubsequences: false)
        guard halves.count == 2, let day = Day(String(halves[0])) else { return nil }
        var clock = halves[1]
        var zone = 0
        if clock.hasSuffix("Z") {
            clock = clock.dropLast()
        } else {
            guard let at = clock.lastIndex(where: { $0 == "+" || $0 == "-" }),
                  let ahead = minutes(clock[clock.index(after: at)...]) else { return nil }
            zone = clock[at] == "-" ? -ahead : ahead
            clock = clock[..<at]
        }
        let parts = clock.split(separator: ":", maxSplits: 2, omittingEmptySubsequences: false)
        guard parts.count >= 2, let start = minutes(clock.prefix(5)) else { return nil }
        let seconds = parts.count == 3 ? parts[2].split(separator: ".").first.flatMap { Int($0) } : 0
        guard let seconds, (0...60).contains(seconds) else { return nil }
        return day.count * 86_400 + (start - zone) * 60 + seconds
    }

    private static func minutes(_ text: Substring) -> Int? {
        let parts = text.split(separator: ":", omittingEmptySubsequences: false).map { Int($0) }
        guard parts.count == 2, let hour = parts[0], let minute = parts[1], (0...23).contains(hour),
              (0...59).contains(minute) else { return nil }
        return hour * 60 + minute
    }
}

struct Reminder: Equatable, Sendable, Identifiable {
    var document: Document
    var late: Bool
    var days: Int

    var id: String { document.id }

    /// The same rule as the server's /reminders, so that the list and the notifications work without a signal.
    static func all(_ documents: [Document], _ profile: Profile, today: Day) -> [Reminder] {
        documents.filter { $0.state == States.issued }.sorted { ($0.dueOn ?? "") < ($1.dueOn ?? "") }
            .compactMap { document in
                let quote = document.kind == Kinds.quote
                guard quote || document.kind == Kinds.invoice else { return nil }
                let due = document.dueOn.flatMap(Day.init)
                if quote, let due, due < today { return nil }
                let wait = quote ? profile.remindQuoteDays : profile.remindInvoiceDays
                guard wait > 0, let start = quote ? document.issuedOn.flatMap(Day.init) : due,
                      today >= start.plus(wait) else { return nil }
                if let chased = document.chasedOn.flatMap(Day.init), today < chased.plus(wait) { return nil }
                return Reminder(document: document, late: !quote, days: today.count - start.count)
            }
    }
}
