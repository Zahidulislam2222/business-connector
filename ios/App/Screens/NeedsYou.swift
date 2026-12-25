import SwiftUI

struct NeedsYouScreen: View {
    @Environment(Shelf.self) private var shelf

    var body: some View {
        let after = shelf.small?.restore.flatMap { $0.needsOwner ? $0 : nil }
        let lost = shelf.small?.lostDetails
        Page(Words.needsYou, pull: true, long: true) {
            if let after { AfterRestore(state: after) }
            if let lost, let theirs = shelf.shown?.profile?.server {
                LostDetails(lost: lost, theirs: theirs)
            }
            if shelf.parked.isEmpty, after == nil, lost == nil { Empty(Words.needsYouEmpty) }
            ForEach(shelf.parked) { ParkedCard(entry: $0) }
        }
    }
}

/// Payment words, tax number or legal name went back to older ones with the backup. Nothing is issued until this is
/// decided.
private struct LostDetails: View {
    let lost: Details
    let theirs: Profile
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var sender = DetailsSender()
    @State private var dropping = false

    var body: some View {
        let ready = !shelf.entries.contains { Kind.split($0.record).word == Kind.profile.rawValue }
        Notice(Words.lostDetails, .bad) {
            Text(Words.lostDetailsText)
            if let words = sender.words { StateWords(words, .bad) }
            Versions(mine: theirs.with(lost).record, theirs: theirs.record)
            if !ready { Text(Words.lostDetailsWait) }
            Buttons {
                SideButton(Words.lostDetailsMine, action: send).disabled(!ready)
                SideButton(Words.takeTheirs) { dropping = true }
            }.disabled(sender.doing.busy)
        }
        .approves(sender)
        .question(Words.takeTheirs, Words.lostDetailsDrop, yes: Words.takeTheirs, asked: $dropping, action: forget)
    }

    private func forget() { services.act { try await services.store.forget(Values.lostDetails) } }

    private func send() {
        sender.send(services, {
            let now = try await services.store.read { Profile(try $0.server(.profile, theirs.id)) } ?? theirs
            return (now.with(lost), now.version)
        }, saved: forget)
    }
}

private struct ParkedCard: View {
    let entry: Entry
    @Environment(Services.self) private var services
    @Environment(Go.self) private var go
    @State private var discarding = false
    @State private var mine: Record?

    /// For these a second try would get the same answer.
    private static let noSecondTry: Set = [
        "removed_elsewhere", "file_missing", "too_large", "too_long", "wrong_type", "already_there",
    ]

    var body: some View {
        let theirs = entry.theirs.flatMap { try? Wire.read($0, as: Change.self) }?.record
        let own = entry.op == Op.save && Kind.split(entry.record).word != Kind.profile.rawValue
        Notice(name, .bad) {
            Text(Say.trouble(entry.code, entry.words))
            if let theirs, let mine { Versions(mine: mine, theirs: theirs) }
            Buttons {
                if entry.code == "changed_elsewhere", entry.op == Op.save {
                    SideButton(Words.keepMine) { decide { try await $0.keepMine(entry.id) } }
                    SideButton(Words.takeTheirs) { decide { try await $0.discard(entry.id) } }
                } else if own, ["removed_elsewhere", "already_issued", "not_found"].contains(entry.code) {
                    SideButton(Words.keepMineAsNew) { decide { try await $0.keepMine(entry.id) } }
                    WordButton(Words.discardChange, bad: true) { discarding = true }
                } else {
                    if entry.op == Op.save { SideButton(Words.open, action: open) }
                    if !Self.noSecondTry.contains(entry.code) {
                        SideButton(Words.tryAgain) { decide { try await $0.tryAgain(entry.id) } }
                    }
                    WordButton(Words.discardChange, bad: true) { discarding = true }
                }
            }
        }
        .task(id: entry) {
            let (word, id) = Kind.split(entry.record)
            guard let kind = Kind(rawValue: word) else { return }
            mine = try? await services.store.read { try $0.find(kind, id) }
        }
        .question(Words.discardChange, Words.discardChangeText, yes: Words.discardChange, asked: $discarding) {
            decide { try await $0.discard(entry.id) }
        }
    }

    private func decide(_ what: @escaping (Store) async throws -> Void) {
        services.act { try await what(services.store) }
    }

    private func open() {
        switch mine {
        case .document(let it): go.to(it)
        case .customer(let it): go.to(.customer(it.id))
        case .price(let it): go.to(.price(it.id))
        case .taxRate: go.to(.taxRates)
        case .profile: go.to(.business)
        default: break
        }
    }

    private var name: String {
        switch mine {
        case .document(let it): Say.title(it) + (it.about.isBlank ? "" : ": \(it.about)")
        case .customer(let it): it.name
        case .price(let it): it.name
        case .taxRate(let it): Say.rate(it)
        case .profile: Words.businessDetails
        case .capture(let it): Words.noteOf(Say.moment(it.recordedAt))
        case .message: Words.message
        case nil:
            if entry.op == Op.file { Words.aFile } else if entry.path == "/restore/documents" {
                entry.body.flatMap { try? Wire.read($0, as: LostDocument.self).number } ?? Words.document
            } else { Words.aChange }
        }
    }
}

/// Both versions, only where they differ.
private struct Versions: View {
    let mine: Record
    let theirs: Record
    @Environment(Shelf.self) private var shelf

    private static let labels = [
        ("name", Words.name), ("company", Words.company), ("legal_name", Words.legalName),
        ("trading_name", Words.tradingName), ("address", Words.address), ("email", Words.email), ("phone", Words.phone),
        ("tax_number", Words.taxNumber), ("payment_words", Words.paymentWords), ("customer_id", Words.customer),
        ("about", Words.about), ("price", Words.price), ("unit", Words.unit), ("tax_rate_id", Words.tax),
        ("also_called", Words.alsoCalled), ("percent", Words.percent), ("days", Words.days),
        ("supply_on", Words.supplyLabel), ("notes", Words.documentNotes), ("terms", Words.terms),
    ]

    private struct Difference: Identifiable {
        let id: String
        let mine: String
        let theirs: String
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.small) {
            ForEach(differences) { it in
                Heading(it.id)
                Text(Words.versionMine(it.mine))
                Text(Words.versionTheirs(it.theirs))
            }
        }
    }

    private func fields(_ record: Record) -> [String: Any] {
        let text = (try? record.forSaving(on: nil)) ?? "{}"
        let all = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] ?? [:]
        return all["profile"] as? [String: Any] ?? all
    }

    private func words(_ name: String, _ value: Any?) -> String {
        switch value {
        case nil, is NSNull: "-"
        case let text as String: (shelf.customer(text)?.name ?? shelf.rate(text)?.name ?? text).or("-")
        case let number as Int where name == "price": Money.written(number, shelf.currency)
        case let number as NSNumber: "\(number)"
        default: "…"
        }
    }

    private var differences: [Difference] {
        let (left, right) = (fields(mine), fields(theirs))
        let known = Self.labels.map(\.0)
        let others = left.keys.filter { !known.contains($0) && !["version", "lines", "kind"].contains($0) }.sorted()
        var found = (Self.labels + others.map { ($0, $0.replacingOccurrences(of: "_", with: " ")) }).compactMap {
            name, label -> Difference? in
            guard left[name] != nil || right[name] != nil else { return nil }
            if (left[name] as? NSObject) == (right[name] as? NSObject) { return nil }
            return Difference(id: label, mine: words(name, left[name]), theirs: words(name, right[name]))
        }
        if case .document(let here) = mine, case .document(let there) = theirs {
            // With price and tax: the price of a line from the list is not among what is sent.
            let (own, other) = (lines(here), lines(there))
            if own != other { found.append(Difference(id: Words.lines, mine: own.or("-"), theirs: other.or("-"))) }
            found.append(Difference(
                id: Words.total, mine: Money.written(here.total, here.currency),
                theirs: Money.written(there.total, there.currency)))
        }
        return found
    }

    /// One line in one row of text: "2 × £89.50 Kitchen tap, VAT 20%".
    private func lines(_ document: Document) -> String {
        document.lines.map { line in
            let price = line.price.map { Money.written($0, document.currency) } ?? Words.noPrice
            let tax = line.taxPercent.map { Words.rateWords(line.taxName, $0) } ?? Words.noTax
            return "\(Say.quantity(line.quantity, line.unit)) × \(price) \(line.name), \(tax)"
        }.joined(separator: "\n")
    }
}

/// The server was put back from a backup. The owner says what really happened since.
private struct AfterRestore: View {
    let state: RestoreState
    @Environment(Services.self) private var services
    @State private var doing = Doing()

    var body: some View {
        let open = state.numbers.contains { !$0.confirmed }
        let gaps = state.numbers.flatMap(\.missing)
        VStack(alignment: .leading, spacing: Space.medium) {
            Notice(Words.restoreTitle, .wait) { Text(Words.restoreText) }
            if let trouble = doing.trouble { Notice(Say.trouble(trouble), .bad) }
            if open { ConfirmNumbers(state: state, doing: doing) }
            ForEach(state.checks) { check in
                if let lost = check.document {
                    LostPaper(state: state, check: check, lost: lost, doing: doing, ready: !open)
                } else {
                    MarkCheck(check: check, doing: doing, ready: !open)
                }
            }
            if !open, !gaps.isEmpty { Text(Words.restoreMissing(gaps.joined(separator: ", "))) }
            if !open, state.checksOpen {
                MainButton(Words.restoreDone, busy: doing.busy) {
                    doing.ask({ await services.online.closeCheck() }) { services.courier.ask() }
                }
            }
        }
    }
}

private struct MarkCheck: View {
    let check: RestoreCheck
    let doing: Doing
    let ready: Bool
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf

    var body: some View {
        let there = shelf.document(check.documentId)?.server?.state ?? ""
        let back = check.mark == "undo"
        let other = !back && [States.accepted, States.declined].contains(there)
        let question: String? = switch check.mark {
        case "undo": Words.restoreUndo
        case "accepted": other ? Words.restoreDeclinedThere : Words.restoreAccepted
        case "declined": other ? Words.restoreAcceptedThere : Words.restoreDeclined
        case "paid": Words.restorePaid
        default: nil
        }
        Block {
            Heading(check.number)
            Text(question ?? Words.restoreUnknown)
            if question != nil {
                Buttons {
                    SideButton(back ? Words.restoreUndoYes : Words.restoreRight) { decide(true) }.disabled(!ready)
                    SideButton(back || other ? Words.restoreBackupRight : Words.restoreWrong) { decide(false) }
                }.disabled(doing.busy)
            }
        }
    }

    private func decide(_ apply: Bool) {
        doing.ask({ await services.online.decide(check.id, apply: apply) }) { services.courier.ask() }
    }
}

/// An issued document that only this phone still has. Taking it back is like issuing it: look at all of it, then
/// unlock.
private struct LostPaper: View {
    let state: RestoreState
    let check: RestoreCheck
    let lost: LostDocument
    let doing: Doing
    let ready: Bool
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var shown = false

    var body: some View {
        let paper = lost.paper
        let quote = state.checks.first { $0.document?.id == lost.fromQuoteId }?.number
            ?? shelf.document(lost.fromQuoteId)?.value.number
        VStack(alignment: .leading, spacing: Space.small) {
            Block {
                Heading(Say.title(paper))
                Text(check.says)
                if !check.cannotPrint.isEmpty {
                    StateWords(Words.restoreLetters(check.cannotPrint.joined(separator: " ")), .wait)
                }
                if !shown {
                    Buttons {
                        SideButton(Words.restoreLook) { shown = true }
                        leaveOut
                    }
                }
            }
            if shown {
                WholePaper(document: paper, quote: lost.fromQuoteId == nil ? nil : quote)
                MainButton(Words.restoreTake, busy: doing.busy) { approve(paper) }.disabled(!ready)
                leaveOut
            }
        }
        // Only what was on the screen can be signed.
        .onChange(of: check.fingerprint) { shown = false }
    }

    private var leaveOut: some View {
        SideButton(Words.restoreWrong) {
            doing.ask({ await services.online.decide(check.id, apply: false) }) { services.courier.ask() }
        }.disabled(doing.busy)
    }

    private func approve(_ paper: Document) {
        let question = Words.unlockRestore(
            Say.title(paper), Money.written(paper.total, paper.currency), lost.customer.name)
        Task {
            switch await services.keys.approve(question, "restore", check.id, check.fingerprint) {
            case .yes(let approval): take(approval)
            case .cancelled: doing.trouble = Trouble("not_unlocked")
            case .noKey: take(.without(check.fingerprint))
            }
        }
    }

    private func take(_ approval: Approval) {
        doing.ask({ await services.online.decide(check.id, apply: true, approval) }, refused: { problem in
            services.courier.ask()
            guard problem.error == "changed_elsewhere" else { return services.openedPage(problem) }
            shown = false
            doing.trouble = Trouble("look_again")
            return true
        }) { services.act { try await services.store.isBack(lost.id) } }
    }
}

private struct ConfirmNumbers: View {
    let state: RestoreState
    let doing: Doing
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var typed: [String: String] = [:]

    private static let kinds = [Kinds.quote, Kinds.invoice, Kinds.creditNote]

    /// The highest number that any device has shown so far is a better guess than the backup's.
    private func guess(_ kind: String) -> Int {
        let known = state.numbers.first { $0.kind == kind }
        let unsent = shelf.entries.filter { $0.path == "/restore/documents" }
            .compactMap { $0.body.flatMap { try? Wire.read($0, as: LostDocument.self) } }
        let lost = (unsent + state.checks.compactMap(\.document)).filter { $0.kind == kind }.map(\.number)
        let here = shelf.documents.filter { $0.value.kind == kind }.compactMap(\.value.number)
        let prefix = known?.prefix ?? ""
        let numbers = (lost + here).compactMap { Int($0.hasPrefix(prefix) ? String($0.dropFirst(prefix.count)) : $0) }
        return max(numbers.max() ?? 0, (known?.next ?? 1) - 1)
    }

    var body: some View {
        let values = Self.kinds.map { typed[$0] ?? "\(guess($0))" }
        let numbers = values.compactMap { Say.days($0, 0...99_999_999) }
        Block {
            Heading(Words.restoreNumbers)
            Text(Words.restoreNumbersText)
            ForEach(Array(Self.kinds.enumerated()), id: \.element) { at, kind in
                Field(
                    Say.kind(kind), Binding { values[at] } set: { typed[kind] = $0 }, longest: 8, keyboard: .numberPad,
                    hint: state.numbers.first { $0.kind == kind }?.prefix)
            }
            MainButton(Words.restoreConfirm, busy: doing.busy) {
                guard numbers.count == 3 else { return }
                let last = LastNumbers(quote: numbers[0], invoice: numbers[1], creditNote: numbers[2])
                doing.ask({ await services.online.lastNumbers(last) }) { services.courier.ask() }
            }.disabled(numbers.count != 3)
        }
    }
}
