import Foundation
import GRDB

/// All records as the screens show them: the owner's own version while it waits, otherwise the server's. Newest first;
/// what waits on this phone comes before the rest.
struct Shown: Equatable, Sendable {
    var profile: Seen<Profile>?
    var customers: [Seen<Customer>] = []
    var taxRates: [Seen<TaxRate>] = []
    var prices: [Seen<Price>] = []
    var documents: [Seen<Document>] = []
    var captures: [Seen<Capture>] = []
    var messages: [Seen<Message>] = []
}

/// The copy on this phone and everything that still has to leave it. Screens read only from here.
final class Store: Sendable {
    let queue: DatabaseQueue
    let files: Files
    private let whenAdded = Locked<@Sendable () -> Void> {}
    private let decoded = Locked<[String: (text: String, record: Record)]>([:])

    init(_ queue: DatabaseQueue, _ files: Files) {
        self.queue = queue
        self.files = files
    }

    /// Called after something was put into the outbox.
    func onAdded(_ call: @escaping @Sendable () -> Void) { whenAdded.change { $0 = call } }

    // Reading

    func read<T: Sendable>(_ how: @escaping @Sendable (Work) throws -> T) async throws -> T {
        try await queue.read { try how(Work(db: $0)) }
    }

    func write<T: Sendable>(_ how: @escaping @Sendable (Work) throws -> T) async throws -> T {
        try await queue.write { try how(Work(db: $0)) }
    }

    /// The value now, and again after each change of what it was read from.
    func follow<T: Sendable & Equatable>(_ how: @escaping @Sendable (Work) throws -> T) -> AsyncThrowingStream<T, Error> {
        let values = ValueObservation.tracking { try how(Work(db: $0)) }.removeDuplicates()
            .values(in: queue, bufferingPolicy: .bufferingNewest(1))
        return AsyncThrowingStream { out in
            let task = Task {
                do {
                    for try await value in values { out.yield(value) }
                    out.finish()
                } catch { out.finish(throwing: error) }
            }
            out.onTermination = { _ in task.cancel() }
        }
    }

    private func read(_ kind: Kind, _ slot: String, _ id: String, _ body: String) throws -> Record {
        let name = "\(slot):\(kind.key(id))"
        if let known = decoded.value[name], known.text == body { return known.record }
        let record = try kind.read(body)
        decoded.change { $0[name] = (body, record) }
        return record
    }

    func shown(_ work: Work) throws -> Shown {
        var server: [(kind: Kind, record: Record, change: Int)] = []
        for row in try work.rows() {
            guard let kind = Kind(rawValue: row.kind) else { continue }
            server.append((kind, try read(kind, "server", row.id, row.body), row.change))
        }
        var mine: [String: Record?] = [:]
        for row in try work.allMine() {
            guard let kind = Kind(rawValue: row.kind) else { continue }
            mine[kind.key(row.id)] = .some(row.removed ? nil : try read(kind, "mine", row.id, row.body))
        }
        func list<T: Kept>(_: T.Type) -> [Seen<T>] {
            let there = server.filter { $0.kind == T.slot }
            let known = Set(there.map(\.record.key))
            let new = mine.filter { !known.contains($0.key) }.compactMap { T($0.value) }.sorted { $0.id < $1.id }
            return new.map { Seen(value: $0, waiting: true, server: nil) } + there.compactMap { row in
                guard let value = T(row.record) else { return nil }
                guard let own = mine[row.record.key] else {
                    return Seen(value: value, waiting: false, server: value, change: row.change)
                }
                return T(own).map { Seen(value: $0, waiting: true, server: value) }
            }
        }
        return Shown(
            profile: list(Profile.self).first, customers: list(Customer.self), taxRates: list(TaxRate.self),
            prices: list(Price.self), documents: list(Document.self), captures: list(Capture.self),
            messages: list(Message.self))
    }

    func find<T: Kept>(_: T.Type, _ id: String) async throws -> T? { T(try await read { try $0.find(T.slot, id) }) }

    func waitingNow() async throws -> [Entry] { try await read { try $0.entries() } }

    func value(_ name: String) async throws -> String? { try await read { try $0.value(name) } }

    func put(_ name: String, _ value: String) async throws { try await write { try $0.put(name, value) } }

    func forget(_ name: String) async throws { try await write { try $0.forget(name) } }

    // Changes by the owner

    private func change<T: Sendable>(_ how: @escaping @Sendable (Work) throws -> T) async throws -> T {
        let result = try await write(how)
        whenAdded.value()
        return result
    }

    /// A change after which some files are not needed any more. They go only when it is on the disk.
    private func changeAndDrop(_ how: @escaping @Sendable (Work) throws -> [String]) async throws {
        try await change(how).forEach { files.remove(files.note($0)) }
    }

    /// Creates or changes a customer, price, tax rate, draft or the business details. `opened` is what the form showed
    /// at first; nil for a new record.
    func save(_ record: some Kept, opened: (some Kept)?) async throws {
        try await change { work in
            if let opened { try work.put(record.record, on: opened.record) } else { try work.put(record.record) }
        }
    }

    func save<T: Kept>(_ record: T) async throws { try await save(record, opened: T?.none) }

    /// Changes the draft that was on the screen. What another device changed meanwhile stays when it is something else;
    /// when it is the same thing, both versions go to the owner.
    func changeDraft(_ opened: Document, _ how: @escaping @Sendable (inout Document) -> Void) async throws {
        let wanted = changed(opened, how)
        if wanted == opened { return }
        try await change { work in
            if try work.mine(Kind.document.rawValue, opened.id)?.removed == true { return }
            let now = Document(try work.find(.document, opened.id))
            if let merged = Document.merge(opened: opened, wanted: wanted, now: now) {
                try work.put(merged.record)
            } else {
                try work.put(wanted.record, on: opened.record)
            }
        }
    }

    /// The same for the days of the reminders.
    func changeReminders(_ opened: Profile, quoteDays: Int, invoiceDays: Int) async throws {
        try await change { work in
            let now = Profile(try work.find(.profile, opened.id))
            let clear = now.map {
                $0.remindQuoteDays == opened.remindQuoteDays && $0.remindInvoiceDays == opened.remindInvoiceDays
            } ?? false
            var wanted = clear ? now ?? opened : opened
            wanted.remindQuoteDays = quoteDays
            wanted.remindInvoiceDays = invoiceDays
            if clear { try work.put(wanted.record) } else { try work.put(wanted.record, on: opened.record) }
        }
    }

    func base(for opened: some Kept) async throws -> Int { try await read { try $0.base(for: opened.record) } }

    func remove(_ kind: Kind, _ id: String) async throws {
        try await changeAndDrop { work in
            let removal = Outbox.removal(try work.about(kind.key(id)))
            try removal.drop.forEach(work.remove)
            let gone = kind == .capture ? try work.dropFiles(of: Capture(work.find(kind, id))) : []
            if removal.send {
                let body = try work.find(kind, id)?.text() ?? ""
                try MineRow(kind: kind.rawValue, id: id, body: body, removed: true).insert(work.db)
                try work.add(work.command(kind.key(id), Op.remove, "\(kind.address(id))/remove"))
            } else {
                try work.removeMine(kind.rawValue, id)
            }
            return gone
        }
    }

    // Documents

    func mark(_ document: Document, _ mark: String) async throws {
        try await change { work in
            let key = document.record.key
            let last = try work.about(key).last
            try work.putMine(changed(document) { $0.state = States.after(mark: mark) }.record)
            if mark == "undo", let last, last.op == Op.mark, !last.maybeArrived {
                try work.remove(last)
                if try work.about(key).isEmpty { try work.removeMine(Kind.document.rawValue, document.id) }
            } else {
                let body = try Wire.text(MarkIn(key: newId(), mark: mark))
                try work.add(work.command(key, Op.mark, "/documents/\(document.id)/mark", body: body, gives: .document))
            }
        }
    }

    /// The server copies the quote's lines at the quote's prices. Until then this phone shows its own copy.
    func makeInvoice(_ quote: Document, days: Int) async throws -> String {
        let invoice = changed(quote.draftCopy(Kinds.invoice)) {
            $0.days = days
            $0.fromQuoteId = quote.id
        }
        try await change { work in
            try work.putMine(invoice.record)
            try work.add(work.make(invoice.id, from: quote.id, "invoice", NewId(id: invoice.id)))
        }
        return invoice.id
    }

    func makeCreditNote(_ invoice: Document, reason: String) async throws -> String {
        let note = changed(invoice.draftCopy(Kinds.creditNote)) {
            $0.days = 0
            $0.reason = reason
            $0.correctsId = invoice.id
            $0.correctsNumber = invoice.number
        }
        try await change { work in
            try work.putMine(note.record)
            try work.add(work.make(note.id, from: invoice.id, "credit", CreditIn(id: note.id, reason: reason)))
        }
        return note.id
    }

    func saidWrong(_ document: Document) async throws {
        try await change { work in
            try work.put(Values.saidWrong(document.id), "yes")
            try work.add(work.command("wrong:\(document.id)", Op.other, "/documents/\(document.id)/wrong"))
        }
    }

    func messageShared(_ message: Message) async throws {
        try await change { work in
            try work.putMine(changed(message) { $0.state = "shared" }.record)
            try work.add(work.command(message.record.key, Op.other, "/messages/\(message.id)/shared", gives: .message))
        }
    }

    // Notes

    func startNote(_ id: String = newId()) async throws -> String {
        let note = UnsavedNote(id: id, startedAt: Date.now.ISO8601Format())
        try await write { try note.insert($0.db) }
        return id
    }

    func changeNote(_ id: String, _ how: @escaping @Sendable (inout UnsavedNote) -> Void) async throws {
        try await write { work in
            if let note = try work.note(id) { try changed(note, how).insert(work.db) }
        }
    }

    func note(_ id: String) async throws -> UnsavedNote? { try await read { try $0.note(id) } }

    func file(_ id: String) async throws -> FileRow? { try await read { try $0.file(id) } }

    /// What the owner typed over a message. Nothing is kept for a message that is not here any more.
    func keepWords(_ text: String, of message: String) async throws {
        try await write { work in
            if try work.find(.message, message) != nil { try work.put(Values.message(message), text) }
        }
    }

    /// False when the note was deleted meanwhile. Then the file goes too. What `how` throws stops all of it.
    func addFile(
        _ file: FileRow, to note: String, _ how: @escaping @Sendable (inout UnsavedNote) throws -> Void
    ) async throws -> Bool {
        let added = try await write { work in
            guard let old = try work.note(note) else { return false }
            try file.insert(work.db)
            try changed(old, how).insert(work.db)
            return true
        }
        if !added { files.remove(files.note(file.name)) }
        return added
    }

    /// A file that is not wanted in a note any more.
    func dropFile(_ id: String, from note: String) async throws {
        let gone = try await write { work in
            if var old = try work.note(note) {
                if old.voiceId == id { old.voiceId = nil }
                old.photoIds.removeAll { $0 == id }
                try old.insert(work.db)
            }
            return try work.dropFile(id)
        }
        gone.forEach { files.remove(files.note($0)) }
    }

    func dropNote(_ id: String) async throws {
        let gone = try await write { work in
            guard let note = try work.note(id) else { return [String]() }
            try note.delete(work.db)
            return try note.fileIds.flatMap(work.dropFile)
        }
        gone.forEach { files.remove(files.note($0)) }
    }

    /// From an unsaved note to one in the outbox: its files first, then the note that names them.
    func saveNote(_ id: String, wantsDraft: Bool) async throws {
        try await change { work in
            guard let note = try work.note(id) else { return }
            try note.fileIds.forEach(work.upload)
            let capture = Capture(
                id: note.id, text: note.text.trimmed, recordedAt: note.startedAt, voiceId: note.voiceId,
                photoIds: note.photoIds, customerId: note.customerId)
            try work.add(capture, wantsDraft: wantsDraft)
            try note.delete(work.db)
        }
    }

    /// "Try again" and "stop" of a draft that AI is making.
    func command(_ capture: Capture, again: Bool) async throws {
        try await change { work in
            let state = again ? Capture.State.working : Capture.State.kept
            try work.putMine(changed(capture) { $0.state = state }.record)
            let path = "/captures/\(capture.id)/\(again ? "again" : "stop")"
            try work.add(work.command(capture.record.key, Op.other, path, gives: .capture))
        }
    }

    // What the owner decides about a parked entry

    /// Gives up this change. What the server has is shown again.
    func discard(_ seq: Int) async throws {
        try await changeAndDrop { work in
            guard let entry = try work.entry(seq) else { return [] }
            let (word, id) = Kind.split(entry.record)
            if word == "file" { return try work.leaveOut(entry, file: id) }
            guard let kind = Kind(rawValue: word) else {
                try work.remove(entry)
                return []
            }
            if kind == .capture, entry.op == Op.other, entry.creates {
                try work.about(entry.record).forEach(work.remove)
                let gone = try work.dropFiles(of: Capture(work.find(kind, id)))
                try work.removeMine(word, id)
                return gone
            }
            try work.about(entry.record).filter { $0.id >= seq }.forEach(work.remove)
            _ = try work.takeCopy(of: entry)
            if try work.about(entry.record).isEmpty { try work.removeMine(word, id) }
            return []
        }
    }

    /// The owner's version wins, or lives on as a new record when the old one is closed.
    func keepMine(_ seq: Int) async throws {
        try await change { work in
            guard var entry = try work.entry(seq) else { return }
            let (word, id) = Kind.split(entry.record)
            guard let kind = Kind(rawValue: word), let shown = try work.find(kind, id) else { return }
            let theirs = try work.takeCopy(of: entry)
            let gone = entry.code != "changed_elsewhere"  // then all of its lines are new to the server
            let mine = Document(shown)?.withKeptPrices(gone ? nil : Document(theirs)).record ?? shown
            if !gone {
                try work.putMine(mine)
                entry = entry.ready
                entry.body = try mine.forSaving(on: theirs)
                entry.needs = mine.needs
                entry.base = theirs?.version ?? entry.base
                try work.update(entry)
                return
            }
            guard let fresh = mine.asNew else { return }
            try work.about(entry.record).forEach(work.remove)
            try work.removeMine(word, id)
            if entry.code == "removed_elsewhere" { try work.removeServer(word, id) }
            try work.put(fresh)
            try work.use(fresh.id, insteadOf: id)
        }
    }

    /// A lost document is back on the server, so what was refused because it was missing has a chance again.
    func isBack(_ document: String) async throws {
        try await change { work in
            for entry in try work.entries()
            where entry.parked && entry.code == "not_found" && entry.path.hasPrefix("/documents/\(document)/") {
                try work.update(entry.ready)
            }
        }
    }

    func tryAgain(_ seq: Int) async throws {
        try await change { work in if let entry = try work.entry(seq) { try work.update(entry.ready) } }
    }

    /// A direct save took the place of whatever still waited about this record.
    func settled(_ kind: Kind, _ id: String) async throws {
        try await write { work in
            try work.about(kind.key(id)).forEach(work.remove)
            try work.removeMine(kind.rawValue, id)
        }
    }

    /// An answer of the server to something that did not go through the outbox, such as issuing.
    func take(_ record: some Kept) async throws {
        try await write { try $0.putServer(record.record, change: Held.answered) }
    }

    /// Everything of this business leaves the phone. The owner's name goes first: when the phone stops in between, what
    /// is left belongs to nobody and is removed before the next sign-in.
    func wipe() async throws {
        try await forget(Values.business)
        try files.clear()
        try await write { work in
            for table in Tables.all { try work.db.execute(sql: "DELETE FROM \(table)") }
        }
        decoded.change { $0 = [:] }
        try await queue.vacuum()  // so that nothing of it is left in the file either
    }
}

extension Document {
    /// A draft with the same customer and lines, for an invoice or a credit note.
    fileprivate func draftCopy(_ kind: String) -> Document {
        changed(self) {
            ($0.id, $0.version, $0.kind, $0.state, $0.madeBy) = (newId(), 0, kind, States.draft, "owner")
            ($0.number, $0.issuedOn, $0.dueOn, $0.chasedOn, $0.pdfId) = (nil, nil, nil, nil, nil)
            ($0.captureId, $0.fromQuoteId, $0.notes, $0.fingerprint, $0.expired) = (nil, nil, "", "", false)
        }
    }
}

extension Record {
    /// Nil for what only the server makes.
    fileprivate var asNew: Record? {
        switch self {
        case .document(let it):
            changed(it) {
                ($0.id, $0.version, $0.state) = (newId(), 0, States.draft)
                ($0.captureId, $0.heard, $0.suggestion) = (nil, nil, nil)
                for at in $0.lines.indices { $0.lines[at].id = newId() }
            }.record
        case .customer(let it): changed(it) { ($0.id, $0.version) = (newId(), 0) }.record
        case .price(let it): changed(it) { ($0.id, $0.version) = (newId(), 0) }.record
        case .taxRate(let it): changed(it) { ($0.id, $0.version) = (newId(), 0) }.record
        default: nil
        }
    }
}
