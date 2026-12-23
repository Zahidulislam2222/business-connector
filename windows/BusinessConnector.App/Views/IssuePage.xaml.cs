using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class IssuePage : ScreenPage
{
    public IssuePage() => InitializeComponent();

    public IssueScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (IssueScreen)screen;

    protected override void Bind() => Bindings.Update();
}
