import SwiftUI

struct More: View {
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go

    var body: some View {
        let asked = shelf.small?.requests?.requests.count(where: \.waiting) ?? 0
        let stuck = shelf.parked.count + (shelf.small?.lostDetails == nil ? 0 : 1)
        Page(Words.more, pull: true) {
            Rows {
                row(Words.reminders, shelf.reminders?.count ?? 0, .reminders)
                row(Words.requests, asked, .requests)
                row(Words.needsYou, stuck, .needsYou)
            }
            Rows {
                ListRow(Words.activity) { go.to(.activity) }
                ListRow(Words.settings) { go.to(.settings) }
            }
        }
    }

    private func row(_ name: String, _ count: Int, _ place: Place) -> some View {
        ListRow(name, count > 0 ? Words.waitingCount(count) : "") { go.to(place) } end: { Count(number: count) }
    }
}

struct RemindersScreen: View {
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go

    var body: some View {
        Page(Words.reminders, pull: true) {
            if shelf.small?.restore?.checksOpen == true { Notice(Words.remindersAfterRestore, .wait) }
            if let found = shelf.reminders {
                if found.isEmpty { Empty(Words.remindersEmpty) }
                ForEach(found) { reminder in
                    let document = reminder.document
                    Block {
                        Heading([document.customer?.name, document.number].compactMap(\.self).joined(separator: ": "))
                        Text(Money.written(document.total, document.currency)).font(.money)
                        StateMark(reminder.late ? Words.daysLate(reminder.days) : Words.daysQuiet(reminder.days), .wait)
                        Buttons {
                            SideButton(Words.writeMessage) { go.to(.message(document.id)) }
                            SideButton(Words.open) { go.to(document) }
                        }
                    }
                }
            } else {
                Loading()
            }
        }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) { BandButton(Words.reminderDays) { go.to(.reminderDays) } }
        }
    }
}

struct RequestsScreen: View {
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var doing = Doing()

    var body: some View {
        Page(Words.requests, pull: true) {
            Soft(Words.requestsAbout)
            if let trouble = doing.trouble { Notice(Say.trouble(trouble), .bad) }
            if let rows = shelf.small?.requests?.requests {
                if rows.isEmpty { Empty(Words.requestsEmpty) }
                ForEach(rows) { RequestCard(request: $0, doing: doing) }
            } else {
                Loading()
            }
        }
        .onAppear { services.courier.ask() }
    }
}

private struct RequestCard: View {
    let request: ClaudeRequest
    let doing: Doing
    @Environment(Services.self) private var services

    var body: some View {
        Block {
            Heading(request.what)
            ForEach(Array(request.details.enumerated()), id: \.offset) { _, row in
                Text(Words.isNow(row.first ?? "", row.count > 1 ? row[1] : ""))
            }
            StateMark(request.state, request.waiting ? .wait : .good)
            if !request.message.isBlank { Soft(request.message) }
            if request.waiting {
                Soft(Words.requestUntil(Say.moment(request.expiresAt)))
                MainButton(Words.requestYes, busy: doing.busy, action: approve)
                SideButton(Words.requestNo, wide: true) {
                    doing.ask({ await services.online.refuse(request) }) { services.courier.ask() }
                }.disabled(doing.busy)
            }
        }
    }

    private func approve() {
        Task {
            let question = Words.unlockRequest(request.what)
            switch await services.keys.approve(question, "request", request.id, request.fingerprint) {
            case .yes(let approval): send(approval)
            case .cancelled: doing.trouble = Trouble("not_unlocked")
            case .noKey: send(.without(request.fingerprint))
            }
        }
    }

    private func send(_ approval: Approval) {
        doing.ask({ await services.online.approve(request, approval) }, refused: services.openedPage) {
            services.courier.ask()
        }
    }
}

struct ActivityScreen: View {
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var doing = Doing()
    @State private var older: [ActivityLine] = []
    @State private var next: Int?

    var body: some View {
        let kept = shelf.small?.activity?.lines ?? []
        let known = Set(kept.map(\.id))
        let lines = kept + older.filter { !known.contains($0.id) }
        Page(Words.activity) {
            if let trouble = doing.trouble { Notice(Say.trouble(trouble), .wait) }
            if lines.isEmpty { if doing.busy { Loading() } else { Soft(Words.activityEmpty) } }
            Rows {
                ForEach(lines) { line in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(line.what).font(.body.weight(.medium))
                        Soft(Words.activityLine(Say.moment(line.at), line.who, line.outcome))
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Space.medium)
                    .padding(.vertical, 10)
                    .background(Tint.card)
                    .accessibilityElement(children: .combine)
                }
            }
            if let next { SideButton(Words.olderLines) { load(next) }.disabled(doing.busy) }
        }
        .onAppear { if next == nil { load(nil) } }
    }

    private func load(_ before: Int?) {
        doing.ask({ await services.online.activity(before: before) }) { page in
            if before != nil { older += page.lines }
            next = page.older
        }
    }
}
