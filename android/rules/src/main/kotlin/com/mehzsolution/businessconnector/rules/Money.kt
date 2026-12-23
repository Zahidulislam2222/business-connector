package com.mehzsolution.businessconnector.rules

import java.math.BigDecimal

/** How amounts are written and read. An amount is a whole number of the smallest unit, never a decimal. */
object Money {
    private val signs = mapOf("GBP" to "£", "EUR" to "€", "USD" to "$", "BDT" to "৳")
    const val MAX = 10_000_000_000L

    fun sign(currency: String): String = signs[currency] ?: "$currency "

    fun written(amount: Long, currency: String): String {
        val size = Math.abs(amount)
        val whole = (size / 100).toString().reversed().chunked(3).joinToString(",").reversed()
        return (if (amount < 0) "-" else "") + sign(currency) + whole + "." + (size % 100).toString().padStart(2, '0')
    }

    /** What the owner typed. Null: not an amount, or one that could mean two things. See contract/rules/typed.json. */
    fun read(text: String, currency: String): Long? {
        val plain = text.trim().removePrefix(sign(currency).trim()).trim()
        val value = Numbers.read(plain, places = 2, commaGroups = true) ?: return null
        return value.takeIf { it <= BigDecimal(MAX).movePointLeft(2) }?.movePointRight(2)?.longValueExact()
    }

    /** For a field that can be edited: "89.50". */
    fun plain(amount: Long): String = "${amount / 100}.${(amount % 100).toString().padStart(2, '0')}"
}

/** Quantities and percentages: decimal text, never floating point. */
object Numbers {
    private const val PLACES = 3
    private val whole = Regex("""\d{1,9}""")
    private val digits = Regex("""\d+""")
    private val threes = Regex("""[1-9]\d{0,2}(?:([.,])\d{3})(?:\1\d{3})*""")

    fun quantity(text: String): String? = read(text.trim(), PLACES, commaGroups = false)
        ?.takeIf { it.signum() > 0 && it <= BigDecimal(100_000) }?.let(::text)

    fun percent(text: String): String? = read(text.trim().removeSuffix("%").trim(), PLACES, commaGroups = false)
        ?.takeIf { it <= BigDecimal(100) }?.let(::text)

    /**
     * The rule of contract/rules/typed.json. `commaGroups`: a comma before three digits groups by three, as in an
     * amount of money. Elsewhere it could mean two things, so it is refused and never guessed.
     */
    internal fun read(text: String, places: Int, commaGroups: Boolean): BigDecimal? {
        val point = text.lastIndexOf('.')
        val comma = text.lastIndexOf(',')
        val single = text.count { it == '.' || it == ',' } == 1
        val at = when {
            point >= 0 && comma >= 0 -> maxOf(point, comma)
            comma < 0 -> point
            !single || (commaGroups && threes.matches(text)) -> -1
            text.length - comma - 1 == 3 && !text.startsWith("0") -> return null
            else -> comma
        }
        val before = if (at < 0) text else text.substring(0, at)
        val after = if (at < 0) "" else text.substring(at + 1)
        val plain = when {
            before.isEmpty() && at >= 0 -> "0"
            threes.matches(before) && (at < 0 || text[at] !in before) -> before.filter(Char::isDigit)
            else -> before
        }
        if (!whole.matches(plain) || (at >= 0 && !(digits.matches(after) && after.length <= places))) return null
        return BigDecimal(if (at < 0) plain else "$plain.$after")
    }

    fun text(value: BigDecimal): String =
        if (value.signum() == 0) "0" else value.stripTrailingZeros().toPlainString()
}
