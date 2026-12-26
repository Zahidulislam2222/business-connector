import SwiftUI

/// The start: notes and drafts that are still work.
struct Jobs: View {
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go
    @Environment(\.verticalSizeClass) private var height

    private enum Row: Identifiable {
        case note(Seen<Capture>)
        case draft(Seen<Document>)

        var id: String { switch self { case .note(let it): it.id; case .draft(let it): it.id } }
        var change: Int { switch self { case .note(let it): it.change; case .draft(let it): it.change } }
    }

    private var rows: [Row] {
        let known = Set(shelf.documents.map(\.id))
        // A note whose draft is here is shown as that draft, and a finished one is among the documents.
        let open = (shelf.shown?.captures ?? []).filter {
            $0.value.state != Capture.State.drafted || !known.contains($0.value.documentId ?? "")
        }
        let drafts = shelf.documents.filter { $0.value.state == States.draft }
        let all = drafts.map(Row.draft) + open.map(Row.note)
        return all.enumerated().sorted {  // the same order for equal places
            $0.element.change == $1.element.change ? $0.offset < $1.offset : $0.element.change > $1.element.change
        }.map(\.element)
    }

    var body: some View {
        let own = shelf.profile
        let name = own.map { $0.tradingName.or($0.legalName) } ?? ""
        let notes = shelf.notes ?? []
        let rows = rows
        Page(Words.jobs, below: name.isBlank ? nil : name, pull: true, long: true) {
            if let words = shelf.needsYou { NeedsYouBanner(words: words) }
            if let own, own.legalName.isBlank || own.address.isBlank {
                Notice(Words.jobsAddDetails, .wait) { SideButton(Words.businessDetails) { go.to(.business) } }
            }
            if let own, !own.aiAgreed {
                Block {
                    Text(Words.jobsAiOffer)
                    SideButton(Words.jobsAiRead) { go.to(.ai) }
                }
            }
            if own == nil, !shelf.sync.noSignal {
                Loading()
            } else if notes.isEmpty, rows.isEmpty {
                Empty(Words.jobsEmpty)
            } else {
                ForEach(notes) { UnsavedCard(note: $0) }
                ForEach(rows) { row in
                    switch row {
                    case .note(let seen): CaptureCard(capture: seen.value)
                    case .draft(let seen): DocumentCard(seen: seen)
                    }
                }
            }
        } bottom: {
            // A phone on its side: the list needs the height more than the buttons do.
            if height == .compact {
                HStack(spacing: Space.small) {
                    others(wide: false)
                    speak
                }
            } else {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Space.small) { others(wide: true) }
                    VStack(spacing: Space.small) { others(wide: true) }
                }
                speak
            }
        }
    }

    private var speak: some View {
        MainButton(Words.speakANote, icon: "mic.fill", starts: true) { note(speak: true) }
    }

    @ViewBuilder private func others(wide: Bool) -> some View {
        SideButton(Words.typeANote, icon: "pencil", wide: wide) { note() }
        SideButton(Words.takeAPhoto, icon: "camera", wide: wide) { note(photo: true) }
    }

    private func note(speak: Bool = false, photo: Bool = false) {
        let id = newId()
        services.make({ _ = try await services.store.startNote(id) }) { go.to(.note(id, speak: speak, photo: photo)) }
    }
}

struct NeedsYouBanner: View {
    let words: String
    @Environment(Go.self) private var go

    var body: some View { Notice(words, .bad) { SideButton(Words.needsYouLook) { go.to(.needsYou) } } }
}

private struct UnsavedCard: View {
    let note: UnsavedNote
    @Environment(Go.self) private var go

    var body: some View {
        let words = note.text.firstLine
        let moment = Words.noteOf(Say.moment(note.startedAt))
        Docket(
            title: words.or(moment), stub: words.isBlank ? "" : moment, state: Words.noteUnsaved, tone: .wait
        ) { go.to(.note(note.id)) }
    }
}

private struct CaptureCard: View {
    let capture: Capture
    @Environment(Go.self) private var go

    var body: some View {
        let words = capture.text.or(capture.heard).firstLine
        let moment = Words.noteOf(Say.moment(capture.recordedAt))
        let state = Say.capture(capture.state, capture.problem)
        Docket(
            title: words.or(moment), stub: words.isBlank ? "" : moment, state: state.words, tone: state.tone
        ) { go.to(.capture(capture.id)) }
    }
}

struct DocumentCard: View {
    let seen: Seen<Document>
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go

    var body: some View {
        let document = seen.value
        let name = document.customer?.name ?? shelf.customer(document.customerId)?.name
        let heads = [name, document.about.isBlank ? nil : document.about, Say.title(document)].compactMap(\.self)
        Docket(
            title: heads[0], about: heads.dropFirst().dropLast().joined(),
            amount: Money.written(document.total, document.currency), stub: heads.count > 1 ? heads[heads.count - 1] : "",
            state: Say.state(document), tone: document.tone, more: seen.waiting ? Words.savedOnThisPhone : ""
        ) { go.to(document) }
    }
}
