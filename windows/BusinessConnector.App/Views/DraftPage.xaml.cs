using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class DraftPage : ScreenPage
{
    public DraftPage() => InitializeComponent();

    public DraftScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (DraftScreen)screen;

    protected override void Bind() => Bindings.Update();
}
