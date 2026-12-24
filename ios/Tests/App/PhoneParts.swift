import AVFoundation
import CryptoKit
import Foundation
import ImageIO
import Testing
import UniformTypeIdentifiers
@testable import BusinessConnector

/// What only works on an iPhone or its simulator.
@Suite(.serialized) struct SecretTests {
    let keychain = Keychain(service: "test.\(UUID().uuidString)")

    @Test func `the tokens come back after a new start and are gone after the removal`() throws {
        defer { try? keychain.remove() }
        let file = KeychainSecrets(keychain: keychain)
        #expect(file.read() == Secrets())
        let tokens = Tokens(accessToken: "a", refreshToken: "r", expiresIn: 60, deviceId: "d")
        let secrets = Secrets(session: Session(tokens, approves: true, now: 0), clock: 3)
        try file.write(secrets)
        try file.write(changed(secrets) { $0.clock = 4 })
        #expect(KeychainSecrets(keychain: keychain).read().clock == 4)
        #expect(KeychainSecrets(keychain: keychain).read().session?.refresh == "r")
        try keychain.remove()
        #expect(file.read() == Secrets())
    }

    @Test func `both keys sign what the server can check`() async throws {
        defer { try? keychain.remove() }
        let keys = PhoneKeys(keychain: keychain)
        #expect(throws: (any Error).self) { try keys.publicKey() }
        try keys.renew()
        let text = Data("words".utf8)
        let request = try P256.Signing.PublicKey(rawRepresentation: keys.publicKey())
        #expect(try request.isValidSignature(.init(rawRepresentation: keys.sign(text)), for: text))

        let approval = try P256.Signing.PublicKey(derRepresentation: #require(try keys.approvalKey()))
        guard case .yes(let answer) = await keys.approve("You issue this", "issue", "doc", "print") else {
            Issue.record("not approved")
            return
        }
        let signed = approvalText(command: "issue", target: "doc", fingerprint: "print", key: answer.key)
        let plain = answer.signature.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        let der = try #require(Data(base64Encoded: plain + String(repeating: "=", count: (4 - plain.count % 4) % 4)))
        #expect(try approval.isValidSignature(.init(derRepresentation: der), for: Data(signed.utf8)))

        let before = try keys.publicKey()
        try keys.renew()
        #expect(try keys.publicKey() != before)
        try keys.forget()
        guard case .noKey = await keys.approve("", "issue", "doc", "print") else {
            Issue.record("a key was left")
            return
        }
    }
}

struct FileTests {
    @Test func `no backup takes the work on this phone`() throws {
        let root = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let files = try Files(root: root.appending(path: "work"), caches: root)
        #expect(try files.root.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup == true)
    }

    @Test func `a copy for others has the number as its name and nothing that leads elsewhere`() throws {
        let root = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let files = try Files(root: root.appending(path: "work"), caches: root)
        try files.write(Data("pdf".utf8), to: files.paper("a"))
        let copy = try #require(files.named(files.paper("a"), "../Q/1"))
        #expect(copy.deletingLastPathComponent().path == files.shared.path)
        #expect(copy.lastPathComponent == "..-Q-1.pdf")
        #expect(files.named(files.paper("a"), "../Q/1") == copy)
    }
}

@MainActor struct PhotoTests {
    /// A picture as a camera makes it: lying on its side, with a place in it.
    private func camera(_ width: Int, _ height: Int) throws -> Data {
        let ground = try #require(CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue))
        for at in 0..<40 {
            ground.setFillColor(CGColor(red: Double(at % 7) / 7, green: Double(at % 5) / 5, blue: 0.5, alpha: 1))
            ground.fill(CGRect(x: at * width / 40, y: 0, width: width / 40 + 1, height: height))
        }
        let out = NSMutableData()
        let target = try #require(CGImageDestinationCreateWithData(out, UTType.jpeg.identifier as CFString, 1, nil))
        CGImageDestinationAddImage(target, try #require(ground.makeImage()), [
            kCGImagePropertyOrientation: 6,
            kCGImagePropertyGPSDictionary: [
                kCGImagePropertyGPSLatitude: 53.8, kCGImagePropertyGPSLatitudeRef: "N",
                kCGImagePropertyGPSLongitude: 1.5, kCGImagePropertyGPSLongitudeRef: "W",
            ],
        ] as CFDictionary)
        #expect(CGImageDestinationFinalize(target))
        return out as Data
    }

    private func about(_ picture: Data) throws -> [CFString: Any] {
        let source = try #require(CGImageSourceCreateWithData(picture as CFData, nil))
        return try #require(CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any])
    }

    @Test func `a photo gets smaller, upright and loses its place`() throws {
        let taken = try camera(3000, 2000)
        #expect(try about(taken)[kCGImagePropertyGPSDictionary] != nil)
        let small = try #require(Photos.smaller(taken, largest: Photos.usualBytes))
        let after = try about(small)
        #expect(after[kCGImagePropertyGPSDictionary] == nil)
        #expect(after[kCGImagePropertyPixelWidth] as? Int == 1333)
        #expect(after[kCGImagePropertyPixelHeight] as? Int == 2000)
        #expect((after[kCGImagePropertyOrientation] as? Int ?? 1) == 1)
        let tight = try #require(Photos.smaller(taken, largest: 1))
        #expect(tight.count < small.count, "the lowest quality is used when it must be small")
        #expect(Photos.smaller(Data("no picture".utf8), largest: 1) == nil)
    }
}

@MainActor struct RecordingTests {
    /// Sound in the form in which the recorder writes it.
    private func adts(seconds: Double, to file: URL) throws {
        let settings: [String: Any] = [
            AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 44_100, AVNumberOfChannelsKey: 1,
            AVEncoderBitRateKey: 64_000,
        ]
        let out = try AVAudioFile(forWriting: file, settings: settings)
        let count = AVAudioFrameCount(44_100 * seconds)
        let sound = try #require(AVAudioPCMBuffer(pcmFormat: out.processingFormat, frameCapacity: count))
        sound.frameLength = count
        let samples = try #require(sound.floatChannelData)[0]
        for at in 0..<Int(count) { samples[at] = Float(sin(Double(at) * 440 * 2 * .pi / 44_100)) * 0.4 }
        try out.write(from: sound)
    }

    @Test func `a recording that broke off in the middle still becomes a voice note`() async throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let raw = folder.appending(path: "voice.aac")
        try adts(seconds: 4, to: raw)
        let whole = try Data(contentsOf: raw)
        #expect(Adts(whole) != nil, "the recorder's form is the one this app can repair")
        try whole.dropLast(150).write(to: raw)

        let target = folder.appending(path: "voice.m4a")
        #expect(try await Recorder.toM4a(raw, target))
        let made = try Data(contentsOf: target)
        #expect(made.dropFirst(4).prefix(4) == Data("ftyp".utf8))
        let length = try await AVURLAsset(url: target).load(.duration).seconds
        #expect(abs(length - 4) < 0.2)
    }

    @Test func `a file without sound is no recording`() async throws {
        let raw = FileManager.default.temporaryDirectory.appending(path: "\(UUID().uuidString).aac")
        defer { try? FileManager.default.removeItem(at: raw) }
        try Data().write(to: raw)
        #expect(try await !Recorder.toM4a(raw, raw.appendingPathExtension("m4a")))
    }
}

@MainActor struct MorningTests {
    @Test func `the coming mornings say how many, and never who or how much`() throws {
        let today = try #require(Day("2026-12-24"))
        let profile = changed(Profile(id: "b")) { ($0.remindQuoteDays, $0.remindInvoiceDays) = (3, 2) }
        let quote = changed(Document(id: "q", state: States.issued)) {
            ($0.issuedOn, $0.dueOn, $0.customer) = ("2026-12-24", "2027-01-23", CustomerWords(name: "Anna Cole"))
        }
        let invoice = changed(Document(id: "i", kind: Kinds.invoice, state: States.issued)) {
            ($0.issuedOn, $0.dueOn) = ("2026-12-20", "2026-12-24")
        }
        let days = Reminding.plan([quote, invoice], profile, today: today, hour: 8)
        #expect(days["2026-12-25"] == nil)
        #expect(days["2026-12-26"] == "1 late invoice")
        #expect(days["2026-12-27"] == "1 late invoice. 1 quote without an answer")
        #expect(!days.values.contains { $0.contains("Anna") || $0.contains("£") })
        let later = Reminding.plan([invoice], profile, today: today.plus(5), hour: 10)
        #expect(later["2026-12-29"] == nil, "this morning is over")
        #expect(later["2026-12-30"] != nil)
        #expect(Reminding.plan([quote, invoice], Profile(id: "b"), today: today, hour: 8).isEmpty)
    }
}

@MainActor struct WayTests {
    @Test func `an issued draft leaves only its paper on the way back`() {
        let go = Go()
        go.to(.draft("a"))
        go.to(.issue("a"))
        go.to(.issue("a"))
        #expect(go.paths[.jobs] == [.draft("a"), .issue("a")])
        go.isIssued("a")
        #expect(go.paths[.jobs] == [.paper("a")])
        go.isIssued("b")
        #expect(go.paths[.jobs] == [.paper("a")])
    }

    @Test func `days, moments and codes are said in words`() {
        #expect(Say.day("2026-12-04") == "4 December 2026")
        #expect(Say.trouble("in_use") == Words.troubleInUse)
        #expect(Say.trouble("new_code", "The server's own words") == "The server says: The server's own words")
        #expect(Say.ai("odd") == Words.aiFailed)
        #expect(Say.moment("no moment") == "no moment")
    }

    @Test func `the addresses of this build are complete`() {
        #expect(URL(string: Build.this.server)?.host() != nil)
        #expect(Build.this.number > 0)
        #expect(!Build.this.wayBack.isEmpty)
    }
}
