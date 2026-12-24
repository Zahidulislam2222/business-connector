import Foundation

/// What the outbox needs to know about one waiting entry to decide what comes next.
protocol Waiting {
    /// The record this is about, such as "customer:<id>".
    var record: String { get }
    var op: String { get }
    var creates: Bool { get }
    /// Records that must exist on the server first. They hold this entry back only while their creation waits.
    var needs: Set<String> { get }
    /// Records whose entries must all be done first, such as the mark "accepted" before the invoice.
    var after: Set<String> { get }
    var parked: Bool { get }
    /// It was sent and no clear answer came, so the server may have it.
    var maybeArrived: Bool { get }
    /// Milliseconds since 1970.
    var notBefore: Int { get }
    /// Why it is parked.
    var code: String { get }
}

enum Op {
    static let save = "save"
    static let remove = "remove"
    static let file = "file"
    static let mark = "mark"
    static let other = "other"
}

enum Outcome: Equatable {
    case saved
    /// `everything`: nothing else has a chance now, so the whole outbox waits.
    case later(everything: Bool, maybeArrived: Bool)
    case needsOwner(String)
}

enum Outbox {
    private static let firstPause = 5_000
    private static let longestPause = 15 * 60_000

    /// The first entry that can be sent now. Entries about one record keep their order.
    static func next<T: Waiting>(_ inOrder: [T], now: Int) -> T? {
        inOrder.indices.first { at in
            !inOrder[at].parked && inOrder[at].notBefore <= now && before(inOrder, at).isEmpty
        }.map { inOrder[$0] }
    }

    /// The places of all entries that must be done before the one at this place.
    private static func before(_ inOrder: [some Waiting], _ at: Int) -> [Int] {
        let entry = inOrder[at]
        return inOrder.indices.filter { other in
            let it = inOrder[other]
            return (other < at && (it.record == entry.record || entry.after.contains(it.record)))
                || (it.creates && it.record != entry.record && entry.needs.contains(it.record))
        }
    }

    /// When it is worth looking again; nil when only the owner can help. An entry behind a parked one waits for the
    /// owner too, and one behind a pause waits for the end of that pause.
    static func nextTime(_ inOrder: [some Waiting]) -> Int? {
        var known: [Int: Int?] = [:]
        func time(_ at: Int) -> Int? {
            if let answer = known[at] { return answer }
            known[at] = .some(nil)  // also the answer for entries that wait for each other
            if inOrder[at].parked { return nil }
            var latest = inOrder[at].notBefore
            for other in before(inOrder, at) {
                guard let earlier = time(other) else { return nil }
                latest = max(latest, earlier)
            }
            known[at] = latest
            return latest
        }
        return inOrder.indices.compactMap(time).min()
    }

    /// `status` is nil when no answer came.
    static func outcome(status: Int?, code: String, op: String) -> Outcome {
        guard let status else { return .later(everything: true, maybeArrived: true) }
        if (200...299).contains(status) { return .saved }
        // Removing what is not there any more is what the owner wanted.
        if op == Op.remove, status == 404 || status == 410 { return .saved }
        if status == 429 { return .later(everything: true, maybeArrived: false) }
        // A file that arrived damaged is sent again; the content on this phone was checked before.
        if code == "uploads_paused" || code == "broken_upload" { return .later(everything: false, maybeArrived: false) }
        if status >= 500 || status == 408 { return .later(everything: false, maybeArrived: true) }
        return .needsOwner(code.isEmpty ? "http_\(status)" : code)
    }

    static func pause(_ tries: Int) -> Int { min(firstPause << min(max(tries, 0), 10), longestPause) }

    enum Place<T> {
        /// `again`: it was parked because of its content, and with the new content it has a chance.
        case into(T, again: Bool)
        case atTheEnd
    }

    /// Where a newer edit of the same record goes. It replaces the body of the last entry while that one waits. An
    /// entry that may have reached the server keeps its body, because only the same words make a repeat harmless.
    static func place<T: Waiting>(for sameRecord: [T]) -> Place<T> {
        guard let last = sameRecord.last, last.op == Op.save, !last.maybeArrived else { return .atTheEnd }
        return .into(last, again: last.parked && !twoVersions.contains(last.code))
    }

    /// These stay parked until the owner chose between the two versions.
    static let twoVersions: Set = ["changed_elsewhere", "removed_elsewhere"]

    /// Removing a record: what waits about it is not needed any more, and a record that never left needs no word. A
    /// refused one may be there: its first answer can have been lost before another device changed it.
    static func removal<T: Waiting>(_ sameRecord: [T]) -> (drop: [T], send: Bool) {
        let drop = sameRecord.filter { !$0.maybeArrived }
        return (drop, !drop.contains { $0.creates && !$0.parked })
    }

    /// The edits behind a refused one, when they carry its content on: the newest takes its place. Otherwise the owner
    /// could repair the content but never get the refused words out of the way.
    static func newer<T: Waiting>(than refused: T, behind: [T]) -> T? {
        refused.op == Op.save && behind.allSatisfy { $0.op == Op.save } ? behind.last : nil
    }
}
