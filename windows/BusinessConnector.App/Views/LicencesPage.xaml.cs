using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class LicencesPage : ScreenPage
{
    public LicencesPage() => InitializeComponent();

    public LicencesScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (LicencesScreen)screen;

    protected override void Bind() => Bindings.Update();
}
