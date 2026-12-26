import SwiftUI

struct MessageScreen: View {
    let document: String
    @Environment(Shelf.self) private var shelf
    @State private var asking = false

    var body: some View {
        if let about = shelf.document(document)?.value {
            let latest = shelf.shown?.messages.first { $0.value.documentId == document }?.value
            if let latest, !asking {
                ReadyMessage(document: about, message: latest) { asking = true }.id(latest.id + latest.state)
            } else {
                NewMessage(document: about) { asking = false }
            }
        } else {
            GonePage(title: Words.message)
        }
    }
}

private struct NewMessage: View {
    let document: Document
    let made: () -> Void
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var doing = Doing()
    @State private var chase = false
    @State private var byAi = false
    @State private var tone = "friendly"
    /// One id for this message, so that asking again after a lost answer never makes a second one.
    @State private var id = newId()

    var body: some View {
        let quote = document.kind == Kinds.quote
        let ai = shelf.small?.config?.ai
        let aiReady = ai?.ready == true
        Page(Words.writeMessage) {
            if let trouble = doing.trouble {
                Notice(trouble.code == "no_signal" ? Words.messageNoSignal : Say.trouble(trouble), .bad)
            }
            Block {
                Heading(Say.title(document))
                Choose(quote ? Words.messageSendQuote : Words.messageSendInvoice, !chase) { chase = false }
                if document.state == States.issued {
                    Choose(quote ? Words.messageChaseQuote : Words.messageChaseInvoice, chase) { chase = true }
                }
            }
            Block {
                Heading(Words.messageWhoWrites)
                Choose(Words.messageTemplate, !byAi) { byAi = false }
                if aiReady {
                    Choose(Words.messageAi(ai?.writingCompany ?? ""), byAi) { byAi = true }
                } else {
                    Soft(Say.ai(ai?.whyNot ?? "ai_off"))
                }
                if byAi, aiReady {
                    Heading(Words.tone)
                    Choose(Words.toneFriendly, tone == "friendly") { tone = "friendly" }
                    Choose(Words.toneFormal, tone == "formal") { tone = "formal" }
                    Choose(Words.toneFirm, tone == "firm") { tone = "firm" }
                }
            }
            Soft(Words.messageNothingSent)
        } bottom: {
            MainButton(Words.makeMessage, busy: doing.busy) {
                let purpose = (chase ? "chase_" : "send_") + (quote ? "quote" : "invoice")
                let wanted = MessageIn(id: id, purpose: purpose, byAi: byAi && aiReady, tone: tone)
                doing.ask({ await services.online.message(document.id, wanted) }) { _ in
                    id = newId()
                    services.courier.ask()
                    made()
                }
            }
        }
        .onAppear { chase = document.state == States.issued && document.chasedOn != nil }
    }
}

private struct ReadyMessage: View {
    let document: Document
    let message: Message
    let another: () -> Void
    @Environment(Services.self) private var services
    @Environment(\.dismiss) private var dismiss
    /// What the owner typed, now or before. Without it the page shows what the server has, which changes while AI writes.
    @State private var typed: String?
    @State private var changed = false
    @State private var file: URL?
    @State private var sharing: Shared?

    var body: some View {
        let writing = message.state == "writing"
        let words = Binding { typed ?? message.text } set: {
            if $0 != typed ?? message.text { (typed, changed) = ($0, true) }
        }
        Page(Words.message, pull: true) {
            if writing {
                Notice(Words.messageWriting, .wait)
                Loading()
            } else {
                if message.madeBy == "ai" { Notice(Words.messageByAi, .wait) }
                if message.state == "shared" { StateMark(Words.messageShared, .good) }
                Field(Words.message, words, longest: 4000, lines: 6)
                Soft(file == nil ? Words.messageWithoutPdf : Words.messageWithPdf)
                Text(Words.messageNothingSent)
                WordButton(Words.messageAnother, action: another)
            }
        } bottom: {
            if !writing {
                if message.state != "shared" {
                    SideButton(Words.iSentIt, wide: true) {
                        services.act({ try await services.store.messageShared(message) }) { dismiss() }
                    }
                }
                MainButton(Words.shareMessage, action: share)
            }
        }
        .task {
            let kept = try? await services.store.value(Values.message(message.id))
            if !changed { typed = kept }
            if let pdf = document.pdfId { file = await services.online.paper(pdf).value }
        }
        // What was typed stays, also when the app is closed.
        .onChange(of: typed) { keep() }
        .onDisappear(perform: keep)
        .sheet(item: $sharing) { ShareSheet(shared: $0) }
    }

    private func keep() {
        guard changed, let typed else { return }
        services.act { try await services.store.keepWords(typed, of: message.id) }
    }

    private func share() {
        let copy = file.flatMap { services.store.files.named($0, document.number ?? document.id) }
        sharing = Shared(items: [typed ?? message.text] + (copy.map { [$0] } ?? []))
    }
}
