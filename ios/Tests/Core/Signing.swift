import Foundation
import Testing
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

struct SigningTests {
    private func plain(_ text: Substring) throws -> Data {
        var padded = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        while padded.count % 4 != 0 { padded += "=" }
        return try #require(Data(base64Encoded: padded))
    }

    private func part(_ text: Substring) throws -> [String: Any] {
        try #require(JSONSerialization.jsonObject(with: plain(text)) as? [String: Any])
    }

    @Test func `the thumbprint of the standard's own kind of key`() throws {
        // RFC 9449 names this key and its thumbprint in its examples.
        let key = try plain("l8tFrhx-34tV3hRICRDY9zCkDlpBhF42UQUfWVAWBFs") + plain("9VE4jf_Ok_o64zbTTlcuNJajHmt6v9TDVrU0CdvGRDA")
        #expect(Proof.thumbprint(key) == "0ZcOCORZNYy-DWpqq30jZyJGHTN0d2HglBV3uiguA4I")
    }

    @Test func `a proof says what it is for and carries a raw signature`() throws {
        let pair = P256.Signing.PrivateKey()
        let unsigned = Proof.unsigned(
            key: pair.publicKey.rawRepresentation, id: "a", method: "PUT", url: "https://x.test/api/v1/me",
            at: 1_800_000_000, token: "token")
        let proof = try Proof.signed(unsigned, pair.signature(for: Data(unsigned.utf8)).rawRepresentation)
        let parts = proof.split(separator: ".")
        let signature = try P256.Signing.ECDSASignature(rawRepresentation: plain(parts[2]))
        #expect(pair.publicKey.isValidSignature(signature, for: Data("\(parts[0]).\(parts[1])".utf8)))
        let (head, body) = try (part(parts[0]), part(parts[1]))
        #expect(head["typ"] as? String == "dpop+jwt")
        #expect(head["alg"] as? String == "ES256")
        #expect((head["jwk"] as? [String: String])?["crv"] == "P-256")
        #expect(body["htu"] as? String == "https://x.test/api/v1/me")
        #expect(body["ath"] as? String == base64Url(sha256(Data("token".utf8))))
        #expect(body["iat"] as? Int == 1_800_000_000)
    }

    @Test func `the token address gets a proof without a token hash`() throws {
        let text = Proof.unsigned(
            key: Data(count: 64), id: "a", method: "POST", url: "https://x.test/app/token", at: 1, token: nil)
        #expect(try part(text.split(separator: ".")[1])["ath"] == nil)
    }

    @Test func `a file is read in pieces and gives the same sum`() throws {
        let place = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        let content = Data((0..<700_000).map { UInt8(truncatingIfNeeded: $0) })
        try content.write(to: place)
        defer { try? FileManager.default.removeItem(at: place) }
        #expect(try sha256(of: place) == sha256(content))
        #expect(hex(sha256(Data("abc".utf8))) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
    }
}
