/// Whose copy this is. A sign-in into another business never mixes with the work of the one before.
final class Account: Sendable {
    private let store: Store
    private let vault: Vault
    private let api: Api
    private let forgetKeys: @Sendable () throws -> Void

    /// One sync at a time, and none while the copy is removed.
    let running = Gate()

    /// Set while the owner has to decide what happens to unsent work of the earlier business: the new one's id.
    let otherBusiness = Current<String?>(nil)

    /// Set when the server could not be told about a sign-out: the page on which the owner can remove this phone, or
    /// empty when it is not known.
    let notTold = Current<String?>(nil)

    init(_ store: Store, _ vault: Vault, _ api: Api, forgetKeys: @escaping @Sendable () throws -> Void) {
        self.store = store
        self.vault = vault
        self.api = api
        self.forgetKeys = forgetKeys
    }

    /// Whatever is here without a known owner, such as after a removal that was cut short, never becomes a part of the
    /// account that signs in now. This is done before the sign-in, because notes made after it belong to that account.
    func beforeSignIn() async throws {
        try await running.pass { [store] in
            let (known, unsent) = try await store.read { try ($0.value(Values.business) != nil, $0.unsentCount()) }
            if known { return }
            if unsent == 0 { try await store.wipe() } else {
                try await store.put(Values.noOwner, "yes")  // the owner is asked before it goes
            }
        }
    }

    /// Before the first sync after a sign-in. It is tried again with every sync until the server answered.
    func check() async throws {
        if otherBusiness.value != nil { return }
        let answer = try await api.get("/profile")
        guard answer.ok else { throw NoAnswer(why: "no profile") }
        let id = try answer.read(Profile.self).id
        let (known, noOwner, unsent) = try await store.read {
            try ($0.value(Values.business), $0.value(Values.noOwner) != nil, $0.unsentCount())
        }
        let strange = known.map { $0 != id } ?? noOwner
        if strange, unsent > 0 {
            otherBusiness.set(id)
            return
        }
        if strange { try await store.wipe() }
        try await open(id)
    }

    func startAgain(with id: String) async throws {
        try await running.pass { [self] in
            try await store.wipe()
            try await open(id)
        }
    }

    private func open(_ id: String) async throws {
        try await store.put(Values.business, id)
        otherBusiness.set(nil)
        try vault.change { $0.session?.checked = true }
    }

    /// Ends this phone's access. A running sync is stopped first, so that nothing is written after the removal and
    /// nothing goes out with the next sign-in.
    func signOut(removeCopy: Bool) async throws {
        let page = (try? await store.read { try $0.value(Values.me, as: Me.self) })?.accountPage ?? ""
        let told = await tell()
        try vault.change { ($0.session, $0.signIn) = (nil, nil) }
        try? forgetKeys()  // the copy has to go all the same; the next sign-in makes new keys
        api.stop()
        try await running.pass { [self] in
            otherBusiness.set(nil)
            if removeCopy { try await store.wipe() }
        }
        if !told { notTold.set(page) }
    }

    private func tell() async -> Bool {
        guard let device = vault.session?.deviceId else { return true }
        do { return try await api.call("POST", "/devices/\(device)/remove").ok } catch { return error is SignedOut }
    }
}
