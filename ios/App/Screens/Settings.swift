import SwiftUI

struct SettingsScreen: View {
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(Go.self) private var go
    @State private var doing = Doing()
    @State private var leaving = false
    @State private var export: FileCopy?
    @State private var saved = false

    var body: some View {
        let me = shelf.small?.me
        let config = shelf.small?.config
        Page(Words.settings) {
            if let me, !me.email.isBlank { Soft(me.email) }
            Rows {
                ListRow(Words.businessDetails, me?.business ?? "") { go.to(.business) }
                ListRow(Words.reminderDays) { go.to(.reminderDays) }
                ListRow(Words.ai, shelf.profile?.aiOn == true ? Words.aiIsOn : Words.aiIsOff) { go.to(.ai) }
                ListRow(Words.devices) { go.to(.devices) }
            }
            Rows {
                ListRow(Words.recovery, me.map(recovery) ?? "") { services.openPage(me?.accountPage) }
                ListRow(Words.accountPage, Words.opensBrowser) { services.openPage(me?.accountPage) }
                ListRow(Words.removal, Words.removalText) { services.openPage(config?.removalPage) }
                ListRow(Words.export, Words.exportText, action: load)
            }
            if doing.busy { StateMark(Words.exportWorking, .wait) }
            if saved { StateMark(Words.exportDone, .good) }
            if let trouble = doing.trouble { StateMark(Say.trouble(trouble), .bad) }
            Rows {
                ListRow(Words.help, me?.supportEmail ?? "") { services.openPage(config?.helpPage) }
                ListRow(Words.privacy, Words.opensBrowser) { services.openPage(config?.privacyPage) }
                ListRow(Words.licences) { go.to(.licences) }
            }
            Soft(Words.version(services.build.version, services.build.number))
            SideButton(Words.signOut) { leaving = true }
        }
        .sheet(isPresented: $leaving) { SignOut() }
        .fileExporter(
            isPresented: Binding { export != nil } set: { if !$0 { export = nil } }, document: export,
            contentTypes: [.zip], defaultFilename: "business-connector-export"
        ) { result in
            switch result {
            case .success: saved = true
            case .failure: doing.trouble = Trouble("not_written")
            }
            dropCopy()
        } onCancellation: { dropCopy() }
    }

    private func recovery(_ me: Me) -> String {
        "\(Words.codesLeft(me.codesLeft)). \(me.hasSecondContact ? Words.contactSet : Words.contactMissing)"
    }

    private func load() {
        saved = false
        dropCopy()  // an older one is never handed out as a new one
        doing.ask({ await services.online.export() }) { export = FileCopy(file: $0) }
    }

    private func dropCopy() { services.store.files.remove(services.online.exportPlace) }
}

private struct SignOut: View {
    @Environment(Services.self) private var services
    @Environment(Go.self) private var go
    @Environment(\.dismiss) private var dismiss
    @State private var unsent = 0
    @State private var remove = false

    var body: some View {
        Sheet(Words.signOut) {
            if unsent > 0 { StateMark(Words.signOutUnsent(unsent), .bad) }
            Choose(Words.signOutKeep, !remove) { remove = false }
            Choose(Words.signOutRemove, remove) { remove = true }
            MainButton(Words.signOut) {
                let gone = remove
                services.recorder.stop()
                services.act {
                    if gone {  // nothing that is still being made may come after the removal
                        await services.photos.finish()
                        await services.recorder.finishAll()
                    }
                    try await services.account.signOut(removeCopy: gone)
                }
                dismiss()
                go.paths = [:]
                if gone { go.tab = .jobs }
            }
        }
        .presentationDetents([.medium, .large])
        .task { unsent = (try? await services.store.read { try $0.unsentCount() }) ?? 0 }
    }
}

struct BusinessScreen: View {
    @Environment(Shelf.self) private var shelf

    var body: some View {
        if let seen = shelf.shown?.profile { BusinessPage(seen) } else { Page(Words.businessDetails) { Loading() } }
    }
}

private struct BusinessPage: View {
    @State private var opened: Profile
    @State private var server: Profile
    @State private var form: Profile
    @State private var quoteDays: String
    @State private var invoiceDays: String
    @State private var sender = DetailsSender()
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(\.dismiss) private var dismiss

    private static let messages = [
        ("send_quote", Words.messageSendQuote), ("send_invoice", Words.messageSendInvoice),
        ("chase_quote", Words.messageChaseQuote), ("chase_invoice", Words.messageChaseInvoice),
    ]

    init(_ seen: Seen<Profile>) {
        _opened = State(initialValue: seen.value)
        _server = State(initialValue: seen.server ?? seen.value)
        _form = State(initialValue: seen.value)
        _quoteDays = State(initialValue: "\(seen.value.quoteValidDays)")
        _invoiceDays = State(initialValue: "\(seen.value.invoiceDueDays)")
    }

    private var whole: Profile? {
        guard let quote = Say.days(quoteDays, 1...365), let invoice = Say.days(invoiceDays, 0...365) else { return nil }
        return changed(form) { ($0.quoteValidDays, $0.invoiceDueDays) = (quote, invoice) }
    }

    var body: some View {
        Page(Words.businessDetails) {
            if let words = sender.words { Notice(words, .bad) }
            Group {
                Field(Words.legalName, $form.legalName, hint: Words.needsUnlock)
                Field(Words.tradingName, $form.tradingName)
                Field(Words.address, $form.address, longest: 500, lines: 3)
                Field(Words.legalAddress, $form.legalAddress, longest: 500, lines: 2)
                Field(Words.email, $form.email, longest: 254, keyboard: .emailAddress)
                Field(Words.phone, $form.phone, longest: 40, keyboard: .phonePad)
                Field(Words.taxNumber, $form.taxNumber, longest: 40, hint: Words.needsUnlock)
                Field(Words.paymentWords, $form.paymentWords, longest: 1000, lines: 3, hint: Words.paymentHint)
            }
            Tick(Words.pricesIncludeTax, $form.pricesIncludeTax)
            Block {
                Heading(Words.currency)
                ForEach(shelf.small?.config?.currencies ?? [form.currency], id: \.self) { each in
                    Choose(each, form.currency == each) { form.currency = each }
                }
            }
            DaysField(label: Words.validDaysLabel, days: $quoteDays, fits: 1...365)
            DaysField(label: Words.dueDaysLabel, days: $invoiceDays, fits: 0...365)
            Field(Words.terms, $form.terms, longest: 4000, lines: 3)
            Heading(Words.ownMessages)
            Soft(Words.ownMessagesAbout)
            ForEach(Self.messages, id: \.0) { name, label in
                Field(label, Binding { form.messages[name] ?? "" } set: { form.messages[name] = $0.isBlank ? nil : $0 },
                      longest: 1000, lines: 2)
            }
            Field(Words.signOff, $form.signOff, longest: 200)
        } bottom: {
            MainButton(Words.save, busy: sender.doing.busy, action: save).disabled(whole == nil)
        }
        .approves(sender)
    }

    private func save() {
        guard let whole else { return }
        if whole.details == server.details {
            return services.act({ try await services.store.save(whole, opened: opened) }) { dismiss() }
        }
        sender.send(services, { (whole, try await services.store.base(for: opened)) }) {
            services.act({ try await services.store.settled(.profile, opened.id) }) { dismiss() }
        }
    }
}

struct ReminderDaysScreen: View {
    @Environment(Shelf.self) private var shelf

    var body: some View {
        if let profile = shelf.profile { ReminderDaysPage(profile) } else { Page(Words.reminderDays) { Loading() } }
    }
}

private struct ReminderDaysPage: View {
    @State private var opened: Profile
    @State private var quote: String
    @State private var invoice: String
    @State private var canAsk = false
    @Environment(Services.self) private var services
    @Environment(\.dismiss) private var dismiss

    private static let fits = 0...90

    init(_ profile: Profile) {
        _opened = State(initialValue: profile)
        _quote = State(initialValue: "\(profile.remindQuoteDays)")
        _invoice = State(initialValue: "\(profile.remindInvoiceDays)")
    }

    var body: some View {
        let days = (quote: Say.days(quote, Self.fits), invoice: Say.days(invoice, Self.fits))
        Page(Words.reminderDays) {
            Soft(Words.reminderDaysAbout)
            DaysField(label: Words.remindQuote, days: $quote, fits: Self.fits)
            DaysField(label: Words.remindInvoice, days: $invoice, fits: Self.fits)
            if services.reminding.allowed { StateMark(Words.notificationsOn, .good) } else {
                Text(Words.notificationsOff)
                if canAsk {
                    SideButton(Words.remindMe) {
                        Task {
                            await services.reminding.ask()
                            canAsk = await services.reminding.canAsk()
                        }
                    }
                } else {
                    SideButton(Words.openSettings, action: services.openPhoneSettings)
                }
            }
        } bottom: {
            MainButton(Words.save) {
                guard let quote = days.quote, let invoice = days.invoice else { return }
                services.act({
                    try await services.store.changeReminders(opened, quoteDays: quote, invoiceDays: invoice)
                }) { dismiss() }
            }.disabled(days.quote == nil || days.invoice == nil)
        }
        .task { canAsk = await services.reminding.canAsk() }
    }
}

/// What goes to which company, before anything goes there.
struct AiScreen: View {
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var doing = Doing()

    var body: some View {
        let on = shelf.profile?.aiOn == true
        let config = shelf.small?.config
        Page(Words.ai) {
            if let trouble = doing.trouble { Notice(Say.trouble(trouble), .bad) }
            if let ai = config?.ai {
                StateMark(on ? Words.aiIsOn : Words.aiIsOff, on ? .good : .wait)
                if on, !ai.ready { Notice(Say.ai(ai.whyNot), .wait) }
                Text(Words.aiWhat)
                Block {
                    Heading(ai.speechCompany)
                    Text(Words.aiSpeech)
                }
                Block {
                    Heading(ai.writingCompany)
                    Text(Words.aiWriting)
                }
                Text(Words.aiNotSent)
                if on { Soft(Words.aiToday(ai.callsToday, ai.callsADay)) }
                WordButton(Words.privacy) { services.openPage(config?.privacyPage) }
                if on { SideButton(Words.aiSwitchOff) { turn(false) }.disabled(doing.busy) }
            } else {
                Soft(Words.aiNeedsSignal)
            }
        } bottom: {
            if !on { MainButton(Words.aiAgree, busy: doing.busy) { turn(true) }.disabled(config == nil) }
        }
    }

    private func turn(_ on: Bool) {
        doing.ask({ await services.online.switchAi(on) }) { _ in services.courier.ask() }
    }
}

struct DevicesScreen: View {
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @State private var doing = Doing()
    @State private var removing: Device?

    /// As the server's account page calls them.
    private static let systems = ["android": "Android", "ios": "iPhone", "windows": "Windows"]

    var body: some View {
        let devices = shelf.small?.devices?.devices ?? []
        Page(Words.devices) {
            if let trouble = doing.trouble { Notice(Say.trouble(trouble), .wait) }
            if devices.isEmpty, doing.busy { Loading() }
            ForEach(devices) { device in
                Block {
                    Heading(device.name)
                    Soft(Words.deviceSince(Self.systems[device.platform] ?? device.platform, Say.moment(device.createdAt)))
                    Soft(device.canApprove ? Words.deviceApproves : Words.deviceApprovesNot)
                    if device.thisOne { StateMark(Words.thisPhone, .good) } else {
                        WordButton(Words.remove, bad: true) { removing = device }
                    }
                }
            }
        }
        .onAppear { doing.ask({ await services.online.devices() }) }
        .question(
            Words.removeQuestion(removing?.name ?? ""), Words.removeDeviceText, yes: Words.remove,
            asked: Binding { removing != nil } set: { if !$0 { removing = nil } }
        ) {
            guard let id = removing?.id else { return }
            doing.ask({ () async -> Answer<Devices> in
                if case .no(let problem) = await services.online.removeDevice(id) { return .no(problem) }
                return await services.online.devices()
            })
        }
    }
}

struct LicencesScreen: View {
    @State private var parts: [String] = []

    var body: some View {
        Page(Words.licences) {
            ForEach(Array(parts.enumerated()), id: \.offset) { Text($1) }
        }
        .task {
            guard let file = Bundle.main.url(forResource: "licences", withExtension: "txt"),
                  let text = try? String(contentsOf: file, encoding: .utf8) else { return }
            parts = text.components(separatedBy: "\n\n").map(\.trimmed).filter { !$0.isEmpty }
        }
    }
}
