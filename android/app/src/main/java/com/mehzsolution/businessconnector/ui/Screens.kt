package com.mehzsolution.businessconnector.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Person
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.material3.NavigationRailItemDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.graphics.vector.rememberVectorPainter
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavController
import androidx.navigation.NavDestination.Companion.hasRoute
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavGraphBuilder
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.toRoute
import com.mehzsolution.businessconnector.R
import com.mehzsolution.businessconnector.data.Values
import com.mehzsolution.businessconnector.net.SignIn
import com.mehzsolution.businessconnector.rules.Document
import com.mehzsolution.businessconnector.rules.States
import com.mehzsolution.businessconnector.ui.theme.LocalLivery
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable

/** The way into the app through the browser, which only the activity can open. */
interface Entrance {
    var answer: SignIn.Result?
    val opening: Boolean

    fun signIn()
}

val LocalEntrance = staticCompositionLocalOf<Entrance> { error("only the activity can open the browser") }

/** The places of the app. */
object At {
    @Serializable data object Jobs

    @Serializable data object Documents

    @Serializable data object Customers

    @Serializable data object Prices

    @Serializable data object More

    @Serializable data class Note(val id: String, val speak: Boolean = false, val photo: Boolean = false)

    @Serializable data class Capture(val id: String)

    @Serializable data class Draft(val id: String)

    @Serializable data class Issue(val id: String)

    @Serializable data class Paper(val id: String)

    @Serializable data class Message(val document: String)

    @Serializable data class Customer(val id: String?)

    @Serializable data class Price(val id: String?)

    @Serializable data object TaxRates

    @Serializable data object Reminders

    @Serializable data object Requests

    @Serializable data object Activity

    @Serializable data object NeedsYou

    @Serializable data object Settings

    @Serializable data object Business

    @Serializable data object ReminderDays

    @Serializable data object Ai

    @Serializable data object Devices

    @Serializable data object Licences
}

/** Ways between the screens. */
class Go(private val nav: NavController) {
    fun back() {
        // A second tap while the screen is leaving does nothing.
        if (nav.currentBackStackEntry?.lifecycle?.currentState == Lifecycle.State.RESUMED) nav.popBackStack()
    }

    fun to(place: Any) = nav.navigate(place) { launchSingleTop = true }

    /** The present screen is done and leaves no trace on the way back. */
    fun instead(place: Any) = nav.navigate(place) {
        nav.currentDestination?.let { popUpTo(it.id) { inclusive = true } }
    }

    fun document(document: Document) =
        to(if (document.state == States.DRAFT) At.Draft(document.id) else At.Paper(document.id))

    fun tab(place: Any) = nav.navigate(place) {
        popUpTo(nav.graph.findStartDestination().id) { saveState = true }
        launchSingleTop = true
        restoreState = true
    }
}

@Composable
fun AppScreens(openReminders: Boolean = false, remindersOpened: () -> Unit = {}) {
    val services = LocalServices.current
    val secrets by services.vault.secrets.collectAsStateWithLifecycle()
    val known by remember { services.store.watch(Values.BUSINESS).map { it ?: "" } }
        .collectAsStateWithLifecycle(null)
    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        when {
            known == null -> Unit // for the blink of an eye
            known == "" && secrets.session == null -> Welcome()
            else -> Inside(openReminders, remindersOpened)
        }
        OtherBusiness()
        NotTold()
    }
}

private class Tab(val place: Any, val name: Int, val icon: @Composable () -> Painter)

private val tabs = listOf(
    Tab(At.Jobs, R.string.jobs) { rememberVectorPainter(Icons.Filled.Home) },
    Tab(At.Documents, R.string.documents) { painterResource(R.drawable.ic_document) },
    Tab(At.Customers, R.string.customers) { rememberVectorPainter(Icons.Filled.Person) },
    Tab(At.Prices, R.string.prices) { painterResource(R.drawable.ic_pound) },
    Tab(At.More, R.string.more) { rememberVectorPainter(Icons.Filled.Menu) },
)

private val WIDE = 600.dp

@Composable
private fun Inside(openReminders: Boolean, remindersOpened: () -> Unit) {
    val nav = rememberNavController()
    val go = remember(nav) { Go(nav) }
    val here = nav.currentBackStackEntryAsState().value?.destination
    val tab = tabs.find { here?.hasRoute(it.place::class) == true }
    val wide = windowSize().width >= WIDE
    LaunchedEffect(openReminders) {
        if (openReminders) {
            go.to(At.Reminders)
            remindersOpened()
        }
    }
    if (wide) {
        Row(Modifier.fillMaxSize()) {
            if (tab != null) {
                val livery = LocalLivery.current
                // The band goes on beside the pages, so the clock above it stays readable.
                NavigationRail(containerColor = livery.mast) {
                    Column(Modifier.fillMaxHeight().verticalScroll(rememberScrollState())) {
                        for (each in tabs) {
                            NavigationRailItem(
                                selected = each == tab,
                                onClick = { go.tab(each.place) },
                                icon = { Icon(each.icon(), null) },
                                label = { Text(stringResource(each.name)) },
                                colors = NavigationRailItemDefaults.colors(
                                    selectedIconColor = livery.onMast, selectedTextColor = livery.onMast,
                                    indicatorColor = livery.mastLight,
                                    unselectedIconColor = livery.onMastSoft, unselectedTextColor = livery.onMastSoft,
                                ),
                            )
                        }
                    }
                }
            }
            Places(nav, go, Modifier.weight(1f))
        }
    } else {
        val bar = tab != null && !WindowInsets.isImeVisible
        Column(Modifier.fillMaxSize()) {
            val used = if (bar) Modifier.consumeWindowInsets(WindowInsets.navigationBars) else Modifier
            Places(nav, go, Modifier.weight(1f).then(used))
            if (bar) {
                TabBar(tab, go)
            }
        }
    }
}

/** Five words have to fit beside each other, so their size follows the owner's text size only this far. */
private const val TAB_TEXT_MOST = 1.1f

@Composable
private fun TabBar(tab: Tab?, go: Go) {
    val usual = LocalDensity.current
    val density = Density(usual.density, usual.fontScale.coerceAtMost(TAB_TEXT_MOST))
    CompositionLocalProvider(LocalDensity provides density) {
        NavigationBar(containerColor = MaterialTheme.colorScheme.surfaceContainer, tonalElevation = 0.dp) {
            for (each in tabs) {
                NavigationBarItem(
                    selected = each == tab,
                    onClick = { go.tab(each.place) },
                    icon = { Icon(each.icon(), null) },
                    label = { Text(stringResource(each.name), maxLines = 1, overflow = TextOverflow.Ellipsis) },
                )
            }
        }
    }
}

@Composable
private fun Places(nav: androidx.navigation.NavHostController, go: Go, modifier: Modifier) {
    NavHost(nav, At.Jobs, modifier) { places(go) }
}

private fun NavGraphBuilder.places(go: Go) {
    composable<At.Jobs> { Jobs(go) }
    composable<At.Documents> { Documents(go) }
    composable<At.Customers> { Customers(go) }
    composable<At.Prices> { Prices(go) }
    composable<At.More> { More(go) }
    composable<At.Note> { it.toRoute<At.Note>().let { at -> NoteScreen(go, at.id, at.speak, at.photo) } }
    composable<At.Capture> { CaptureScreen(go, it.toRoute<At.Capture>().id) }
    composable<At.Draft> { DraftScreen(go, it.toRoute<At.Draft>().id) }
    composable<At.Issue> { IssueScreen(go, it.toRoute<At.Issue>().id) }
    composable<At.Paper> { PaperScreen(go, it.toRoute<At.Paper>().id) }
    composable<At.Message> { MessageScreen(go, it.toRoute<At.Message>().document) }
    composable<At.Customer> { CustomerScreen(go, it.toRoute<At.Customer>().id) }
    composable<At.Price> { PriceScreen(go, it.toRoute<At.Price>().id) }
    composable<At.TaxRates> { TaxRates(go) }
    composable<At.Reminders> { RemindersScreen(go) }
    composable<At.Requests> { RequestsScreen(go) }
    composable<At.Activity> { ActivityScreen(go) }
    composable<At.NeedsYou> { NeedsYouScreen(go) }
    composable<At.Settings> { SettingsScreen(go) }
    composable<At.Business> { BusinessScreen(go) }
    composable<At.ReminderDays> { ReminderDaysScreen(go) }
    composable<At.Ai> { AiScreen(go) }
    composable<At.Devices> { DevicesScreen(go) }
    composable<At.Licences> { LicencesScreen(go) }
}

/** The phone is signed out, but the server does not know it. */
@Composable
private fun NotTold() {
    val account = LocalServices.current.account
    val context = LocalContext.current
    val page = account.notTold.collectAsStateWithLifecycle().value ?: return
    Question(
        title = stringResource(R.string.not_told_title),
        text = stringResource(R.string.not_told_text),
        yes = stringResource(if (page.isEmpty()) R.string.understood else R.string.account_page),
        onYes = {
            account.seenNotTold()
            if (page.isNotEmpty()) openPage(context, page)
        },
        onNo = account::seenNotTold,
        no = stringResource(R.string.close),
    )
}

/** After a sign-in into another business, while work of the earlier one is not sent yet. */
@Composable
private fun OtherBusiness() {
    val services = LocalServices.current
    val other by services.account.otherBusiness.collectAsStateWithLifecycle()
    val id = other ?: return
    Question(
        title = stringResource(R.string.other_business_title),
        text = stringResource(R.string.other_business_text),
        yes = stringResource(R.string.other_business_remove),
        onYes = {
            services.scope.launch {
                services.account.startAgainWith(id)
                services.courier.ask()
            }
        },
        no = stringResource(R.string.other_business_keep),
        onNo = { services.scope.launch { services.account.signOut(removeCopy = false) } },
        bad = true,
    )
}
