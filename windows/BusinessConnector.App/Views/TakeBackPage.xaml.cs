using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class TakeBackPage : ScreenPage
{
    public TakeBackPage() => InitializeComponent();

    public TakeBackScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (TakeBackScreen)screen;

    protected override void Bind() => Bindings.Update();
}
