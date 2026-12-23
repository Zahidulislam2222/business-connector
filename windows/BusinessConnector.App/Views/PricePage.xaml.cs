using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class PricePage : ScreenPage
{
    public PricePage() => InitializeComponent();

    public PriceScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (PriceScreen)screen;

    protected override void Bind() => Bindings.Update();
}
