package com.mehzsolution.businessconnector.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color

/** What Material has no name for. State is always written in words too, never in color alone. */
internal data class StateColors(val good: Color, val bad: Color, val wait: Color)

internal val LocalStateColors = staticCompositionLocalOf {
    StateColors(LightTokens.good, LightTokens.bad, LightTokens.wait)
}

/** Every place that Material may paint gets one of the values from design/tokens.json. */
private val light: ColorScheme = with(LightTokens) {
    lightColorScheme(
        primary = brand, onPrimary = onBrand, primaryContainer = hairline, onPrimaryContainer = ink,
        inversePrimary = DarkTokens.brand, secondary = softInk, onSecondary = card,
        secondaryContainer = hairline, onSecondaryContainer = ink, tertiary = wait, onTertiary = card,
        tertiaryContainer = hairline, onTertiaryContainer = ink, background = paper, onBackground = ink,
        surface = paper, onSurface = ink, surfaceVariant = hairline, onSurfaceVariant = softInk,
        surfaceTint = card, inverseSurface = ink, inverseOnSurface = paper, error = bad, onError = card,
        errorContainer = hairline, onErrorContainer = ink, outline = line, outlineVariant = hairline, scrim = ink,
        surfaceBright = card, surfaceDim = paper, surfaceContainer = card, surfaceContainerHigh = card,
        surfaceContainerHighest = hairline, surfaceContainerLow = card, surfaceContainerLowest = card,
    )
}

private val dark: ColorScheme = with(DarkTokens) {
    darkColorScheme(
        primary = brand, onPrimary = onBrand, primaryContainer = hairline, onPrimaryContainer = ink,
        inversePrimary = LightTokens.brand, secondary = softInk, onSecondary = card,
        secondaryContainer = hairline, onSecondaryContainer = ink, tertiary = wait, onTertiary = card,
        tertiaryContainer = hairline, onTertiaryContainer = ink, background = paper, onBackground = ink,
        surface = paper, onSurface = ink, surfaceVariant = hairline, onSurfaceVariant = softInk,
        surfaceTint = card, inverseSurface = ink, inverseOnSurface = paper, error = bad, onError = card,
        errorContainer = hairline, onErrorContainer = ink, outline = line, outlineVariant = hairline, scrim = paper,
        surfaceBright = card, surfaceDim = paper, surfaceContainer = card, surfaceContainerHigh = card,
        surfaceContainerHighest = hairline, surfaceContainerLow = card, surfaceContainerLowest = card,
    )
}

private val control = RoundedCornerShape(Space.controlRadius)
private val shapes = Shapes(
    extraSmall = control,
    small = control,
    medium = RoundedCornerShape(Space.cardRadius),
    large = RoundedCornerShape(Space.cardRadius),
    extraLarge = RoundedCornerShape(Space.cardRadius),
)

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    val night = isSystemInDarkTheme()
    val states = with(DarkTokens) { if (night) StateColors(good, bad, wait) else LocalStateColors.current }
    CompositionLocalProvider(LocalStateColors provides states) {
        MaterialTheme(colorScheme = if (night) dark else light, shapes = shapes, content = content)
    }
}
