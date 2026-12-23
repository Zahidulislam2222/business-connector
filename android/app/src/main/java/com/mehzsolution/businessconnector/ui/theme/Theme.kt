package com.mehzsolution.businessconnector.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.DeviceFontFamilyName
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/** What Material has no name for. State is always written in words too, never in color alone. */
internal data class StateColors(
    val good: Color,
    val bad: Color,
    val wait: Color,
    val goodSoft: Color,
    val badSoft: Color,
    val waitSoft: Color,
    val plain: Color,
    val plainSoft: Color,
)

/** The band with the title, the one yellow button, and the quiet grounds. */
internal data class LiveryColors(
    val mast: Color,
    val onMast: Color,
    val onMastSoft: Color,
    val mastLight: Color,
    val signal: Color,
    val signalDark: Color,
    val onSignal: Color,
    val brandSoft: Color,
    val plainSoft: Color,
)

private val lightStates = with(LightTokens) { StateColors(good, bad, wait, goodSoft, badSoft, waitSoft, softInk, plainSoft) }
private val darkStates = with(DarkTokens) { StateColors(good, bad, wait, goodSoft, badSoft, waitSoft, softInk, plainSoft) }
private val lightLivery = with(LightTokens) {
    LiveryColors(mast, onMast, onMastSoft, mastLight, signal, signalDark, onSignal, brandSoft, plainSoft)
}
private val darkLivery = with(DarkTokens) {
    LiveryColors(mast, onMast, onMastSoft, mastLight, signal, signalDark, onSignal, brandSoft, plainSoft)
}

internal val LocalStateColors = staticCompositionLocalOf { lightStates }
internal val LocalLivery = staticCompositionLocalOf { lightLivery }

/** Every place that Material may paint gets one of the values from design/tokens.json. */
private val light: ColorScheme = with(LightTokens) {
    lightColorScheme(
        primary = brand, onPrimary = onBrand, primaryContainer = hairline, onPrimaryContainer = ink,
        inversePrimary = DarkTokens.brand, secondary = softInk, onSecondary = card,
        secondaryContainer = brandSoft, onSecondaryContainer = brand, tertiary = wait, onTertiary = card,
        tertiaryContainer = hairline, onTertiaryContainer = ink, background = bench, onBackground = ink,
        surface = bench, onSurface = ink, surfaceVariant = hairline, onSurfaceVariant = softInk,
        surfaceTint = card, inverseSurface = ink, inverseOnSurface = paper, error = bad, onError = card,
        errorContainer = hairline, onErrorContainer = ink, outline = line, outlineVariant = hairline, scrim = ink,
        surfaceBright = card, surfaceDim = bench, surfaceContainer = card, surfaceContainerHigh = card,
        surfaceContainerHighest = plainSoft, surfaceContainerLow = card, surfaceContainerLowest = card,
    )
}

private val dark: ColorScheme = with(DarkTokens) {
    darkColorScheme(
        primary = brand, onPrimary = onBrand, primaryContainer = hairline, onPrimaryContainer = ink,
        inversePrimary = LightTokens.brand, secondary = softInk, onSecondary = card,
        secondaryContainer = brandSoft, onSecondaryContainer = brand, tertiary = wait, onTertiary = card,
        tertiaryContainer = hairline, onTertiaryContainer = ink, background = bench, onBackground = ink,
        surface = bench, onSurface = ink, surfaceVariant = hairline, onSurfaceVariant = softInk,
        surfaceTint = card, inverseSurface = ink, inverseOnSurface = paper, error = bad, onError = card,
        errorContainer = hairline, onErrorContainer = ink, outline = line, outlineVariant = hairline, scrim = paper,
        surfaceBright = card, surfaceDim = bench, surfaceContainer = card, surfaceContainerHigh = card,
        surfaceContainerHighest = plainSoft, surfaceContainerLow = card, surfaceContainerLowest = card,
    )
}

private val control = RoundedCornerShape(Space.controlRadius)
private val shapes = Shapes(
    extraSmall = control,
    small = control,
    medium = RoundedCornerShape(Space.cardRadius),
    large = RoundedCornerShape(Space.cardRadius),
    extraLarge = RoundedCornerShape(Space.docketRadius),
)

/**
 * The phone's own narrow letters, as on road signs and the sides of vans: for titles and amounts. Everything that is
 * read as a sentence keeps the usual letters. Nothing is loaded, and names in other scripts still show.
 */
private val sign = FontFamily(
    Font(DeviceFontFamilyName("sans-serif-condensed"), FontWeight.Bold),
    Font(DeviceFontFamilyName("sans-serif-condensed"), FontWeight.Normal),
)

/** Digits of one width, so that amounts stand under each other. */
private const val EVEN_DIGITS = "tnum"

private fun signed(size: Int, line: Int) = TextStyle(
    fontFamily = sign, fontWeight = FontWeight.Bold, fontSize = size.sp, lineHeight = line.sp,
    fontFeatureSettings = EVEN_DIGITS,
)

private val type = Typography().run {
    copy(
        displaySmall = signed(44, 48),
        headlineLarge = signed(34, 38),
        headlineMedium = signed(30, 34),
        headlineSmall = signed(25, 28),
        titleLarge = signed(26, 30),
        titleMedium = titleMedium.copy(fontSize = 17.sp, lineHeight = 23.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.sp),
        bodyLarge = bodyLarge.copy(letterSpacing = 0.sp, fontFeatureSettings = EVEN_DIGITS),
        bodyMedium = bodyMedium.copy(fontSize = 15.sp, lineHeight = 21.sp, letterSpacing = 0.sp, fontFeatureSettings = EVEN_DIGITS),
        labelLarge = labelLarge.copy(fontSize = 15.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.sp),
    )
}

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    val night = isSystemInDarkTheme()
    CompositionLocalProvider(
        LocalStateColors provides if (night) darkStates else lightStates,
        LocalLivery provides if (night) darkLivery else lightLivery,
    ) {
        MaterialTheme(colorScheme = if (night) dark else light, shapes = shapes, typography = type, content = content)
    }
}
