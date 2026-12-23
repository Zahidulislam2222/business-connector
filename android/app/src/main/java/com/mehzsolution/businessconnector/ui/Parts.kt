package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.BorderStroke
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
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Kind
import com.mehzsolution.businessconnector.data.text
import com.mehzsolution.businessconnector.rules.Kept
import com.mehzsolution.businessconnector.ui.theme.LocalStateColors
import com.mehzsolution.businessconnector.ui.theme.Space

private val WIDEST = 640.dp

/** One screen: title, the line that tells how things are, a list, and the main action where the thumb reaches. */
@Composable
fun Page(
    title: String,
    back: (() -> Unit)? = null,
    pull: Boolean = false, // pulling down asks the server; for screens that show what other devices may have changed
    actions: @Composable () -> Unit = {},
    bottom: (@Composable ColumnScope.() -> Unit)? = null,
    content: LazyListScope.() -> Unit,
) {
    Scaffold(
        contentWindowInsets = WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Top),
        topBar = {
            TopAppBar(
                title = { Text(title, Modifier.semantics { heading() }) },
                navigationIcon = {
                    if (back != null) {
                        IconButton(onClick = back) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back))
                        }
                    }
                },
                actions = { actions() },
                windowInsets = WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Top),
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background,
                    scrolledContainerColor = MaterialTheme.colorScheme.background,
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
                    verticalArrangement = Arrangement.spacedBy(Space.medium),
                    content = content,
                )
            }
            if (pull) {
                val courier = LocalServices.current.courier
                PullToRefreshBox(isRefreshing = false, onRefresh = courier::askNow, place) { list(Modifier.fillMaxSize()) }
            } else {
                list(place)
            }
            if (bottom != null) {
                Column(
                    Modifier.widthIn(max = WIDEST).fillMaxWidth().align(Alignment.CenterHorizontally)
                        .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Bottom))
                        .padding(horizontal = Space.medium, vertical = Space.small),
                    verticalArrangement = Arrangement.spacedBy(Space.small),
                    content = bottom,
                )
            }
        }
    }
}

@Composable
fun Block(
    modifier: Modifier = Modifier,
    touch: (() -> Unit)? = null,
    edge: Color = MaterialTheme.colorScheme.outlineVariant,
    content: @Composable ColumnScope.() -> Unit,
) {
    val inner = Modifier.fillMaxWidth().padding(Space.medium)
    val border = BorderStroke(1.dp, edge)
    val colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer)
    val inside: @Composable ColumnScope.() -> Unit = {
        Column(inner, verticalArrangement = Arrangement.spacedBy(Space.small), content = content)
    }
    if (touch == null) {
        Card(modifier.fillMaxWidth(), colors = colors, border = border, content = inside)
    } else {
        Card(touch, modifier.fillMaxWidth(), colors = colors, border = border, content = inside)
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

enum class Tone { GOOD, WAIT, BAD }

@Composable
fun toneColor(tone: Tone): Color = with(LocalStateColors.current) {
    when (tone) {
        Tone.GOOD -> good
        Tone.WAIT -> wait
        Tone.BAD -> bad
    }
}

/** A state in words. The color only repeats what the words say. */
@Composable
fun StateWords(text: String, tone: Tone, modifier: Modifier = Modifier) {
    Text(
        text, modifier,
        color = toneColor(tone),
        style = MaterialTheme.typography.bodyMedium,
        fontWeight = FontWeight.Medium,
    )
}

/** Something the owner should read before going on. Read aloud when it appears. */
@Composable
fun Notice(text: String, tone: Tone, content: @Composable ColumnScope.() -> Unit = {}) {
    Block(edge = toneColor(tone)) {
        StateWords(text, tone, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        content()
    }
}

@Composable
fun MainButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    busy: Boolean = false,
    icon: (@Composable () -> Unit)? = null,
) {
    Button(
        onClick = onClick,
        modifier = modifier.fillMaxWidth().heightIn(min = 56.dp),
        enabled = enabled && !busy,
        shape = MaterialTheme.shapes.small,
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

@Composable
fun SideButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    icon: (@Composable () -> Unit)? = null,
) {
    OutlinedButton(
        onClick = onClick,
        modifier = modifier.heightIn(min = Space.target),
        enabled = enabled,
        shape = MaterialTheme.shapes.small,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
    ) {
        if (icon != null) Box(Modifier.padding(end = Space.small)) { icon() }
        Text(text)
    }
}

@Composable
fun WordButton(text: String, onClick: () -> Unit, bad: Boolean = false, enabled: Boolean = true) {
    TextButton(onClick, Modifier.heightIn(min = Space.target), enabled = enabled) {
        Text(text, color = if (bad && enabled) MaterialTheme.colorScheme.error else Color.Unspecified)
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
    val weight = if (strong) FontWeight.Bold else FontWeight.Normal
    FlowRow(
        Modifier.fillMaxWidth().semantics(mergeDescendants = true) {},
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(left, Modifier.padding(end = Space.medium), fontWeight = weight)
        Text(right, fontWeight = weight)
    }
}

@Composable
fun ListRow(title: String, below: String = "", onClick: () -> Unit, end: @Composable () -> Unit = {}) {
    Surface(color = MaterialTheme.colorScheme.background) {
        Row(
            Modifier.fillMaxWidth().clickable(onClick = onClick).heightIn(min = 56.dp)
                .padding(vertical = Space.small),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text(title, style = MaterialTheme.typography.bodyLarge)
                if (below.isNotEmpty()) Soft(below)
            }
            end()
        }
    }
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
