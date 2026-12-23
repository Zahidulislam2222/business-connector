using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class ActivityListPage : ScreenPage
{
    public ActivityListPage() => InitializeComponent();

    public ActivityScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (ActivityScreen)screen;

    protected override void Bind() => Bindings.Update();
}
