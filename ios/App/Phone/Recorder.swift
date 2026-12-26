import AVFoundation
import Foundation
import Observation
import UIKit

/// Records while the app is on the screen. The sound goes to the disk as it is spoken, in a form that stays readable
/// when the app is killed, and becomes an M4A file when the recording ends or at the next start.
@MainActor @Observable
final class Recorder {
    struct Recording: Equatable {
        var note: String
        var seconds = 0
        var level = 0.0
    }

    private(set) var recording: Recording?
    /// Notes whose recording is not part of them yet. False: it did not work, for example on a full phone.
    private(set) var unfinished: [String: Bool] = [:]
    /// A call or another app ended the last recording.
    private(set) var interrupted = false

    @ObservationIgnored private let store: Store
    @ObservationIgnored private let finishing = Gate()
    @ObservationIgnored private var recorder: AVAudioRecorder?
    @ObservationIgnored private var meter: Task<Void, Never>?
    @ObservationIgnored private var watch: Task<Void, Never>?

    nonisolated private static let raw = "aac"
    nonisolated private static let rate = 44_100
    nonisolated private static let bits = 64_000
    nonisolated private static let spareBytes = 200_000
    nonisolated private static let spareSeconds = 2
    /// So much of a recording is lost at most when the battery dies while speaking.
    nonisolated private static let settleSeconds = 5
    nonisolated private static let quietest = -50.0  // decibels that still count as silence

    init(_ store: Store) {
        self.store = store
    }

    nonisolated private static func rawFile(_ note: String, _ store: Store) -> URL {
        store.files.note("\(note).\(raw)")
    }

    /// False when the microphone is taken or does not answer.
    func start(_ note: String, longestSeconds: Int, longestBytes: Int) -> Bool {
        if recorder != nil { return true }
        interrupted = false
        let file = Self.rawFile(note, store)
        if store.files.isHere(file) {
            // The last one is still on its way into the note, and a new one would be written over it.
            finishSoon(note)
            return true
        }
        let sound = AVAudioSession.sharedInstance()
        do {
            try sound.setCategory(.record, mode: .default)
            try sound.setActive(true)
            let new = try AVAudioRecorder(url: file, settings: [
                AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: Self.rate, AVNumberOfChannelsKey: 1,
                AVEncoderBitRateKey: Self.bits,
            ])
            new.isMeteringEnabled = true
            guard new.record() else {
                quiet()
                store.files.remove(file)
                return false
            }
            recorder = new
        } catch {
            quiet()
            store.files.remove(file)
            return false
        }
        recording = Recording(note: note)
        UIApplication.shared.isIdleTimerDisabled = true  // a locked phone would end the recording
        watchForCalls()
        meter = Task { await measure(file, longestSeconds - Self.spareSeconds, longestBytes - Self.spareBytes) }
        return true
    }

    private func watchForCalls() {
        watch = Task { [weak self] in
            for await about in NotificationCenter.default.notifications(named: AVAudioSession.interruptionNotification)
                .map({ $0.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt }) {
                guard about == AVAudioSession.InterruptionType.began.rawValue else { continue }
                self?.interrupted = true
                self?.stop()
                return
            }
        }
    }

    private func measure(_ file: URL, _ longestSeconds: Int, _ longestBytes: Int) async {
        var settled = 0
        while !Task.isCancelled, let recorder {
            try? await Task.sleep(for: .milliseconds(100))
            guard !Task.isCancelled else { return }
            guard recorder.isRecording else {
                interrupted = true  // something took the microphone, and its message may come later
                return stop()
            }
            recorder.updateMeters()
            let seconds = Int(recorder.currentTime)
            let level = max(0, 1 - Double(recorder.averagePower(forChannel: 0)) / Self.quietest)
            recording?.seconds = seconds
            recording?.level = min(1, level)
            if seconds >= longestSeconds { return stop() }
            guard seconds >= settled + Self.settleSeconds else { continue }
            settled = seconds
            let size = await Task.detached { () -> Int in
                try? Files.settle(file)
                return (try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            }.value
            if size >= longestBytes { return stop() }
        }
    }

    func stop() {
        guard let old = recorder, let note = recording?.note else { return }
        recorder = nil
        meter?.cancel()
        watch?.cancel()
        old.stop()
        quiet()
        UIApplication.shared.isIdleTimerDisabled = false
        recording = nil
        finishSoon(note)
    }

    private func quiet() {
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    private func finishSoon(_ note: String) {
        unfinished[note] = true
        Task { await finish(note) }
    }

    /// Waits until a recording that just stopped is part of its note. False: it is kept, but not in the note yet.
    @discardableResult
    func finish(_ note: String) async -> Bool {
        if recording?.note == note { return false }
        let done = await finishing.pass { [store] in await Self.putIntoNote(note, store) }
        unfinished[note] = done ? nil : false
        return done
    }

    /// Everything that is still on its way, before the app is put to sleep.
    func finishAll() async {
        for note in unfinished.keys { await finish(note) }
    }

    nonisolated private static func putIntoNote(_ note: String, _ store: Store) async -> Bool {
        let raw = rawFile(note, store)
        guard store.files.isHere(raw) else { return true }
        let id = newId()
        let target = store.files.note("\(id).m4a")
        do {
            if try await toM4a(raw, target) {
                try Files.settle(target)
                let size = try target.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                let file = FileRow(
                    id: id, kind: "voice", name: target.lastPathComponent, sha256: hex(try sha256(of: target)),
                    size: size)
                _ = try await store.addFile(file, to: note) { $0.voiceId = id }
            }
            store.files.remove(raw)
            return true
        } catch {
            store.files.remove(target)
            return false
        }
    }

    /// After a start: recordings that ended with the app.
    func recover() async {
        let all = (try? FileManager.default.contentsOfDirectory(at: store.files.notes, includingPropertiesForKeys: nil))
        let notes = (all ?? []).filter { $0.pathExtension == Self.raw }.map { $0.deletingPathExtension().lastPathComponent }
        for note in notes where recording?.note != note { unfinished[note] = true }
        for note in notes { await finish(note) }
    }

    struct NotMade: Error {}

    /// The same sound in the M4A box that the server takes. False when there is no sound in the file.
    nonisolated static func toM4a(_ raw: URL, _ target: URL) async throws -> Bool {
        // The app may have been killed in the middle of the last frame.
        guard let sound = Adts(try Data(contentsOf: raw, options: .mappedIfSafe)), let end = sound.frames.last?.upperBound
        else { return false }
        let handle = try FileHandle(forWritingTo: raw)
        try handle.truncate(atOffset: UInt64(end))
        try handle.close()
        let asset = AVURLAsset(url: raw, options: [AVURLAssetPreferPreciseDurationAndTimingKey: true])
        guard let export = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetPassthrough) else {
            throw NotMade()
        }
        export.outputURL = target
        export.outputFileType = .m4a
        await export.export()
        guard export.status == .completed else { throw NotMade() }
        return true
    }
}

/// Plays one recording.
@MainActor @Observable
final class Player: NSObject, AVAudioPlayerDelegate {
    private(set) var plays = false
    @ObservationIgnored private var player: AVAudioPlayer?

    func start(_ file: URL) {
        let sound = AVAudioSession.sharedInstance()
        try? sound.setCategory(.playback)
        try? sound.setActive(true)
        player = try? AVAudioPlayer(contentsOf: file)
        player?.delegate = self
        plays = player?.play() ?? false
        if !plays { stop() }
    }

    func stop() {
        guard let old = player else { return }  // the sound may belong to a recording
        old.stop()
        player = nil
        plays = false
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully: Bool) {
        Task { @MainActor in stop() }
    }
}
