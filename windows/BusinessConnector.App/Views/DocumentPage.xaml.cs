using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class DocumentPage : ScreenPage
{
    public DocumentPage()
    {
        InitializeComponent();
        FocusWhen(nameof(ViewModel.AsksReason), () => ViewModel.AsksReason, ReasonCard, ReasonBox);
    }

    public DocumentScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (DocumentScreen)screen;

    protected override void Bind() => Bindings.Update();
}
