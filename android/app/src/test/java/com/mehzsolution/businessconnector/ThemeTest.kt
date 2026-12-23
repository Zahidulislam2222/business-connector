package com.mehzsolution.businessconnector

import com.mehzsolution.businessconnector.rules.wire
import java.io.File
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Test

/** The two colors that Android needs before the app draws are the same as in design/tokens.json. */
class ThemeTest {
    private val tokens = wire.parseToJsonElement(File("../../design/tokens.json").readText())
        .jsonObject.getValue("colors").jsonObject

    private fun token(name: String, mode: String) =
        (tokens.getValue(name) as JsonObject).getValue(mode).jsonPrimitive.content.lowercase()

    private fun resource(folder: String, name: String): String {
        val text = File("src/main/res/$folder/colors.xml").readText()
        return checkNotNull(Regex("""name="$name">(#\w+)<""").find(text)).groupValues[1].lowercase()
    }

    @Test
    fun `colors before the first frame come from the tokens`() {
        assertEquals(token("paper", "light"), resource("values", "paper"))
        assertEquals(token("brand", "light"), resource("values", "brand"))
        assertEquals(token("paper", "dark"), resource("values-night", "paper"))
    }
}
