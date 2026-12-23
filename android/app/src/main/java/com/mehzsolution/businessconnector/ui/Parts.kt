package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.FlowRowScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SheetState
import androidx.compose.material3.SheetValue
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.rememberBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Matrix
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.text
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.ui.theme.LocalLivery
import com.mehzsolution.businessconnector.ui.theme.LocalStateColors
import com.mehzsolution.businessconnector.ui.theme.Space

private val WIDEST = 640.dp

/** One screen: title, the line that tells how things are, a list, and the main action where the thumb reaches. */
@Composable
fun Page(
    title: String,
    back: (() -> Unit)? = null,
    below: String? = null, // a second line in the band
    gap: Dp = Space.medium, // between the parts of the list
    pull: Boolean = false, // pulling down asks the server; for screens that show what other devices may have changed
    actions: @Composable () -> Unit = {},
    bottom: (@Composable ColumnScope.() -> Unit)? = null,
    content: LazyListScope.() -> Unit,
) {
    val livery = LocalLivery.current
    Scaffold(
        contentWindowInsets = WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Top),
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(title, Modifier.semantics { heading() }, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        // With large text the band has room for the title only.
                        if (below != null && LocalDensity.current.fontScale <= LARGE) {
                            Text(
                                below, color = livery.onMastSoft, style = MaterialTheme.typography.bodyMedium,
                                maxLines = 1, overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                },
                navigationIcon = {
                    if (back != null) {
                        IconButton(onClick = back) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back))
                        }
                    }
                },
                actions = { CompositionLocalProvider(LocalOnMast provides true) { actions() } },
                expandedHeight = if (below == null) TopAppBarDefaults.TopAppBarExpandedHeight else 84.dp,
                windowInsets = WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Top),
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = livery.mast,
                    scrolledContainerColor = livery.mast,
                    navigationIconContentColor = livery.onMast,
                    titleContentColor = livery.onMast,
                    actionIconContentColor = livery.onMast,
                ),
            )
        },
    ) { inside ->
        Column(Modifier.fillMaxSize().padding(inside).imePadding()) {
            StatusLine()
            // Without buttons below, the last line can still be scrolled clear of the system's own bar.
            val bar = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
            val end = if (bottom == null) bar else 0.dp
            val place = Modifier.weight(1f).widthIn(max = WIDEST).fillMaxWidth().align(Alignment.CenterHorizontally)
            val list = @Composable { size: Modifier ->
                LazyColumn(
                    size,
                    contentPadding = PaddingValues(Space.medium, Space.medium, Space.medium, Space.medium + end),
                    verticalArrangement = Arrangement.spacedBy(gap),
                    content = content,
                )
            }
            if (pull) {
                val courier = LocalServices.current.courier
                PullToRefreshBox(isRefreshing = false, onRefresh = courier::askNow, place) { list(Modifier.fillMaxSize()) }
            } else {
                list(place)
            }
            if (bottom != null) Dock(bottom)
        }
    }
}

/** The main action lies on its own ground, right above the thumb. */
@Composable
private fun Dock(content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainer)) {
        HorizontalDivider()
        Column(
            Modifier.widthIn(max = WIDEST).fillMaxWidth().align(Alignment.CenterHorizontally)
                .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Bottom))
                .padding(horizontal = Space.medium, vertical = Space.medium * 3 / 4),
            verticalArrangement = Arrangement.spacedBy(Space.small),
        ) { CompositionLocalProvider(LocalOnCard provides true) { content() } }
    }
}

/** Words that belong together, on a white card. An edge is only for what is being approved or recorded. */
@Composable
fun Block(
    modifier: Modifier = Modifier,
    touch: (() -> Unit)? = null,
    edge: Color? = null,
    ground: Color = MaterialTheme.colorScheme.surfaceContainer,
    shape: Shape = MaterialTheme.shapes.medium,
    content: @Composable ColumnScope.() -> Unit,
) {
    val border = edge?.let { BorderStroke(2.dp, it) }
    val colors = CardDefaults.cardColors(ground, MaterialTheme.colorScheme.onSurface)
    val inside: @Composable ColumnScope.() -> Unit = {
        Column(
            Modifier.fillMaxWidth().padding(Space.medium),
            verticalArrangement = Arrangement.spacedBy(Space.small),
        ) { CompositionLocalProvider(LocalOnCard provides true) { content() } }
    }
    if (touch == null) {
        Card(modifier.fillMaxWidth(), colors = colors, border = border, shape = shape, content = inside)
    } else {
        Card(touch, modifier.fillMaxWidth(), colors = colors, border = border, shape = shape, content = inside)
    }
}

/** A sheet of paper has nearly sharp corners. Everything on it is what the customer will read. */
@Composable
fun PaperSheet(edge: Color? = null, content: @Composable ColumnScope.() -> Unit) =
    Block(edge = edge, shape = RoundedCornerShape(Space.paperRadius), content = content)

/**
 * A part of a paper that is longer than the screen. The parts follow each other without a gap and look like one sheet;
 * a fine line separates them.
 */
@Composable
fun PaperPart(
    first: Boolean = false,
    last: Boolean = false,
    touch: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val top = if (first) Space.paperRadius else 0.dp
    val bottom = if (last) Space.paperRadius else 0.dp
    val shape = RoundedCornerShape(top, top, bottom, bottom)
    val color = MaterialTheme.colorScheme.surfaceContainer
    val inside = @Composable {
        Column {
            if (!first) HorizontalDivider(Modifier.padding(horizontal = Space.medium))
            Column(
                Modifier.fillMaxWidth().padding(horizontal = Space.medium, vertical = Space.medium * 3 / 4),
                verticalArrangement = Arrangement.spacedBy(Space.small / 2),
            ) { CompositionLocalProvider(LocalOnCard provides true) { content() } }
        }
    }
    if (touch == null) {
        Surface(Modifier.fillMaxWidth(), shape = shape, color = color, content = inside)
    } else {
        Surface(touch, Modifier.fillMaxWidth(), shape = shape, color = color, content = inside)
    }
}

/**
 * One slip of the job book: the job above, and below the holes a stub that says how it stands. The stub has the color
 * of the state and always its words.
 */
@Composable
fun Docket(
    title: String,
    about: String,
    amount: String?,
    stub: String,
    state: String,
    tone: Tone,
    modifier: Modifier = Modifier,
    more: String = "",
    touch: (() -> Unit)? = null,
) {
    val large = LocalDensity.current.fontScale > LARGE
    val whole = modifier.fillMaxWidth().clip(RoundedCornerShape(Space.docketRadius))
    Column(if (touch == null) whole else whole.clickable(role = Role.Button, onClick = touch)) {
        Column(
            Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainer, Torn(above = true))
                .padding(start = Space.medium, end = Space.medium, top = 14.dp, bottom = 14.dp),
        ) {
            val words: @Composable (Modifier) -> Unit = { place ->
                Column(place, verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(title, style = MaterialTheme.typography.titleMedium)
                    if (about.isNotEmpty()) Soft(about)
                }
            }
            if (amount == null || large) {
                words(Modifier)
                if (amount != null) Text(amount, style = MaterialTheme.typography.headlineSmall)
            } else {
                Row(horizontalArrangement = Arrangement.spacedBy(Space.medium)) {
                    words(Modifier.weight(1f))
                    Text(amount, style = MaterialTheme.typography.headlineSmall, softWrap = false)
                }
            }
        }
        val holes = MaterialTheme.colorScheme.background
        FlowRow(
            Modifier.fillMaxWidth().background(softColor(tone), Torn(above = false))
                .drawBehind {
                    val step = HOLE.toPx() * 2.2f
                    drawLine(
                        holes, Offset(NOTCH.toPx() + step, 0f), Offset(size.width - NOTCH.toPx() - step / 2, 0f),
                        strokeWidth = HOLE.toPx(), cap = StrokeCap.Round,
                        pathEffect = PathEffect.dashPathEffect(floatArrayOf(0.1f, step)),
                    )
                }
                .padding(horizontal = Space.medium, vertical = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            itemVerticalAlignment = Alignment.CenterVertically,
        ) {
            if (stub.isNotEmpty()) Soft(stub, Modifier.padding(end = Space.medium))
            StateMark(state, tone)
            if (more.isNotEmpty()) Soft(more, Modifier.fillMaxWidth())
        }
    }
}

private val NOTCH = 9.dp
private val HOLE = 4.dp

/** Above this text size, things that stand side by side go below each other. */
const val LARGE = 1.3f

/** One half of a slip: round corners outside, and half of a punched hole at each side of the tear. */
private class Torn(private val above: Boolean) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline {
        val r = with(density) { Space.docketRadius.toPx() }
        val n = with(density) { NOTCH.toPx() }
        val (w, h) = size
        val path = Path().apply {
            moveTo(r, 0f)
            lineTo(w - r, 0f)
            arcTo(Rect(w - 2 * r, 0f, w, 2 * r), 270f, 90f, false)
            lineTo(w, h - n)
            arcTo(Rect(Offset(w, h), n), 270f, -90f, false)
            lineTo(n, h)
            arcTo(Rect(Offset(0f, h), n), 0f, -90f, false)
            lineTo(0f, r)
            arcTo(Rect(0f, 0f, 2 * r, 2 * r), 180f, 90f, false)
            close()
        }
        if (!above) {
            path.transform(Matrix().apply {
                translate(0f, h)
                scale(1f, -1f)
            })
        }
        return Outline.Generic(path)
    }
}

@Composable
fun Heading(text: String) {
    Text(text, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
}

@Composable
fun Soft(text: String, modifier: Modifier = Modifier) {
    Text(
        text, modifier,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        style = MaterialTheme.typography.bodyMedium,
    )
}

typealias Tone = com.mehzsolution.businessconnector.rules.Tone

@Composable
fun toneColor(tone: Tone): Color = with(LocalStateColors.current) {
    when (tone) {
        Tone.PLAIN -> plain
        Tone.GOOD -> good
        Tone.WAIT -> wait
        Tone.BAD -> bad
    }
}

@Composable
fun softColor(tone: Tone): Color = with(LocalStateColors.current) {
    when (tone) {
        Tone.PLAIN -> plainSoft
        Tone.GOOD -> goodSoft
        Tone.WAIT -> waitSoft
        Tone.BAD -> badSoft
    }
}

/** The same shape for the same kind of state everywhere, so that it is not told by color alone. */
@Composable
private fun ToneIcon(tone: Tone, modifier: Modifier = Modifier) {
    val icon = when (tone) {
        Tone.PLAIN -> return // nothing to do and nothing to celebrate
        Tone.GOOD -> Icons.Filled.CheckCircle
        Tone.WAIT -> Icons.Filled.Info
        Tone.BAD -> Icons.Filled.Warning
    }
    Icon(icon, null, modifier, tint = toneColor(tone))
}

@Composable
fun StateMark(text: String, tone: Tone) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        ToneIcon(tone, Modifier.size(18.dp))
        StateWords(text, tone, Modifier.weight(1f, fill = false))
    }
}

/** A state in words. The color only repeats what the words say. */
@Composable
fun StateWords(text: String, tone: Tone, modifier: Modifier = Modifier) {
    Text(
        text, modifier,
        color = toneColor(tone),
        style = MaterialTheme.typography.bodyMedium,
        fontWeight = FontWeight.SemiBold,
    )
}

/** How things are, right under the band and as wide as it. */
@Composable
fun Strip(text: String, tone: Tone, content: @Composable ColumnScope.() -> Unit = {}) {
    Column(
        Modifier.fillMaxWidth().background(softColor(tone)).padding(horizontal = Space.medium, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(Space.small),
    ) {
        StateMark(text, tone)
        CompositionLocalProvider(LocalOnCard provides false) { content() }
    }
}

/** Something the owner should read before going on. Read aloud when it appears. */
@Composable
fun Notice(text: String, tone: Tone, content: @Composable ColumnScope.() -> Unit = {}) {
    Block(ground = softColor(tone)) {
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            ToneIcon(tone, Modifier.padding(top = 1.dp).size(20.dp))
            StateWords(text, tone, Modifier.weight(1f).semantics { liveRegion = LiveRegionMode.Polite })
        }
        CompositionLocalProvider(LocalOnCard provides false) { content() }
    }
}

@Composable
fun MainButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    busy: Boolean = false,
    starts: Boolean = false, // the yellow one: it starts a job, and there is only one in the app
    icon: (@Composable () -> Unit)? = null,
) {
    val livery = LocalLivery.current
    Button(
        onClick = onClick,
        modifier = modifier.fillMaxWidth().heightIn(min = if (starts) 64.dp else 56.dp),
        enabled = enabled && !busy,
        shape = MaterialTheme.shapes.medium,
        colors = if (starts) {
            ButtonDefaults.buttonColors(livery.signal, livery.onSignal)
        } else {
            ButtonDefaults.buttonColors()
        },
    ) {
        if (busy) {
            val waiting = stringResource(R.string.please_wait)
            CircularProgressIndicator(
                Modifier.padding(end = Space.small).heightIn(max = 24.dp).widthIn(max = 24.dp)
                    .semantics { contentDescription = waiting },
                strokeWidth = 2.dp,
            )
        } else if (icon != null) {
            Box(Modifier.padding(end = Space.small)) { icon() }
        }
        Text(text, style = MaterialTheme.typography.titleMedium)
    }
}

/** True inside the band with the title. */
private val LocalOnMast = staticCompositionLocalOf { false }

/** True on the white of a card, a paper or the ground of the main action. */
private val LocalOnCard = staticCompositionLocalOf { false }

@Composable
fun SideButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    icon: (@Composable () -> Unit)? = null,
) {
    // Green on white, and white on every other ground, so that it does not sink in.
    val ground = if (LocalOnCard.current) LocalLivery.current.brandSoft else MaterialTheme.colorScheme.surfaceContainer
    Button(
        onClick = onClick,
        modifier = modifier.heightIn(min = Space.target),
        enabled = enabled,
        shape = MaterialTheme.shapes.small,
        colors = ButtonDefaults.buttonColors(ground, MaterialTheme.colorScheme.primary),
        contentPadding = PaddingValues(horizontal = Space.medium, vertical = Space.small),
    ) {
        if (icon != null) Box(Modifier.padding(end = Space.small)) { icon() }
        Text(text)
    }
}

@Composable
fun WordButton(text: String, onClick: () -> Unit, bad: Boolean = false, enabled: Boolean = true) {
    TextButton(onClick, Modifier.heightIn(min = Space.target), enabled = enabled) {
        // On the band everything is white; what it does is asked again before it happens.
        val color = when {
            !enabled -> Color.Unspecified
            LocalOnMast.current -> LocalLivery.current.onMast
            bad -> MaterialTheme.colorScheme.error
            else -> Color.Unspecified
        }
        Text(text, color = color)
    }
}

@Composable
fun Field(
    label: String,
    value: String,
    onChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    longest: Int = 120,
    lines: Int = 1,
    keyboard: KeyboardType = KeyboardType.Text,
    problem: String? = null,
    hint: String? = null,
) {
    OutlinedTextField(
        value = value,
        onValueChange = { onChange(it.take(longest)) },
        modifier = modifier.fillMaxWidth(),
        label = { Text(label) },
        singleLine = lines == 1,
        minLines = lines,
        isError = problem != null,
        shape = MaterialTheme.shapes.small,
        colors = OutlinedTextFieldDefaults.colors(
            focusedContainerColor = MaterialTheme.colorScheme.surfaceContainer,
            unfocusedContainerColor = MaterialTheme.colorScheme.surfaceContainer,
            errorContainerColor = MaterialTheme.colorScheme.surfaceContainer,
        ),
        supportingText = (problem ?: hint)?.let { { Text(it) } },
        keyboardOptions = KeyboardOptions(
            capitalization = if (keyboard == KeyboardType.Text) {
                KeyboardCapitalization.Sentences
            } else {
                KeyboardCapitalization.None
            },
            keyboardType = keyboard,
        ),
    )
}

@Composable
fun Tick(text: String, on: Boolean, onChange: (Boolean) -> Unit, modifier: Modifier = Modifier) {
    Row(
        modifier.fillMaxWidth().heightIn(min = Space.target)
            .toggleable(value = on, role = Role.Checkbox, onValueChange = onChange),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.small),
    ) {
        Checkbox(checked = on, onCheckedChange = null)
        Text(text, Modifier.weight(1f))
    }
}

@Composable
fun Option(text: String, chosen: Boolean, onChoose: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = Space.target)
            .selectable(selected = chosen, role = Role.RadioButton, onClick = onChoose),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Space.small),
    ) {
        RadioButton(selected = chosen, onClick = null)
        Text(text, Modifier.weight(1f))
    }
}

/** Words on the left and an amount on the right; at large text sizes the amount goes below. */
@Composable
fun Pair(left: String, right: String, strong: Boolean = false) {
    val style = with(MaterialTheme.typography) { if (strong) headlineSmall else bodyLarge }
    FlowRow(
        Modifier.fillMaxWidth().semantics(mergeDescendants = true) {},
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(left, Modifier.padding(end = Space.medium), style = style)
        Text(right, style = style)
    }
}

/** The last line of a paper: what it comes to. */
@Composable
fun Total(words: String, amount: String) {
    Surface(color = LocalLivery.current.plainSoft, shape = MaterialTheme.shapes.small) {
        FlowRow(
            Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}
                .padding(horizontal = Space.medium * 3 / 4, vertical = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            itemVerticalAlignment = Alignment.CenterVertically,
        ) {
            Text(words, Modifier.padding(end = Space.medium), style = MaterialTheme.typography.titleMedium)
            Text(amount, style = MaterialTheme.typography.headlineMedium)
        }
    }
}

/**
 * A line of a list. Lines that follow each other are one card: only its first and its last line have round corners, and
 * the ground shows between them ([ROWS] as the gap of the page).
 */
@Composable
fun ListRow(
    title: String,
    below: String = "",
    onClick: () -> Unit,
    at: Int = 0,
    of: Int = 1,
    end: @Composable () -> Unit = { Further() },
) {
    val top = if (at == 0) Space.cardRadius else 0.dp
    val bottom = if (at == of - 1) Space.cardRadius else 0.dp
    Surface(
        onClick, Modifier.fillMaxWidth(), color = MaterialTheme.colorScheme.surfaceContainer,
        shape = RoundedCornerShape(top, top, bottom, bottom),
    ) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(horizontal = Space.medium, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(Space.medium),
        ) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(title, style = MaterialTheme.typography.titleMedium)
                if (below.isNotEmpty()) Soft(below)
            }
            end()
        }
    }
}

/** The same line where there is nothing to open. */
@Composable
fun ListLine(title: String, below: String, at: Int, of: Int) {
    val top = if (at == 0) Space.cardRadius else 0.dp
    val bottom = if (at == of - 1) Space.cardRadius else 0.dp
    Surface(
        Modifier.fillMaxWidth(), color = MaterialTheme.colorScheme.surfaceContainer,
        shape = RoundedCornerShape(top, top, bottom, bottom),
    ) {
        Column(
            Modifier.padding(horizontal = Space.medium, vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Text(title, fontWeight = FontWeight.Medium)
            Soft(below)
        }
    }
}

/** The line leads to another screen. */
@Composable
private fun Further() = Icon(
    Icons.AutoMirrored.Filled.KeyboardArrowRight, null, tint = MaterialTheme.colorScheme.onSurfaceVariant,
)

/** How many things wait behind a line of a list. */
@Composable
fun Count(number: Int) {
    if (number == 0) return Further()
    Surface(color = MaterialTheme.colorScheme.primary, shape = CircleShape) {
        Text(
            number.toString(), Modifier.padding(horizontal = 9.dp, vertical = 2.dp).clearAndSetSemantics {},
            style = MaterialTheme.typography.labelLarge,
        )
    }
}

/** What can be done with a file: a picture above one word, side by side. */
@Composable
fun FlowRowScope.Tile(text: String, icon: Painter, onClick: () -> Unit) {
    Button(
        onClick, Modifier.weight(1f).heightIn(min = 72.dp), shape = MaterialTheme.shapes.small,
        colors = ButtonDefaults.buttonColors(LocalLivery.current.brandSoft, MaterialTheme.colorScheme.primary),
        contentPadding = PaddingValues(Space.small),
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Icon(icon, null)
            Text(text, textAlign = TextAlign.Center)
        }
    }
}

/** The gap between the lines of one list. */
val ROWS = 1.5.dp

/** A list without anything in it yet: an empty slip that says how the first one is made. */
@Composable
fun Empty(text: String) {
    val line = MaterialTheme.colorScheme.outline
    Text(
        text,
        Modifier.fillMaxWidth().drawBehind {
            val dash = Space.small.toPx()
            drawRoundRect(
                line, cornerRadius = CornerRadius(Space.docketRadius.toPx()),
                style = Stroke(1.5.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(dash, dash))),
            )
        }.padding(Space.large),
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        style = MaterialTheme.typography.bodyLarge,
    )
}

/** One of a few views of the same list. */
@Composable
fun Chip(text: String, chosen: Boolean, onChoose: () -> Unit) {
    FilterChip(
        selected = chosen, onClick = onChoose, label = { Text(text) },
        modifier = Modifier.heightIn(min = Space.target), shape = MaterialTheme.shapes.small, border = null,
        colors = FilterChipDefaults.filterChipColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainer,
            labelColor = MaterialTheme.colorScheme.onSurface,
            selectedContainerColor = MaterialTheme.colorScheme.primary,
            selectedLabelColor = MaterialTheme.colorScheme.onPrimary,
        ),
    )
}

@Composable
fun Question(
    title: String,
    text: String,
    yes: String,
    onYes: () -> Unit,
    onNo: () -> Unit,
    bad: Boolean = false,
    no: String = stringResource(R.string.go_back),
    more: @Composable () -> Unit = {},
) {
    AlertDialog(
        onDismissRequest = onNo,
        title = { Text(title) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(Space.small)) {
                Text(text)
                more()
            }
        },
        confirmButton = { WordButton(yes, onYes, bad = bad) },
        dismissButton = { WordButton(no, onNo) },
    )
}

@Composable
fun Loading() {
    val words = stringResource(R.string.loading)
    Box(Modifier.fillMaxWidth().padding(Space.large), Alignment.Center) {
        CircularProgressIndicator(Modifier.semantics { contentDescription = words })
    }
}

/** A sheet with a form opens in full, so that the keyboard does not hide half of it. */
@Composable
fun rememberFullSheet(): SheetState =
    rememberBottomSheetState(SheetValue.Hidden, enabledValues = setOf(SheetValue.Hidden, SheetValue.Expanded))

/** Buttons side by side, and below each other when the window is narrow or the text is large. */
@Composable
fun Buttons(content: @Composable FlowRowScope.() -> Unit) {
    FlowRow(
        horizontalArrangement = Arrangement.spacedBy(Space.small),
        verticalArrangement = Arrangement.spacedBy(Space.small),
        content = content,
    )
}

/** The window, which on a wide screen or beside another app is not the whole display. */
@Composable
fun windowSize(): DpSize {
    val size = LocalWindowInfo.current.containerSize
    return with(LocalDensity.current) { DpSize(size.width.toDp(), size.height.toDp()) }
}

/**
 * What a form was opened with. It stays the same when the phone is turned, also when a newer version came in: old
 * words must never be saved on the version of somebody else's change.
 */
@Suppress("UNCHECKED_CAST")
@Composable
fun <T : Kept> rememberOpened(kind: Kind, known: T?): T? {
    val text = rememberSaveable { known?.text().orEmpty() }
    return remember(text) { if (text.isEmpty()) null else kind.read(text) as T }
}
