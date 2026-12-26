import Foundation
import GRDB
import Testing

#if canImport(BusinessConnectorCore)
@testable import BusinessConnectorCore
#else
@testable import BusinessConnector
#endif

/// Gives the next answer to each question and remembers what was asked. Nil: the answer got lost.
final class Queue: Carrier {
    let answers: Locked<[Reply?]>
    let asked = Locked<[Question]>([])
    let file: (content: String, sum: String)

    init(_ answers: Reply?...) {
        self.answers = Locked(answers)
        file = ("", "")
    }

    init(content: String, sum: String) {
        answers = Locked([Reply(status: 200)])
        file = (content, sum)
    }

    func ask(_ question: Question) async throws -> Reply {
        asked.change { $0.append(question) }
        guard let answer = answers.change({ $0.isEmpty ? nil : $0.removeFirst() }) else { throw Lost() }
        return answer
    }

    func load(_ question: Question, to place: URL) async throws -> (reply: Reply, sha256: String?) {
        let reply = try await ask(question)
        try Data(file.content.utf8).write(to: place)
        return (reply, file.sum)
    }

    func stop() {}
}

struct AskingTests {
    private let file = MemoryFile(signedIn())
    private let good = Reply(status: 200, text: "{}")
    private let tokens = Reply(
        status: 200, text: #"{"access_token":"access-2","refresh_token":"refresh-1","expires_in":3600,"device_id":"device-1"}"#)

    private func proof(_ question: Question) throws -> [String: Any] {
        let part = try #require(question.headers["DPoP"]).split(separator: ".")[1]
        var padded = part.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        while padded.count % 4 != 0 { padded += "=" }
        let plain = try #require(Data(base64Encoded: padded))
        return try #require(JSONSerialization.jsonObject(with: plain) as? [String: Any])
    }

    @Test func `every request is signed for its own method and address, without the query`() async throws {
        let line = Queue(good, good)
        let api = api(line, Vault(file))
        _ = try await api.get("/changes", [("after", "7")])
        _ = try await api.get("/changes", [("after", "7")])
        let first = line.asked.value[0]
        #expect(first.query == "after=7")
        #expect(first.headers["Authorization"] == "DPoP access-1")
        #expect(first.headers["X-App-Version"] == "ios/1")
        let (one, other) = try (proof(first), proof(line.asked.value[1]))
        #expect(one["htm"] as? String == "GET")
        #expect(one["htu"] as? String == "https://x.test/api/v1/changes")
        #expect(one["ath"] as? String == base64Url(sha256(Data("access-1".utf8))))
        #expect((one["jti"] as? String ?? "").count >= 16)
        #expect(one["jti"] as? String != other["jti"] as? String)
    }

    @Test func `a wrong clock is corrected once and the difference is kept`() async throws {
        let now = 1_800_000_000
        let off = problem(401, "clock_is_off", #","server_time":\#(now + 900)"#)
        let line = Queue(off, good, off, off)
        let api = api(line, Vault(file)) { now * 1000 }
        #expect(try await api.get("/me").ok)
        #expect(try proof(line.asked.value[1])["iat"] as? Int == now + 900)
        #expect(file.read().clock == 900)
        await #expect(throws: NoAnswer.self) { try await api.get("/me") }
        #expect(line.asked.value.count == 4)
    }

    @Test func `many requests with an old token cause one renewal`() async throws {
        file.write(signedIn(expiresAt: 0))
        let line = Queue(tokens, good, good, good, good, good, good, good, good)
        let api = api(line, Vault(file))
        try await withThrowingTaskGroup(of: Bool.self) { group in
            for _ in 0..<8 { group.addTask { try await api.get("/me").ok } }
            for try await ok in group { #expect(ok) }
        }
        let asked = line.asked.value
        #expect(asked.count { $0.address == "https://x.test/app/token" } == 1)
        #expect(asked.dropFirst().allSatisfy { $0.headers["Authorization"] == "DPoP access-2" })
        #expect(try proof(asked[0])["ath"] == nil, "the token address knows no token hash")
    }

    @Test func `a renewal whose answer got lost is asked again with the same code`() async throws {
        file.write(signedIn(expiresAt: 0))
        let line = Queue(nil, tokens, good)
        #expect(try await api(line, Vault(file)).get("/me").ok)
        let asked = line.asked.value
        #expect(asked[0].content == asked[1].content)
        #expect(asked[0].content == .form("client_id=ios&grant_type=refresh_token&refresh_token=refresh-1"))
        #expect(file.read().session?.access == "access-2")
    }

    @Test func `a token that ended early is renewed and the request repeated`() async throws {
        #expect(try await api(Queue(problem(401, "sign_in_again"), tokens, good), Vault(file)).get("/me").ok)
    }

    @Test func `an ended access signs out and touches nothing else`() async throws {
        file.write(changed(signedIn(expiresAt: 0)) { $0.clock = 5 })
        let line = Queue(Reply(status: 400, text: #"{"error":"invalid_grant"}"#))
        let api = api(line, Vault(file))
        await #expect(throws: SignedOut.self) { try await api.get("/me") }
        #expect(file.read() == Secrets(clock: 5))
        await #expect(throws: SignedOut.self) { try await api.get("/me") }
        #expect(line.asked.value.count == 1, "nothing is asked without a sign-in")
    }

    @Test func `no signal during a renewal is not a sign-out`() async throws {
        file.write(signedIn(expiresAt: 0))
        let api = api(Queue(nil, nil, nil, Reply(status: 502, text: "<html>")), Vault(file))
        for _ in 0..<2 {
            await #expect(throws: NoAnswer.self) { try await api.get("/me") }
            #expect(file.read().session?.refresh == "refresh-1")
        }
    }

    @Test func `an old app is told so, and a refused proof is made new once`() async throws {
        let api = api(Queue(problem(426, "update_needed"), problem(401, "bad_proof"), good), Vault(file))
        await #expect(throws: UpdateNeeded.self) { try await api.get("/me") }
        #expect(try await api.get("/me").ok)
    }

    @Test func `a file is only kept when all of it arrived`() async throws {
        let place = folder()
        try FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: place) }
        let target = place.appending(path: "paper.pdf")
        let broken = Queue(content: "the pap", sum: hex(sha256(Data("the paper".utf8))))
        await #expect(throws: NoAnswer.self) { try await api(broken, Vault(file)).download("/files/a", to: target) }
        #expect(try FileManager.default.contentsOfDirectory(atPath: place.path) == [])
        let whole = Queue(content: "the paper", sum: hex(sha256(Data("the paper".utf8))))
        _ = try await api(whole, Vault(file)).download("/files/a", to: target)
        #expect(try String(contentsOf: target, encoding: .utf8) == "the paper")
        #expect(try FileManager.default.contentsOfDirectory(atPath: place.path) == ["paper.pdf"])
    }

    // Signing in

    private func signIn(_ line: Queue, _ vault: Vault, approves: Bool = true) -> SignIn {
        SignIn(
            server: "https://x.test", wayBack: "https://x.test/app/back", deviceName: "Anna’s iPhone & co", vault: vault,
            keys: TestKeys(approves: approves), api: api(line, vault), now: { 1000 })
    }

    @Test func `a sign-in asks the browser for a code and swaps it with its own secret`() async throws {
        let (line, vault) = (Queue(tokens), Vault(MemoryFile()))
        let signIn = signIn(line, vault)
        let address = try #require(URLComponents(url: signIn.begin(), resolvingAgainstBaseURL: false))
        let fields = Dictionary((address.queryItems ?? []).map { ($0.name, $0.value ?? "") }) { first, _ in first }
        let step = try #require(vault.secrets.value.signIn)
        #expect(address.path == "/app/authorize")
        #expect(fields["client_id"] == "ios")
        #expect(fields["redirect_uri"] == "https://x.test/app/back")
        #expect(fields["code_challenge"] == base64Url(sha256(Data(step.verifier.utf8))))
        #expect(fields["state"] == step.state)
        #expect(fields["device_name"] == "Anna’s iPhone & co")
        #expect(fields["dpop_jkt"] == Proof.thumbprint(try signIn.keys.publicKey()))
        #expect(fields["approval_key"]?.isEmpty == false)
        let back = try #require(URL(string: "https://x.test/app/back?code=abc&state=\(step.state)"))
        #expect(try await signIn.finish(back) == .done)
        #expect(line.asked.value[0].content == .form(
            "client_id=ios&grant_type=authorization_code&code=abc&code_verifier=\(step.verifier)"
                + "&redirect_uri=https%3A%2F%2Fx.test%2Fapp%2Fback"))
        #expect(vault.session?.access == "access-2")
        #expect(vault.session?.checked == false)
        #expect(vault.session?.expiresAt == 3_601_000)
        #expect(vault.secrets.value.signIn == nil)
    }

    @Test func `an answer that does not belong to the open sign-in changes nothing`() async throws {
        let (line, vault) = (Queue(tokens), Vault(MemoryFile()))
        let signIn = signIn(line, vault, approves: false)
        #expect(try !signIn.begin().absoluteString.contains("approval_key"))
        let step = try #require(vault.secrets.value.signIn)
        for strange in ["https://x.test/app/back?code=abc&state=other", "https://evil.test/app/back?code=abc&state=\(step.state)"] {
            let address = try #require(URL(string: strange))
            #expect(try await signIn.finish(address) == .tryAgain)
            #expect(vault.secrets.value.signIn == step)
        }
        let no = try #require(URL(string: "https://x.test/app/back?error=access_denied&state=\(step.state)"))
        #expect(try await signIn.finish(no) == .refused)
        #expect(line.asked.value.isEmpty)
        #expect(vault.secrets.value == Secrets())
    }

    @Test func `a sign-in without a signal can be finished later`() async throws {
        let vault = Vault(MemoryFile())
        let signIn = signIn(Queue(nil, nil, nil, tokens), vault)
        _ = try signIn.begin()
        let back = try #require(URL(string: "https://x.test/app/back?code=a&state=\(vault.secrets.value.signIn?.state ?? "")"))
        #expect(try await signIn.finish(back) == .noSignal)
        #expect(try await signIn.finish(back) == .done)
    }
}

struct KeepingTests {
    @Test func `each save is on the disk before the app goes on`() async throws {
        let phone = try Phone()
        let how = try await phone.store.queue.read { db in
            try [String.fetchOne(db, sql: "PRAGMA journal_mode"), String.fetchOne(db, sql: "PRAGMA synchronous")]
        }
        #expect(how == ["truncate", "2"])
    }

    /// Unsent work is only here, so tables that the app does not know are never emptied.
    @Test func `tables of a newer app are refused and kept`() async throws {
        let phone = try Phone()
        try await phone.store.save(Customer(id: "anna"))
        try await phone.store.write { try $0.db.execute(sql: "INSERT INTO grdb_migrations VALUES ('999')") }
        #expect(throws: Tables.FromNewerApp.self) { try phone.again() }
        let left = try DatabaseQueue(path: phone.place.appending(path: "copy.db").path)
        #expect(try await left.read { try Int.fetchOne($0, sql: "SELECT count(*) FROM outbox") } == 1)
    }

    /// What this version writes must be read by every later one. When this fails, the change needs a migration of the
    /// bodies that are already on phones.
    @Test func `records that the first version kept can still be read`() throws {
        let place = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "kept-1.json")
        let kept: [String: String] = try Wire.read(String(contentsOf: place, encoding: .utf8))
        #expect(kept.count == Kind.allCases.count)
        for (kind, body) in kept { _ = try #require(Kind(rawValue: kind)).read(body) }
    }

    @Test func `removing the copy leaves nothing, also no files`() async throws {
        let phone = try Phone()
        let store = phone.store
        try await store.save(Customer(id: "anna", name: "Anna Cole of Mill Lane"))
        try store.files.write(Data([1]), to: store.files.paper("a"))
        try await store.wipe()
        for table in Tables.all {
            #expect(try await store.read { try Int.fetchOne($0.db, sql: "SELECT count(*) FROM \(table)") } == 0, "\(table)")
        }
        #expect(!store.files.isHere(store.files.paper("a")))
        let raw = try Data(contentsOf: phone.place.appending(path: "copy.db"))
        #expect(raw.range(of: Data("Mill Lane".utf8)) == nil)
    }

    @Test func `a screen that follows the copy hears of each change`() async throws {
        let phone = try Phone()
        let store = phone.store
        var names = store.follow { try store.shown($0).customers.map(\.value.name) }.makeAsyncIterator()
        #expect(try await names.next() == [])
        try await store.save(Customer(id: "anna", name: "Anna"))
        #expect(try await names.next() == ["Anna"])
    }

    /// Business text and tokens never reach a log, because nothing here writes one.
    @Test func `the app writes no log`() throws {
        let root = URL(filePath: #filePath).appending(path: "../../..").standardized
        let words = /\bprint\(|\bNSLog\(|\bLogger\(|\bos_log\(|\bdump\(/
        var seen = 0
        for part in ["Core", "App"] {
            let files = FileManager.default.enumerator(at: root.appending(path: part), includingPropertiesForKeys: nil)
            for case let file as URL in files ?? .init() where file.pathExtension == "swift" {
                seen += 1
                #expect(try String(contentsOf: file, encoding: .utf8).firstMatch(of: words) == nil, "\(file.path)")
            }
        }
        #expect(seen > 15)
    }
}
