package com.mehzsolution.businessconnector.rules

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MoneyTest {
    @Test
    fun `amounts as people type them`() {
        val good = mapOf(
            "89.5" to 8950L, "£1,250" to 125000L, "89,50" to 8950L, " 7 " to 700L, ".5" to 50L, "0" to 0L,
            "1,234,567.89" to 123456789L,
        )
        for ((typed, amount) in good) assertEquals(typed, amount, Money.read(typed, "GBP"))
        for (bad in listOf("", "-5", "1.234", "five", "1.2.3", "£", "1e5", "9999999999", "1,23,4", "1.234.567", "0,125", "1,234.567", "1234,567")) {
            assertNull(bad, Money.read(bad, "GBP"))
        }
        assertEquals("89.05", Money.plain(8905))
        assertEquals("-£1,234.00", Money.written(-123400, "GBP"))
    }

    @Test
    fun `quantities and percentages keep to the server's limits`() {
        assertEquals("1.5", Numbers.quantity("1,5"))
        assertEquals("0.125", Numbers.quantity("0.125"))
        assertEquals("100000", Numbers.quantity("100,000.0"))
        assertEquals("2", Numbers.quantity("2.00"))
        for (bad in listOf("0", "-1", "100001", "0.1234", "a", "", "100,000", ",125", ".")) assertNull(bad, Numbers.quantity(bad))
        assertEquals("20", Numbers.percent("20%"))
        assertEquals("0", Numbers.percent("0"))
        assertEquals("17.5", Numbers.percent("17.50"))
        assertNull(Numbers.percent("101"))
    }
}
