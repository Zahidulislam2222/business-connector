struct Session: Codable, Equatable, Sendable {
    var access: String
    var refresh: String
    var expiresAt: Int
    var deviceId: String
    var approves: Bool
    /// The business behind this sign-in was compared with the copy on this phone. Until then nothing is sent.
    var checked = false

    init(_ tokens: Tokens, approves: Bool, now: Int) {
        (access, refresh, expiresAt, deviceId) = ("", "", 0, "")
        self.approves = approves
        take(tokens, now: now)
    }

    mutating func take(_ tokens: Tokens, now: Int) {
        access = tokens.accessToken
        refresh = tokens.refreshToken
        expiresAt = now + tokens.expiresIn * 1000
        deviceId = tokens.deviceId
    }
}

/// A sign-in that is open in the browser.
struct OpenSignIn: Codable, Equatable, Sendable {
    var verifier: String
    var state: String
    var approves: Bool
}

struct Secrets: Codable, Equatable, Sendable {
    var session: Session?
    var signIn: OpenSignIn?
    /// Seconds to add to this phone's clock to get the server's.
    var clock = 0
}

protocol SecretsFile: Sendable {
    func read() -> Secrets
    func write(_ secrets: Secrets) throws
}

final class Vault: Sendable {
    let secrets: Current<Secrets>
    private let file: any SecretsFile

    init(_ file: any SecretsFile) {
        self.file = file
        secrets = Current(file.read())
    }

    var session: Session? { secrets.value.session }

    func change(_ how: (inout Secrets) -> Void) throws { try secrets.change(first: file.write, how) }
}
