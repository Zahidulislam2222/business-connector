import AuthenticationServices
import Foundation
import Network
import Observation
import SwiftUI

/// The two addresses of this build, from project.yml.
struct Build: Sendable {
    let server: String
    let wayBack: String
    let version: String
    let number: Int

    static let this: Build = {
        func word(_ name: String) -> String { Bundle.main.object(forInfoDictionaryKey: name) as? String ?? "" }
        return Build(
            server: word("BCServer"), wayBack: word("BCWayBack"), version: word("CFBundleShortVersionString"),
            number: Int(word("CFBundleVersion")) ?? 0)
    }()

    var callback: ASWebAuthenticationSession.Callback {
        let parts = URLComponents(string: wayBack)
        if parts?.scheme == "https", let host = parts?.host, let path = parts?.path {
            return .https(host: host, path: path)
        }
        return .customScheme(parts?.scheme ?? "")
    }
}

/// The parts of the app, made once and handed on by constructors.
@MainActor @Observable
final class Services {
    let store: Store
    let vault: Vault
    let account: Account
    let sync: Sync
    let online: Online
    let courier: Courier
    let keys: PhoneKeys
    let shelf: Shelf
    let recorder: Recorder
    let photos: Photos
    let reminding: Reminding
    let go = Go()
    let build: Build

    /// The browser is open for a sign-in.
    private(set) var signingIn = false
    private(set) var signInAnswer: SignIn.Result?
    @ObservationIgnored private var making = false
    /// Something the owner did could not be written down. It is never silently given up.
    var notSaved = false

    @ObservationIgnored private let signer: SignIn
    @ObservationIgnored private let signal = NWPathMonitor()

    init(build: Build = .this) throws {
        self.build = build
        let folders = FileManager.default
        let root = try folders.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
            .appending(path: "business")
        let files = try Files(root: root, caches: folders.temporaryDirectory)
        let place = root.appending(path: "copy.sqlite")
        // The keychain survives when the app is deleted. Without its copy, an old sign-in is nobody's.
        if !files.isHere(place) { try Keychain.ours.remove() }
        store = Store(try Tables.open(place), files)
        vault = Vault(KeychainSecrets(keychain: .ours))
        keys = PhoneKeys(keychain: .ours)
        let api = Api(
            server: build.server, version: "\(Api.client)/\(build.number)", vault: vault, key: keys, carrier: Web())
        account = Account(store, vault, api, forgetKeys: keys.forget)
        sync = Sync(store, api, vault, account)
        online = Online(api: api, store: store)
        courier = Courier(sync, store)
        signer = SignIn(
            server: build.server, wayBack: build.wayBack, deviceName: UIDevice.current.model, vault: vault, keys: keys,
            api: api)
        recorder = Recorder(store)
        photos = Photos(store)
        reminding = Reminding()
        shelf = Shelf()
        store.onAdded { [courier] in courier.ask() }
    }

    func start() {
        shelf.follow(store, sync, vault, account)
        reminding.start()
        Task { await recorder.recover() }
        signal.pathUpdateHandler = { [courier] path in
            if path.status == .satisfied { Task { await courier.askNow() } }
        }
        signal.start(queue: .global(qos: .utility))
    }

    /// The app leaves the screen. The system gives it a short time to put things in order and to send what waits.
    func leave() {
        recorder.stop()
        let time = BackgroundTime()
        time.task = Task {
            await recorder.finishAll()
            await sync.run()  // before the photos: one from iCloud can take all the time there is
            if photos.busy > 0 {
                await photos.finish()
                await sync.run()
            }
            time.end()
        }
    }

    /// Does something to the copy on this phone, also when its screen is closed meanwhile. `then` comes only when it is
    /// really written down.
    func act(_ work: @escaping @MainActor () async throws -> Void, then: @escaping @MainActor () -> Void = {}) {
        Task {
            do {
                try await work()
                then()
            } catch { notSaved = true }
        }
    }

    /// Makes something new, once: a second tap while the first is being written down does nothing.
    func make<T: Sendable>(_ work: @escaping @MainActor () async throws -> T, then: @escaping @MainActor (T) -> Void) {
        if making { return }
        making = true
        Task {
            defer { making = false }
            do { then(try await work()) } catch { notSaved = true }
        }
    }

    func signIn(with browser: WebAuthenticationSession) {
        if signingIn { return }
        signingIn = true
        signInAnswer = nil
        Task {
            defer { signingIn = false }
            do {
                try await account.beforeSignIn()
                let address = try signer.begin()
                let back = try await browser.authenticate(
                    using: address, callback: build.callback, preferredBrowserSession: .ephemeral,
                    additionalHeaderFields: [:])
                signInAnswer = try await signer.finish(back)
                if signInAnswer == .done { courier.ask() }
            } catch let closed as ASWebAuthenticationSessionError where closed.code == .canceledLogin {
                // The owner closed the browser.
            } catch { signInAnswer = .tryAgain }
        }
    }

    /// A page of our own server, in the owner's browser.
    func openPage(_ address: String?) {
        guard let address, address.hasPrefix(build.server + "/"), let url = URL(string: address) else { return }
        UIApplication.shared.open(url)
    }

    /// True when this phone cannot approve and the server named the page on which it can be done.
    func openedPage(_ problem: Problem) -> Bool {
        guard problem.error == "use_web_page", let page = problem.page else { return false }
        openPage(page)
        return true
    }

    func openPhoneSettings() {
        if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
    }
}

/// Asks the system not to stop the app before the last things are done.
@MainActor
private final class BackgroundTime {
    private var id = UIBackgroundTaskIdentifier.invalid
    var task: Task<Void, Never>?

    init() {
        id = UIApplication.shared.beginBackgroundTask { [weak self] in
            MainActor.assumeIsolated {
                self?.task?.cancel()
                self?.end()
            }
        }
    }

    func end() {
        if id == .invalid { return }
        UIApplication.shared.endBackgroundTask(id)
        id = .invalid
    }
}
