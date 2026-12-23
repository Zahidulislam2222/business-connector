package com.mehzsolution.businessconnector.rules

import java.time.LocalDate
import java.time.temporal.ChronoUnit

data class Reminder(val document: Document, val late: Boolean, val days: Long)

/** The same rule as the server's /reminders, so that the list and the notifications work without a signal. */
fun remindersOf(documents: List<Document>, profile: Profile, today: LocalDate): List<Reminder> =
    documents.filter { it.state == States.ISSUED }.sortedBy { it.dueOn }.mapNotNull { document ->
        val quote = document.kind == Kinds.QUOTE
        if (!quote && document.kind != Kinds.INVOICE) return@mapNotNull null
        val due = document.dueOn?.let(LocalDate::parse)
        if (quote && due != null && due < today) return@mapNotNull null
        val wait = (if (quote) profile.remindQuoteDays else profile.remindInvoiceDays).toLong()
        val start = (if (quote) document.issuedOn?.let(LocalDate::parse) else due) ?: return@mapNotNull null
        val rests = document.chasedOn?.let { today < LocalDate.parse(it).plusDays(wait) } ?: false
        if (wait <= 0 || today < start.plusDays(wait) || rests) return@mapNotNull null
        Reminder(document, late = !quote, days = ChronoUnit.DAYS.between(start, today))
    }
