import Foundation

/// How a direct question to the server ended.
enum Answer<Value: Sendable>: Sendable {
    case done(Value)
    case no(Problem)
    case noSignal
    /// Signed out or too old; the line at the top of the screen says what to do.
    case stopped

    var value: Value? { if case .done(let value) = self { value } else { nil } }
}

/// What needs a signal and is never put into the outbox: the owner approves what is true at that moment. When an
/// answer is lost, the very same question is asked again, which the server answers in the same way.
struct Online: Sendable {
    let api: Api
    let store: Store

    private static let tries = 3

    func document(_ id: String) async -> Answer<Document> { await take { try await api.get("/documents/\(id)") } }

    func issue(_ id: String, _ approval: Approval, confirmed: Bool) async -> Answer<Document> {
        await take { try await post("/documents/\(id)/issue", IssueIn(approval: approval, detailsConfirmed: confirmed)) }
    }

    func saveDetails(_ profile: Profile, version: Int, _ approval: Approval?) async -> Answer<Profile> {
        let body = ProfileSave(version: version, profile: profile.forSaving, approval: approval)
        return await take { try await api.call("PUT", "/profile", Wire.text(body)) }
    }

    func switchAi(_ on: Bool) async -> Answer<Profile> { await take { try await post("/profile/ai", Switch(on: on)) } }

    func message(_ document: String, _ wanted: MessageIn) async -> Answer<Message> {
        await take { try await post("/documents/\(document)/message", wanted) }
    }

    func pdfAgain(_ document: String) async -> Answer<Void> { await tell("/documents/\(document)/pdf") }

    /// From this phone when it was loaded before.
    func paper(_ pdf: String) async -> Answer<URL> { await file(pdf, store.files.paper(pdf)) }

    func photo(_ id: String) async -> Answer<URL> {
        if let row = try? await store.file(id), store.files.isHere(store.files.note(row.name)) {
            return .done(store.files.note(row.name))
        }
        return await file(id, store.files.seen.appending(path: "\(id).jpg"))
    }

    private func file(_ id: String, _ target: URL) async -> Answer<URL> {
        store.files.isHere(target) ? .done(target) : await load("/files/\(id)", target)
    }

    var exportPlace: URL { store.files.shared.appending(path: "business-connector-export.zip") }

    func export() async -> Answer<URL> { await load("/export", exportPlace) }

    private func load(_ path: String, _ target: URL) async -> Answer<URL> {
        await ask({
            try FileManager.default.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
            return try await api.download(path, to: target)
        }, { _ in target })
    }

    func approve(_ request: ClaudeRequest, _ approval: Approval) async -> Answer<Void> {
        await tell("/requests/\(request.id)/approve", Decision(approval: approval))
    }

    func refuse(_ request: ClaudeRequest) async -> Answer<Void> {
        await tell("/requests/\(request.id)/refuse", Refusal(fingerprint: request.fingerprint))
    }

    func activity(before: Int?) async -> Answer<ActivityPage> {
        await ask({ try await api.get("/activity", before.map { [("before", String($0))] } ?? []) }, { reply in
            let page = try reply.read(ActivityPage.self)
            if before == nil { try await store.put(Values.activity, reply.text) }
            return page
        })
    }

    func devices() async -> Answer<Devices> {
        await ask({ try await api.get("/devices") }, { reply in
            let devices = try reply.read(Devices.self)
            try await store.put(Values.devices, reply.text)
            return devices
        })
    }

    func removeDevice(_ id: String) async -> Answer<Void> { await tell("/devices/\(id)/remove") }

    func lastNumbers(_ numbers: LastNumbers) async -> Answer<Void> {
        await restore { try await post("/restore/numbers", numbers) }
    }

    /// Taking a document back is like issuing it, so it needs the approval of exactly what was shown.
    func decide(_ check: String, apply: Bool, _ approval: Approval? = nil) async -> Answer<Void> {
        await restore { try await post("/restore/checks/\(check)", Choice(apply: apply, approval: approval)) }
    }

    func closeCheck() async -> Answer<Void> { await restore { try await api.call("POST", "/restore/close") } }

    private func post(_ path: String, _ body: some Encodable) async throws -> Reply {
        try await api.call("POST", path, Wire.text(body))
    }

    private func take<T: Kept>(_ question: () async throws -> Reply) async -> Answer<T> {
        await ask(question) { reply in
            let record = try reply.read(T.self)
            try await store.take(record)
            return record
        }
    }

    private func tell(_ path: String, _ body: (some Encodable)? = String?.none) async -> Answer<Void> {
        await ask({ try await api.call("POST", path, body.map { try Wire.text($0) }) }, { _ in })
    }

    private func restore(_ question: () async throws -> Reply) async -> Answer<Void> {
        await ask(question) { reply in
            _ = try reply.read(RestoreState.self)
            try await store.put(Values.restore, reply.text)
        }
    }

    private func ask<T>(_ question: () async throws -> Reply, _ read: (Reply) async throws -> T) async -> Answer<T> {
        for last in (0..<Self.tries).reversed() {
            do {
                let reply = try await question()
                if reply.ok { return .done(try await read(reply)) }
                if reply.status < 500 || last == 0 { return .no(reply.problem) }
            } catch is SignedOut {
                return .stopped
            } catch is UpdateNeeded {
                return .stopped
            } catch {
                // No answer. The same question again does no harm.
            }
        }
        return .noSignal
    }
}
