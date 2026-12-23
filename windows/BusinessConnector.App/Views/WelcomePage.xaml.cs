using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class WelcomePage : ScreenPage
{
    public WelcomePage() => InitializeComponent();

    public WelcomeScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (WelcomeScreen)screen;

    protected override void Bind() => Bindings.Update();
}
