import CryptoKit
import Foundation
import LocalAuthentication

enum Approved: Sendable {
    case yes(Approval)
    case cancelled
    /// This phone cannot approve: it had no passcode at the sign-in, or the passcode was removed since.
    case noKey
}

/// Asks for the unlock and signs exactly one thing that was on the screen.
protocol Approver: Sendable {
    /// `words` say in the question of the iPhone what is approved.
    func approve(_ words: String, _ command: String, _ target: String, _ fingerprint: String) async -> Approved
    var hasLock: Bool { get }
}

#if targetEnvironment(simulator)

/// Only in builds for the simulator, which has no Secure Enclave and no passcode: ordinary keys, and an unlock that
/// always says what the start of the app asked for. None of this is in a build for a phone.
struct PhoneKeys: DeviceKeys, Approver {
    static let unlockWord = "simulated-unlock"
    let keychain: Keychain

    private var unlock: String { UserDefaults.standard.string(forKey: Self.unlockWord) ?? "yes" }

    var hasLock: Bool { unlock != "none" }

    private func key(_ name: String) throws -> P256.Signing.PrivateKey? {
        try keychain.read(name).map { try P256.Signing.PrivateKey(rawRepresentation: $0) }
    }

    func renew() throws {
        try forget()
        try keychain.write(KeyName.request, P256.Signing.PrivateKey().rawRepresentation)
        if hasLock { try keychain.write(KeyName.approval, P256.Signing.PrivateKey().rawRepresentation) }
    }

    func forget() throws { try KeyName.all.forEach(keychain.remove) }

    func publicKey() throws -> Data {
        guard let key = try key(KeyName.request) else { throw KeyName.Missing() }
        return key.publicKey.rawRepresentation
    }

    func sign(_ text: Data) throws -> Data {
        guard let key = try key(KeyName.request) else { throw KeyName.Missing() }
        return try key.signature(for: text).rawRepresentation
    }

    func approvalKey() throws -> Data? { try key(KeyName.approval)?.publicKey.derRepresentation }

    func approve(_ words: String, _ command: String, _ target: String, _ fingerprint: String) async -> Approved {
        guard hasLock, let own = try? key(KeyName.approval) else { return .noKey }
        guard unlock == "yes" else { return .cancelled }
        let id = newId()
        let text = Data(approvalText(command: command, target: target, fingerprint: fingerprint, key: id).utf8)
        guard let signature = try? own.signature(for: text) else { return .noKey }
        return .yes(Approval(fingerprint: fingerprint, key: id, signature: base64Url(signature.derRepresentation)))
    }
}

#else

/// Both keys of this phone live in the Secure Enclave and cannot leave it. The keychain holds only their sealed form.
struct PhoneKeys: DeviceKeys, Approver {
    let keychain: Keychain

    var hasLock: Bool { LAContext().canEvaluatePolicy(.deviceOwnerAuthentication, error: nil) }

    /// Usable without a question, so that work can be sent.
    private static func quiet() throws -> SecAccessControl {
        try access(kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly, .privateKeyUsage)
    }

    /// Face ID, Touch ID or the passcode, each time. The key is gone when the passcode is taken off the phone.
    private static func unlocked() throws -> SecAccessControl {
        try access(kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly, [.privateKeyUsage, .userPresence])
    }

    private static func access(_ when: CFString, _ flags: SecAccessControlCreateFlags) throws -> SecAccessControl {
        guard let access = SecAccessControlCreateWithFlags(nil, when, flags, nil) else { throw KeyName.Missing() }
        return access
    }

    func renew() throws {
        try forget()
        let request = try SecureEnclave.P256.Signing.PrivateKey(accessControl: Self.quiet())
        try keychain.write(KeyName.request, request.dataRepresentation)
        if hasLock {
            let approval = try SecureEnclave.P256.Signing.PrivateKey(accessControl: Self.unlocked())
            try keychain.write(KeyName.approval, approval.dataRepresentation)
        }
    }

    func forget() throws { try KeyName.all.forEach(keychain.remove) }

    private func request() throws -> SecureEnclave.P256.Signing.PrivateKey {
        guard let sealed = try keychain.read(KeyName.request) else { throw KeyName.Missing() }
        return try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: sealed)
    }

    func publicKey() throws -> Data { try request().publicKey.rawRepresentation }

    func sign(_ text: Data) throws -> Data { try request().signature(for: text).rawRepresentation }

    func approvalKey() throws -> Data? {
        guard let sealed = try keychain.read(KeyName.approval) else { return nil }
        return try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: sealed).publicKey.derRepresentation
    }

    @MainActor
    func approve(_ words: String, _ command: String, _ target: String, _ fingerprint: String) async -> Approved {
        guard let sealed = try? keychain.read(KeyName.approval) else { return .noKey }
        let context = LAContext()  // a new one, so that every approval asks again
        do {
            let access = try Self.unlocked()
            guard try await context.evaluateAccessControl(access, operation: .useKeySign, localizedReason: words)
            else { return .cancelled }
            let key = try SecureEnclave.P256.Signing.PrivateKey(
                dataRepresentation: sealed, authenticationContext: context)
            let id = newId()  // one for this tap; every repeat of the request carries the same one
            let text = Data(approvalText(command: command, target: target, fingerprint: fingerprint, key: id).utf8)
            let signature = try key.signature(for: text).derRepresentation
            return .yes(Approval(fingerprint: fingerprint, key: id, signature: base64Url(signature)))
        } catch let problem as LAError {
            return problem.code == .passcodeNotSet ? .noKey : .cancelled
        } catch {
            return .noKey
        }
    }
}

#endif

enum KeyName {
    struct Missing: Error {}

    static let request = "request-key"
    static let approval = "approval-key"
    static let all = [request, approval]
}
