import PDFKit
import QuickLook
import SwiftUI
import UIKit
import UniformTypeIdentifiers

struct PaperScreen: View {
    let id: String
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go
    @State private var crediting = false
    @State private var reason = ""
    @State private var canRemind = false

    var body: some View {
        if let seen = shelf.document(id) { page(seen) } else { GonePage(title: Words.document) }
    }

    private func page(_ seen: Seen<Document>) -> some View {
        let document = seen.value
        let can = document.can
        let made = shelf.documents.map(\.value).filter { $0.fromQuoteId == id || $0.correctsId == id }
        return Page(Say.title(document), pull: true) {
            docket(seen)
            if !can.isEmpty || !made.isEmpty { actions(document, can, made) }
            if canRemind, shelf.small?.remindersAsked == false { remindersOffer }
            Pdf(document: document)
        } bottom: {
            if can.contains(.message) { MainButton(Words.writeMessage) { go.to(.message(id)) } }
        }
        .task { canRemind = await services.reminding.canAsk() }
        .alert(Words.creditNote, isPresented: $crediting) {
            TextField(Words.reason, text: $reason)
            Button(Words.creditMake) {
                let why = reason.trimmed
                if why.isEmpty { return }
                Task {
                    do { go.to(.draft(try await services.store.makeCreditNote(document, reason: String(why.prefix(300))))) }
                    catch { services.notSaved = true }
                }
            }
            Button(Words.goBack, role: .cancel) {}
        } message: { Text(Words.creditText) }
    }

    private func docket(_ seen: Seen<Document>) -> some View {
        let document = seen.value
        let more = [
            Words.issuedOn(Say.day(document.issuedOn)), document.correctsNumber.map(Words.corrects),
            document.chasedOn.map { Words.wroteOn(Say.day($0)) }, document.recovered ? Words.recovered : nil,
            seen.waiting ? Words.savedOnThisPhone : nil,
        ].compactMap(\.self).joined(separator: "\n")
        let until = document.kind == Kinds.quote ? Words.validUntil : Words.dueOn
        return Docket(
            title: document.customer?.name ?? Say.title(document), about: document.about,
            amount: Money.written(document.total, document.currency),
            stub: document.dueOn.map { until(Say.day($0)) } ?? "", state: Say.state(document), tone: document.tone,
            more: more)
    }

    private func actions(_ document: Document, _ can: Set<Can>, _ made: [Document]) -> some View {
        Buttons {
            if can.contains(.accepted) {
                SideButton(Words.accepted, icon: "checkmark") { mark(document, "accepted") }
            }
            if can.contains(.declined) { SideButton(Words.declined) { mark(document, "declined") } }
            if can.contains(.paid) { SideButton(Words.paid, icon: "checkmark") { mark(document, "paid") } }
            ForEach(made) { other in SideButton(Say.title(other)) { go.to(other) } }
            if can.contains(.invoice), !made.contains(where: { $0.fromQuoteId == id }) {
                SideButton(Words.makeInvoice) {
                    Task {
                        do {
                            let days = shelf.profile?.invoiceDueDays ?? 0
                            go.to(.draft(try await services.store.makeInvoice(document, days: days)))
                        } catch { services.notSaved = true }
                    }
                }
            }
            if can.contains(.credit), !made.contains(where: { $0.correctsId == id }) {
                SideButton(Words.creditNote) {
                    reason = ""
                    crediting = true
                }
            }
            if can.contains(.undo) { WordButton(Words.undo) { mark(document, "undo") } }
        }
    }

    private func mark(_ document: Document, _ word: String) {
        services.act { try await services.store.mark(document, word) }
    }

    /// Asked where it makes sense: after something was issued that can stay without an answer.
    private var remindersOffer: some View {
        Block {
            Text(Words.remindersOffer)
            Buttons {
                SideButton(Words.remindMe) {
                    Task {
                        await services.reminding.ask()
                        asked()
                    }
                }
                WordButton(Words.notNow, action: asked)
            }
        }
    }

    private func asked() { services.act { try await services.store.put(Values.remindersAsked, "yes") } }
}

private struct Pdf: View {
    let document: Document
    @Environment(Services.self) private var services
    @State private var file: URL?
    @State private var pages: [UIImage] = []
    @State private var problem: String?
    @State private var tries = 0
    @State private var making = false
    @State private var look: URL?
    @State private var sharing: Shared?
    @State private var saving: FileCopy?

    nonisolated private static let pagesShown = 10
    private static let makingTries = 6

    private var number: String { document.number ?? document.id }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.small) {
            if document.pdfId == nil || making {
                StateMark(Words.pdfBeingMade, .wait)
            } else if problem == "file_missing" || problem == "not_found" {
                StateWords(Words.pdfMissing, .bad)
                SideButton(Words.pdfAgain, action: make)
            } else if problem != nil {
                StateWords(Words.pdfNoSignal, .wait)
                SideButton(Words.loadAgain) { tries += 1 }
            } else if let file {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Space.small) { tiles(file) }
                    VStack(spacing: Space.small) { tiles(file) }
                }
                ForEach(Array(pages.enumerated()), id: \.offset) { at, page in
                    Image(uiImage: page).resizable().scaledToFit()
                        .accessibilityLabel(Words.pdfPage(at + 1, pages.count))
                }
            } else {
                Loading()
            }
        }
        .task(id: [document.pdfId ?? "", "\(tries)"]) { await load() }
        .quickLookPreview($look)
        .sheet(item: $sharing) { ShareSheet(shared: $0) }
        .fileExporter(
            isPresented: Binding { saving != nil } set: { if !$0 { saving = nil } }, document: saving,
            contentType: .pdf, defaultFilename: number
        ) { _ in }
    }

    @ViewBuilder private func tiles(_ file: URL) -> some View {
        Tile(Words.sharePdf, icon: "square.and.arrow.up") { sharing = copy(file).map { Shared(items: [$0]) } }
        Tile(Words.openPdf, icon: "doc.text") { look = copy(file) }
        Tile(Words.savePdf, icon: "square.and.arrow.down") { saving = FileCopy(file: file) }
    }

    private func copy(_ file: URL) -> URL? {
        let copy = services.store.files.named(file, number)
        if copy == nil { services.notSaved = true }
        return copy
    }

    private func load() async {
        guard let pdf = document.pdfId else { return }
        problem = nil
        switch await services.online.paper(pdf) {
        case .done(let place):
            file = place
            pages = await Task.detached { Self.pictures(place) }.value
        case .no(let answer): problem = answer.error
        default: problem = "no_signal"
        }
    }

    private func make() {
        making = true
        Task {
            _ = await services.online.pdfAgain(document.id)
            // There is no push, so the new file is asked for a few times.
            for _ in 0..<Self.makingTries {
                try? await Task.sleep(for: .seconds(5))
                services.courier.ask()
            }
            making = false
            tries += 1
        }
    }

    nonisolated private static func pictures(_ file: URL) -> [UIImage] {
        guard let pdf = PDFDocument(url: file) else { return [] }
        return (0..<min(pdf.pageCount, pagesShown)).compactMap { at in
            guard let page = pdf.page(at: at) else { return nil }
            let size = page.bounds(for: .mediaBox).size
            let wide: CGFloat = 1200
            return page.thumbnail(of: CGSize(width: wide, height: wide * size.height / max(size.width, 1)), for: .mediaBox)
        }
    }
}

extension Files {
    /// A copy with the document's number as its name, for the app that the owner chooses.
    func named(_ file: URL, _ number: String) -> URL? {
        let name = number.map { $0 == "/" || $0 == ":" ? "-" : String($0) }.joined()
        let copy = shared.appending(path: "\(name).pdf")
        do {
            try FileManager.default.createDirectory(at: shared, withIntermediateDirectories: true)
            if isHere(copy) { try FileManager.default.removeItem(at: copy) }
            try FileManager.default.copyItem(at: file, to: copy)
            return copy
        } catch { return nil }
    }
}

struct Shared: Identifiable {
    let id = UUID()
    let items: [Any]
}

/// The phone's own share sheet. This app sends nothing to a customer by itself.
struct ShareSheet: UIViewControllerRepresentable {
    let shared: Shared

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: shared.items, applicationActivities: nil)
    }

    func updateUIViewController(_ sheet: UIActivityViewController, context: Context) {}
}

/// A file that the owner puts where they want it.
struct FileCopy: FileDocument {
    static let readableContentTypes: [UTType] = [.pdf, .zip]
    let file: URL

    init(file: URL) { self.file = file }

    init(configuration: ReadConfiguration) throws { throw CocoaError(.featureUnsupported) }  // this app opens none

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper { try FileWrapper(url: file) }
}
