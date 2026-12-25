import CoreGraphics
import Foundation
import ImageIO
import Observation
import UniformTypeIdentifiers

/// Makes a photo smaller and turns it upright. Only the picture itself is written again, so the place, the time and
/// everything else that a camera adds are gone before the photo is saved here.
@MainActor @Observable
final class Photos {
    /// How many choices of photos are still being made smaller.
    private(set) var busy = 0
    @ObservationIgnored private let store: Store
    @ObservationIgnored private var waiting: [CheckedContinuation<Void, Never>] = []

    /// The most for one photo until the server said its own limit once.
    nonisolated static let usualBytes = 4_000_000
    nonisolated private static let longestSide = 2_000
    nonisolated private static let qualities = [0.85, 0.70, 0.55, 0.40]

    init(_ store: Store) {
        self.store = store
    }

    /// Counted from the moment of the tap, so that a note never closes before its photos are part of it.
    func begin(_ work: @escaping @MainActor () async -> Void) {
        busy += 1
        Task {
            await work()
            busy -= 1
            guard busy == 0 else { return }
            waiting.forEach { $0.resume() }
            waiting = []
        }
    }

    func finish() async {
        if busy > 0 { await withCheckedContinuation { waiting.append($0) } }
    }

    enum Outcome { case added, broken, tooMany, notSaved, noNote }

    struct TooMany: Error {}

    /// What could not be written, for another try. Only as long as the app runs: a full phone keeps nothing.
    private(set) var unsaved: [String: [Data]] = [:]

    struct Refused: Equatable {
        var times = 0
        var tooMany = false
    }

    /// For each note, the photos that could not be read or were too many. A note that is just being saved stays open
    /// for them.
    private(set) var refused: [String: Refused] = [:]

    func cannotRead(_ note: String, tooMany: Bool = false) {
        refused[note] = Refused(times: (refused[note]?.times ?? 0) + 1, tooMany: tooMany)
    }

    func takeUnsaved(_ note: String) -> [Data] { unsaved.removeValue(forKey: note) ?? [] }

    func add(_ picture: Data, to note: String, largest: Int, most: Int) async -> Outcome {
        let done = await write(picture, note, largest, most)
        if done == .notSaved { unsaved[note, default: []].append(picture) }
        if done == .broken || done == .tooMany { cannotRead(note, tooMany: done == .tooMany) }
        return done
    }

    private func write(_ picture: Data, _ note: String, _ largest: Int, _ most: Int) async -> Outcome {
        let store = store
        return await Task.detached {
            guard let content = Self.smaller(picture, largest: largest) else { return .broken }
            let id = newId()
            let target = store.files.note("\(id).jpg")
            do {
                try store.files.write(content, to: target)
                let file = FileRow(
                    id: id, kind: "photo", name: target.lastPathComponent, sha256: hex(sha256(content)),
                    size: content.count)
                let added = try await store.addFile(file, to: note) {
                    // Counted here, because several choices can be on their way at once.
                    guard $0.photoIds.count < most else { throw TooMany() }
                    $0.photoIds.append(id)
                }
                return added ? .added : .noNote
            } catch {
                store.files.remove(target)
                return error is TooMany ? .tooMany : .notSaved
            }
        }.value
    }

    nonisolated static func smaller(_ picture: Data, largest: Int) -> Data? {
        guard let source = CGImageSourceCreateWithData(picture as CFData, nil),
              let small = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                  kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                  kCGImageSourceThumbnailMaxPixelSize: longestSide,
              ] as CFDictionary),
              let plain = plain(small) else { return nil }
        var last: Data?
        for quality in qualities {
            last = jpeg(plain, quality)
            if let last, last.count <= largest { return last }
        }
        return last
    }

    /// Eight bits a color on white, as every JPEG reader understands it.
    nonisolated private static func plain(_ picture: CGImage) -> CGImage? {
        guard let colors = CGColorSpace(name: CGColorSpace.sRGB),
              let ground = CGContext(
                  data: nil, width: picture.width, height: picture.height, bitsPerComponent: 8, bytesPerRow: 0,
                  space: colors, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
        let whole = CGRect(x: 0, y: 0, width: picture.width, height: picture.height)
        ground.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        ground.fill(whole)
        ground.draw(picture, in: whole)
        return ground.makeImage()
    }

    nonisolated private static func jpeg(_ picture: CGImage, _ quality: Double) -> Data? {
        let out = NSMutableData()
        guard let target = CGImageDestinationCreateWithData(out, UTType.jpeg.identifier as CFString, 1, nil) else {
            return nil
        }
        CGImageDestinationAddImage(target, picture, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
        return CGImageDestinationFinalize(target) ? out as Data : nil
    }
}
