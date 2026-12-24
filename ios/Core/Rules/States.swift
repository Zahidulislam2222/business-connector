enum Kinds {
    static let quote = "quote"
    static let invoice = "invoice"
    static let creditNote = "credit_note"
}

enum States {
    static let draft = "draft"
    static let issued = "issued"
    static let accepted = "accepted"
    static let declined = "declined"
    static let invoiced = "invoiced"
    static let paid = "paid"
    static let credited = "credited"

    /// The state after a mark, for the copy on this phone until the server answers.
    static func after(mark: String) -> String { mark == "undo" ? issued : mark }
}

enum Can: String, Sendable {
    case edit, discard, issue, accepted, declined, paid, undo, invoice, credit, message
}

/// How a state looks. The cases are in contract/rules/tones.json, so that all apps show the same color.
enum Tone: String, Sendable {
    case plain, good, wait, bad
}

extension Document {
    /// The buttons of a document. The server refuses everything else.
    var can: Set<Can> {
        switch (kind, state) {
        case (Kinds.quote, States.draft), (Kinds.invoice, States.draft): [.edit, .discard, .issue]
        case (Kinds.creditNote, States.draft): [.discard, .issue]
        case (Kinds.quote, States.issued): [.accepted, .declined, .message]
        case (Kinds.quote, States.accepted): [.undo, .invoice, .message]
        case (Kinds.quote, States.declined): [.undo, .message]
        case (Kinds.quote, States.invoiced): [.message]
        case (Kinds.invoice, States.issued): [.paid, .credit, .message]
        case (Kinds.invoice, States.paid): [.undo, .credit, .message]
        case (Kinds.invoice, States.credited): [.message]
        default: []
        }
    }

    var tone: Tone {
        switch state {
        case States.accepted, States.invoiced, States.paid: .good
        case States.issued: kind == Kinds.creditNote ? .good : .wait
        case States.draft: .wait
        default: .plain
        }
    }
}
