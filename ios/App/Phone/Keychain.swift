import Foundation
import Security

/// Small secrets of this app. They stay on this phone and in no backup, and open after the first unlock.
struct Keychain: Sendable {
    struct Problem: Error { var status: OSStatus }

    static let ours = Keychain(service: "com.mehzsolution.businessconnector")

    let service: String

    private func place(_ name: String?) -> [CFString: Any] {
        var query: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: service]
        if let name { query[kSecAttrAccount] = name }
        return query
    }

    func read(_ name: String) throws -> Data? {
        var query = place(name)
        query[kSecReturnData] = true
        var found: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &found)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw Problem(status: status) }
        return found as? Data
    }

    func write(_ name: String, _ content: Data) throws {
        let value: [CFString: Any] = [
            kSecValueData: content, kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        var status = SecItemUpdate(place(name) as CFDictionary, value as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(place(name).merging(value) { $1 } as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw Problem(status: status) }
    }

    /// Without a name: everything.
    func remove(_ name: String? = nil) throws {
        let status = SecItemDelete(place(name) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw Problem(status: status) }
    }
}

/// The tokens of the sign-in.
struct KeychainSecrets: SecretsFile {
    private static let name = "secrets"
    let keychain: Keychain

    func read() -> Secrets {
        guard let content = try? keychain.read(Self.name) else { return Secrets() }
        return (try? JSONDecoder().decode(Secrets.self, from: content)) ?? Secrets()
    }

    func write(_ secrets: Secrets) throws { try keychain.write(Self.name, JSONEncoder().encode(secrets)) }
}
