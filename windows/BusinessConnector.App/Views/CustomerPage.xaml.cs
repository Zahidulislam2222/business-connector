using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class CustomerPage : ScreenPage
{
    public CustomerPage() => InitializeComponent();

    public CustomerScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (CustomerScreen)screen;

    protected override void Bind() => Bindings.Update();
}
