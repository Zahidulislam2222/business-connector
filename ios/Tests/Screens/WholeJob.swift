import CryptoKit
import XCTest

/// One whole job as an owner does it, with the real app and our own server on the same computer (Tests/server.py).
/// Only the unlock is simulated, because a simulator has no Secure Enclave.
@MainActor
final class WholeJob: XCTestCase {
    private let app = XCUIApplication()
    private let words = ProcessInfo.processInfo.environment
    /// What Apple's accessibility check found. All of it is wanted, so the job goes on until the end.
    private var findings: [String] = []

    override func setUp() async throws {
        continueAfterFailure = false
    }

    // Small steps

    private func field(_ name: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(
            format: "label == %@ AND (elementType == %d OR elementType == %d)", name,
            XCUIElement.ElementType.textField.rawValue, XCUIElement.ElementType.textView.rawValue)).firstMatch
    }

    private func show(_ element: XCUIElement, _ name: String) {
        XCTAssertTrue(element.waitForExistence(timeout: 20) || scroll(to: element), "not found: \(name)")
        if !element.isHittable { _ = scroll(to: element) }
        // Under the main action a line counts as reachable, but the tap would hit the main action.
        if element.frame.midY > app.frame.height * 0.7 { app.swipeUp(velocity: .slow) }
    }

    @discardableResult private func scroll(to element: XCUIElement) -> Bool {
        for down in [true, false] {
            for _ in 0..<12 {
                if element.exists, element.isHittable { return true }
                if down { app.swipeUp(velocity: .slow) } else { app.swipeDown(velocity: .slow) }
            }
        }
        return false
    }

    private func tap(_ name: String) {
        let button = app.buttons[name].firstMatch
        show(button, name)
        button.tap()
    }

    private func write(_ text: String, in name: String) {
        let field = field(name)
        show(field, name)
        field.tap()
        if !app.keyboards.firstMatch.waitForExistence(timeout: 5) { field.tap() }
        if let old = field.value as? String, !old.isEmpty {
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: old.count))
        }
        field.typeText(text)
    }

    private func see(_ text: String, seconds: TimeInterval = 30) {
        let found = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", text)).firstMatch
        XCTAssertTrue(found.waitForExistence(timeout: seconds), "not shown: \(text)")
    }

    private func comes(_ what: String, _ element: XCUIElement, seconds: TimeInterval) -> Bool {
        let state = XCTNSPredicateExpectation(predicate: NSPredicate(format: what), object: element)
        return XCTWaiter().wait(for: [state], timeout: seconds) == .completed
    }

    private func picture(_ name: String) {
        let picture = XCTAttachment(screenshot: app.screenshot())
        picture.name = name
        picture.lifetime = .keepAlways
        add(picture)
    }

    /// The tabs are below, or at the side on a phone with a short screen, where they are ordinary buttons.
    private func open(_ tab: String) {
        let below = app.tabBars.buttons[tab].firstMatch
        let button = below.waitForExistence(timeout: 3) ? below : app.buttons[tab].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 20), "no tab \(tab)")
        button.tap()
    }

    private func back() {
        let button = app.buttons["BackButton"].firstMatch
        (button.exists ? button : app.navigationBars.buttons.firstMatch).tap()
    }

    /// The code of an authenticator app (RFC 6238).
    private func code(_ secret: String) -> String {
        let signs = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
        var (bits, count, key) = (0, 0, Data())
        for sign in secret.uppercased() {
            guard let value = signs.firstIndex(of: sign) else { continue }
            (bits, count) = (bits << 5 | value, count + 5)
            if count >= 8 {
                count -= 8
                key.append(UInt8(bits >> count & 0xFF))
                bits &= (1 << count) - 1
            }
        }
        let step = UInt64(Date.now.timeIntervalSince1970 / 30)
        let moment = Data((0..<8).reversed().map { UInt8(step >> ($0 * 8) & 0xFF) })
        let sum = Array(HMAC<Insecure.SHA1>.authenticationCode(for: moment, using: SymmetricKey(data: key))).map(Int.init)
        let at = sum[19] & 15
        let number = ((sum[at] & 127) << 24 | sum[at + 1] << 16 | sum[at + 2] << 8 | sum[at + 3]) % 1_000_000
        return String(format: "%06d", number)
    }

    /// Into a field of the web page. The keyboard may lie on it; then the page is pushed up a little, as a person does.
    private func type(_ text: String, into field: XCUIElement) {
        for _ in 0..<6 {
            field.tap()
            if comes("hasKeyboardFocus == true", field, seconds: 3) { return field.typeText(text) }
            let middle = app.webViews.firstMatch.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.3))
            middle.press(forDuration: 0.05, thenDragTo: middle.withOffset(CGVector(dx: 0, dy: -120)))
        }
        XCTFail("no keyboard for \(field)")
    }

    private func signIn() throws {
        let email = try XCTUnwrap(words["BC_EMAIL"], "start Tests/server.py and hand its account to the test")
        let password = try XCTUnwrap(words["BC_PASSWORD"])
        let secret = try XCTUnwrap(words["BC_CODE_SECRET"])
        tap("Sign in")
        let page = app.webViews.firstMatch
        let first = page.textFields.firstMatch
        XCTAssertTrue(first.waitForExistence(timeout: 60), "the sign-in page did not open")
        type(email, into: first)
        type(password, into: page.secureTextFields.firstMatch)
        type(code(secret) + "\n", into: page.textFields.element(boundBy: 1))
        let allow = page.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Allow'")).firstMatch
        // The browser may ask to keep the password. Its question lies over the page and hides it from the test.
        let keep = app.buttons["Not Now"].firstMatch
        for _ in 0..<15 {
            if keep.waitForExistence(timeout: 2) { keep.tap() } else if allow.exists { break }
        }
        XCTAssertTrue(allow.waitForExistence(timeout: 10), "the permission page did not come")
        picture("02 permission in the browser")
        if !allow.isHittable { page.swipeUp() }
        allow.tap()
    }

    // The job

    func testWholeJobFromSignInToPaid() throws {
        app.launchArguments = ["-simulated-unlock", "yes"]
        app.launch()
        see("From a spoken note to a quote")
        picture("01 welcome")
        try signIn()

        // Business details: legal name and payment words need the owner's approval.
        tap("Business details")
        write("Hill Plumbing Ltd", in: "Legal name")
        write("2 Mill Lane, Leeds LS1 4AB", in: "Address")
        write("Bank transfer to 00-00-00 00000000", in: "How to pay")
        picture("03 business details")
        try audit("03 business details")
        tap("Save")
        see("You approve exactly this")
        picture("04 approve details")
        try audit("04 approve details")
        tap("Approve")
        see("AI can turn a note into a quote draft", seconds: 40)

        // One price and one customer.
        open("Prices")
        tap("Add a price")
        write("Kitchen tap", in: "What is it?")
        write("89.50", in: "Price in £")
        tap("Save")
        see("£89.50")
        picture("05 prices")
        open("Customers")
        tap("Add a customer")
        write("Anna Cole", in: "Name")
        write("9 High Street, Leeds LS2 7AA", in: "Address")
        tap("Save")
        see("Anna Cole")
        picture("06 customers")

        // The owner agrees to AI, types a note, and gets a draft.
        open("Jobs")
        tap("Read about AI drafts")
        picture("07 what AI gets")
        try audit("07 what AI gets")
        tap("I agree. Switch AI drafts on")
        see("AI drafts are on.")
        back()
        tap("Type a note")
        write("Job for Anna Cole. Two kitchen taps and one old pipe to take away.", in: "What is the job?")
        picture("08 note")
        // The page moves the keyboard away when it is pulled down, and the photo buttons come free.
        let above = app.coordinate(withNormalizedOffset: CGVector(dx: 0.4, dy: 0.25))
        above.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.4, dy: 0.95)))
        XCTAssertTrue(app.keyboards.firstMatch.waitForNonExistence(timeout: 10), "the keyboard stays")
        try audit("08 note")
        tap("Save note")
        see("Draft made by AI", seconds: 90)
        picture("09 jobs")
        app.buttons.matching(NSPredicate(format: "label CONTAINS 'Draft made by AI'")).firstMatch.tap()
        see("Made by AI. Check every line.")
        picture("10 draft")
        try audit("10 draft")

        // AI found no price for one line, and this app never guesses one.
        let pipe = app.buttons.matching(NSPredicate(format: "label CONTAINS 'Take away old pipe'")).firstMatch
        show(pipe, "the line without a price")
        pipe.tap()
        write("25", in: "Price in £")
        picture("11 line")
        try audit("11 line")
        tap("Done")
        see("£204.00")
        tap("Look and issue")
        see("This is the whole paper", seconds: 60)
        picture("12 look and issue")
        try audit("12 look and issue")
        app.buttons["Issue"].firstMatch.tap()
        see("Issued, no answer yet", seconds: 60)
        see("Share the PDF", seconds: 90)
        picture("13 issued quote")
        try audit("13 issued quote")

        // The customer said yes: an invoice, and a message about it.
        tap("Accepted")
        tap("Make an invoice")
        see("Invoice draft")
        let next = app.buttons["Look and issue"].firstMatch
        XCTAssertTrue(next.waitForExistence(timeout: 20))
        XCTAssertTrue(comes("isEnabled == true", next, seconds: 60), "the invoice draft cannot be issued")
        next.tap()
        see("This is the whole paper", seconds: 60)
        app.buttons["Issue"].firstMatch.tap()
        see("Issued, not paid yet", seconds: 60)
        see("Share the PDF", seconds: 90)
        tap("Write a message")
        tap("Make the message")
        XCTAssertTrue(app.buttons["I sent it"].waitForExistence(timeout: 60))
        picture("14 message")
        try audit("14 message")
        tap("I sent it")
        tap("Paid")
        XCTAssertTrue(app.buttons["Undo"].waitForExistence(timeout: 20))
        picture("15 paid invoice")

        // All of it is still here after a new start.
        app.terminate()
        app.launch()
        open("Documents")
        tap("All")
        see("Invoiced")
        see("Paid")
        try look(around: "light")
        XCUIDevice.shared.appearance = .dark
        try look(around: "dark")
        XCUIDevice.shared.appearance = .light
        app.terminate()
        app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        try look(around: "largest text")
        app.terminate()
        app.launchArguments.removeLast(2)
        app.launch()
        XCUIDevice.shared.orientation = .landscapeLeft
        try look(around: "turned")
        XCUIDevice.shared.orientation = .portrait
        XCTAssertEqual(findings, [], "accessibility")
    }

    /// The main screens once more, with Apple's own check for people who see or tap less well.
    private func look(around how: String) throws {
        for name in ["Jobs", "Documents", "Customers", "Prices", "More"] {
            open(name)
            if name == "Documents" { tap("All") }
            picture("\(how) \(name)")
            try audit("\(how) \(name)")
        }
        open("Documents")
        let paper = app.buttons.matching(NSPredicate(format: "label CONTAINS 'Anna Cole'")).firstMatch
        show(paper, "a document")
        paper.tap()
        see("Kitchen taps")
        picture("\(how) paper")
        try audit("\(how) paper")
        back()
        open("More")
        tap("Settings")
        picture("\(how) settings")
        try audit("\(how) settings")
        back()
    }

    /// Printed at once, so that it is also there when the job stops before its end. Three things do not fail the job:
    /// what the keyboard covers, words that scroll inside a field of one line, and "Dynamic Type partially
    /// unsupported". The last one also names words that only left the screen when the text grew; for it, the main
    /// screens are looked at with the largest text.
    private func audit(_ place: String) throws {
        let keyboard = app.keyboards.firstMatch
        let covered = keyboard.exists ? keyboard.frame : .null
        try app.performAccessibilityAudit { issue in
            let element = issue.element
            let line = "\(place): \(issue.compactDescription) | \(element?.label ?? "-")"
            let known = issue.auditType == .dynamicType
                || issue.auditType == .textClipped && element?.elementType == .textField
                || element?.frame.intersects(covered) == true
            print("AUDIT\(known ? " (known)" : "") \(line)")
            if !known { self.findings.append(line) }
            return true
        }
    }
}
