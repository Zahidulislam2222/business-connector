import Foundation
import GRDB

/// What the line at the top of every screen tells.
struct SyncStatus: Equatable, Sendable {
    var working = false
    var noSignal = false
    var updateNeeded = false
    var uploadsPaused = false
}

/// Sends the outbox in order, then loads what changed. One run at a time.
final class Sync: Sendable {
    /// Answers of this app to itself: the file is gone, and an answer that it cannot read.
    private static let fileGone = 410
    private static let notUnderstood = 502
    private static let slowKinds: Set = [Kind.capture.rawValue, Kind.document.rawValue, Kind.message.rawValue]

    private let store: Store
    private let api: Api
    private let vault: Vault
    /// Finds out whose copy this is before the first sync after a sign-in.
    private let account: Account
    private let now: Clock

    /// False after each start of the app and each sign-in: the server may have been put back from a backup since.
    private let generationKnown = Locked(false)
    let status = Current(SyncStatus())

    init(_ store: Store, _ api: Api, _ vault: Vault, _ account: Account, now: @escaping Clock = systemClock) {
        self.store = store
        self.api = api
        self.vault = vault
        self.account = account
        self.now = now
    }

    /// True when nothing is left that a later try could send. `quick` skips the small answers, for the short questions
    /// while something is being made. After "update needed" only `opened` asks again: a new start of the app, or its
    /// next opening.
    @discardableResult
    func run(quick: Bool = false, opened: Bool = false) async -> Bool {
        await account.running.pass { [self] in
            if vault.session == nil || (status.value.updateNeeded && !opened) { return true }
            status.change { ($0.working, $0.uploadsPaused) = (true, false) }
            defer { status.change { $0.working = false } }
            do {
                try await all(quick)
                status.change { ($0.noSignal, $0.updateNeeded) = (false, false) }
            } catch is SignedOut {
                // The screens watch the vault and offer the sign-in.
            } catch is UpdateNeeded {
                status.change { $0.updateNeeded = true }
            } catch is NoAnswer {
                status.change { $0.noSignal = vault.session != nil }
            } catch {
                return false  // The phone is full or locked. Everything is still here, and the screens say so.
            }
            guard let session = vault.session, !status.value.updateNeeded else { return true }
            if !session.checked { return account.otherBusiness.value != nil }  // then the owner decides
            guard let entries = try? await store.waitingNow() else { return false }
            return Outbox.nextTime(entries) == nil
        }
    }

    private func all(_ quick: Bool) async throws {
        if vault.session?.checked != true {
            generationKnown.change { $0 = false }
            try await account.check()
        }
        guard vault.session?.checked == true else { return }
        // A restore ends all sign-ins. What waits here was made on versions from before it, and the same number can
        // stand for something else now, so nothing is sent until both copies were compared.
        let first = !generationKnown.value
        if first {
            try await pull()
            generationKnown.change { $0 = true }
        }
        let waits = try await !store.waitingNow().isEmpty
        if !first || waits {
            try await sendAll()
            try await pull()
        }
        if try await offerMarks() { try await sendAll() }
        // Later changes of these details have nothing to do with the restore any more.
        try await store.write { if try $0.lostDetails() == nil { try $0.forget(Values.lostDetails) } }
        if !quick { try await lookAround() }
    }

    /// The owner asked or the signal came back: pauses end now.
    func endPauses() async throws {
        try await store.write { work in
            for var entry in try work.entries() where !entry.parked && entry.notBefore > 0 {
                entry.notBefore = 0
                try work.update(entry)
            }
        }
    }

    // Out

    private func sendAll() async throws {
        while true {
            // From here on the server may have it, also when this app is stopped in the next moment. Read and marked
            // in one step, so that an edit comes either before it and is sent, or after it and waits behind it.
            let next = try await store.write { [now] work -> Entry? in
                guard let entry = Outbox.next(try work.entries(), now: now()) else { return nil }
                try work.update(changed(entry) { $0.maybeArrived = true })
                return entry
            }
            guard let entry = next else { return }
            let outcome: Outcome
            do {
                outcome = try await settle(entry, understood(entry, send(entry)))
            } catch let problem as NoAnswer {
                _ = try await settle(entry, nil)
                throw problem
            } catch where error is SignedOut || error is UpdateNeeded {
                try await notSent(entry)
                throw error
            }
            if case .later(everything: true, _) = outcome { throw NoAnswer(why: "the server asked for a pause") }
        }
    }

    /// An answer that this app cannot read is like one that got lost: the entry stays and is sent again later.
    private func understood(_ entry: Entry, _ answer: Reply) -> Reply {
        guard answer.ok else { return answer }
        do {
            if let kind = Kind(rawValue: entry.gives) { _ = try kind.read(answer.text) }
            if entry.gives == Values.restore { _ = try answer.read(RestoreState.self) }
            return answer
        } catch { return Reply(status: Self.notUnderstood) }
    }

    private func notSent(_ entry: Entry) async throws {
        try await store.write { work in
            guard var now = try work.entry(entry.id) else { return }
            now.maybeArrived = entry.maybeArrived
            try work.update(now)
        }
    }

    private func send(_ entry: Entry) async throws -> Reply {
        if entry.op != Op.file { return try await api.call(entry.method, entry.path, entry.withVersion()) }
        // A damaged file would be refused again and again, so it is looked at here first.
        guard let row = try await store.file(Kind.split(entry.record).id),
              let sum = try? sha256(of: store.files.note(row.name)), hex(sum) == row.sha256 else {
            return Reply(status: Self.fileGone, text: #"{"error":"file_missing","message":""}"#)
        }
        let media = row.kind == "voice" ? "audio/mp4" : "image/jpeg"
        return try await api.upload(row.id, store.files.note(row.name), media: media, sha256: row.sha256)
    }

    private func settle(_ entry: Entry, _ answer: Reply?) async throws -> Outcome {
        let problem = answer.flatMap { $0.ok ? nil : $0.problem }
        let outcome = Outbox.outcome(status: answer?.status, code: problem?.error ?? "", op: entry.op)
        try await store.write { [now] work in
            var current = try work.entry(entry.id)
            switch outcome {
            case .saved:
                try Self.saved(work, entry, answer)
            case .later(_, let maybeArrived):
                current?.maybeArrived = entry.maybeArrived || maybeArrived
                current?.tries = entry.tries + 1
                current?.notBefore = now() + Outbox.pause(entry.tries)
                if let current { try work.update(current) }
            case .needsOwner(let code):
                current?.parked = true
                current?.maybeArrived = false
                current?.code = code
                current?.words = problem?.message ?? ""
                current?.theirs = try problem?.current.map { try Wire.text($0) }
                if let current { try Self.refused(work, current) }
            }
        }
        if problem?.error == "uploads_paused" { status.change { $0.uploadsPaused = true } }
        return outcome
    }

    private static func refused(_ work: Work, _ entry: Entry) throws {
        let behind = try work.about(entry.record).filter { $0.id > entry.id }
        guard let newest = Outbox.newer(than: entry, behind: behind) else { return try work.update(entry) }
        try behind.forEach(work.remove)
        let now = changed(entry) { ($0.body, $0.needs) = (newest.body, newest.needs) }
        // Other content gets a chance of its own. Two versions still need the owner.
        try work.update(Outbox.twoVersions.contains(entry.code) ? now : now.ready)
    }

    private static func saved(_ work: Work, _ entry: Entry, _ answer: Reply?) throws {
        try work.remove(entry)
        let (word, id) = Kind.split(entry.record)
        var version: Int?
        if entry.op == Op.remove { try work.removeServer(word, id) }
        if entry.op == Op.file, var file = try work.file(id) {
            file.sent = true
            try file.insert(work.db)
        }
        if let answer, answer.ok {
            if entry.gives == Values.restore { try work.put(Values.restore, answer.text) }
            if let record = try Kind(rawValue: entry.gives)?.read(answer.text) {
                version = record.version
                try work.putServer(record, change: Held.answered)
            }
        }
        let left = try work.about(entry.record)
        if left.isEmpty { try work.removeMine(word, id) }
        // They were made on top of what was just saved.
        for var next in left where next.base != nil {
            next.base = version ?? next.base
            try work.update(next)
        }
    }

    // In

    private func pull() async throws {
        let (known, after) = try await store.read {
            try ($0.value(Values.generation).flatMap(Int.init), $0.value(Values.cursor).flatMap(Int.init) ?? 0)
        }
        guard let known else { return try await loadNewCopy(nil) }
        // The server's own word for a place. It is only handed back, never compared.
        var cursor = after
        while true {
            let page = try await page(cursor, known)
            if page.reload || page.generation != known { return try await loadNewCopy(known) }
            try await take(page, copy: nil)
            cursor = page.cursor
            try await tidyFiles()
            if !page.more { return }
        }
    }

    private func page(_ after: Int, _ generation: Int?) async throws -> Changes {
        var query = [("after", String(after))]
        if let generation { query.append(("generation", String(generation))) }
        let answer = try await api.get("/changes", query)
        guard answer.ok else { throw NoAnswer(why: "no changes") }
        return try answer.read()
    }

    /// `copy`: the new one that is being loaded; nil for the copy in use, which remembers its place.
    private func take(_ page: Changes, copy: Int?) async throws {
        let gone = try await store.write { work in
            var gone: [String] = []
            for change in page.changes {
                if !change.removed, let record = change.record {
                    try work.putServer(record, change: change.change, copy: copy)
                    continue
                }
                // A note that waits here with an edit of its own keeps its files.
                if change.kind == Kind.capture.rawValue, try work.mine(change.kind, change.id) == nil {
                    let old = Capture(try work.server(.capture, change.id))
                    gone += try (old?.fileIds ?? []).flatMap(work.dropFile)
                }
                try work.removeServer(change.kind, change.id, copy: copy)
            }
            if copy == nil { try work.put(Values.cursor, String(page.cursor)) }
            return gone
        }
        gone.forEach { store.files.remove(store.files.note($0)) }
    }

    /// Everything again, beside the copy in use. Only when all of it is here, the new copy takes the place of the old
    /// one, and after a restore the server gets back what it lost.
    private func loadNewCopy(_ known: Int?, again: Bool = true) async throws {
        let new = try await store.write { work in
            let new = try 1 - work.copyInUse()
            try work.clear(copy: new)
            return new
        }
        var last = try await page(0, nil)
        while true {
            if last.reload {
                // The first load took too long, or a restore came in between: from the start, once.
                if again { return try await loadNewCopy(known, again: false) }
                throw NoAnswer(why: "the server started again while loading")
            }
            try await take(last, copy: new)
            if !last.more { break }
            last = try await page(last.cursor, last.generation)
        }
        try await store.write { [last] work in
            var lost: [SendBack] = []
            if let known, known != last.generation, let restored = last.restoredCounter {
                func held(_ copy: Int) throws -> [Held] {
                    try work.rows(copy: copy).compactMap { row in
                        try row.read().map { Held(record: $0, change: row.change) }
                    }
                }
                let old = try held(1 - new)
                let there = Dictionary(try held(new).map { ($0.record.id, $0) }) { first, _ in first }
                if let details = Restore.lostDetails(old, there, restoredCounter: restored) {
                    try work.put(Values.lostDetails, details)
                }
                lost = try Restore.compare(old, there, restoredCounter: restored)
            }
            try work.put(Values.copy, String(new))
            try work.put(Values.cursor, String(last.cursor))
            try work.put(Values.generation, String(last.generation))
            try work.clear(copy: 1 - new)
            for item in lost { try Self.sendBack(work, item) }
        }
        try await tidyFiles()
        if try await !store.waitingNow().isEmpty { try await sendAll() }
    }

    private static func sendBack(_ work: Work, _ item: SendBack) throws {
        let about = try work.about(item.record.key)
        if about.contains(where: { $0.op == Op.remove }) { return }  // the owner removed it here meanwhile
        switch item {
        case .asNew(.capture(let it)): if about.isEmpty { try work.sendAgain(it) }
        case .asNew(let it): try work.sendAgain(it, base: Work.noVersion)
        case .asChange(let it, let base): try work.sendAgain(it, base: base)
        // No version of the server is 0, so it answers with its own copy and both are shown.
        case .asConflict(let it): try work.sendAgain(it, base: Work.noVersion)
        case .asCredit(let it):
            // The draft of a credit note is made by the server from its invoice, so its command is given again.
            guard about.isEmpty, let invoice = it.correctsId else { return }
            try work.putMine(it.record)
            try work.add(work.make(it.id, from: invoice, "credit", CreditIn(id: it.id, reason: it.reason)))
        case .asLostDocument(let it, let mark):
            try claim(work, "restore:\(it.id)", "/restore/documents", LostDocument(it))
            if let mark {
                var marks = try lostMarks(work)
                marks[it.id] = mark
                try work.put(Values.lostMarks, marks)
            }
        case .asLostMark(let it, let mark): try claim(work, it.id, mark: mark)
        case .asAiSwitch(let it):
            let body = try Wire.text(Switch(on: it.aiOn))
            try work.add(work.command(it.record.key, Op.other, "/profile/ai", body: body, gives: .profile))
        }
    }

    private static func claim(_ work: Work, _ record: String, _ path: String, _ body: some Encodable) throws {
        try work.add(Entry(record: record, op: Op.other, path: path, body: Wire.text(body), gives: Values.restore))
    }

    private static func claim(_ work: Work, _ document: String, mark: String) throws {
        try claim(work, "restore:\(document):mark", "/restore/marks", LostMark(documentId: document, mark: mark))
    }

    private static func lostMarks(_ work: Work) throws -> [String: String] {
        try work.value(Values.lostMarks, as: [String: String].self) ?? [:]
    }

    /// A mark can be offered only when its document is on the server again. True when there is one to send.
    private func offerMarks() async throws -> Bool {
        try await store.write { work in
            var marks = try Self.lostMarks(work)
            let back = try marks.keys.sorted().compactMap { Document(try work.server(.document, $0)) }
                .filter { $0.state != States.draft }
            if back.isEmpty { return false }
            for document in back {
                let mark = marks.removeValue(forKey: document.id)
                if document.state == States.issued, let mark { try Self.claim(work, document.id, mark: mark) }
            }
            try work.put(Values.lostMarks, marks)
            return true
        }
    }

    /// Files go when their note is answered. When the server misses one that is still here, it is sent again.
    private func tidyFiles() async throws {
        let gone = try await store.write { work in
            let here = Dictionary(try work.files().map { ($0.id, $0) }) { first, _ in first }
            if here.isEmpty { return [String]() }
            let waiting = Set(try work.entries().map(\.record))
            var gone: [String] = []
            for row in try work.rows() where row.kind == Kind.capture.rawValue {
                guard !waiting.contains(Kind.capture.key(row.id)), let capture = Capture(try row.read()) else { continue }
                for file in capture.fileIds.compactMap({ here[$0] }) where file.sent && !waiting.contains("file:\(file.id)") {
                    switch capture.state {
                    case Capture.State.drafted, Capture.State.kept: gone += try work.dropFile(file.id)
                    case Capture.State.uploading:
                        if capture.missingFiles.contains(file.id) { try work.uploadAgain(file.id) }
                    default: break
                    }
                }
            }
            return gone
        }
        gone.forEach { store.files.remove(store.files.note($0)) }
    }

    /// The small answers that are kept to show them without a signal.
    private func lookAround() async throws {
        try await keep(Values.config, "/config", Config.self)
        try await keep(Values.me, "/me", Me.self)
        try await keep(Values.requests, "/requests", ClaudeRequests.self)
        try await keep(Values.restore, "/restore", RestoreState.self)
    }

    private func keep<T: Decodable>(_ name: String, _ path: String, _: T.Type) async throws {
        let answer = try await api.get(path)
        guard answer.ok else { return }
        _ = try answer.read(T.self)  // an answer that this app cannot read is not kept
        try await store.put(name, answer.text)
    }

    /// Something is being made on the server, and an open app should soon ask again.
    func waitsForServer() async throws -> Bool {
        try await store.read { work in
            try work.rows().contains { row in
                guard Self.slowKinds.contains(row.kind) else { return false }
                return switch try row.read() {
                case .capture(let it): it.state == Capture.State.working
                case .document(let it): it.state != States.draft && it.pdfId == nil
                case .message(let it): it.state == "writing"
                default: false
                }
            }
        }
    }
}

extension Entry {
    fileprivate func withVersion() throws -> String? {
        guard let body, let base else { return body }
        guard var fields = try JSONSerialization.jsonObject(with: Data(body.utf8)) as? [String: Any] else { return body }
        fields["version"] = base
        let how: JSONSerialization.WritingOptions = [.sortedKeys, .withoutEscapingSlashes]
        return String(decoding: try JSONSerialization.data(withJSONObject: fields, options: how), as: UTF8.self)
    }
}
