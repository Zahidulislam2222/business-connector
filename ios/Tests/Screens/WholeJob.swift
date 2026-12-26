import CryptoKit
import UIKit
import XCTest

/// One whole job as an owner does it, with the real app and our own server on the same computer (Tests/server.py).
/// Only the unlock is simulated, because a simulator has no Secure Enclave.
@MainActor
final class WholeJob: XCTestCase {
    private let app = XCUIApplication()
    private let words = ProcessInfo.processInfo.environment
    /// What Apple's accessibility check found. All of it is wanted, so the job goes on until the end.
    private var findings: [String] = []
    private var blackClocks: [String] = []

    override func setUp() async throws {
        continueAfterFailure = false
    }

    // Small steps

    private func field(_ name: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(
            format: "label == %@ AND (elementType == %d OR elementType == %d)", name,
            XCUIElement.ElementType.textField.rawValue, XCUIElement.ElementType.textView.rawValue)).firstMatch
    }

    /// Brings something between the bars. Under the main action it would count as reachable, but a tap would hit the
    /// main action. "Hittable" is not asked, because plain words never are.
    private func show(_ element: XCUIElement, _ name: String) {
        XCTAssertTrue(element.waitForExistence(timeout: 10) || scroll(to: element), "not found: \(name)")
        if bars.contains(where: { holds($0, name) }) { return }
        for _ in 0..<12 {
            let (top, bottom) = free
            let middle = element.frame.midY
            if middle > top + 10, middle < bottom - 10 { return }
            drag((top + bottom) / 2 - middle)
            if !element.exists || abs(element.frame.midY - middle) < 1 { return }  // the end of the list
        }
    }

    /// Moves the list by this much, but not farther than the bars allow. Apple's own swipe does nothing on a turned phone.
    private func drag(_ way: CGFloat) {
        let (top, bottom) = free
        let reach = min(abs(way), (bottom - top) * 0.8)
        let middle = app.coordinate(withNormalizedOffset: .zero)
            .withOffset(CGVector(dx: app.frame.width * 0.4, dy: (top + bottom) / 2))
        let half = CGVector(dx: 0, dy: way < 0 ? -reach / 2 : reach / 2)
        middle.withOffset(CGVector(dx: 0, dy: -half.dy))
            .press(forDuration: 0.05, thenDragTo: middle.withOffset(half), withVelocity: .slow, thenHoldForDuration: 0.2)
    }

    /// What lies over the list: the band, the main action, the tabs, the keyboard. Behind a sheet, which is known by its
    /// "Go back", the main action and the tabs of the page are still listed, but cover nothing.
    private var bars: [XCUIElement] {
        let bands = app.navigationBars.allElementsBoundByIndex
        let below = [app.otherElements["dock"].firstMatch, app.tabBars.firstMatch]
        let sheet = app.navigationBars.buttons["Go back"].firstMatch.exists
        return (bands + (sheet ? [] : below) + [app.keyboards.firstMatch]).filter(\.exists)
    }

    private func holds(_ bar: XCUIElement, _ name: String) -> Bool {
        bar.descendants(matching: .any).matching(NSPredicate(format: "label == %@", name)).firstMatch.exists
    }

    /// The height between the bars, where a tap reaches the list.
    private var free: (top: CGFloat, bottom: CGFloat) {
        var (top, bottom) = (app.frame.minY, app.frame.maxY)
        for bar in bars.map(\.frame) where bar.width > app.frame.width / 3 {  // the tabs may also stand at the side
            if bar.midY < app.frame.height / 3 { top = max(top, bar.maxY) } else { bottom = min(bottom, bar.minY) }
        }
        // On an upright phone a row of suggestions lies above what counts as the keyboard, but not above a number pad.
        let keyboard = app.keyboards.firstMatch
        if keyboard.exists, app.frame.height > app.frame.width, keyboard.keys.count > 20 {
            bottom = min(bottom, keyboard.frame.minY - 44)
        }
        return (top, bottom)
    }

    @discardableResult private func scroll(to element: XCUIElement) -> Bool {
        for down in [true, false] {
            for _ in 0..<12 {
                if element.exists { return true }
                drag(down ? -(free.bottom - free.top) * 0.8 : (free.bottom - free.top) * 0.8)
            }
        }
        return false
    }

    private func tap(_ name: String) {
        let button = app.buttons[name].firstMatch
        show(button, name)
        button.tap()
    }

    /// A button that is known by a part of its words.
    private func tap(part: String) {
        let button = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", part)).firstMatch
        show(button, part)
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
        enter(text, in: field)
    }

    /// A slow phone loses the first letters while the keyboard comes. A person sees that and types again.
    private func enter(_ text: String, in field: XCUIElement) {
        for _ in 0..<3 {
            field.typeText(text)
            func there() -> String { field.value as? String ?? "" }
            let secret = field.elementType == .secureTextField  // shows dots
            if waits(3, { secret ? there().count == text.count : there() == text }) { return }
            print("LETTERS LOST: \(there().count) of \(text.count) are there")
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: there().count + 3))
        }
        XCTFail("letters are lost while typing")
    }

    private func see(_ text: String, seconds: TimeInterval = 30) {
        let found = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", text)).firstMatch
        XCTAssertTrue(found.waitForExistence(timeout: seconds), "not shown: \(text)")
    }

    private func comes(_ what: String, _ element: XCUIElement, seconds: TimeInterval) -> Bool {
        let state = XCTNSPredicateExpectation(predicate: NSPredicate(format: what), object: element)
        return XCTWaiter().wait(for: [state], timeout: seconds) == .completed
    }

    private func waits(_ seconds: Int, _ until: () -> Bool) -> Bool {
        for _ in 0..<seconds {
            if until() { return true }
            sleep(1)
        }
        return until()
    }

    /// The simulated iPhone Duo stays upright, whatever a test asks. It is known by its tabs, which stand above each other.
    /// There nothing turned is looked at, and the log says so. Every other phone must turn.
    private func turn() -> Bool {
        let (first, last) = (app.buttons["Jobs"].firstMatch, app.buttons["More"].firstMatch)
        XCTAssertTrue(first.waitForExistence(timeout: 20) && last.exists, "no tabs")
        let duo = abs(first.frame.midX - last.frame.midX) < 20 && last.frame.midY - first.frame.midY > 100
        XCUIDevice.shared.orientation = .landscapeLeft
        if waits(10, { self.app.frame.width > self.app.frame.height }) { return true }
        print("NOT TURNED: this phone was looked at upright only")
        XCTAssertTrue(duo, "the phone does not turn")
        return false
    }

    private func picture(_ name: String) {
        sleep(1)  // what still moves is blurred, and a pressed button is pale
        let shot = screenshot()
        let picture = XCTAttachment(screenshot: shot)
        picture.name = name
        picture.lifetime = .keepAlways
        add(picture)
        // A phone with a short screen has the clock at the side. iOS chooses its color, and is sometimes late by some
        // seconds. What was found to stop that costs too much (ios/README.md), so a few
        // black clocks are known, but not many.
        if app.frame.height > app.frame.width, app.frame.height < app.frame.width * 1.6 {
            let clock = contrast(shot.image, CGRect(x: app.frame.width - 72, y: 84, width: 48, height: 18))
            print(String(format: "CLOCK %.1f to 1 on: \(name)", clock))
            if clock < 4.5 { blackClocks.append(name) }
        }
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
            if comes("hasKeyboardFocus == true", field, seconds: 3) { return enter(text, in: field) }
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
        let number = page.textFields.element(boundBy: 1)
        type(code(secret), into: number)
        number.typeText("\n")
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
        // AI writes one. The page is left while it does, and its words must be there later, not those of the template.
        tap("Write a message")
        tap(part: "AI (")
        tap("Make the message")
        see("The message is being written.")
        back()
        tap("Write a message")
        XCTAssertTrue(app.buttons["I sent it"].waitForExistence(timeout: 90))
        let words = field("Message")
        XCTAssertTrue(comes("value CONTAINS 'Could you have a look'", words, seconds: 20), "the words of AI are lost")
        tap("Make another message")
        tap("Make the message")
        XCTAssertTrue(comes("value CONTAINS 'INV-0001'", words, seconds: 60), "no message from the template")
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
        XCTAssertGreaterThan(light, 0.5, "the light look is not light")
        try look(around: "light")
        try set(look: "dark")
        if !isDark() {
            findings.append("the look does not change while the app is open")
            app.terminate()
            app.launch()
            XCTAssertTrue(isDark(), "the dark look is not dark, also after a new start")
        }
        try look(around: "dark")
        try set(look: "light")
        app.terminate()
        app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        try look(around: "largest text")
        try forms("largest text")
        let turns = turn()
        if turns { try look(around: "turned, largest text") }
        app.terminate()
        app.launchArguments.removeLast(2)
        app.launch()
        if turns {
            try look(around: "turned")
            open("Jobs")
            tap("Type a note")
            typeNote("turned")
        }
        XCUIDevice.shared.orientation = .portrait
        XCTAssertTrue(waits(10) { self.app.frame.height > self.app.frame.width }, "the phone is not upright again")
        open("Jobs")
        tap("Type a note")
        typeNote("upright")
        print("CLOCK black on \(blackClocks.count): \(blackClocks)")
        XCTAssertEqual(findings, [], "accessibility")
        XCTAssertFalse(blackClocks.contains("01 welcome"), "the clock is black from the start")
        XCTAssertLessThan(blackClocks.count, 8, "clocks that cannot be read: \(blackClocks)")
    }

    /// `XCUIDevice.appearance` does nothing when xcodebuild starts the tests (Apple's forum, thread 812656). So the wish
    /// goes into a file of the Mac, and gates.sh switches the simulator.
    private func set(look: String) throws {
        let file = try XCTUnwrap(words["BC_LOOK"], "start the test with gates.sh")
        try look.write(toFile: file, atomically: true, encoding: .utf8)
    }

    /// How light the screen is, from 0 to 1.
    private var light: Double {
        guard let image = app.screenshot().image.cgImage,
              let ground = CGContext(
                data: nil, width: 16, height: 16, bitsPerComponent: 8, bytesPerRow: 64, space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return -1 }
        ground.draw(image, in: CGRect(x: 0, y: 0, width: 16, height: 16))
        guard let dots = ground.data?.assumingMemoryBound(to: UInt8.self) else { return -1 }
        return Double((0..<1024).filter { $0 % 4 != 3 }.reduce(0) { $0 + Int(dots[$1]) }) / (768 * 255)
    }

    private func isDark() -> Bool {
        for _ in 0..<20 {
            if light < 0.4 { return true }
            sleep(1)
        }
        print("LOOK: \(light)")
        return false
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
        XCTAssertTrue(app.buttons["Share the PDF"].waitForExistence(timeout: 20) || scroll(to: app.buttons["Share the PDF"]))
        picture("\(how) paper")
        try audit("\(how) paper")
        if how == "light" {  // once by the swipe from the edge
            app.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0.5))
                .press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)))
            XCTAssertTrue(app.navigationBars["Documents"].waitForExistence(timeout: 10), "the swipe does not go back")
        } else {
            back()
        }
        open("More")
        tap("Settings")
        picture("\(how) settings")
        try audit("\(how) settings")
        if how == "light" { scroll(upAndDown: 3) }
        back()
    }

    /// To the end and back in steps of different size, because a page once froze at one place only.
    private func scroll(upAndDown times: Int) {
        for turn in 0..<times {
            for way in [-1.0, 1.0] {
                for step in 0..<4 {
                    drag(way * (110 + CGFloat(turn * 37 + step * 23)))
                    let start = Date()
                    XCTAssertTrue(app.staticTexts["Settings"].firstMatch.exists, "the page is gone")
                    XCTAssertLessThan(Date().timeIntervalSince(start), 20, "the page does not answer")
                }
            }
        }
    }

    /// The forms of the job once more. The draft is thrown away at the end.
    private func forms(_ how: String) throws {
        func page(_ name: String) throws {
            picture("\(how) \(name)")
            try audit("\(how) \(name)")
        }
        open("Jobs")
        tap("Type a note")
        XCTAssertTrue(field("What is the job?").waitForExistence(timeout: 20))
        try page("note")
        typeNote(how)
        open("Documents")
        tap("New quote")
        see("Choose a customer")
        try page("draft")
        tap("Add by hand")
        XCTAssertTrue(app.buttons["Go back"].waitForExistence(timeout: 20))
        try page("line")
        tap("Go back")
        tap("Add from the price list")
        tap(part: "Kitchen tap")
        tap(part: "Choose a customer")
        tap(part: "Anna Cole")
        tap("Look and issue")
        see("This is the whole paper", seconds: 60)
        try page("look and issue")
        back()
        tap("Discard")
        agree("Discard")
        // The list may be at its end, and a long one makes only what is near. So the page itself is asked for.
        XCTAssertTrue(app.navigationBars["Documents"].waitForExistence(timeout: 20), "the draft is not gone")
        let paper = app.buttons.matching(NSPredicate(format: "label CONTAINS 'INV-0001'")).firstMatch
        show(paper, "the invoice")
        paper.tap()
        tap("Write a message")
        XCTAssertTrue(field("Message").waitForExistence(timeout: 20))
        try page("message")
        back()
        back()
    }

    /// Answers the question of an alert. A tap while it still opens can get lost.
    private func agree(_ name: String) {
        let button = app.alerts.buttons[name].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 10), "no question before: \(name)")
        sleep(1)
        button.tap()
        if !button.waitForNonExistence(timeout: 5) {
            print("SECOND TAP needed: \(name)")
            button.tap()
        }
        XCTAssertTrue(button.waitForNonExistence(timeout: 5), "the question stays: \(name)")
    }

    /// With the keyboard open there is little height. What is typed must still be seen. The note is not kept.
    private func typeNote(_ how: String) {
        write("Two taps", in: "What is the job?")
        XCTAssertTrue(app.keyboards.firstMatch.exists, "no keyboard")
        picture("\(how) typing")
        let (frame, (top, bottom)) = (field("What is the job?").frame, free)
        let seen = min(frame.maxY, bottom) - max(frame.minY, top)
        print("TYPING \(how): \(seen) points of the field are seen")
        XCTAssertGreaterThan(seen, 40, "what is typed cannot be seen")
        tap("Delete")
        agree("Delete")
    }

    /// Printed at once, so that it is also there when the job stops before its end. Everything found fails the job, but:
    /// - contrast is measured in the picture, and only less than 4.5 to 1 fails. Apple's check also names buttons in the
    ///   band that measure almost 7 to 1. What lies under a bar is brought out and measured there.
    /// - "Dynamic Type partially unsupported" also names words that only left the screen when the text grew. For it, the
    ///   pages are looked at with the largest text.
    /// - words that scroll inside a field of one line, and an email address, which is no word a person could say.
    /// - what Apple's check does not tie to a part of the screen. It is printed, and the pictures are looked at.
    private func audit(_ place: String) throws {
        let screen = screenshot().image
        let (bars, area) = (self.bars, self.free)
        let keyboard = app.keyboards.firstMatch.exists ? app.keyboards.firstMatch : nil
        var hidden: [String] = []
        try app.performAccessibilityAudit { issue in
            let element = issue.element
            let (name, frame) = (element?.label ?? "-", element?.frame ?? .null)
            let line = "\(place): \(issue.compactDescription) | \(name)"
            var known = element == nil
                || issue.auditType == .dynamicType && issue.compactDescription.contains("partially")
                || issue.auditType == .textClipped && element?.elementType == .textField
                || issue.auditType == .sufficientElementDescription && name.contains("@")
            var why = issue.detailedDescription
            // The empty suggestions above the letters belong to Apple's keyboard. It does not always name them as its own.
            if let keyboard, !name.isEmpty, keyboard.frame.contains(frame), self.holds(keyboard, name) { known = true }
            if keyboard != nil, issue.detailedDescription.contains("TUIPredictionViewCell") { known = true }
            if issue.auditType == .contrast, element != nil {
                if frame.minY >= area.top && frame.maxY <= area.bottom || bars.contains(where: { self.holds($0, name) }) {
                    let ratio = self.contrast(screen, self.inside(element, frame))
                    (known, why) = (ratio >= 4.5, String(format: "%.1f", ratio))
                } else {
                    hidden.append(name)
                    (known, why) = (true, "covered, measured below")
                }
            }
            print("AUDIT\(known ? " (known)" : "") \(line) | \(element?.elementType.rawValue ?? 0) \(frame) \(why)")
            if !known { self.findings.append(line) }
            return true
        }
        for name in Set(hidden).sorted() {
            let element = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", name)).firstMatch
            show(element, name)
            sleep(1)
            let (top, bottom) = free
            let seen = inside(element, element.frame)
                .intersection(CGRect(x: 0, y: top, width: app.frame.width, height: max(bottom - top, 0)))
            let ratio = seen.isNull ? 0 : contrast(screenshot().image, seen)
            let state = ratio >= 4.5 ? " (known)" : ""
            print("AUDIT\(state) \(place): uncovered | \(name) | \(seen) \(String(format: "%.1f", ratio))")
            if ratio < 4.5 {
                findings.append("\(place): contrast of \(name)")
                picture("\(place) not readable \(name)")
            }
        }
    }

    /// The picture of a turned app is cut off, the one of the whole screen is not.
    private func screenshot() -> XCUIScreenshot {
        app.frame.width > app.frame.height ? XCUIScreen.main.screenshot() : app.screenshot()
    }

    /// Without the round ends of a button. There lies another ground, which would look like contrast.
    private func inside(_ element: XCUIElement?, _ frame: CGRect) -> CGRect {
        element?.elementType == .button ? frame.insetBy(dx: min(frame.width * 0.2, 16), dy: frame.height * 0.2) : frame
    }

    /// The lowest contrast (WCAG) of the words in this place. Each word group is measured against the ground of its own
    /// line, so that a dark title does not hide pale words below it.
    private func contrast(_ screen: UIImage, _ frame: CGRect) -> Double {
        guard let whole = screen.cgImage else { return 0 }
        var place = frame
        // The picture of the whole screen stays upright when the phone is turned to the left.
        let lies = app.frame.width > app.frame.height && whole.width < whole.height
        if lies {
            place = CGRect(x: app.frame.height - frame.maxY, y: frame.minX, width: frame.height, height: frame.width)
        }
        let (short, long) = (min(app.frame.width, app.frame.height), max(app.frame.width, app.frame.height))
        let scale = CGFloat(whole.width) / (whole.width < whole.height ? short : long)
        guard let image = whole.cropping(to: place.applying(CGAffineTransform(scaleX: scale, y: scale))),
              let ground = CGContext(
                data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return 0 }
        ground.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        guard let dots = ground.data?.assumingMemoryBound(to: UInt8.self) else { return 0 }
        let parts = (0..<256).map { value -> Double in
            let share = Double(value) / 255
            return share <= 0.03928 ? share / 12.92 : pow((share + 0.055) / 1.055, 2.4)
        }
        // Lines of words run across, also when the picture lies.
        let (across, down) = lies ? (image.height, image.width) : (image.width, image.height)
        func tone(_ x: Int, _ y: Int) -> Double {
            let at = 4 * (lies ? x * image.width + (image.width - 1 - y) : y * image.width + x)
            return 0.2126 * parts[Int(dots[at])] + 0.7152 * parts[Int(dots[at + 1])] + 0.0722 * parts[Int(dots[at + 2])]
        }
        let ink = (0..<down).map { y -> [Double] in
            let row = (0..<across).map { tone($0, y) }
            let own = row.sorted()[across / 2]
            return row.map {
                let ratio = (max($0, own) + 0.05) / (min($0, own) + 0.05)
                return ratio > 1.3 ? ratio : 0
            }
        }
        let point = max(Int(scale), 1)
        var lowest: Double?
        // Cut between lines and between words until one group is left.
        func cut(_ wide: ClosedRange<Int>, _ high: ClosedRange<Int>, _ deep: Int) {
            let lines = runs(high, gap: point) { y in wide.contains { ink[y][$0] > 0 } }
            for line in lines {
                let words = runs(wide, gap: 10 * point) { x in line.contains { ink[$0][x] > 0 } }
                guard let first = words.first, let last = words.last else { continue }
                if deep < 5, lines.count > 1 || words.count > 1 {
                    words.forEach { cut($0, line, deep + 1) }
                    continue
                }
                let word = first.lowerBound...last.upperBound
                // The round corners of a button and the notches of a slip lie at the edge. They are no words.
                let edge = word.lowerBound <= point || word.upperBound >= across - 1 - point
                if line.count < 5 * point || edge && word.count <= 14 * point { continue }
                let all = line.flatMap { ink[$0][word].filter { $0 > 0 } }.sorted()
                if all.count >= 30 { lowest = min(lowest ?? .infinity, all[all.count * 98 / 100]) }
            }
        }
        cut(0...across - 1, 0...down - 1, 0)
        return lowest ?? 0
    }

    /// Where something is, without breaks longer than the gap.
    private func runs(_ among: ClosedRange<Int>, gap: Int, _ there: (Int) -> Bool) -> [ClosedRange<Int>] {
        var found: [ClosedRange<Int>] = []
        for at in among where there(at) {
            if let last = found.last, at - last.upperBound <= gap {
                found[found.count - 1] = last.lowerBound...at
            } else {
                found.append(at...at)
            }
        }
        return found
    }
}
