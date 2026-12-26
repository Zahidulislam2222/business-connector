import Foundation
import GRDB

/// What is done to the copy on this phone inside one transaction. A change is always written together with its outbox
/// entry, so that a stop at any moment loses nothing.
struct Work {
    let db: Database

    /// No record of the server has it.
    static let noVersion = 0

    // Single values

    func value(_ name: String) throws -> String? {
        try String.fetchOne(db, sql: "SELECT value FROM single_values WHERE name = ?", arguments: [name])
    }

    func value<T: Decodable>(_ name: String, as type: T.Type) throws -> T? { try value(name).map { try Wire.read($0) } }

    func put(_ name: String, _ value: String) throws {
        try db.execute(sql: "INSERT OR REPLACE INTO single_values (name, value) VALUES (?, ?)", arguments: [name, value])
    }

    func put(_ name: String, _ value: some Encodable) throws { try put(name, Wire.text(value) as String) }

    func forget(_ name: String) throws {
        try db.execute(sql: "DELETE FROM single_values WHERE name = ?", arguments: [name])
    }

    func copyInUse() throws -> Int { try value(Values.copy).flatMap(Int.init) ?? 0 }

    // The server's copy

    func rows(copy: Int? = nil) throws -> [RecordRow] {
        try RecordRow.fetchAll(
            db, sql: "SELECT * FROM records WHERE copy = ? ORDER BY change DESC", arguments: [copy ?? copyInUse()])
    }

    func row(_ kind: String, _ id: String, copy: Int) throws -> RecordRow? {
        try RecordRow.fetchOne(
            db, sql: "SELECT * FROM records WHERE copy = ? AND kind = ? AND id = ?", arguments: [copy, kind, id])
    }

    func server(_ kind: Kind, _ id: String) throws -> Record? { try row(kind.rawValue, id, copy: copyInUse())?.read() }

    func putServer(_ record: Record, change: Int, copy: Int? = nil) throws {
        let copy = try copy ?? copyInUse()
        let kind = record.kind.rawValue
        // Two answers can cross on the way. The older one never wins.
        if let before = try row(kind, record.id, copy: copy), before.version > record.version { return }
        try RecordRow(copy: copy, kind: kind, id: record.id, version: record.version, change: change, body: record.text())
            .insert(db)
    }

    func removeServer(_ kind: String, _ id: String, copy: Int? = nil) throws {
        try db.execute(
            sql: "DELETE FROM records WHERE copy = ? AND kind = ? AND id = ?", arguments: [copy ?? copyInUse(), kind, id])
    }

    func clear(copy: Int) throws { try db.execute(sql: "DELETE FROM records WHERE copy = ?", arguments: [copy]) }

    // The owner's own versions

    func mine(_ kind: String, _ id: String) throws -> MineRow? {
        try MineRow.fetchOne(db, sql: "SELECT * FROM mine WHERE kind = ? AND id = ?", arguments: [kind, id])
    }

    func allMine() throws -> [MineRow] { try MineRow.fetchAll(db) }

    func putMine(_ record: Record) throws {
        try MineRow(kind: record.kind.rawValue, id: record.id, body: record.text(), removed: false).insert(db)
    }

    func removeMine(_ kind: String, _ id: String) throws {
        try db.execute(sql: "DELETE FROM mine WHERE kind = ? AND id = ?", arguments: [kind, id])
    }

    /// The record as the owner sees it now.
    func find(_ kind: Kind, _ id: String) throws -> Record? {
        guard let mine = try mine(kind.rawValue, id) else { return try server(kind, id) }
        return mine.removed ? nil : try kind.read(mine.body)
    }

    // The outbox

    func entries() throws -> [Entry] { try Entry.fetchAll(db, sql: "SELECT * FROM outbox ORDER BY seq") }

    func about(_ record: String) throws -> [Entry] {
        try Entry.fetchAll(db, sql: "SELECT * FROM outbox WHERE record = ? ORDER BY seq", arguments: [record])
    }

    func entry(_ seq: Int) throws -> Entry? { try Entry.fetchOne(db, key: seq) }

    func add(_ entry: Entry) throws {
        var entry = entry
        try entry.insert(db)
    }

    func update(_ entry: Entry) throws { try entry.update(db) }

    func remove(_ entry: Entry) throws { try entry.delete(db) }

    // Notes and files

    func notes() throws -> [UnsavedNote] {
        try UnsavedNote.fetchAll(db, sql: "SELECT * FROM unsaved_notes ORDER BY startedAt DESC")
    }

    func note(_ id: String) throws -> UnsavedNote? { try UnsavedNote.fetchOne(db, key: id) }

    func files() throws -> [FileRow] { try FileRow.fetchAll(db) }

    func file(_ id: String) throws -> FileRow? { try FileRow.fetchOne(db, key: id) }

    func unsentCount() throws -> Int { try entries().count + notes().count + (lostDetails() == nil ? 0 : 1) }

    /// Nil when the server has them again.
    func lostDetails() throws -> Details? {
        guard let lost = try value(Values.lostDetails, as: Details.self) else { return nil }
        let there = try rows().first { $0.kind == Kind.profile.rawValue }?.read()
        return lost == Profile(there)?.details ? nil : lost
    }

    // Saving

    /// Which version a change was made on. A version number alone does not tell: after a restore the server counts
    /// from an older one, and the same number can come again with other content. So the content decides. When it is
    /// not what the owner had on the screen, the answer is 0, which no record of the server has: it refuses the
    /// change and both versions are shown.
    func base(for opened: Record) throws -> Int {
        guard let there = try server(opened.kind, opened.id), let here = try find(opened.kind, opened.id) else {
            return opened.version  // new, or removed: the server says so
        }
        if try there.says(opened) { return there.version }
        // Still only on this phone; what waits knows its version.
        return try here.says(opened) ? opened.version : Self.noVersion
    }

    func put(_ record: Record, on opened: Record) throws {
        let base = try base(for: opened)
        try put(record, base: base, strange: base == Self.noVersion && opened.version != base)
    }

    /// `base` is the version that was on the screen when the change was made.
    func put(_ given: Record, base: Int? = nil, strange: Bool = false) throws {
        let record = Document(given)?.withPreview.record ?? given
        let base = base ?? record.version
        let server = try server(record.kind, record.id)
        try putMine(record)
        let same = try about(record.key)
        let body = try record.forSaving(on: server)
        switch Outbox.place(for: same) {
        case .into(var entry, let again):
            entry.body = body
            entry.needs = record.needs
            if strange, !entry.creates { entry.base = base }
            try update(again ? entry.ready : entry)
        case .atTheEnd:
            try add(Entry(
                record: record.key, op: Op.save, method: "PUT", path: record.kind.address(record.id), body: body,
                base: base, gives: record.kind.rawValue, creates: server == nil && !same.contains(where: \.creates),
                needs: record.needs))
        }
    }

    func command(_ record: String, _ op: String, _ path: String, body: String? = nil, gives: Kind? = nil) -> Entry {
        Entry(record: record, op: op, path: path, body: body, gives: gives?.rawValue ?? "")
    }

    /// The server makes one document from another one.
    func make(_ id: String, from source: String, _ word: String, _ body: some Encodable) throws -> Entry {
        try changed(command(
            Kind.document.key(id), Op.other, "/documents/\(source)/\(word)", body: Wire.text(body), gives: .document)
        ) {
            $0.creates = true
            $0.after = [Kind.document.key(source)]
        }
    }

    // After a restore

    /// For what the server lost or has in an older state. An edit that waits already is newer than that and takes its
    /// place. Lines keep the price that the owner saw.
    func sendAgain(_ record: Record, base: Int) throws {
        let server = try server(record.kind, record.id)
        let waiting = try about(record.key).filter { $0.op == Op.save }
        let newest = try waiting.isEmpty ? record : find(record.kind, record.id) ?? record
        let kept: Record
        switch newest {
        case .document(let it): kept = it.withKeptPrices(Document(server)).record
        case .profile(let it): kept = it.with((Profile(server) ?? it).details).record  // these need the approval
        default: kept = newest
        }
        guard let first = waiting.first else {
            if try server?.says(kept) != true { try put(kept, base: base) }
            return
        }
        try putMine(kept)
        try waiting.dropFirst().forEach(remove)
        // An earlier refusal was about what the server had before.
        try update(changed(first.ready) {
            $0.body = try? kept.forSaving(on: server)
            $0.needs = kept.needs
            $0.base = base
            $0.creates = server == nil
            $0.maybeArrived = false
        })
    }

    func sendAgain(_ capture: Capture) throws {
        let here = try capture.fileIds.filter { try file($0) != nil }
        try here.forEach(uploadAgain)
        // Without its voice file the note keeps at least the words that were heard.
        let words = capture.voiceId.map(here.contains) == true ? "" : capture.heard
        let again = changed(capture) {
            $0.version = 0
            $0.state = Capture.State.here
            $0.text = [capture.text, words].filter { !$0.isBlank }.joined(separator: "\n")
            $0.voiceId = capture.voiceId.flatMap { here.contains($0) ? $0 : nil }
            $0.photoIds = capture.photoIds.filter(here.contains)
        }
        if !again.text.isBlank || !here.isEmpty { try add(again, wantsDraft: capture.documentId == nil) }
    }

    // Notes on their way

    func upload(_ id: String) throws {
        let key = "file:\(id)"
        if try about(key).isEmpty {
            try add(Entry(record: key, op: Op.file, method: "PUT", path: "/files/\(id)", creates: true))
        }
    }

    func uploadAgain(_ id: String) throws {
        guard var file = try file(id) else { return }
        file.sent = false
        try file.insert(db)
        try upload(id)
    }

    func add(_ capture: Capture, wantsDraft: Bool) throws {
        try putMine(capture.record)
        let body = CaptureIn(
            text: capture.text, recordedAt: capture.recordedAt, voiceId: capture.voiceId, photoIds: capture.photoIds,
            customerId: capture.customerId, wantsDraft: wantsDraft)
        try add(Entry(
            record: capture.record.key, op: Op.other, method: "PUT", path: Kind.capture.address(capture.id),
            body: Wire.text(body), gives: Kind.capture.rawValue, creates: true,
            needs: Set(capture.fileIds.map { "file:\($0)" } + (capture.customerId.map { [Kind.customer.key($0)] } ?? []))))
    }

    /// The names of the files that nobody needs any more. They are deleted when this transaction is on the disk.
    func dropFile(_ id: String) throws -> [String] {
        guard let file = try file(id) else { return [] }
        try file.delete(db)
        return [file.name]
    }

    func dropFiles(of capture: Capture?) throws -> [String] {
        try (capture?.fileIds ?? []).flatMap { id in
            try about("file:\(id)").forEach(remove)
            return try dropFile(id)
        }
    }

    // What the owner decides about a parked entry

    /// The server's copy at the moment of the conflict is what is shown from now on.
    func takeCopy(of entry: Entry) throws -> Record? {
        guard let record = try entry.theirs.map({ try Wire.read($0, as: Change.self) })?.record else { return nil }
        try putServer(record, change: Held.answered)
        return record
    }

    /// The note goes without this file. A note that has nothing else goes with it.
    func leaveOut(_ entry: Entry, file id: String) throws -> [String] {
        try remove(entry)
        let gone = try dropFile(id)
        guard var owner = try entries().first(where: { $0.needs.contains(entry.record) }), let body = owner.body else {
            return gone
        }
        var left: CaptureIn = try Wire.read(body)
        if left.voiceId == id { left.voiceId = nil }
        left.photoIds.removeAll { $0 == id }
        let note = Kind.split(owner.record).id
        if left.text.isBlank, left.voiceId == nil, left.photoIds.isEmpty {
            try remove(owner)
            try removeMine(Kind.capture.rawValue, note)
            return gone
        }
        owner.body = try Wire.text(left)
        owner.needs.remove(entry.record)
        try update(owner)
        if let seen = Capture(try find(.capture, note)) {
            try putMine(changed(seen) { ($0.voiceId, $0.photoIds) = (left.voiceId, left.photoIds) }.record)
        }
        return gone
    }

    /// Waiting work that names the old record names the new one from now on. Ids are unique in every text.
    func use(_ new: String, insteadOf old: String) throws {
        for var entry in try entries() where entry.body?.contains(old) == true || entry.needs.contains(where: { $0.contains(old) }) {
            entry.body = entry.body?.replacingOccurrences(of: old, with: new)
            entry.needs = Set(entry.needs.map { $0.replacingOccurrences(of: old, with: new) })
            try update(entry)
        }
        for var row in try allMine() where row.body.contains(old) {
            row.body = row.body.replacingOccurrences(of: old, with: new)
            try row.insert(db)
        }
    }
}
