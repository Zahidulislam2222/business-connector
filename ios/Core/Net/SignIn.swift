import Foundation

/// Both keys of this phone. They are made new for each sign-in.
protocol DeviceKeys: RequestKey {
    func renew() throws
    func forget() throws
    /// As DER SubjectPublicKeyInfo, or nil when this phone has no passcode.
    func approvalKey() throws -> Data?
}

/// Sign-in in the system browser (RFC 8252) with PKCE. The app never sees the password.
struct SignIn: Sendable {
    enum Result: Sendable, Equatable { case done, refused, tryAgain, noSignal, updateNeeded }

    let server: String
    let wayBack: String
    let deviceName: String
    let vault: Vault
    let keys: any DeviceKeys
    let api: Api
    var now: Clock = systemClock

    /// Makes both keys and returns the address for the browser.
    func begin() throws -> URL {
        try keys.renew()
        let approval = try keys.approvalKey()
        let step = OpenSignIn(
            verifier: Api.random(bytes: 48), state: Api.random(bytes: 16), approves: approval != nil)
        try vault.change { ($0.session, $0.signIn) = (nil, step) }
        var fields = [
            ("client_id", Api.client), ("response_type", "code"), ("redirect_uri", wayBack),
            ("code_challenge", base64Url(sha256(Data(step.verifier.utf8)))), ("code_challenge_method", "S256"),
            ("state", step.state), ("dpop_jkt", Proof.thumbprint(try keys.publicKey())), ("device_name", deviceName),
        ]
        if let approval { fields.append(("approval_key", base64Url(approval))) }
        let query = fields.map { "\($0.0)=\(Api.escaped($0.1))" }.joined(separator: "&")
        guard let address = URL(string: "\(server)/app/authorize?\(query)") else { throw NoAnswer(why: "no address") }
        return address
    }

    /// The browser came back. An answer that does not belong to the open sign-in changes nothing.
    func finish(_ address: URL) async throws -> Result {
        let fields = URLComponents(url: address, resolvingAgainstBaseURL: false)?.queryItems ?? []
        func field(_ name: String) -> String? { fields.first { $0.name == name }?.value }
        guard let step = vault.secrets.value.signIn, field("state") == step.state,
              address.absoluteString.split(separator: "?").first.map(String.init) == wayBack else { return .tryAgain }
        guard let code = field("code") else {
            try vault.change { $0.signIn = nil }
            return field("error") == "access_denied" ? .refused : .tryAgain
        }
        do {
            let answer = try await api.swap(code: code, verifier: step.verifier, wayBack: wayBack)
            guard answer.ok else {
                try vault.change { $0.signIn = nil }
                return .tryAgain
            }
            let tokens = try answer.read(Tokens.self)
            try vault.change { ($0.session, $0.signIn) = (Session(tokens, approves: step.approves, now: now()), nil) }
            return .done
        } catch is UpdateNeeded {
            return .updateNeeded
        } catch is NoAnswer {
            return .noSignal
        }
    }
}
