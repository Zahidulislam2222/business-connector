import Foundation
#if canImport(CryptoKit)
import CryptoKit
#else
import Crypto
#endif

#if canImport(BusinessConnectorCore)
@testable import BusinessConnectorCore
#else
@testable import BusinessConnector
#endif

final class MemoryFile: SecretsFile {
    let content: Locked<Secrets>

    init(_ secrets: Secrets = Secrets()) {
        content = Locked(secrets)
    }

    func read() -> Secrets { content.value }
    func write(_ secrets: Secrets) { content.change { $0 = secrets } }
}

struct TestKeys: DeviceKeys {
    let pair = Locked(P256.Signing.PrivateKey())
    var approves = true

    func publicKey() -> Data { pair.value.publicKey.rawRepresentation }
    func sign(_ text: Data) throws -> Data { try pair.value.signature(for: text).rawRepresentation }
    func renew() { pair.change { $0 = P256.Signing.PrivateKey() } }
    func forget() {}
    func approvalKey() -> Data? { approves ? pair.value.publicKey.derRepresentation : nil }
}

let far = 4_000_000_000_000

func signedIn(expiresAt: Int = far, checked: Bool = true) -> Secrets {
    let tokens = Tokens(accessToken: "access-1", refreshToken: "refresh-1", expiresIn: 0, deviceId: "device-1")
    return Secrets(session: changed(Session(tokens, approves: true, now: expiresAt)) { $0.checked = checked })
}

func api(_ carrier: any Carrier, _ vault: Vault, now: @escaping Clock = systemClock) -> Api {
    Api(server: "https://x.test", version: "ios/1", vault: vault, key: TestKeys(), carrier: carrier, now: now)
}

struct Lost: Error {}

struct TooSlow: Error {}

@MainActor func until(_ what: @MainActor () -> Bool) async throws {
    for _ in 0..<1000 {
        if what() { return }
        try await Task.sleep(for: .milliseconds(10))
    }
    throw TooSlow()
}

func problem(_ status: Int, _ code: String, _ more: String = "") -> Reply {
    Reply(status: status, text: #"{"error":"\#(code)","message":"The server's words"\#(more)}"#)
}

func folder() -> URL { FileManager.default.temporaryDirectory.appending(path: "bc-\(UUID().uuidString)") }

/// The rules of the real server that syncing depends on: versions, one counter, removal marks, a generation.
final class SmallServer: Carrier {
    struct Row {
        var record: Record
        var change: Int
        var removed: Bool
    }

    struct State {
        var rows: [String: Row] = [:]
        var files: Set<String> = []
        var calls: [String] = []
        var counter = 0
        var generation = 1
        var restoredCounter: Int?
        var pageSize = 200
        /// How often a first load is told to begin again, as after a day.
        var beginAgain = 0
        var place = 0
        /// Answers that take the place of the usual one, by "METHOD /path". Nil is the usual one.
        var instead: [String: [Reply?]] = [:]
        /// Happens on the phone while the server works on this request.
        var meanwhile: [String: @Sendable () async throws -> Void] = [:]
        /// The request is done, but its answer gets lost, also when the client asks again at once.
        var losesAnswer: Set<String> = []
        var losesAll: Set<String> = []
        var stopped = 0

        mutating func put(_ record: any Kept, removed: Bool = false) {
            counter += 1
            rows[record.id] = Row(record: record.record, change: counter, removed: removed)
        }
    }

    let state = Locked(State())

    init() { put(Profile(id: "business", version: 1)) }

    var calls: [String] { state.value.calls }

    func put(_ record: any Kept, removed: Bool = false) { state.change { $0.put(record, removed: removed) } }

    func find<T: Kept>(_: T.Type, _ id: String) -> T? {
        state.value.rows[id].flatMap { $0.removed ? nil : T($0.record) }
    }

    func count(_ call: String) -> Int { calls.count { $0 == call } }

    func stop() { state.change { $0.stopped += 1 } }

    func load(_ question: Question, to file: URL) async throws -> (reply: Reply, sha256: String?) { throw Lost() }

    func ask(_ question: Question) async throws -> Reply {
        let path = question.address.replacingOccurrences(of: "https://x.test/api/v1", with: "")
        let name = "\(question.method) \(path)"
        let meanwhile = state.change { state in
            state.calls.append(name)
            return state.meanwhile.removeValue(forKey: name)
        }
        try await meanwhile?()
        return try state.change { state in
            if state.losesAll.contains(name) { throw Lost() }
            if var next = state.instead[name], !next.isEmpty {
                let answer = next.removeFirst()
                state.instead[name] = next
                if let answer { return answer }
            }
            let answer = try Self.answer(&state, question, path)
            if state.losesAnswer.contains(name) { throw Lost() }
            return answer
        }
    }

    private static func answer(_ state: inout State, _ question: Question, _ path: String) throws -> Reply {
        let parts = path.split(separator: "/").map(String.init)
        var body: [String: Any] = [:]
        if case .json(let text) = question.content {
            body = try JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any] ?? [:]
        }
        func answerWith(_ record: any Kept) throws -> Reply {
            state.put(record)
            return Reply(status: 200, text: try record.record.text())
        }
        if path == "/changes" { return try changes(&state, question) }
        if parts[0] == "files" {
            state.files.insert(parts[1])
            return Reply(status: 200, text: #"{"id":"\#(parts[1])","kind":"photo","size":1,"sha256":""}"#)
        }
        if parts.count > 2, parts[2] == "remove" {
            guard let row = state.rows[parts[1]] else { return problem(404, "not_found") }
            state.counter += 1
            state.rows[parts[1]] = Row(record: row.record, change: state.counter, removed: true)
            return Reply(status: 200, text: #"{"done":true}"#)
        }
        if parts[0] == "captures", question.method == "PUT" {
            if let old = state.rows[parts[1]] { return Reply(status: 200, text: try old.record.text()) }
            var note = Capture(id: parts[1], version: 1)
            note.text = body["text"] as? String ?? ""
            note.recordedAt = body["recorded_at"] as? String ?? ""
            note.voiceId = body["voice_id"] as? String
            note.photoIds = body["photo_ids"] as? [String] ?? []
            note.missingFiles = note.fileIds.filter { !state.files.contains($0) }
            note.state = note.missingFiles.isEmpty ? Capture.State.kept : Capture.State.uploading
            return try answerWith(note)
        }
        if parts.count > 2, parts[2] == "mark" {
            guard let row = state.rows[parts[1]], !row.removed, var old = Document(row.record) else {
                return problem(404, "not_found")
            }
            old.version += 1
            old.state = States.after(mark: body["mark"] as? String ?? "")
            return try answerWith(old)
        }
        if parts[0] == "restore" { return Reply(status: 200, text: restoreText) }
        if question.method == "PUT" { return try save(&state, parts, body) }
        return problem(404, "not_found")
    }

    static let restoreText = #"{"restored_counter":null,"checks_open":true,"numbers":[],"checks":[]}"#

    private static func save(_ state: inout State, _ parts: [String], _ body: [String: Any]) throws -> Reply {
        let id = parts.count > 1 ? parts[1] : "business"
        guard let kind = Kind.allCases.first(where: { $0.address(id) == "/" + parts.joined(separator: "/") }),
              let base = body["version"] as? Int else { return problem(404, "not_found") }
        let row = state.rows[id]
        if row?.removed == true { return problem(410, "removed_elsewhere") }
        if row == nil, base != 0 { return problem(404, "not_found") }
        // What the client did not say has its usual value.
        let usual: any Kept = switch kind {
        case .profile: Profile(id: id)
        case .customer: Customer(id: id)
        case .taxRate: TaxRate(id: id)
        case .price: Price(id: id)
        default: Document(id: id)
        }
        func fields(_ text: String) throws -> [String: Any] {
            try JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any] ?? [:]
        }
        var content = try fields(usual.record.text()).merging(body["profile"] as? [String: Any] ?? body) { $1 }
        if let lines = content["lines"] as? [[String: Any]] {
            let line = try fields(Wire.text(Line(id: "")))
            content["lines"] = lines.map { line.merging($0) { $1 } }
        }
        content["id"] = id
        content["version"] = (row?.record.version ?? 0) + 1
        let new = try kind.read(String(decoding: JSONSerialization.data(withJSONObject: content), as: UTF8.self))
        if let row, kind != .profile, try row.record.says(new) { return Reply(status: 200, text: try row.record.text()) }
        if let row, row.record.version != base {
            let current = """
                {"change":\(row.change),"kind":"\(kind.rawValue)","id":"\(id)","removed":false,\
                "\(kind.rawValue)":\(try row.record.text())}
                """
            return problem(409, "changed_elsewhere", #","current":\#(current)"#)
        }
        state.counter += 1
        state.rows[id] = Row(record: new, change: state.counter, removed: false)
        return Reply(status: 200, text: try new.text())
    }

    private static func changes(_ state: inout State, _ question: Question) throws -> Reply {
        let query = Dictionary(question.query.split(separator: "&").map { part in
            let both = part.split(separator: "=")
            return (String(both[0]), Int(both[1]) ?? 0)
        }) { first, _ in first }
        let after = query["after"] ?? 0
        let reload = Changes(
            generation: state.generation, reload: true, cursor: 0, more: false, changes: [],
            restoredCounter: state.restoredCounter)
        if (query["generation"] ?? state.generation) != state.generation || after > state.counter {
            return Reply(status: 200, text: try Wire.text(reload))
        }
        // A first load is counted by places below zero, so an app that calculates with the cursor fails here.
        let first = after <= 0
        if after < 0, state.beginAgain > 0 {
            state.beginAgain -= 1
            return Reply(status: 200, text: try Wire.text(reload))
        }
        if after == 0 { state.place = 0 }
        let inOrder = state.rows.values.sorted { $0.change < $1.change }
        let found = first ? Array(inOrder.filter { !$0.removed }.dropFirst(state.place)) : inOrder.filter { $0.change > after }
        let page = found.prefix(state.pageSize)
        if first { state.place += page.count }
        let more = found.count > page.count
        let answer = Changes(
            generation: state.generation, reload: false,
            cursor: more ? (first ? -1000 + state.place : page.last?.change ?? 0) : state.counter, more: more,
            changes: page.map { row in
                var change = Change(change: row.change, kind: row.record.kind.rawValue, id: row.record.id, removed: row.removed)
                if row.removed { return change }
                switch row.record {
                case .profile(let it): change.profile = it
                case .customer(let it): change.customer = it
                case .taxRate(let it): change.taxRate = it
                case .price(let it): change.price = it
                case .document(let it): change.document = it
                case .capture(let it): change.capture = it
                case .message(let it): change.message = it
                }
                return change
            }, restoredCounter: state.restoredCounter)
        return Reply(status: 200, text: try Wire.text(answer))
    }
}

/// A phone without a screen, on a real database.
final class Phone: Sendable {
    let server: SmallServer
    let file: MemoryFile
    let clock = Locked(1_000_000)
    let place: URL
    let store: Store
    let vault: Vault
    let api: Api
    let account: Account
    let sync: Sync
    let courier: Courier

    init(_ server: SmallServer = SmallServer(), _ file: MemoryFile = MemoryFile(signedIn()), at place: URL = folder()) throws {
        self.server = server
        self.file = file
        self.place = place
        let files = try Files(root: place, caches: place.appending(path: "caches"))
        store = Store(try Tables.open(place.appending(path: "copy.db")), files)
        vault = Vault(file)
        api = BusinessConnectorTests.api(server, vault)
        account = Account(store, vault, api) {}
        sync = Sync(store, api, vault, account) { [clock] in clock.value }
        courier = Courier(sync, store) { [clock] in clock.value }
    }

    /// The app is killed and started again.
    func again() throws -> Phone {
        try store.queue.close()
        let next = try Phone(server, file, at: place)
        next.clock.change { $0 = clock.value }
        return next
    }

    deinit { try? FileManager.default.removeItem(at: place) }

    func later() { clock.change { $0 += 3_600_000 } }

    func entries() async throws -> [Entry] { try await store.waitingNow() }

    func shown() async throws -> Shown { try await store.read { [store] in try store.shown($0) } }

    func seen<T: Kept>(_ list: KeyPath<Shown, [Seen<T>]>, _ id: String) async throws -> Seen<T>? {
        try await shown()[keyPath: list].first { $0.id == id }
    }
}

enum BusinessConnectorTests {
    static func api(_ carrier: any Carrier, _ vault: Vault) -> Api {
        Api(server: "https://x.test", version: "ios/1", vault: vault, key: TestKeys(), carrier: carrier)
    }
}
