import Foundation

/// The app's words for codes, states, days and amounts.
enum Say {
    private static let troubles = [
        "no_signal": Words.troubleNoSignal, "stopped": Words.troubleStopped,
        "changed_elsewhere": Words.troubleChangedElsewhere, "quote_missing": Words.troubleQuoteMissing,
        "other_draft": Words.troubleOtherDraft, "unsupported_currency": Words.troubleUnsupportedCurrency,
        "invoice_missing": Words.troubleInvoiceMissing, "not_written": Words.troubleNotWritten,
        "look_again": Words.issueChanged, "removed_elsewhere": Words.troubleRemovedElsewhere,
        "check_fields": Words.troubleCheckFields, "file_missing": Words.troubleFileMissing,
        "too_large": Words.troubleTooLarge, "too_long": Words.troubleTooLong, "wrong_type": Words.troubleWrongType,
        "photo_has_location": Words.troublePhotoHasLocation, "already_issued": Words.troubleAlreadyIssued,
        "already_there": Words.troubleAlreadyThere, "approval_needed": Words.troubleApprovalNeeded,
        "approval_not_valid": Words.troubleApprovalNotValid, "no_key": Words.noKey, "not_unlocked": Words.notUnlocked,
        "in_use": Words.troubleInUse, "unknown_item": Words.troubleUnknownItem,
        "unknown_customer": Words.troubleUnknownCustomer, "unknown_tax_rate": Words.troubleUnknownTaxRate,
        "note_has_a_draft": Words.troubleNoteHasADraft, "has_an_invoice": Words.troubleHasAnInvoice,
        "has_a_credit_note": Words.troubleHasACreditNote, "too_many_requests": Words.troubleTooManyRequests,
        "our_side": Words.troubleOurSide, "no_lines": Words.missingNoLines,
        "line_without_price": Words.missingLineWithoutPrice, "no_customer": Words.missingNoCustomer,
        "customer_without_address": Words.missingCustomerWithoutAddress,
        "business_details_missing": Words.missingBusinessDetails, "tax_number_missing": Words.missingTaxNumber,
        "numbers_not_confirmed": Words.missingNumbersNotConfirmed, "restore_check_open": Words.missingRestoreCheckOpen,
        "ai_not_agreed": Words.aiNotAgreed, "ai_off": Words.aiIsOff, "ai_switched_off": Words.aiSwitchedOff,
        "daily_limit": Words.aiDailyLimit, "monthly_limit": Words.aiMonthlyLimit, "budget": Words.aiMonthlyLimit,
        "provider_paused": Words.aiProviderPaused, "nothing_heard": Words.aiNothingHeard,
    ]

    /// A code without words here is shown with the server's own words.
    static func trouble(_ code: String, _ words: String = "") -> String {
        troubles[code] ?? Words.troubleUnknown(words.or(code))
    }

    static func trouble(_ trouble: Trouble) -> String { self.trouble(trouble.code, trouble.words) }

    /// Why AI made no draft, in the owner's words. Codes of single failures are for us, not for the owner.
    static func ai(_ code: String) -> String { troubles[code] ?? Words.aiFailed }

    static func kind(_ kind: String) -> String {
        switch kind {
        case Kinds.invoice: Words.invoice
        case Kinds.creditNote: Words.creditNote
        default: Words.quote
        }
    }

    static func title(_ document: Document) -> String {
        document.number.map { "\(kind(document.kind)) \($0)" } ?? Words.draftOf(kind(document.kind))
    }

    static func state(_ document: Document) -> String {
        switch (document.state, document.madeBy) {
        case (States.draft, "ai"): return Words.stateAiDraft
        case (States.draft, "claude"): return Words.stateClaudeDraft
        case (States.draft, _): return Words.stateDraft
        default: break
        }
        if document.expired { return Words.stateExpired }
        switch document.state {
        case States.accepted: return Words.stateAccepted
        case States.declined: return Words.stateDeclined
        case States.invoiced: return Words.stateInvoiced
        case States.paid: return Words.statePaid
        case States.credited: return Words.stateCredited
        default: break
        }
        switch document.kind {
        case Kinds.quote: return Words.stateWaitingForAnswer
        case Kinds.invoice: return Words.stateUnpaid
        default: return Words.stateIssued
        }
    }

    static func capture(_ state: String, _ problem: String) -> (words: String, tone: Tone) {
        switch state {
        case Capture.State.here: (Words.noteHere, .wait)
        case Capture.State.uploading: (Words.noteUploading, .wait)
        case Capture.State.working: (Words.noteWorking, .wait)
        case Capture.State.paused: (ai(problem), .wait)
        case Capture.State.failed: (ai(problem), .bad)
        default: (Words.noteKept, .good)
        }
    }

    static func day(_ date: String?) -> String {
        guard let date, let parts = Day(date)?.parts else { return date ?? "" }
        return "\(parts.day) \(months[parts.month - 1]) \(parts.year)"
    }

    private static let months = [
        "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
        "December",
    ]

    /// A moment of the server or of this phone, in the phone's own time.
    static func moment(_ time: String) -> String {
        guard let seconds = Moment.seconds(time) else { return time }
        let parts = Calendar(identifier: .gregorian).dateComponents([.month, .day, .hour, .minute], from: Date(timeIntervalSince1970: Double(seconds)))
        guard let month = parts.month, let day = parts.day, let hour = parts.hour, let minute = parts.minute else {
            return time
        }
        return "\(day) \(months[month - 1].prefix(3)), \(two(hour)):\(two(minute))"
    }

    static func clock(_ seconds: Int) -> String { "\(seconds / 60):\(two(seconds % 60))" }

    private static func two(_ number: Int) -> String { number < 10 ? "0\(number)" : "\(number)" }

    static func quantity(_ quantity: String, _ unit: String) -> String {
        unit.isBlank || unit == Price.each ? quantity : "\(quantity) \(unit)"
    }

    static func rate(_ rate: TaxRate) -> String { Words.rateWords(rate.name, rate.percent) }

    static func price(_ price: Price, _ currency: String) -> String {
        let money = Money.written(price.price, currency)
        return price.unit.isBlank || price.unit == Price.each ? Words.priceEach(money) : Words.pricePer(money, price.unit)
    }

    static func letters(_ letters: [String]) -> String { Words.missingLetters(letters.joined(separator: " ")) }

    static func matches(_ search: String, _ texts: String?...) -> Bool {
        search.isBlank || texts.contains { $0?.localizedCaseInsensitiveContains(search.trimmed) == true }
    }
}
