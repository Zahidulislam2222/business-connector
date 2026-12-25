import AuthenticationServices
import SwiftUI

struct AppScreens: View {
    @Environment(Shelf.self) private var shelf
    @Environment(Services.self) private var services

    var body: some View {
        Group {
            if let small = shelf.small, shelf.shown != nil {
                if small.business == nil, !shelf.signedIn { Welcome() } else { Inside() }
            } else {
                Tint.mast.ignoresSafeArea()  // for the blink of an eye, as dark as the launch screen before it
            }
        }
        .modifier(ClockGround())
        // After a sign-in into another business, while work of the earlier one is not sent yet.
        .alert(Words.otherBusinessTitle, isPresented: .constant(shelf.otherBusiness != nil)) {
            Button(Words.otherBusinessRemove, role: .destructive) {
                guard let id = shelf.otherBusiness else { return }
                services.act({ try await services.account.startAgain(with: id) }, then: services.courier.ask)
            }
            Button(Words.otherBusinessKeep, role: .cancel) {
                services.act { try await services.account.signOut(removeCopy: false) }
            }
        } message: { Text(Words.otherBusinessText) }
        // The phone is signed out, but the server does not know it.
        .alert(Words.notToldTitle, isPresented: .constant(shelf.notTold != nil)) {
            if let page = shelf.notTold, !page.isEmpty {
                Button(Words.accountPage) {
                    shelf.seenNotTold()
                    services.openPage(page)
                }
                Button(Words.close, role: .cancel) { shelf.seenNotTold() }
            } else {
                Button(Words.understood, role: .cancel) { shelf.seenNotTold() }
            }
        } message: { Text(Words.notToldText) }
    }
}

private struct Inside: View {
    @Environment(Go.self) private var go

    var body: some View {
        @Bindable var go = go
        TabView(selection: $go.tab) {
            tab(.jobs, Words.jobs, "house") { Jobs() }
            tab(.documents, Words.documents, "doc.text") { Documents() }
            tab(.customers, Words.customers, "person.2") { Customers() }
            tab(.prices, Words.prices, "sterlingsign.circle") { Prices() }
            tab(.more, Words.more, "ellipsis.circle") { More() }
        }
    }

    private func tab(_ tab: Tab, _ name: String, _ icon: String, @ViewBuilder start: () -> some View) -> some View {
        NavigationStack(path: Binding { go.paths[tab] ?? [] } set: { go.paths[tab] = $0 }) {
            start().navigationDestination(for: Place.self) { place in
                Screen(place: place).environment(\.pushed, true).toolbar(.hidden, for: .tabBar)
            }
        }
        .tabItem { Label(name, systemImage: icon) }
        .tag(tab)
    }
}

private struct Screen: View {
    let place: Place

    var body: some View {
        switch place {
        case .note(let id, let speak, let photo): NoteScreen(id: id, speak: speak, photo: photo)
        case .capture(let id): CaptureScreen(id: id)
        case .draft(let id): DraftScreen(id: id)
        case .issue(let id): IssueScreen(id: id)
        case .paper(let id): PaperScreen(id: id)
        case .message(let id): MessageScreen(document: id)
        case .customer(let id): CustomerScreen(id: id)
        case .price(let id): PriceScreen(id: id)
        case .taxRates: TaxRates()
        case .reminders: RemindersScreen()
        case .requests: RequestsScreen()
        case .activity: ActivityScreen()
        case .needsYou: NeedsYouScreen()
        case .settings: SettingsScreen()
        case .business: BusinessScreen()
        case .reminderDays: ReminderDaysScreen()
        case .ai: AiScreen()
        case .devices: DevicesScreen()
        case .licences: LicencesScreen()
        }
    }
}

/// For a record that is not here any more.
struct GonePage: View {
    let title: String

    var body: some View { Page(title) { Soft(Words.gone) } }
}

struct Welcome: View {
    @Environment(Services.self) private var services
    @Environment(\.webAuthenticationSession) private var browser

    var body: some View {
        NavigationStack {
            Page(Words.appName) {
                Text(Words.welcomeTitle).font(.bigTitle).accessibilityAddTraits(.isHeader)
                example
                Text(Words.welcomeWhat)
                Text(Words.welcomeOffline)
                Text(Words.welcomeAi)
                if !services.keys.hasLock { Notice(Words.welcomeNoLock, .wait) }
                SignInAnswer()
                Soft(Words.welcomeBrowser)
            } bottom: {
                MainButton(Words.signIn, busy: services.signingIn, starts: true) { services.signIn(with: browser) }
            }
        }
    }

    /// What the app does, shown once: words said on site, and the quote they became.
    private var example: some View {
        VStack(alignment: .leading, spacing: Space.small) {
            HStack(spacing: Space.small) {
                Image(systemName: "mic.fill").foregroundStyle(Tint.signal)
                Text(Words.welcomeExampleSaid).foregroundStyle(Tint.onMast)
            }
            .padding(.horizontal, Space.medium)
            .padding(.vertical, 12)
            .background(Tint.mast, in: RoundedRectangle(cornerRadius: Space.docketRadius))
            Docket(
                title: Words.welcomeExampleCustomer, about: Words.welcomeExampleAbout, amount: Words.welcomeExampleTotal,
                stub: Words.welcomeExampleKind, state: Words.stateAccepted, tone: .good)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Words.welcomeExample)
    }
}

struct SignInAnswer: View {
    @Environment(Services.self) private var services

    var body: some View {
        switch services.signInAnswer {
        case .refused: Notice(Words.signInRefused, .bad)
        case .tryAgain: Notice(Words.signInTryAgain, .bad)
        case .noSignal: Notice(Words.signInNoSignal, .bad)
        case .updateNeeded: Notice(Words.statusUpdate, .bad)
        case .done, nil: EmptyView()
        }
    }
}

/// How things are, in one line under the title of every screen. The most important thing comes first.
struct StatusLine: View {
    @Environment(Services.self) private var services
    @Environment(Shelf.self) private var shelf
    @Environment(\.webAuthenticationSession) private var browser
    @Environment(\.scenePhase) private var phase
    @State private var storageLow = false

    var body: some View {
        let left = shelf.entries.count { !$0.parked }
        Group {
            if shelf.sync.updateNeeded {
                Strip(Words.statusUpdate, .bad)
            } else if shelf.small?.business != nil, !shelf.signedIn {
                Strip(Words.statusSignedOut, .bad) {
                    SideButton(Words.signIn) { services.signIn(with: browser) }.disabled(services.signingIn)
                    SignInAnswer()
                }
            } else if storageLow {
                Strip(Words.statusStorage, .bad)
            } else if shelf.sync.noSignal {
                Strip(left > 0 ? Words.statusNoSignalSaved(Words.savedHere(left)) : Words.statusNoSignal, .wait)
            } else if shelf.sync.uploadsPaused {
                Strip(Words.statusUploadsPaused, .wait)
            } else if left > 0 {
                Strip(shelf.sync.working ? Words.sending(left) : Words.savedHere(left), .wait)
            }
        }
        .onChange(of: phase, initial: true) { storageLow = services.store.files.storageIsLow }
    }
}
