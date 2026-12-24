import Foundation

/// The sign-in ended. What is on this phone stays.
struct SignedOut: Error {}

/// The server does not work with this version of the app any more.
struct UpdateNeeded: Error {}

/// No answer came, or one that this app cannot use. The same question can be asked again.
struct NoAnswer: Error {
    var why: String
}

/// One question to the server.
struct Question: Sendable {
    enum Content: Sendable, Equatable {
        case none
        case json(String)
        case form(String)
        case file(URL, media: String)
    }

    var method: String
    /// Without the query, as it is signed.
    var address: String
    var query = ""
    var headers: [String: String] = [:]
    var content = Content.none
    /// Files get more time.
    var slow = false
}

/// One answer of the server.
struct Reply: Sendable {
    var status: Int
    var text = ""

    var ok: Bool { (200...299).contains(status) }

    /// Empty when something between us and the server answered.
    var problem: Problem { (try? Wire.read(text)) ?? Problem() }

    func read<T: Decodable>(_ type: T.Type = T.self) throws -> T {
        do { return try Wire.read(text) } catch { throw NoAnswer(why: "an answer that this app cannot read") }
    }
}

/// What carries questions to the server. It follows no redirects and keeps nothing.
protocol Carrier: Sendable {
    func ask(_ question: Question) async throws -> Reply

    /// Writes a good answer to `file` and says the sum that the server gave for it. Any other answer comes as text.
    func load(_ question: Question, to file: URL) async throws -> (reply: Reply, sha256: String?)

    /// Ends every question that is still open. Whoever asked gets no answer.
    func stop()
}

/// The key that signs every request. It cannot leave the phone and needs no unlock.
protocol RequestKey: Sendable {
    /// 64 bytes: x, then y.
    func publicKey() throws -> Data
    /// ECDSA with SHA-256: 64 bytes, not DER.
    func sign(_ text: Data) throws -> Data
}

/// Talks to the server. Every request is signed with this phone's key; no answer and no address is ever logged.
final class Api: Sendable {
    static let client = "ios"
    private static let soon = 30_000
    private static let tokenTries = 3

    private let server: String
    private let version: String
    private let vault: Vault
    private let key: any RequestKey
    private let carrier: any Carrier
    private let now: Clock
    private let renewing = Gate()

    init(
        server: String, version: String, vault: Vault, key: any RequestKey, carrier: any Carrier,
        now: @escaping Clock = systemClock
    ) {
        self.server = server
        self.version = version
        self.vault = vault
        self.key = key
        self.carrier = carrier
        self.now = now
    }

    func stop() { carrier.stop() }

    func get(_ path: String, _ query: [(String, String)] = []) async throws -> Reply {
        try await call("GET", path, query: query)
    }

    func call(_ method: String, _ path: String, _ body: String? = nil, query: [(String, String)] = []) async throws -> Reply {
        let question = Question(
            method: method, address: address(path), query: query.map { "\($0.0)=\($0.1)" }.joined(separator: "&"),
            content: body.map { .json($0) } ?? .none)
        return try await signed(question, carrier.ask)
    }

    func upload(_ id: String, _ file: URL, media: String, sha256: String) async throws -> Reply {
        let question = Question(
            method: "PUT", address: address("/files/\(id)"), headers: ["X-Content-SHA256": sha256],
            content: .file(file, media: media), slow: true)
        return try await signed(question, carrier.ask)
    }

    /// Puts the content in place only when all of it arrived.
    func download(_ path: String, to target: URL) async throws -> Reply {
        let part = target.appendingPathExtension("part")
        defer { try? FileManager.default.removeItem(at: part) }
        return try await signed(Question(method: "GET", address: address(path), slow: true)) { question in
            let (reply, sum) = try await self.carrier.load(question, to: part)
            guard reply.ok else { return reply }
            do {
                if let sum, try hex(sha256(of: part)) != sum { throw NoAnswer(why: "the file did not arrive whole") }
                if FileManager.default.fileExists(atPath: target.path) { try FileManager.default.removeItem(at: target) }
                try FileManager.default.moveItem(at: part, to: target)
            } catch { throw NoAnswer(why: "the file could not be kept") }
            return reply
        }
    }

    func swap(code: String, verifier: String, wayBack: String) async throws -> Reply {
        try await token([
            ("grant_type", "authorization_code"), ("code", code), ("code_verifier", verifier), ("redirect_uri", wayBack),
        ])
    }

    private func address(_ path: String) -> String { "\(server)/api/v1\(path)" }

    private func signed(_ question: Question, _ send: @Sendable (Question) async throws -> Reply) async throws -> Reply {
        var repaired: Set<String> = []
        while true {
            let access = try await access()
            var question = question
            question.headers["Authorization"] = "DPoP \(access)"
            question.headers["DPoP"] = try proof(question, access)
            question.headers["X-App-Version"] = version
            let reply = try await answer { try await send(question) }
            guard reply.status == 401 else { return reply }
            let problem = reply.problem
            guard repaired.insert(problem.error).inserted else { throw NoAnswer(why: "refused twice") }
            // Each kind of refusal has one cure, and each cure is tried once.
            switch problem.error {
            case "clock_is_off": try setClock(problem)
            case "sign_in_again": _ = try await renew(access)
            case "bad_proof": break  // a new proof is made for the next try
            default: throw NoAnswer(why: "refused")
            }
        }
    }

    /// Whatever goes wrong on the way is the same for the app: no answer.
    private func answer(_ ask: () async throws -> Reply) async throws -> Reply {
        let reply: Reply
        do { reply = try await ask() } catch let problem as NoAnswer { throw problem } catch {
            throw NoAnswer(why: "no answer came")
        }
        if reply.status == 426 { throw UpdateNeeded() }
        return reply
    }

    private func setClock(_ problem: Problem) throws {
        guard let server = problem.serverTime else { throw NoAnswer(why: "the server did not say its time") }
        try vault.change { $0.clock = server - now() / 1000 }
    }

    private func access() async throws -> String {
        guard let session = vault.session else { throw SignedOut() }
        return session.expiresAt > now() + Self.soon ? session.access : try await renew(session.access)
    }

    /// One renewal at a time. Whoever waited here uses what the first one got.
    private func renew(_ used: String) async throws -> String {
        try await renewing.pass { [self] in
            guard let session = vault.session else { throw SignedOut() }
            if session.access != used { return session.access }
            let answer = try await token([("grant_type", "refresh_token"), ("refresh_token", session.refresh)])
            if answer.ok {
                let fresh = try answer.read(Tokens.self)
                try vault.change { if $0.session?.refresh == session.refresh { $0.session?.take(fresh, now: now()) } }
                return fresh.accessToken
            }
            if answer.problem.error == "invalid_grant" {
                try vault.change { if $0.session?.refresh == session.refresh { $0.session = nil } }
                throw SignedOut()
            }
            throw NoAnswer(why: "no renewal")
        }
    }

    /// The same question can be asked again when its answer got lost: the renewal code stays the same.
    private func token(_ form: [(String, String)]) async throws -> Reply {
        let fields = ([("client_id", Self.client)] + form).map { "\($0.0)=\(Self.escaped($0.1))" }
        var question = Question(
            method: "POST", address: "\(server)/app/token", headers: ["X-App-Version": version],
            content: .form(fields.joined(separator: "&")))
        var lost = 0
        var clockSet = false
        while true {
            question.headers["DPoP"] = try proof(question, nil)
            let reply: Reply
            do { reply = try await answer { try await carrier.ask(question) } } catch let problem as NoAnswer {
                lost += 1
                if lost >= Self.tokenTries { throw problem }
                continue
            }
            if reply.problem.reason != "clock_is_off" || clockSet { return reply }
            try setClock(reply.problem)
            clockSet = true
        }
    }

    private func proof(_ question: Question, _ token: String?) throws -> String {
        let at = now() / 1000 + vault.secrets.value.clock
        let unsigned = try Proof.unsigned(
            key: key.publicKey(), id: Self.random(bytes: 16), method: question.method, url: question.address, at: at,
            token: token)
        return try Proof.signed(unsigned, key.sign(Data(unsigned.utf8)))
    }

    static func random(bytes: Int) -> String {
        var source = SystemRandomNumberGenerator()  // the system's own, made for secrets
        return base64Url(Data((0..<bytes).map { _ in UInt8.random(in: .min ... .max, using: &source) }))
    }

    /// Everything but letters, digits and "-._~" is written as %XX.
    static func escaped(_ text: String) -> String {
        let plain = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        return text.addingPercentEncoding(withAllowedCharacters: plain) ?? ""
    }
}
