package com.mehzsolution.businessconnector.rules

import java.math.BigDecimal
import java.math.RoundingMode

/**
 * The same rule as the server's paperwork/totals.py, for a preview until the server answers. Whole pence only.
 * What counts is always the server's result.
 */
data class Totals(
    val amounts: List<Long?>,
    val nets: List<Long?>,
    val taxes: List<TaxSum>,
    val net: Long,
    val tax: Long,
    val total: Long,
    val complete: Boolean,
)

private val HUNDRED = BigDecimal(100)

private fun whole(value: BigDecimal): Long = value.setScale(0, RoundingMode.HALF_UP).longValueExact()

fun workOut(lines: List<Line>, pricesIncludeTax: Boolean): Totals {
    val sums = linkedMapOf<BigDecimal?, Long>()
    val nets = mutableMapOf<BigDecimal?, Long>()
    val amounts = mutableListOf<Long?>()
    val lineNets = mutableListOf<Long?>()
    for (line in lines) {
        val price = line.price
        if (price == null) {
            amounts += null
            lineNets += null
            continue
        }
        val amount = whole(BigDecimal(line.quantity) * BigDecimal(price))
        val rate = line.taxPercent?.let { BigDecimal(it).stripTrailingZeros() }
        val before = nets[rate] ?: 0
        val sum = (sums[rate] ?: 0) + amount
        sums[rate] = sum
        val net = if (pricesIncludeTax && rate != null) {
            BigDecimal(sum).multiply(HUNDRED).divide(HUNDRED + rate, 0, RoundingMode.HALF_UP).longValueExact()
        } else {
            sum
        }
        nets[rate] = net
        amounts += amount
        lineNets += net - before
    }
    val taxes = sums.keys.filterNotNull().sorted().map { rate ->
        val net = nets.getValue(rate)
        val tax = if (pricesIncludeTax) sums.getValue(rate) - net else whole(BigDecimal(net) * rate.movePointLeft(2))
        TaxSum(Numbers.text(rate), net, tax)
    }
    val net = nets.values.sum()
    val tax = taxes.sumOf { it.tax }
    return Totals(amounts, lineNets, taxes, net, tax, net + tax, null !in amounts)
}

/** The document with sums worked out here. They are shown as "not final". */
fun Document.withPreview(): Document {
    val sums = workOut(lines, pricesIncludeTax)
    return copy(
        lines = lines.mapIndexed { at, line -> line.copy(amount = sums.amounts[at], net = sums.nets[at]) },
        taxes = sums.taxes,
        net = sums.net,
        tax = sums.tax,
        total = sums.total,
        complete = sums.complete,
    )
}
