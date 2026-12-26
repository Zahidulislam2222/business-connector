import SwiftUI

/// Holds the paper that is on the screen, so that only its own fingerprint can be signed.
@MainActor @Observable
final class Issuing {
    private(set) var shown: Document? {
        // The tick is for the details that are on the screen, not for those that come after them.
        didSet { if oldValue?.fingerprint != shown?.fingerprint { ticked = false } }
    }
    /// The owner read the changed payment and tax details.
    var ticked = false
    private(set) var busy = false
    var trouble: Trouble?
    private(set) var mustConfirm = false
    /// The answer to this one got lost. Asking again gives the first answer, never a second number.
    private(set) var unanswered: (approval: Approval, confirmed: Bool)?

    @ObservationIgnored private let id: String
    @ObservationIgnored private let store: Store
    @ObservationIgnored private let sync: Sync
    @ObservationIgnored private let online: Online
    @ObservationIgnored private let courier: Courier
    @ObservationIgnored private let keys: any Approver
    /// Opens the web page on which it can be approved, when the server names one.
    @ObservationIgnored private let opened: @MainActor (Problem) -> Bool

    init(
        _ id: String, _ store: Store, _ sync: Sync, _ online: Online, _ courier: Courier, _ keys: any Approver,
        opened: @escaping @MainActor (Problem) -> Bool
    ) {
        (self.id, self.store, self.sync, self.online) = (id, store, sync, online)
        (self.courier, self.keys, self.opened) = (courier, keys, opened)
    }

    private func work(_ what: @escaping @MainActor () async -> Void) {
        if busy { return }
        busy = true
        Task {
            await what()
            busy = false
        }
    }

    func load(_ why: Trouble? = nil) { work { await self.fetch(why) } }

    /// What waits on this phone goes first: the paper comes from the server's copy.
    private func fetch(_ why: Trouble?) async {
        trouble = why
        try? await sync.endPauses()
        await sync.run(quick: true)
        guard let waiting = try? await store.waitingNow() else { return trouble = Trouble("not_saved") }
        let document = try? await store.find(Document.self, id)
        let about = (document?.record.needs ?? []).union([Kind.document.key(id)])
        let before = waiting.filter { about.contains($0.record) || Kind.split($0.record).word == Kind.profile.rawValue }
        if !before.isEmpty {
            trouble = Trouble(before.contains(where: \.parked) ? "parked_first" : "no_signal")
            return
        }
        if await detailsLost() { return }
        switch await online.document(id) {
        case .done(let answer): (shown, mustConfirm) = (answer, answer.detailsChanged)
        case .no(let problem): trouble = Trouble(problem)
        case .noSignal: trouble = Trouble("no_signal")
        case .stopped: trouble = Trouble("stopped")
        }
    }

    /// The paper would name the older account.
    private func detailsLost() async -> Bool {
        guard (try? await store.read { try $0.lostDetails() == nil }) != true else { return false }
        shown = nil
        trouble = Trouble("details_lost")
        return true
    }

    /// The owner comes back, perhaps from a decision that this paper waited for.
    func lookAgain() {
        let waited = trouble?.code == "parked_first" || trouble?.code == "details_lost"
        if waited || shown?.missing.isEmpty == false { load() }
    }

    var ready: Bool { shown?.missing.isEmpty == true && (!mustConfirm || ticked) }

    func approve() {
        guard ready, let paper = shown else { return }
        let confirmed = mustConfirm
        work {
            let question = Words.unlockIssue(
                Say.kind(paper.kind).lowercased(), Money.written(paper.total, paper.currency), paper.customer?.name ?? "")
            switch await self.keys.approve(question, "issue", self.id, paper.fingerprint) {
            case .yes(let approval): await self.issue(approval, confirmed)
            case .cancelled: self.trouble = Trouble("not_unlocked")
            // Without a key the server names the page on which it can be done.
            case .noKey: await self.issue(.without(paper.fingerprint), confirmed)
            }
        }
    }

    func askAgain() {
        guard let unanswered else { return }
        work { await self.issue(unanswered.approval, unanswered.confirmed) }
    }

    private func issue(_ approval: Approval, _ confirmed: Bool) async {
        trouble = nil
        // An answer that got lost is asked for again in any case: it may be issued already.
        if unanswered == nil, await detailsLost() { return }
        switch await online.issue(id, approval, confirmed: confirmed) {
        case .done(let answer):
            (unanswered, shown) = (nil, answer)
            courier.ask()  // the PDF follows
        case .no(let problem):
            unanswered = nil
            await refused(problem)
        case .noSignal:
            unanswered = (approval, confirmed)
            trouble = Trouble("issue_unanswered")
        case .stopped: trouble = Trouble("stopped")
        }
    }

    private func refused(_ problem: Problem) async {
        if opened(problem) { return }
        switch problem.error {
        case "confirm_details":
            mustConfirm = true
            trouble = Trouble(problem)
        // Never sign what was not on the screen: show the fresh copy first.
        case "changed_elsewhere", "not_ready", "already_issued": await fetch(Trouble(problem))
        default: trouble = Trouble(problem)
        }
    }
}

struct IssueScreen: View {
    let id: String
    @Environment(Services.self) private var services
    @State private var model: Issuing?

    var body: some View {
        Group { if let model { IssuePage(id: id, model: model) } else { Page(Words.lookAndIssue) { Loading() } } }
            .onAppear {
                if let model { return model.lookAgain() }
                let new = Issuing(
                    id, services.store, services.sync, services.online, services.courier, services.keys,
                    opened: services.openedPage)
                model = new
                new.load()
            }
    }
}

private struct IssuePage: View {
    let id: String
    @Bindable var model: Issuing
    @Environment(Go.self) private var go

    var body: some View {
        let document = model.shown
        Page(Words.lookAndIssue) {
            if let trouble = model.trouble { troubleNotice(trouble) }
            if let document { paper(document) } else if model.busy { Loading() }
        } bottom: {
            if model.unanswered != nil {
                MainButton(Words.askAgain, busy: model.busy, action: model.askAgain)
            } else {
                MainButton(Words.issue, busy: model.busy, action: model.approve).disabled(!model.ready)
            }
        }
        .onChange(of: document?.state) { _, state in if let state, state != States.draft { go.isIssued(id) } }
    }

    private func troubleNotice(_ trouble: Trouble) -> some View {
        let words = switch trouble.code {
        case "parked_first": Words.issueParkedFirst
        case "details_lost": Words.issueDetailsLost
        case "issue_unanswered": Words.issueUnanswered
        case "no_signal": Words.issueNoSignal
        case "changed_elsewhere": Words.issueChanged
        case "confirm_details": Words.detailsChanged
        case "not_saved": Words.notSavedText
        default: Say.trouble(trouble)
        }
        return Notice(words, .bad) {
            switch trouble.code {
            case "parked_first", "details_lost": SideButton(Words.needsYou) { go.to(.needsYou) }
            case "issue_unanswered", "not_unlocked", "confirm_details": EmptyView()
            default: SideButton(Words.loadAgain) { model.load() }
            }
        }
    }

    @ViewBuilder private func paper(_ document: Document) -> some View {
        Soft(Words.issueAbout)
        if document.madeBy == "ai" { Notice(Words.madeByAi, .wait) }
        if !document.missing.isEmpty { Missing(codes: document.missing, letters: document.cannotPrint) }
        if model.mustConfirm {
            Notice(Words.detailsChanged, .bad) {
                Text(Words.isNow(Words.legalName, document.business.legalName))
                Text(Words.isNow(Words.taxNumber, document.business.taxNumber))
                Text(Words.isNow(Words.paymentWords, document.business.paymentWords))
                Tick(Words.detailsChecked, $model.ticked)
            }
        }
        WholePaper(document: document)
    }
}

/// Everything the paper will say.
struct WholePaper: View {
    let document: Document
    /// The number of the quote behind an invoice, when it is known.
    var quote: String?

    var body: some View {
        let own = document.business
        let isQuote = document.kind == Kinds.quote
        Block(radius: Space.paperRadius) {
            Text(Say.kind(document.kind)).font(.paperTitle).accessibilityAddTraits(.isHeader)
            if let number = document.number { Text(number).bold() }
            if let day = document.issuedOn { Soft(Words.issuedOn(Say.day(day))) }
            if document.kind != Kinds.creditNote {
                if let due = document.dueOn {
                    Soft(isQuote ? Words.validUntil(Say.day(due)) : Words.dueOn(Say.day(due)))
                } else {
                    Soft(isQuote ? Words.validDays(document.days) : Words.dueDays(document.days))
                }
            }
            if let day = document.supplyOn { Soft(Words.supplyOn(Say.day(day))) }
            if let number = document.correctsNumber { Text(Words.corrects(number)) }
            if document.fromQuoteId != nil { Text(quote.map(Words.fromQuote) ?? Words.fromAQuote) }
            if !document.reason.isBlank { Text(Words.reasonOf(document.reason)) }
            part(Words.paperFrom, [
                own.tradingName, own.legalName, own.address,
                own.legalAddress.isBlank ? "" : Words.registeredAddress(own.legalAddress), own.email, own.phone,
                own.taxNumber.isBlank ? "" : "\(own.taxLabel) \(own.taxNumber)".trimmed,
            ])
            if let it = document.customer { part(Words.paperTo, [it.name, it.company, it.address, it.email, it.phone]) }
            if !document.about.isBlank { part(Words.about, [document.about]) }
            ForEach(document.lines) { line in
                Divider()
                LineWords(line: line, currency: document.currency)
            }
            Divider()
            if document.pricesIncludeTax { Soft(Words.withTax) }
            TaxSums(document: document)
            Total(amount: Money.written(document.total, document.currency))
            if !document.notes.isBlank { part(Words.documentNotes, [document.notes]) }
            if !own.paymentWords.isBlank { part(Words.paymentWords, [own.paymentWords]) }
            if !own.terms.isBlank { part(Words.terms, [own.terms]) }
        }
    }

    private func part(_ title: String, _ texts: [String]) -> some View {
        var seen: Set<String> = []
        let texts = texts.filter { !$0.isBlank && seen.insert($0).inserted }
        return VStack(alignment: .leading, spacing: 4) {
            Soft(title)
            ForEach(texts, id: \.self) { Text($0) }
        }
    }
}
