import AVFoundation
import PhotosUI
import SwiftUI
import UIKit

/// What is allowed for one note until the server said its own limits once.
private enum Usual {
    static let voiceSeconds = 300
    static let voiceBytes = 8_000_000
    static let photos = 6
    static let noteLongest = 8000
}

struct NoteScreen: View {
    let id: String
    let speak: Bool
    let photo: Bool
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(\.dismiss) private var dismiss
    @State private var text: String?
    @State private var wantsDraft = true
    @State private var saving = false
    @State private var removing = false
    @State private var done = false
    @State private var photoMissing = false

    var body: some View {
        if let note = shelf.notes?.first(where: { $0.id == id }) {
            page(note).onAppear { if text == nil { text = note.text } }
        } else {
            Page(Words.newNote) { if !done { Soft(Words.gone) } }
        }
    }

    private func page(_ note: UnsavedNote) -> some View {
        let aiOn = shelf.profile?.aiOn == true
        let words = Binding { text ?? note.text } set: { text = $0 }
        let recording = services.recorder.recording
        let something = !words.wrappedValue.isBlank || !note.fileIds.isEmpty || recording != nil
        return Page(Words.newNote) {
            Voice(note: note, speak: speak)
            Field(Words.noteText, words, longest: Usual.noteLongest, lines: 4)
            NotePhotos(note: note, first: photo)
            CustomerChoice(id: note.customerId) { chosen in change { $0.customerId = chosen } }
            Soft(Words.noteKeptHere)
        } bottom: {
            if aiOn { Tick(Words.noteWantsDraft, $wantsDraft) }
            MainButton(Words.saveNote, busy: saving) { save(aiOn && wantsDraft) }.disabled(!something)
        }
        .toolbar {
            BandItem(Words.delete) { removing = true }
        }
        // Every letter is on the disk before the next one.
        .onChange(of: text) { old, new in if old != nil, let new { change { $0.text = new } } }
        .onDisappear(perform: leave)
        .question(Words.noteDeleteTitle, Words.noteDeleteText, yes: Words.delete, asked: $removing, action: remove)
        // The words beside the photos may be off the screen.
        .alert(Words.notSavedTitle, isPresented: $photoMissing) {
            Button(Words.understood, role: .cancel) {}
        } message: {
            Text(services.photos.refused[id]?.tooMany == true
                ? Words.photoTooMany(shelf.small?.config?.photosPerNote ?? Usual.photos) : Words.photoBroken)
        }
    }

    private func change(_ how: @escaping @Sendable (inout UnsavedNote) -> Void) {
        services.act { try await services.store.changeNote(id, how) }
    }

    private func save(_ draft: Bool) {
        saving = true
        services.recorder.stop()
        let (words, refused) = (text, services.photos.refused[id])
        services.act {
            defer { saving = false }
            await services.photos.finish()
            // A photo or a recording that could not be put into the note stays on the screen, and so does the note.
            guard await services.recorder.finish(id) else { return }
            if services.photos.refused[id] != refused { return photoMissing = true }
            if services.photos.unsaved[id] != nil { return services.notSaved = true }
            if let words { try await services.store.changeNote(id) { $0.text = words } }
            done = true
            do { try await services.store.saveNote(id, wantsDraft: draft) } catch {
                done = false
                throw error
            }
            dismiss()
        }
    }

    private func remove() {
        done = true
        services.recorder.stop()
        services.act({
            await services.photos.finish()
            _ = await services.recorder.finish(id)
            try await services.store.dropNote(id)
        }) { dismiss() }
    }

    /// Going back keeps the note, unless there is nothing in it.
    private func leave() {
        // The camera covers this screen, but does not end it.
        guard !done, !services.go.paths.values.contains(where: { $0.contains { $0.isNote(id) } }) else { return }
        services.recorder.stop()
        let words = text
        services.act {
            if let words { try await services.store.changeNote(id) { $0.text = words } }
            await services.photos.finish()
            guard await services.recorder.finish(id), services.photos.unsaved[id] == nil else { return }
            if try await services.store.note(id)?.isEmpty == true { try await services.store.dropNote(id) }
        }
    }
}

extension Place {
    fileprivate func isNote(_ id: String) -> Bool { if case .note(id, _, _) = self { true } else { false } }
}

private struct Voice: View {
    let note: UnsavedNote
    let speak: Bool
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var permission = AVAudioApplication.shared.recordPermission
    @State private var begun = false
    @State private var broken = false
    @State private var again = false
    @State private var player = Player()

    private var longest: Int { shelf.small?.config?.voiceMaxSeconds ?? Usual.voiceSeconds }

    var body: some View {
        Group {
            if let recording = services.recorder.recording, recording.note == note.id {
                running(recording)
            } else if let working = services.recorder.unfinished[note.id] {
                Block {
                    if working { Soft(Words.recordingSaving) } else {
                        StateWords(Words.recordingWaits, .bad)
                        SideButton(Words.tryAgain) { Task { await services.recorder.finish(note.id) } }
                    }
                }
            } else {
                rest
            }
        }
        .onAppear {
            if speak, !begun, permission == .granted, note.voiceId == nil { start() }
            begun = true
        }
        .onDisappear { player.stop() }
        .question(Words.recordAgain, Words.recordAgainText, yes: Words.recordAgain, asked: $again, action: replace)
    }

    private func running(_ recording: Recorder.Recording) -> some View {
        Block(edge: Tone.bad.color) {
            StateWords(Words.recording, .bad)
            Text(Words.recordingTime(Say.clock(recording.seconds), Say.clock(longest)))
                .font(.bigTitle).monospacedDigit()
            ProgressView(value: recording.level).tint(Tint.brand).accessibilityLabel(Words.recordingLevel)
            MainButton(Words.stop, icon: "stop.fill") { services.recorder.stop() }
        }
    }

    private var rest: some View {
        Block {
            if let voice = note.voiceId {
                StateMark(Words.recorded, .good)
                Buttons {
                    if player.plays { SideButton(Words.stop, icon: "stop.fill", action: player.stop) } else {
                        SideButton(Words.listen, icon: "play.fill") {
                            player.start(services.store.files.note("\(voice).m4a"))
                        }
                    }
                    SideButton(Words.recordAgain) {
                        player.stop()
                        again = true
                    }
                }
            } else if permission == .granted {
                SideButton(Words.speakANote, icon: "mic", action: start)
            } else {
                Text(Words.microphoneWhy)
                if permission == .denied {
                    StateWords(Words.microphoneRefused, .wait)
                    SideButton(Words.openSettings, action: services.openPhoneSettings)
                } else {
                    SideButton(Words.microphoneAllow, icon: "mic") {
                        Task {
                            let yes = await AVAudioApplication.requestRecordPermission()
                            permission = yes ? .granted : .denied
                            if yes { start() }
                        }
                    }
                }
            }
            if broken { StateWords(Words.microphoneBroken, .bad) }
            if services.recorder.interrupted, note.voiceId != nil { StateWords(Words.recordingInterrupted, .wait) }
        }
    }

    private func start() {
        player.stop()
        broken = !services.recorder.start(
            note.id, longestSeconds: longest, longestBytes: shelf.small?.config?.voiceMaxBytes ?? Usual.voiceBytes)
    }

    private func replace() {
        guard let old = note.voiceId else { return start() }
        services.act({ try await services.store.dropFile(old, from: note.id) }, then: start)
    }
}

private struct NotePhotos: View {
    let note: UnsavedNote
    let first: Bool
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var begun = false
    @State private var choosing = false
    @State private var taking = false
    @State private var chosen: [PhotosPickerItem] = []
    @State private var problem: String?
    @State private var refused = false

    private var most: Int { shelf.small?.config?.photosPerNote ?? Usual.photos }
    private var room: Int { most - note.photoIds.count }
    private var waiting: [Data] { services.photos.unsaved[note.id] ?? [] }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.small) {
            Heading(Words.photos)
            if services.photos.busy > 0 { Soft(Words.photoAdding) }
            Buttons {
                ForEach(Array(note.photoIds.enumerated()), id: \.element) { at, photo in
                    VStack(spacing: 0) {
                        Photo(id: photo, words: Words.photoNumber(at + 1))
                        WordButton(Words.remove, bad: true) {
                            services.act { try await services.store.dropFile(photo, from: note.id) }
                        }
                        .accessibilityLabel("\(Words.remove), \(Words.photoNumber(at + 1))")
                    }
                }
            }
            Buttons {
                SideButton(Words.takeAPhoto, icon: "camera", action: take)
                SideButton(Words.choosePhotos, icon: "photo.on.rectangle") { choosing = true }
            }
            .disabled(room <= 0 || services.photos.busy > 0)
            if let problem { StateWords(problem, .bad) }
            if !waiting.isEmpty {
                StateWords(Words.notSavedText, .bad)
                SideButton(Words.tryAgain) { add(services.photos.takeUnsaved(note.id)) }
                    .disabled(services.photos.busy > 0)
            }
            if refused { SideButton(Words.openSettings, action: services.openPhoneSettings) }
        }
        .photosPicker(isPresented: $choosing, selection: $chosen, maxSelectionCount: max(room, 1), matching: .images)
        .onChange(of: chosen) {
            if chosen.isEmpty { return }
            let new = chosen
            chosen = []
            problem = nil
            services.photos.begin {
                for item in new { await add(try? await item.loadTransferable(type: Data.self)) }
            }
        }
        .fullScreenCover(isPresented: $taking) {
            Camera { picture in
                taking = false
                if let picture { add([picture]) }
            }.ignoresSafeArea()
        }
        .onAppear {
            if first, !begun { take() }
            begun = true
        }
    }

    private func add(_ pictures: [Data]) {
        services.photos.begin { for picture in pictures { await add(picture) } }
    }

    private func add(_ picture: Data?) async {
        guard let picture else {
            services.photos.cannotRead(note.id)
            return problem = Words.photoBroken
        }
        let largest = shelf.small?.config?.photoMaxBytes ?? Photos.usualBytes
        switch await services.photos.add(picture, to: note.id, largest: largest, most: most) {
        case .added, .noNote, .notSaved: break
        case .broken: problem = Words.photoBroken
        case .tooMany: problem = Words.photoTooMany(most)
        }
    }

    private func take() {
        problem = nil
        guard UIImagePickerController.isSourceTypeAvailable(.camera) else {
            problem = Words.noCamera
            return
        }
        Task {
            refused = await !AVCaptureDevice.requestAccess(for: .video)
            if refused { problem = Words.cameraRefused } else { taking = true }
        }
    }
}

/// The camera of the iPhone. Its picture never goes into the photo library.
private struct Camera: UIViewControllerRepresentable {
    let done: (Data?) -> Void

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let camera = UIImagePickerController()
        camera.sourceType = .camera
        camera.delegate = context.coordinator
        return camera
    }

    func updateUIViewController(_ camera: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Answer { Answer(done) }

    final class Answer: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        private let done: (Data?) -> Void

        init(_ done: @escaping (Data?) -> Void) { self.done = done }

        func imagePickerController(
            _ camera: UIImagePickerController, didFinishPickingMediaWithInfo about: [UIImagePickerController.InfoKey: Any]
        ) {
            done((about[.originalImage] as? UIImage)?.jpegData(compressionQuality: 0.95))
        }

        func imagePickerControllerDidCancel(_ camera: UIImagePickerController) { done(nil) }
    }
}

/// A small picture of a photo that is here or, for an old note, on the server.
struct Photo: View {
    let id: String
    let words: String
    @Environment(Services.self) private var services
    @State private var picture: UIImage?

    var body: some View {
        Group {
            if let picture {
                Image(uiImage: picture).resizable().scaledToFill().frame(width: 96, height: 96)
                    .clipShape(RoundedRectangle(cornerRadius: Space.controlRadius)).accessibilityLabel(words)
            } else {
                Soft(words)
            }
        }
        .task(id: id) {
            guard let file = await services.online.photo(id).value else { return }
            picture = await UIImage(contentsOfFile: file.path)?.byPreparingThumbnail(ofSize: CGSize(width: 288, height: 288))
        }
    }
}

/// A note that was saved: where it is, what was heard, and what can be done.
struct CaptureScreen: View {
    let id: String
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go
    @Environment(\.dismiss) private var dismiss
    @State private var removing = false
    @State private var missing = false

    var body: some View {
        if let seen = shelf.capture(id) { page(seen) } else { GonePage(title: Words.note) }
    }

    private func page(_ seen: Seen<Capture>) -> some View {
        let capture = seen.value
        let made = shelf.document(capture.documentId)?.value
        let state = Say.capture(capture.state, capture.problem)
        let ai = shelf.small?.config?.ai
        return Page(Words.note, pull: true) {
            Block {
                StateWords(capture.state == Capture.State.drafted ? Words.noteDrafted : state.words, state.tone)
                Soft(Say.moment(capture.recordedAt))
                if let customer = shelf.customer(capture.customerId) { Text(customer.name) }
                if let made {
                    SideButton(Say.title(made)) { go.to(made) }
                } else if capture.state == Capture.State.working {
                    SideButton(Words.stop) { services.act { try await services.store.command(capture, again: false) } }
                }
            }
            if missing { Notice(Words.noteFileMissing, .bad) }
            if !capture.text.isBlank {
                Heading(Words.noteText)
                Text(capture.text)
            }
            if !capture.heard.isBlank {
                Heading(Words.heard)
                Text(capture.heard)
            }
            if !capture.photoIds.isEmpty {
                Buttons {
                    ForEach(Array(capture.photoIds.enumerated()), id: \.element) { at, photo in
                        Photo(id: photo, words: Words.photoNumber(at + 1))
                    }
                }
            }
            if made == nil, capture.state != Capture.State.working {
                let rests = [Capture.State.paused, Capture.State.failed, Capture.State.kept].contains(capture.state)
                if rests, !capture.text.isBlank || capture.voiceId != nil, shelf.profile?.aiOn == true {
                    if let ai, !ai.ready { Soft(Say.ai(ai.whyNot)) }
                    SideButton(Words.tryAi) { services.act { try await services.store.command(capture, again: true) } }
                }
                SideButton(Words.writeByHand) { write(capture) }
            }
        }
        .toolbar {
            BandItem(Words.delete) { removing = true }
        }
        .question(Words.noteDeleteTitle, Words.noteDeleteText, yes: Words.delete, asked: $removing) {
            services.act({ try await services.store.remove(.capture, id) }) { dismiss() }
        }
        .task(id: seen) {
            var gone = false
            if capture.state == Capture.State.uploading, !seen.waiting {
                for file in capture.missingFiles where (try? await services.store.file(file)) == .some(nil) { gone = true }
            }
            missing = gone
        }
    }

    private func write(_ capture: Capture) {
        let quote = changed(Document(new: Kinds.quote, for: shelf.profile)) {
            $0.customerId = capture.customerId
            $0.captureId = capture.id
        }
        services.make({ try await services.store.save(quote) }) { go.instead(of: .capture(id), .draft(quote.id)) }
    }
}
