package com.mehzsolution.businessconnector.ui

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.rules.CaptureState
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.Kinds
import com.mehzsolution.businessconnector.rules.States
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException
import java.util.Locale

/** The app's words for the server's codes. A code without words here is shown with the server's own words. */
private val troubles = mapOf(
    "no_signal" to R.string.trouble_no_signal,
    "stopped" to R.string.trouble_stopped,
    "changed_elsewhere" to R.string.trouble_changed_elsewhere,
    "quote_missing" to R.string.trouble_quote_missing,
    "other_draft" to R.string.trouble_other_draft,
    "unsupported_currency" to R.string.trouble_unsupported_currency,
    "invoice_missing" to R.string.trouble_invoice_missing,
    "not_written" to R.string.trouble_not_written,
    "look_again" to R.string.issue_changed,
    "removed_elsewhere" to R.string.trouble_removed_elsewhere,
    "check_fields" to R.string.trouble_check_fields,
    "file_missing" to R.string.trouble_file_missing,
    "too_large" to R.string.trouble_too_large,
    "too_long" to R.string.trouble_too_long,
    "wrong_type" to R.string.trouble_wrong_type,
    "photo_has_location" to R.string.trouble_photo_has_location,
    "already_issued" to R.string.trouble_already_issued,
    "already_there" to R.string.trouble_already_there,
    "approval_needed" to R.string.trouble_approval_needed,
    "approval_not_valid" to R.string.trouble_approval_not_valid,
    "no_key" to R.string.no_key,
    "not_unlocked" to R.string.not_unlocked,
    "in_use" to R.string.trouble_in_use,
    "unknown_item" to R.string.trouble_unknown_item,
    "unknown_customer" to R.string.trouble_unknown_customer,
    "unknown_tax_rate" to R.string.trouble_unknown_tax_rate,
    "note_has_a_draft" to R.string.trouble_note_has_a_draft,
    "has_an_invoice" to R.string.trouble_has_an_invoice,
    "has_a_credit_note" to R.string.trouble_has_a_credit_note,
    "too_many_requests" to R.string.trouble_too_many_requests,
    "our_side" to R.string.trouble_our_side,
    "no_lines" to R.string.missing_no_lines,
    "line_without_price" to R.string.missing_line_without_price,
    "no_customer" to R.string.missing_no_customer,
    "customer_without_address" to R.string.missing_customer_without_address,
    "business_details_missing" to R.string.missing_business_details,
    "tax_number_missing" to R.string.missing_tax_number,
    "numbers_not_confirmed" to R.string.missing_numbers_not_confirmed,
    "restore_check_open" to R.string.missing_restore_check_open,
    "ai_not_agreed" to R.string.ai_not_agreed,
    "ai_off" to R.string.ai_is_off,
    "ai_switched_off" to R.string.ai_switched_off,
    "daily_limit" to R.string.ai_daily_limit,
    "monthly_limit" to R.string.ai_monthly_limit,
    "budget" to R.string.ai_monthly_limit,
    "provider_paused" to R.string.ai_provider_paused,
    "nothing_heard" to R.string.ai_nothing_heard,
)

@Composable
fun troubleWords(code: String, words: String = ""): String {
    val known = troubles[code]
    return when {
        known != null -> stringResource(known)
        words.isNotBlank() -> stringResource(R.string.trouble_unknown, words)
        else -> stringResource(R.string.trouble_unknown, code)
    }
}

@Composable
fun troubleWords(trouble: Trouble) = troubleWords(trouble.code, trouble.words)

/** Why AI made no draft, in the owner's words. Codes of single failures are for us, not for the owner. */
@Composable
fun aiWords(code: String) = stringResource(troubles[code] ?: R.string.ai_failed)

@StringRes
private fun kindName(kind: String) = when (kind) {
    Kinds.INVOICE -> R.string.invoice
    Kinds.CREDIT_NOTE -> R.string.credit_note
    else -> R.string.quote
}

@Composable
fun kindWords(kind: String) = stringResource(kindName(kind))

@Composable
fun titleOf(document: Document): String =
    document.number?.let { "${kindWords(document.kind)} $it" }
        ?: stringResource(R.string.draft_of, kindWords(document.kind))

@Composable
fun stateWords(document: Document): Pair<String, Tone> = when {
    document.state == States.DRAFT && document.madeBy == "ai" -> R.string.state_ai_draft to Tone.WAIT
    document.state == States.DRAFT && document.madeBy == "claude" -> R.string.state_claude_draft to Tone.WAIT
    document.state == States.DRAFT -> R.string.state_draft to Tone.WAIT
    document.expired -> R.string.state_expired to Tone.WAIT
    document.state == States.ACCEPTED -> R.string.state_accepted to Tone.GOOD
    document.state == States.DECLINED -> R.string.state_declined to Tone.WAIT
    document.state == States.INVOICED -> R.string.state_invoiced to Tone.GOOD
    document.state == States.PAID -> R.string.state_paid to Tone.GOOD
    document.state == States.CREDITED -> R.string.state_credited to Tone.WAIT
    document.kind == Kinds.QUOTE -> R.string.state_waiting_for_answer to Tone.WAIT
    document.kind == Kinds.INVOICE -> R.string.state_unpaid to Tone.WAIT
    else -> R.string.state_issued to Tone.GOOD
}.let { (words, tone) -> stringResource(words) to tone }

@Composable
fun captureWords(state: String, problem: String): Pair<String, Tone> = when (state) {
    CaptureState.HERE -> stringResource(R.string.note_here) to Tone.WAIT
    CaptureState.UPLOADING -> stringResource(R.string.note_uploading) to Tone.WAIT
    CaptureState.WORKING -> stringResource(R.string.note_working) to Tone.WAIT
    CaptureState.PAUSED -> aiWords(problem) to Tone.WAIT
    CaptureState.FAILED -> aiWords(problem) to Tone.BAD
    else -> stringResource(R.string.note_kept) to Tone.GOOD
}

private val day = DateTimeFormatter.ofPattern("d MMMM yyyy", Locale.UK)
private val moment = DateTimeFormatter.ofPattern("d MMM, HH:mm", Locale.UK)

fun dayWords(date: String?): String = date?.let { LocalDate.parse(it).format(day) }.orEmpty()

/** A moment of the server or of this phone, in the phone's own time. */
fun momentWords(time: String): String = try {
    OffsetDateTime.parse(time).atZoneSameInstant(ZoneId.systemDefault()).format(moment)
} catch (_: DateTimeParseException) {
    Instant.parse(time).atZone(ZoneId.systemDefault()).format(moment)
}

fun quantityWords(quantity: String, unit: String) = if (unit.isBlank() || unit == EACH) quantity else "$quantity $unit"

@Composable
fun lettersWords(letters: List<String>) = stringResource(R.string.missing_letters, letters.joinToString(" "))
