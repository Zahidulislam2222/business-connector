using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class MessagePage : ScreenPage
{
    public MessagePage()
    {
        InitializeComponent();
        FocusWhen(nameof(ViewModel.HasText), () => ViewModel.HasText, TextArea, TextArea);
    }

    public MessageScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (MessageScreen)screen;

    protected override void Bind() => Bindings.Update();
}
