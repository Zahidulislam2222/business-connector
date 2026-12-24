import Foundation
import GRDB
import Testing

#if canImport(BusinessConnectorCore)
@testable import BusinessConnectorCore
#else
@testable import BusinessConnector
#endif

/// The store and the sync against a real database and a small server with the same rules as the real one.
struct SyncTests {
    private let phone: Phone
    private var server: SmallServer { phone.server }
    private var store: Store { phone.store }
    private var sync: Sync { phone.sync }
    private let anna = Customer(id: "anna", name: "Anna Cole")
    private let tap = Price(id: "tap", version: 1, name: "Tap", price: 10)
    private let line = Line(id: "l", name: "Tap", quantity: "2", priceFrom: PriceFrom.typed, price: 5)

    init() throws {
        phone = try Phone()
    }

    private func anna(_ version: Int, _ how: (inout Customer) -> Void = { _ in }) -> Customer {
        changed(changed(anna) { $0.version = version }, how)
    }

    private func answer(_ name: String, _ replies: Reply?...) { server.state.change { $0.instead[name] = replies } }

    private func addPhoto(_ note: String, sum: String? = nil) async throws {
        let content = Data([1, 2, 3])
        if sum == nil { try store.files.write(content, to: store.files.note("photo.jpg")) }
        let row = FileRow(id: "photo", kind: "photo", name: "photo.jpg", sha256: sum ?? hex(sha256(content)), size: 3)
        #expect(try await store.addFile(row, to: note) { $0.photoIds = ["photo"] })
    }

    @Test func `a loop that is still ending does not silence the one that came after it`() async throws {
        let slow = Locked(false)
        server.state.change { $0.meanwhile["GET /changes"] = {
            while !slow.value { try await Task.sleep(for: .milliseconds(5)) }
        } }
        let old = Task { await phone.courier.whileOpen() }
        try await until { server.count("GET /changes") == 1 }
        old.cancel()  // to the background and back while a sync hangs
        let new = Task { await phone.courier.whileOpen() }
        try await Task.sleep(for: .milliseconds(50))
        slow.change { $0 = true }
        await old.value
        #expect(phone.courier.isOpen, "otherwise nothing is asked for again while a note is being read")
        try await until { server.count("GET /changes") >= 2 }
        try await Task.sleep(for: .milliseconds(100))
        let before = server.count("GET /changes")
        // Several times, because each must reach the loop that is left.
        for more in 1...3 {
            phone.courier.ask()
            try await until { server.count("GET /changes") >= before + more }
        }
        new.cancel()
        await new.value
        #expect(!phone.courier.isOpen)
    }

    @Test func `a bell wakes everybody who sleeps, also when one is being stopped`() async throws {
        let bell = Bell()
        let first = Task { await bell.sleep(milliseconds: 60_000) }
        try await Task.sleep(for: .milliseconds(30))
        let second = Task { await bell.sleep(milliseconds: 60_000) }
        try await Task.sleep(for: .milliseconds(30))
        first.cancel()
        #expect(await first.value == false)
        await bell.ring()
        #expect(await second.value)
    }

    @Test func `words are kept only for a message that is here`() async throws {
        server.put(Message(id: "m", version: 1))
        await sync.run()
        try await store.keepWords("typed", of: "m")
        try await store.keepWords("typed", of: "gone")
        #expect(try await store.value(Values.message("m")) == "typed")
        #expect(try await store.value(Values.message("gone")) == nil)
    }

    // Work without a signal

    @Test func `work without a signal waits, survives a stop of the app and then arrives once`() async throws {
        await sync.run()
        try await store.save(anna)
        try await store.save(Document(id: "quote", customerId: "anna", about: "Tap", lines: [line]))
        #expect(try await phone.seen(\.customers, "anna")?.waiting == true)
        let phone = try phone.again()
        #expect(try await phone.entries().map(\.record) == ["customer:anna", "document:quote"])
        await phone.sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "Anna Cole")
        #expect(server.find(Document.self, "quote")?.about == "Tap")
        #expect(try await phone.entries() == [])
        #expect(try await phone.seen(\.customers, "anna")?.waiting == false)
        #expect(server.count("PUT /customers/anna") == 1)
    }

    @Test func `edits of a waiting record become one, and a lost answer is no conflict`() async throws {
        await sync.run()
        try await store.save(changed(anna) { $0.name = "A" })
        try await store.save(changed(anna) { $0.name = "An" })
        #expect(try await phone.entries().count == 1)
        server.state.change { $0.losesAnswer = ["PUT /customers/anna"] }
        await sync.run()
        server.state.change { $0.losesAnswer = [] }
        #expect(sync.status.value.noSignal)
        #expect(server.find(Customer.self, "anna")?.name == "An", "the server has it, and this phone cannot know")
        let shown = try #require(try await phone.seen(\.customers, "anna")).value
        try await store.save(changed(shown) { $0.name = "Anna" })
        #expect(try await phone.entries().count == 2, "the sent words stay as they were")
        phone.later()
        await sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "Anna")
        #expect(try await phone.entries() == [])
        #expect(!sync.status.value.noSignal)
    }

    @Test func `an entry that needs the owner is parked and the others go on`() async throws {
        answer("PUT /customers/anna", problem(422, "check_fields"))
        try await store.save(anna)
        try await store.save(Document(id: "quote", customerId: "anna"))
        try await store.save(Price(id: "tap", name: "Tap", price: 1))
        await sync.run()
        #expect(server.find(Price.self, "tap")?.name == "Tap")
        let left = try await phone.entries()
        #expect(left.map(\.parked) == [true, false], "the draft waits for its customer")
        #expect([left[0].code, left[0].words] == ["check_fields", "The server's words"])
        try await store.save(changed(anna) { $0.name = "Anna" })
        await sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "Anna")
        #expect(server.find(Document.self, "quote")?.customerId == "anna")
        #expect(try await phone.entries() == [])
    }

    @Test func `a busy server gets growing pauses`() async throws {
        answer("PUT /customers/anna", problem(500, "our_side"), problem(500, "our_side"))
        try await store.save(anna)
        try await store.save(Price(id: "tap", name: "Tap", price: 1))
        #expect(await !sync.run(), "something is left for later")
        #expect(server.find(Price.self, "tap")?.name == "Tap", "another record does not wait")
        #expect(try await phone.entries().map(\.notBefore) == [phone.clock.value + 5_000])
        await sync.run()
        #expect(server.count("PUT /customers/anna") == 1, "not before its time")
        phone.clock.change { $0 += 5_000 }
        await sync.run()
        #expect(try await phone.entries().map(\.notBefore) == [phone.clock.value + 10_000])
        try await sync.endPauses()
        #expect(await sync.run())
        #expect(try await phone.entries() == [])
    }

    @Test(arguments: [true, false]) func `two versions wait for the owner, who keeps one of them`(keep: Bool) async throws {
        server.put(Customer(id: "c", version: 1, name: "Old"))
        await sync.run()
        server.put(Customer(id: "c", version: 2, name: "Theirs"))
        try await store.save(Customer(id: "c", version: 1, name: "Mine"))
        await sync.run()
        let parked = try #require(try await phone.entries().first)
        #expect(parked.code == "changed_elsewhere")
        let both = try #require(try await phone.seen(\.customers, "c"))
        #expect([both.value.name, both.server?.name] == ["Mine", "Theirs"])
        if keep { try await store.keepMine(parked.id) } else { try await store.discard(parked.id) }
        await sync.run()
        let kept = keep ? "Mine" : "Theirs"
        #expect(server.find(Customer.self, "c")?.name == kept)
        #expect(try await phone.seen(\.customers, "c")?.value.name == kept)
        #expect(try await phone.entries() == [])
    }

    @Test func `a record that was removed elsewhere can live on as a new one, also in what names it`() async throws {
        server.put(anna(1))
        await sync.run()
        server.put(anna(2), removed: true)
        try await store.save(anna(1) { $0.name = "Anna" })
        try await store.save(Document(id: "quote", customerId: "anna"))
        answer("PUT /documents/quote", problem(422, "unknown_customer"))
        await sync.run()
        try await store.keepMine(try await phone.entries().first { $0.record == "customer:anna" }?.id ?? 0)
        try await store.tryAgain(try await phone.entries().first { $0.record == "document:quote" }?.id ?? 0)
        await sync.run()
        let customers = try await phone.shown().customers
        #expect(customers.map(\.value.name) == ["Anna"])
        #expect(customers.first?.id != "anna")
        #expect(server.find(Document.self, "quote")?.customerId == customers.first?.id)
        #expect(try await phone.entries() == [])
    }

    // What comes in

    @Test func `the copy comes in pages and removals arrive`() async throws {
        server.state.change { $0.pageSize = 3 }
        for at in 0..<8 { server.put(Customer(id: "c\(at)", version: 1, name: "Customer \(at)")) }
        await sync.run()
        #expect(try await phone.shown().customers.count == 8)
        server.put(Customer(id: "c3", version: 2), removed: true)
        server.put(Customer(id: "c4", version: 2, name: "Four"))
        await sync.run()
        #expect(try await phone.shown().customers.count == 7)
        #expect(try await phone.seen(\.customers, "c4")?.value.name == "Four")
        #expect(try await store.value(Values.cursor) == String(server.state.value.counter))
    }

    @Test func `a first load that took too long begins again from the start`() async throws {
        server.state.change { ($0.pageSize, $0.beginAgain) = (2, 1) }
        for at in 0..<6 { server.put(Customer(id: "c\(at)", version: 1)) }
        await sync.run()
        #expect(try await phone.shown().customers.count == 6)
        #expect(try await store.value(Values.generation) == "1")
        #expect(!sync.status.value.noSignal)
    }

    @Test func `a page that breaks off is asked for again and nothing is half there`() async throws {
        server.put(anna(1))
        server.state.change { $0.losesAll = ["GET /changes"] }
        await sync.run()
        #expect(try await phone.shown().customers == [])
        server.state.change { $0.losesAll = [] }
        await sync.run()
        #expect(try await phone.shown().customers.map(\.value.name) == ["Anna Cole"])
    }

    @Test func `a waiting edit is never overwritten by what arrives`() async throws {
        server.put(anna(1))
        await sync.run()
        try await store.save(anna(1) { $0.name = "Mine" })
        answer("PUT /customers/anna", problem(500, "our_side"))
        server.put(anna(2) { $0.name = "Theirs" })
        await sync.run()
        let both = try #require(try await phone.seen(\.customers, "anna"))
        #expect([both.value.name, both.server?.name] == ["Mine", "Theirs"])
    }

    // Notes and files

    @Test func `a file that came too slowly is sent again later`() async throws {
        let note = try await store.startNote("note")
        try await addPhoto(note)
        try await store.saveNote(note, wantsDraft: false)
        answer("PUT /files/photo", problem(503, "too_slow"), problem(429, "too_many_requests"))
        for _ in 0..<3 {
            await sync.run()
            #expect(try await phone.entries().allSatisfy { !$0.parked })
            phone.later()
        }
        #expect(server.find(Capture.self, "note")?.photoIds == ["photo"])
        #expect(try await phone.entries() == [])
    }

    @Test func `files go before their note and stay here until the note is answered`() async throws {
        let note = try await store.startNote("note")
        try await addPhoto(note)
        try await store.changeNote(note) { $0.text = "New tap" }
        try await store.saveNote(note, wantsDraft: false)
        answer("PUT /files/photo", problem(503, "uploads_paused"))
        await sync.run()
        let photo = store.files.note("photo.jpg")
        #expect(sync.status.value.uploadsPaused)
        #expect(server.find(Capture.self, "note") == nil, "the note waits for its photo")
        #expect(store.files.isHere(photo))
        phone.later()
        await sync.run()
        let sent = server.calls.filter { $0.hasPrefix("PUT") }
        #expect(sent == ["PUT /files/photo", "PUT /files/photo", "PUT /captures/note"])
        #expect(server.find(Capture.self, "note")?.text == "New tap")
        #expect(!store.files.isHere(photo), "answered, so the phone does not need it")
        #expect(try await store.read { try $0.unsentCount() } == 0)
    }

    @Test func `a file that is gone is parked, and the note can go without it`() async throws {
        let note = try await store.startNote("note")
        try await addPhoto(note, sum: "00")
        try await store.changeNote(note) { $0.text = "Tap" }
        try await store.saveNote(note, wantsDraft: false)
        await sync.run()
        let parked = try #require(try await phone.entries().first { $0.parked })
        #expect(parked.code == "file_missing")
        try await store.discard(parked.id)
        await sync.run()
        #expect(server.find(Capture.self, "note")?.photoIds == [])
        #expect(try await phone.entries() == [])
    }

    @Test func `a photo that is ready after its note was deleted leaves nothing behind`() async throws {
        let photo = store.files.note("late.jpg")
        try store.files.write(Data([1]), to: photo)
        let row = FileRow(id: "late", kind: "photo", name: "late.jpg", sha256: "", size: 1)
        #expect(try await !store.addFile(row, to: "deleted") { _ in })
        #expect(!store.files.isHere(photo))
        #expect(try await store.file("late") == nil)
    }

    @Test func `a note that is thrown away takes its files with it`() async throws {
        let note = try await store.startNote("note")
        try await addPhoto(note)
        try await store.dropNote(note)
        #expect(!store.files.isHere(store.files.note("photo.jpg")))
        #expect(try await store.note(note) == nil)
        #expect(try await store.file("photo") == nil)
    }

    // Marks and removals

    @Test func `marks go in order, a quick undo is not sent, and an invoice waits for them`() async throws {
        let quote = Document(id: "quote", version: 1, state: States.issued, number: "Q-0001", lines: [line])
        server.put(quote)
        await sync.run()
        try await store.mark(quote, "accepted")
        #expect(try await phone.seen(\.documents, "quote")?.value.state == States.accepted)
        try await store.mark(quote, "undo")
        #expect(try await phone.entries() == [])
        try await store.mark(quote, "accepted")
        let made = try await store.makeInvoice(quote, days: 14)
        #expect(try await phone.seen(\.documents, made)?.value.kind == Kinds.invoice)
        let invoice = Document(id: made, version: 1, kind: Kinds.invoice)
        answer("POST /documents/quote/invoice", Reply(status: 200, text: try invoice.record.text()))
        await sync.run()
        let sent = server.calls.filter { $0.hasPrefix("POST") }
        #expect(sent == ["POST /documents/quote/mark", "POST /documents/quote/invoice"])
        #expect(server.find(Document.self, "quote")?.state == States.accepted)
        #expect(try await phone.seen(\.documents, made)?.waiting == false)
    }

    @Test func `what never left the phone is removed without a word`() async throws {
        try await store.save(anna)
        try await store.remove(.customer, "anna")
        #expect(try await phone.entries() == [])
        #expect(try await phone.shown().customers == [])
        server.put(anna(1))
        await sync.run()
        try await store.remove(.customer, "anna")
        #expect(try await phone.shown().customers == [])
        await sync.run()
        #expect(server.find(Customer.self, "anna") == nil)
        #expect(try await phone.entries() == [])
    }

    @Test func `a mark that was refused while its document was missing goes on when it is back`() async throws {
        let quote = Document(id: "quote", version: 1, state: States.issued, number: "Q-0001")
        server.put(quote)
        await sync.run()
        try await store.mark(quote, States.accepted)
        answer("POST /documents/quote/mark", problem(404, "not_found"))
        await sync.run()
        #expect(try await phone.entries().map(\.parked) == [true])
        try await store.isBack("quote")
        await sync.run()
        #expect(server.find(Document.self, "quote")?.state == States.accepted)
        #expect(try await phone.entries() == [])
    }

    // Sign-in and versions of the app

    @Test func `an old app and an ended sign-in stop everything and lose nothing`() async throws {
        try await store.save(anna)
        answer("PUT /customers/anna", problem(426, "update_needed"))
        #expect(await sync.run())
        #expect(sync.status.value.updateNeeded)
        #expect(try await phone.entries().map(\.maybeArrived) == [false], "it was not taken")
        phone.file.write(Secrets())
        let out = try phone.again()
        await out.sync.run()
        #expect(try await out.seen(\.customers, "anna")?.value.name == "Anna Cole")
        out.file.write(signedIn())
        let back = try out.again()
        await back.sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "Anna Cole")
    }

    /// The same phone after a sign-in whose business is not known yet.
    private func signIn(_ answers: Reply?...) throws -> Phone {
        phone.file.write(signedIn(checked: false))
        server.state.change { $0.instead["GET /profile"] = answers }
        return try phone.again()
    }

    private var profile: Reply { get throws { Reply(status: 200, text: try Profile(id: "business", version: 1).record.text()) } }

    @Test func `a sign-in whose first question failed goes on with the next sync, and sends nothing before`() async throws {
        let phone = try signIn(problem(503, "busy"), profile)
        try await phone.account.beforeSignIn()
        try await phone.store.save(anna)
        #expect(await !phone.sync.run(), "there is something to try again")
        #expect(phone.sync.status.value.noSignal)
        #expect(server.calls == ["GET /profile"])
        await phone.sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "Anna Cole")
        #expect(!phone.sync.status.value.noSignal)
    }

    @Test func `an old app asks once and then leaves the server alone until it is opened again`() async throws {
        let old = Array(repeating: Optional(problem(426, "update_needed")), count: 20)
        server.state.change { ($0.instead["GET /changes"], $0.instead["PUT /customers/anna"]) = (old, old) }
        try await store.save(anna)
        await phone.courier.whileOpen()
        #expect(server.calls.count == 1)
        await sync.run()
        #expect(server.calls.count == 1, "not in the background either")
        await phone.courier.whileOpen()
        #expect(server.calls.count == 2)
        #expect(try await phone.entries().count == 1)
    }

    @Test func `an open app sends a change at once and stops when it is closed`() async throws {
        store.onAdded { [courier = phone.courier] in courier.ask() }
        let open = Task { [courier = phone.courier] in await courier.whileOpen() }
        while server.count("GET /restore") == 0 { try await Task.sleep(for: .milliseconds(5)) }
        try await store.save(anna)
        while server.find(Customer.self, "anna") == nil { try await Task.sleep(for: .milliseconds(5)) }
        open.cancel()
        await open.value
    }

    // While sending

    @Test func `an edit in the moment of sending waits behind it and arrives too`() async throws {
        try await store.save(changed(anna) { $0.name = "An" })
        let edited = changed(anna) { $0.phone = "1" }
        server.state.change { $0.meanwhile["PUT /customers/anna"] = { [store] in try await store.save(edited) } }
        await sync.run()
        #expect(server.find(Customer.self, "anna") == changed(edited) { $0.version = 2 })
        #expect(try await phone.entries() == [])
    }

    @Test func `an edit behind a refused one repairs it`() async throws {
        try await store.save(Document(id: "quote", about: "Tap", lines: [line]))
        answer("PUT /documents/quote", problem(422, "unknown_item"))
        server.state.change {
            $0.meanwhile["PUT /documents/quote"] = { [store] in
                guard let draft = try await store.find(Document.self, "quote") else { return }
                try await store.changeDraft(draft) { $0.lines = [] }
            }
        }
        await sync.run()
        #expect(server.find(Document.self, "quote")?.lines == [])
        #expect(try await phone.entries() == [])
    }

    @Test func `an answer that cannot be read is like a lost one`() async throws {
        try await store.save(anna)
        try await store.save(Price(id: "tap", name: "Tap", price: 1))
        let strange = ["<html>", #"{"id":[]}"#, ""]
        server.state.change { $0.instead["PUT /customers/anna"] = strange.map { Reply(status: 200, text: $0) } }
        for _ in strange {
            await sync.run()
            #expect(try await phone.entries().map(\.parked) == [false])
            phone.later()
        }
        #expect(server.find(Price.self, "tap")?.name == "Tap", "the others went on")
        await sync.run()
        #expect(server.find(Customer.self, "anna")?.name == "Anna Cole")
        let page = Reply(status: 200, text: "<html>")
        answer("POST /restore/close", page, page, page)
        guard case .noSignal = await Online(api: phone.api, store: store).closeCheck() else {
            Issue.record("an unreadable answer was taken")
            return
        }
        #expect(try await store.value(Values.restore) == SmallServer.restoreText, "nothing unreadable is kept")
    }

    // Two devices

    @Test func `business details are saved on the newest version only while its content was seen`() async throws {
        server.put(Profile(id: "business", version: 1, address: "2 Mill Lane"))
        await sync.run()
        let opened = changed(try #require(try await phone.shown().profile).value) { $0.remindQuoteDays = 3 }
        server.put(changed(opened) { $0.version = 2 })  // the smaller change of this phone was saved meanwhile
        await sync.run()
        #expect(try await store.base(for: opened) == 2)
        server.put(changed(opened) { ($0.version, $0.address) = (3, "Another device's") })
        await sync.run()
        #expect(try await store.base(for: opened) == 0, "the server never has this one, so it says no")
    }

    @Test func `a sheet that was open while another device changed the same line leads to two versions`() async throws {
        server.put(Document(id: "quote", version: 1, lines: [line]))
        await sync.run()
        let opened = try #require(try await store.find(Document.self, "quote"))
        server.put(Document(id: "quote", version: 2, lines: [changed(line) { $0.quantity = "9" }]))
        await sync.run()
        try await store.changeDraft(opened) { $0.lines[0].quantity = "3" }
        await sync.run()
        #expect(server.find(Document.self, "quote")?.lines.map(\.quantity) == ["9"])
        #expect(try await phone.entries().map(\.code) == ["changed_elsewhere"])
        #expect(try await store.find(Document.self, "quote")?.lines.map(\.quantity) == ["3"])
    }

    @Test func `a sheet that was open while another device changed something else keeps both`() async throws {
        server.put(Document(id: "quote", version: 1, about: "Tap", lines: [line]))
        await sync.run()
        let opened = try #require(try await store.find(Document.self, "quote"))
        server.put(Document(id: "quote", version: 2, about: "Changed on the PC", lines: [line]))
        await sync.run()
        try await store.changeDraft(opened) { $0.notes = "Mine" }
        await sync.run()
        let saved = server.find(Document.self, "quote")
        #expect([saved?.about, saved?.notes] == ["Changed on the PC", "Mine"])
        #expect(try await phone.entries() == [])
    }

    @Test func `days of the reminders that were changed elsewhere are not overwritten`() async throws {
        server.put(Profile(id: "business", version: 1, remindQuoteDays: 7))
        await sync.run()
        let opened = try #require(try await phone.shown().profile).value
        server.put(Profile(id: "business", version: 2, remindQuoteDays: 9))
        await sync.run()
        try await store.changeReminders(opened, quoteDays: 3, invoiceDays: 1)
        await sync.run()
        let parked = try #require(try await phone.entries().first)
        #expect(parked.code == "changed_elsewhere")
        #expect(server.find(Profile.self, "business")?.remindQuoteDays == 9)
        let now = try #require(try await phone.shown().profile?.server)
        try await store.discard(parked.id)
        try await store.changeReminders(now, quoteDays: 3, invoiceDays: 1)
        #expect(try await phone.entries().map(\.base) == [2])
    }

    // Whose copy this is

    @Test func `a sync that is stopped by the sign-out writes nothing afterwards`() async throws {
        try await store.put(Values.business, "business")
        try await store.save(anna)
        server.put(Customer(id: "other", version: 1))
        answer("POST /devices/device-1/remove", Reply(status: 200, text: #"{"done":true}"#))
        let (asked, asking) = AsyncStream.makeStream(of: Void.self)
        let (answers, answering) = AsyncStream.makeStream(of: Void.self)
        server.state.change {
            $0.meanwhile["GET /changes"] = {
                asking.finish()
                for await _ in answers {}
            }
        }
        let running = Task { [sync] in await sync.run() }
        for await _ in asked {}
        let leaving = Task { [account = phone.account] in try await account.signOut(removeCopy: true) }
        while server.state.value.stopped == 0 { try await Task.sleep(for: .milliseconds(5)) }
        #expect(try await phone.entries().count == 1, "nothing is removed under a running sync")
        answering.finish()
        _ = await running.value
        try await leaving.value
        let (left, unsent) = try await store.read { try ($0.rows(copy: 0) + $0.rows(copy: 1), $0.unsentCount()) }
        #expect(left == [])
        #expect(unsent == 0)
        #expect(try await store.value(Values.business) == nil)
        #expect(try await store.value(Values.generation) == nil)
        #expect(phone.account.notTold.value == nil)
    }

    @Test func `a copy without an owner is not used for the next account`() async throws {
        let counter = server.state.value.counter
        try await store.write { work in
            try work.putServer(Customer(id: "old", version: 1, name: "Somebody else's").record, change: 1)
            try work.put(Values.generation, "1")  // the removal of the copy was cut short
            try work.put(Values.cursor, String(counter))
        }
        let phone = try signIn(profile)
        try await phone.account.beforeSignIn()
        try await phone.store.save(anna)  // written after the sign-in, before the first answer
        await phone.sync.run()
        #expect(try await phone.seen(\.customers, "old") == nil)
        #expect(server.find(Customer.self, "anna")?.name == "Anna Cole")
        #expect(try await phone.store.value(Values.business) == "business")
    }

    @Test func `unsent work without an owner goes only after a question`() async throws {
        try await store.save(anna)
        let phone = try signIn(profile)
        try await phone.account.beforeSignIn()
        await phone.sync.run()
        #expect(phone.account.otherBusiness.value == "business")
        #expect(server.find(Customer.self, "anna") == nil)
        try await phone.account.startAgain(with: "business")
        await phone.sync.run()
        #expect(server.find(Customer.self, "anna") == nil)
        #expect(phone.account.otherBusiness.value == nil)
        #expect(try await phone.store.read { try $0.unsentCount() } == 0)
    }

    @Test func `a sign-out that the server did not hear of names the page for it`() async throws {
        let device = Device(id: "device-1", name: "Phone", platform: "ios", createdAt: "", thisOne: true, canApprove: true)
        let me = Me(
            email: "a@example.test", business: "Hill", timezone: "Europe/London", device: device, codesLeft: 9,
            hasSecondContact: false, accountPage: "https://x.test/account", supportEmail: "")
        try await store.put(Values.me, Wire.text(me))
        answer("POST /devices/device-1/remove", problem(503, "busy"))
        try await phone.account.signOut(removeCopy: true)
        #expect(phone.account.notTold.value == "https://x.test/account")
        #expect(phone.vault.session == nil)
    }
}
