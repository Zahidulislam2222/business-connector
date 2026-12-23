using System.ComponentModel;
using BusinessConnector.Core.Screens;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Navigation;

namespace BusinessConnector.App.Views;

/// <summary>A page with its view model. The view model lives as long as the place in the history.</summary>
public abstract partial class ScreenPage : Page
{
    private readonly List<PropertyChangedEventHandler> _watchers = [];
    private bool _movesFocus;

    protected ScreenPage() => Loaded += (_, _) => MoveFocus();

    public Screen Screen { get; private set; } = null!;

    /// <summary>Null until the frame has handed over the view model.</summary>
    public Visit? Visit { get; private set; }

    /// <summary>When something appears that the owner must answer, the view and the keyboard go there.</summary>
    protected void FocusWhen(string property, Func<bool> isThere, FrameworkElement shown, Control first)
    {
        void OnChanged(object? sender, PropertyChangedEventArgs e)
        {
            if (e.PropertyName == property && isThere())
            {
                DispatcherQueue.TryEnqueue(DispatcherQueuePriority.Low, () =>
                {
                    shown.StartBringIntoView(new BringIntoViewOptions { AnimationDesired = false });
                    first.Focus(FocusState.Programmatic);
                });
            }
        }
        _watchers.Add(OnChanged);
    }

    protected abstract void Take(Screen screen);

    /// <summary>Reads everything from the view model. Windows sometimes lays a page out before it gets its view model; the
    /// compiled bindings then find nothing, and without this the page would stay empty.</summary>
    protected abstract void Bind();

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        var visit = (Visit)e.Parameter;
        Screen = visit.Screen;
        _movesFocus = visit.MovesFocus || e.NavigationMode == NavigationMode.Back;
        Take(Screen);
        Screen.Enter();
        Bind();
        foreach (var watcher in _watchers)
        {
            Screen.PropertyChanged += watcher;
        }
        Visit = visit;
        if (IsLoaded)
        {
            MoveFocus();
        }
    }

    protected override void OnNavigatedFrom(NavigationEventArgs e)
    {
        foreach (var watcher in _watchers)
        {
            Screen.PropertyChanged -= watcher;
        }
        Screen.Left();
    }

    /// <summary>After opening something from a list, the keyboard goes on inside the new page.</summary>
    private void MoveFocus()
    {
        if (_movesFocus && FocusManager.FindFirstFocusableElement(this) is UIElement first)
        {
            _movesFocus = false;
            if (first is ButtonBase)
            {
                RestOnPage();
            }
            else
            {
                first.Focus(FocusState.Programmatic);
            }
        }
    }

    /// <summary>A second Enter, meant for the list, must not press the first button here. The page holds the keyboard until
    /// the next Tab, which goes to that button.</summary>
    private void RestOnPage()
    {
        AutomationProperties.SetName(this, Title(this));
        IsTabStop = true;
        Focus(FocusState.Programmatic);
    }

    private static string Title(DependencyObject from)
    {
        for (var at = 0; at < VisualTreeHelper.GetChildrenCount(from); at++)
        {
            var child = VisualTreeHelper.GetChild(from, at);
            if ((child is Controls.PageHead head ? head.Title : Title(child)) is { Length: > 0 } title)
            {
                return title;
            }
        }
        return "";
    }

    protected override void OnLostFocus(RoutedEventArgs e)
    {
        base.OnLostFocus(e);
        IsTabStop = false;
    }
}

/// <summary>What the frame keeps in its history.</summary>
public sealed record Visit(Place Place, Screen Screen, bool MovesFocus);

/// <summary>Small functions for compiled bindings.</summary>
public static class Ui
{
    public static Visibility Not(bool value) => value ? Visibility.Collapsed : Visibility.Visible;

    public static Visibility Neither(bool one, bool other) => Not(one || other);

    public static Visibility Has(string? text) => string.IsNullOrEmpty(text) ? Visibility.Collapsed : Visibility.Visible;

    public static Visibility Any(int count) => count > 0 ? Visibility.Visible : Visibility.Collapsed;

    /// <summary>For a badge, whose own code decides its visibility.</summary>
    public static int Badge(int count) => count > 0 ? count : -1;

    public static double Seen(int count) => count > 0 ? 1 : 0;

    /// <summary>A name for Narrator that says which item a button or field belongs to.</summary>
    public static string For(string what, string which) => $"{what}, {which}";

    /// <summary>A name for Narrator with the number in the badge.</summary>
    public static string Counted(string name, int count) => count == 0 ? name : $"{name}, {count}";

    /// <summary>In a narrow window the menu's two buttons lie over the page, so the page starts under them.</summary>
    public static Thickness BelowButtons(NavigationViewDisplayMode mode) =>
        new(0, mode == NavigationViewDisplayMode.Minimal ? (double)Application.Current.Resources["BcMenuButtons"] : 0, 0, 0);

    public static string When(bool value, string text) => value ? text : "";
}
