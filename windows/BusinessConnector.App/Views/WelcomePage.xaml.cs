using BusinessConnector.App.Controls;
using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Views;

public sealed partial class WelcomePage : ScreenPage
{
    private const double SideBySide = 900;

    public WelcomePage() => InitializeComponent();

    public WelcomeScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (WelcomeScreen)screen;

    protected override void Bind() => Bindings.Update();

    /// <summary>In a narrow window only the sign-in and the band above it; the example needs room.</summary>
    private void OnSize(object sender, SizeChangedEventArgs e)
    {
        var wide = Room.For(SideBySide, All);
        Both.MinHeight = All.ActualHeight; // the band reaches the bottom; what does not fit scrolls
        Rest.Width = new GridLength(wide ? 1 : 0, GridUnitType.Star);
        Grid.SetColumnSpan(Story, wide ? 1 : 2);
        Grid.SetRowSpan(Story, wide ? 2 : 1);
        Grid.SetColumn(Entry, wide ? 1 : 0);
        Grid.SetRow(Entry, wide ? 0 : 1);
        Grid.SetRowSpan(Entry, wide ? 2 : 1);
        Grid.SetColumnSpan(Entry, wide ? 1 : 2);
        Example.Visibility = wide ? Visibility.Visible : Visibility.Collapsed;
    }
}
