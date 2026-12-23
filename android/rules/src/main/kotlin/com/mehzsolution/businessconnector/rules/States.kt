package com.mehzsolution.businessconnector.rules

object Kinds {
    const val QUOTE = "quote"
    const val INVOICE = "invoice"
    const val CREDIT_NOTE = "credit_note"
}

object States {
    const val DRAFT = "draft"
    const val ISSUED = "issued"
    const val ACCEPTED = "accepted"
    const val DECLINED = "declined"
    const val INVOICED = "invoiced"
    const val PAID = "paid"
    const val CREDITED = "credited"
}

enum class Can { EDIT, DISCARD, ISSUE, ACCEPTED, DECLINED, PAID, UNDO, INVOICE, CREDIT, MESSAGE }

/** The buttons of a document. The server refuses everything else. */
fun whatCan(kind: String, state: String): Set<Can> = when (kind to state) {
    Kinds.QUOTE to States.DRAFT, Kinds.INVOICE to States.DRAFT -> setOf(Can.EDIT, Can.DISCARD, Can.ISSUE)
    Kinds.CREDIT_NOTE to States.DRAFT -> setOf(Can.DISCARD, Can.ISSUE)
    Kinds.QUOTE to States.ISSUED -> setOf(Can.ACCEPTED, Can.DECLINED, Can.MESSAGE)
    Kinds.QUOTE to States.ACCEPTED -> setOf(Can.UNDO, Can.INVOICE, Can.MESSAGE)
    Kinds.QUOTE to States.DECLINED -> setOf(Can.UNDO, Can.MESSAGE)
    Kinds.QUOTE to States.INVOICED -> setOf(Can.MESSAGE)
    Kinds.INVOICE to States.ISSUED -> setOf(Can.PAID, Can.CREDIT, Can.MESSAGE)
    Kinds.INVOICE to States.PAID -> setOf(Can.UNDO, Can.CREDIT, Can.MESSAGE)
    Kinds.INVOICE to States.CREDITED -> setOf(Can.MESSAGE)
    else -> emptySet()
}

/** The state after a mark, for the copy on this phone until the server answers. */
fun afterMark(mark: String): String = if (mark == "undo") States.ISSUED else mark
