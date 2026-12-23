using BusinessConnector.App.Services;
using BusinessConnector.App.Views;
using BusinessConnector.Core;
using BusinessConnector.Core.Keys;
using BusinessConnector.Core.Screens;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Windows.Graphics;
using Windows.Networking.Connectivity;

namespace BusinessConnector.App;

/// <summary>The one window: menu, page, and the line that says whether everything is saved.</summary>
public sealed partial class MainWindow : Window, INavigator
{
    /// <summary>The menu grows with the text size, but never takes more than half again.</summary>
    private const double MenuWidth = 260, WidestMenu = 1.5;

    private readonly Microsoft.UI.System.ThemeSettings _contrast;
    private const int UsualWidth = 1280;
    private const int UsualHeight = 840;
    private const int LeastWidth = 360;
    private const int LeastHeight = 480;
    private const int LongestHistory = 20;
    private static readonly TimeSpan LookAgainAfter = TimeSpan.FromSeconds(30);

    private readonly WindowPlatform _platform;
    private readonly Parts _parts;
    private DateTimeOffset _lookedAt;
    private bool _isMoving;
    private bool _hasEnded;

    public MainWindow()
    {
#if DEBUG
        _platform = Testing.Hooks.Platform(this) ?? new WindowPlatform(this);
        _parts = Testing.Hooks.Parts(_platform) ?? new Parts(AppSettings.OfThisBuild(), Places.Data, _platform, new HelloKeyring());
#else
        _platform = new WindowPlatform(this);
        _parts = new Parts(AppSettings.OfThisBuild(), Places.Data, _platform, new HelloKeyring());
#endif
        _parts.Navigator = this;
        Shell = new ShellScreen(_parts);
        InitializeComponent();
        AppWindow.SetIcon(Places.Icon);
        Menu.OpenPaneLength = MenuWidth * Math.Min(Controls.Room.TextSize, WidestMenu);
        _contrast = Microsoft.UI.System.ThemeSettings.CreateForWindowId(AppWindow.Id);
        PaintTitleBar();
        Root.ActualThemeChanged += (_, _) => PaintTitleBar();
        _contrast.Changed += (_, _) => PaintTitleBar();
        Activated += OnActivated;
        AppWindow.Closing += OnClosing;
        Shell.MayLeave = MayLeaveAsync;
    }

    public ShellScreen Shell { get; }

    private ScreenPage? Page => Pages.Content as ScreenPage;

    public void Open()
    {
        SetSize();
        Shell.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(ShellScreen.ShowsWelcome))
            {
                ShowWelcomeOrPages();
            }
        };
        Shell.Enter();
        Bindings.Update(); // a window does this only when it is activated, which can be late
        if (Pages.Content is null && WelcomePlace.Content is null)
        {
            ShowWelcomeOrPages();
        }
        NetworkInformation.NetworkStatusChanged += OnNetwork;
        _platform.NotificationOpened += () =>
        {
            ComeToFront();
            Go(new Place.Reminders());
        };
        _platform.StartNotifications();
#if DEBUG
        if (Testing.Hooks.Show(this, _parts))
        {
            return;
        }
#endif
        Activate();
    }

    public void ComeToFront() => _platform.Front();

    public async void Go(Place place) => await MoveAsync(() => Pages.Navigate(PageOf(place), Visit(place)));

    public async void Replace(Place place) => await MoveAsync(() =>
    {
        Pages.Navigate(PageOf(place), Visit(place));
        Pages.BackStack.RemoveAt(Pages.BackStack.Count - 1);
    });

    public async void Back() => await MoveAsync(() =>
    {
        if (Pages.CanGoBack)
        {
            Pages.GoBack();
        }
        else if (Page?.Screen is not DocumentsScreen)
        {
            Pages.Navigate(typeof(DocumentsPage), Visit(new Place.Documents()));
            Pages.BackStack.Clear();
        }
    });

    private async Task MoveAsync(Action move)
    {
        if (_isMoving)
        {
            return;
        }
        _isMoving = true;
        try
        {
            if (Page is { } page && !await page.Screen.LeaveAsync())
            {
                return;
            }
            move();
            ShowWhere();
            while (Pages.BackStack.Count > LongestHistory)
            {
                Pages.BackStack.RemoveAt(0);
            }
        }
        finally
        {
            _isMoving = false;
        }
    }

    private async Task<bool> MayLeaveAsync()
    {
        if (_isMoving)
        {
            return false;
        }
        _isMoving = true;
        try
        {
            return Page is not { } page || await page.Screen.LeaveAsync();
        }
        finally
        {
            _isMoving = false;
        }
    }

    private Visit Visit(Place place) => new(place, ScreenOf(place), MovesFocus: Pages.Content is not null);

    private Screen ScreenOf(Place place) => place switch
    {
        Place.Documents p => new DocumentsScreen(_parts, p.Filter),
        Place.Draft p => new DraftScreen(_parts, p.Id),
        Place.Issue p => new IssueScreen(_parts, p.Id),
        Place.Document p => new DocumentScreen(_parts, p.Id),
        Place.Message p => new MessageScreen(_parts, p.DocumentId, p.Purpose),
        Place.Notes => new NotesScreen(_parts),
        Place.Customers => new CustomersScreen(_parts),
        Place.Customer p => new CustomerScreen(_parts, p.Id, p.ForDraft),
        Place.Prices => new PricesScreen(_parts),
        Place.Price p => new PriceScreen(_parts, p.Id),
        Place.TaxRate p => new TaxRateScreen(_parts, p.Id),
        Place.Reminders => new RemindersScreen(_parts),
        Place.Requests => new RequestsScreen(_parts),
        Place.Activity => new ActivityScreen(_parts),
        Place.NeedsYou => new NeedsYouScreen(_parts),
        Place.TakeBack p => new TakeBackScreen(_parts, p.CheckId),
        Place.Business p => new BusinessScreen(_parts, p.BringsBack),
        Place.Settings => new SettingsScreen(_parts, () => Shell.ShowsWelcome = true),
        Place.Licences => new LicencesScreen(_parts, Places.Licences),
        _ => throw new InvalidOperationException(place.GetType().Name),
    };

    private static Type PageOf(Place place) => place switch
    {
        Place.Documents => typeof(DocumentsPage),
        Place.Draft => typeof(DraftPage),
        Place.Issue => typeof(IssuePage),
        Place.Document => typeof(DocumentPage),
        Place.Message => typeof(MessagePage),
        Place.Notes => typeof(NotesPage),
        Place.Customers => typeof(CustomersPage),
        Place.Customer => typeof(CustomerPage),
        Place.Prices => typeof(PricesPage),
        Place.Price => typeof(PricePage),
        Place.TaxRate => typeof(TaxRatePage),
        Place.Reminders => typeof(RemindersPage),
        Place.Requests => typeof(RequestsPage),
        Place.Activity => typeof(ActivityListPage),
        Place.NeedsYou => typeof(NeedsYouPage),
        Place.TakeBack => typeof(TakeBackPage),
        Place.Business => typeof(BusinessPage),
        Place.Settings => typeof(SettingsPage),
        Place.Licences => typeof(LicencesPage),
        _ => throw new InvalidOperationException(place.GetType().Name),
    };

    /// <summary>After a sign-in the PC may hold another business, so no page of before stays open or in the history.</summary>
    private void ShowWelcomeOrPages()
    {
        if (Shell.ShowsWelcome)
        {
            Page?.Screen.Left();
            WelcomePlace.Navigate(typeof(WelcomePage), new Visit(new Place.Settings(), new WelcomeScreen(_parts, Shell.SignedIn), true));
            return;
        }
        (WelcomePlace.Content as ScreenPage)?.Screen.Left();
        WelcomePlace.Content = null;
        var start = Shell.StartPlace();
        Pages.Navigate(PageOf(start), Visit(start));
        Pages.BackStack.Clear();
        ShowWhere();
    }

    /// <summary>Marks the open page in the menu. Never from inside the navigation: a change here makes Windows lay out the
    /// new page at once, before it has its view model.</summary>
    private void ShowWhere()
    {
        if (Page?.Visit is not { } visit)
        {
            return;
        }
        Menu.IsBackEnabled = Pages.CanGoBack || visit.Screen is not DocumentsScreen;
        var name = visit.Screen switch
        {
            DraftScreen or IssueScreen or DocumentScreen or MessageScreen or DocumentsScreen => "Documents",
            NotesScreen => "Notes",
            CustomersScreen or CustomerScreen => "Customers",
            PricesScreen or PriceScreen or TaxRateScreen => "Prices",
            NeedsYouScreen or TakeBackScreen => "NeedsYou",
            RemindersScreen => "Reminders",
            RequestsScreen => "Requests",
            ActivityScreen => "Activity",
            BusinessScreen => "Business",
            _ => "Settings",
        };
        Menu.SelectedItem = Menu.MenuItems.Concat(Menu.FooterMenuItems).OfType<NavigationViewItem>().First(i => (string)i.Tag == name);
        Shell.Opens(visit.Place);
    }

    private void OnMenu(NavigationView sender, NavigationViewItemInvokedEventArgs e)
    {
        Go((e.InvokedItemContainer.Tag as string) switch
        {
            "Notes" => new Place.Notes(),
            "Customers" => new Place.Customers(),
            "Prices" => new Place.Prices(),
            "NeedsYou" => new Place.NeedsYou(),
            "Reminders" => new Place.Reminders(),
            "Requests" => new Place.Requests(),
            "Activity" => new Place.Activity(),
            "Business" => new Place.Business(),
            "Settings" => new Place.Settings(),
            _ => new Place.Documents(),
        });
    }

    private void OnBack(NavigationView sender, NavigationViewBackRequestedEventArgs e) => Back();

    private void OnBackKey(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs e)
    {
        e.Handled = true;
        if (!Shell.ShowsWelcome)
        {
            Back();
        }
    }

    private void OnPointer(object sender, PointerRoutedEventArgs e)
    {
        if (e.GetCurrentPoint(Root).Properties.IsXButton1Pressed && !Shell.ShowsWelcome)
        {
            e.Handled = true;
            Back();
        }
    }

    private void OnSyncKey(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs e)
    {
        e.Handled = true;
        Shell.SyncNowCommand.Execute(null);
    }

    private void OnFindKey(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs e)
    {
        if (Page?.FindName("SearchBox") is TextBox box)
        {
            e.Handled = true;
            box.Focus(FocusState.Keyboard);
            box.SelectAll();
        }
    }

    /// <summary>The owner comes back, perhaps from the browser or from the phone.</summary>
    private void OnActivated(object sender, WindowActivatedEventArgs e)
    {
        if (e.WindowActivationState != WindowActivationState.Deactivated && DateTimeOffset.UtcNow - _lookedAt > LookAgainAfter)
        {
            _lookedAt = DateTimeOffset.UtcNow;
            _parts.Engine.Nudge();
        }
    }

    private void OnNetwork(object sender)
    {
        if (NetworkInformation.GetInternetConnectionProfile()?.GetNetworkConnectivityLevel() == NetworkConnectivityLevel.InternetAccess)
        {
            _parts.Engine.Nudge();
        }
    }

    /// <summary>A form that was not saved asks first. Closing by a script or by Windows itself does not come here.</summary>
    private async void OnClosing(AppWindow sender, AppWindowClosingEventArgs e)
    {
        if (Page is not { } page || page.Screen.ClosesQuietly())
        {
            End();
            return;
        }
        e.Cancel = true;
        if (await MayLeaveAsync())
        {
            End();
            Close();
        }
    }

    /// <summary>Everything typed is written to the copy on this PC. What was not sent goes out at the next start.</summary>
    private void End()
    {
        if (_hasEnded)
        {
            return;
        }
        _hasEnded = true;
        NetworkInformation.NetworkStatusChanged -= OnNetwork;
        Page?.Screen.Left();
        Shell.Left();
        _platform.StopNotifications();
        _parts.Dispose();
    }

    /// <summary>The bar of the window continues the band of the menu. In a contrast theme it stays as Windows draws it.</summary>
    private void PaintTitleBar()
    {
        var bar = AppWindow.TitleBar;
        if (_contrast.HighContrast)
        {
            bar.ResetToDefault();
            return;
        }
        var themes = (ResourceDictionary)Application.Current.Resources.MergedDictionaries
            .First(d => d.ThemeDictionaries.TryGetValue("Light", out var light) && ((ResourceDictionary)light).ContainsKey("BcMastBrush"))
            .ThemeDictionaries[Root.ActualTheme == ElementTheme.Dark ? "Default" : "Light"];
        Windows.UI.Color Color(string name) => ((Microsoft.UI.Xaml.Media.SolidColorBrush)themes[name]).Color;
        var (mast, over, words, soft) = (Color("BcMastBrush"), Color("BcMastLightBrush"), Color("BcOnMastBrush"), Color("BcOnMastSoftBrush"));
        (bar.BackgroundColor, bar.ForegroundColor) = (mast, words);
        (bar.InactiveBackgroundColor, bar.InactiveForegroundColor) = (mast, soft);
        (bar.ButtonBackgroundColor, bar.ButtonForegroundColor) = (mast, words);
        (bar.ButtonInactiveBackgroundColor, bar.ButtonInactiveForegroundColor) = (mast, soft);
        (bar.ButtonHoverBackgroundColor, bar.ButtonHoverForegroundColor) = (over, words);
        (bar.ButtonPressedBackgroundColor, bar.ButtonPressedForegroundColor) = (over, soft);
    }

    private void SetSize()
    {
        var scale = GetDpiForWindow(WinRT.Interop.WindowNative.GetWindowHandle(this)) / 96.0;
        var room = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Nearest).WorkArea;
        AppWindow.Resize(new SizeInt32(Math.Min((int)(UsualWidth * scale), room.Width), Math.Min((int)(UsualHeight * scale), room.Height)));
        if (AppWindow.Presenter is OverlappedPresenter presenter)
        {
            presenter.PreferredMinimumWidth = (int)(LeastWidth * scale);
            presenter.PreferredMinimumHeight = (int)(LeastHeight * scale);
        }
    }

    [System.Runtime.InteropServices.LibraryImport("user32.dll")]
    private static partial uint GetDpiForWindow(nint window);
}
