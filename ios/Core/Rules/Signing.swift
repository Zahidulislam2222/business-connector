import Foundation
#if canImport(CryptoKit)
import CryptoKit
#else
import Crypto
#endif

func base64Url(_ value: Data) -> String {
    value.base64EncodedString().replacingOccurrences(of: "+", with: "-")
        .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
}

func sha256(_ value: Data) -> Data { Data(SHA256.hash(data: value)) }

func hex(_ value: Data) -> String { value.map { ($0 < 16 ? "0" : "") + String($0, radix: 16) }.joined() }

/// Goes through a file in pieces, so that its size does not matter.
func sha256(of file: URL) throws -> Data {
    let handle = try FileHandle(forReadingFrom: file)
    defer { try? handle.close() }
    var digest = SHA256()
    while let piece = try handle.read(upToCount: 256 * 1024), !piece.isEmpty { digest.update(data: piece) }
    return Data(digest.finalize())
}

/// The exact text that the approval key signs.
func approvalText(command: String, target: String, fingerprint: String, key: String) -> String {
    ["business-connector approval v1", command, target, fingerprint, key].joined(separator: "\n")
}

/// The proof of RFC 9449 that a request comes from this device: new for every request.
enum Proof {
    /// `key`: the 64 bytes of a P-256 public key, x then y. The members stand in the order that RFC 7638 asks for.
    static func jwk(_ key: Data) -> String {
        #"{"crv":"P-256","kty":"EC","x":"\#(base64Url(key.prefix(32)))","y":"\#(base64Url(key.suffix(32)))"}"#
    }

    static func thumbprint(_ key: Data) -> String { base64Url(sha256(Data(jwk(key).utf8))) }

    /// What the key signs. `url` is without the query; `token` is nil only for the token address. No part can hold a
    /// sign that JSON would have to write in another way: they are made here or come from the build.
    static func unsigned(key: Data, id: String, method: String, url: String, at: Int, token: String?) -> String {
        let head = #"{"typ":"dpop+jwt","alg":"ES256","jwk":\#(jwk(key))}"#
        let ath = token.map { #","ath":"\#(base64Url(sha256(Data($0.utf8))))""# } ?? ""
        let body = #"{"jti":"\#(id)","htm":"\#(method)","htu":"\#(url)","iat":\#(at)\#(ath)}"#
        return [head, body].map { base64Url(Data($0.utf8)) }.joined(separator: ".")
    }

    /// `signature`: the two plain numbers of ECDSA, 64 bytes, not DER.
    static func signed(_ unsigned: String, _ signature: Data) -> String { unsigned + "." + base64Url(signature) }
}
