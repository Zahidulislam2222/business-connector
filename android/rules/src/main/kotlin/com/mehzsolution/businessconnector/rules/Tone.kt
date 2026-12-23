package com.mehzsolution.businessconnector.rules

/** How a state looks. The cases are in contract/rules/tones.json, so that both apps show the same color. */
enum class Tone { PLAIN, GOOD, WAIT, BAD }

val Document.tone: Tone
    get() = when (state) {
        States.ACCEPTED, States.INVOICED, States.PAID -> Tone.GOOD
        States.ISSUED -> if (kind == Kinds.CREDIT_NOTE) Tone.GOOD else Tone.WAIT
        States.DRAFT -> Tone.WAIT
        else -> Tone.PLAIN
    }
