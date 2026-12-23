using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class TaxRatePage : ScreenPage
{
    public TaxRatePage() => InitializeComponent();

    public TaxRateScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (TaxRateScreen)screen;

    protected override void Bind() => Bindings.Update();
}
