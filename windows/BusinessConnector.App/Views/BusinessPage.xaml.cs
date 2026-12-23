using BusinessConnector.Core.Screens;

namespace BusinessConnector.App.Views;

public sealed partial class BusinessPage : ScreenPage
{
    public BusinessPage()
    {
        InitializeComponent();
        FocusWhen(nameof(ViewModel.AsksApproval), () => ViewModel.AsksApproval, Approval, ApproveButton);
    }

    public BusinessScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (BusinessScreen)screen;

    protected override void Bind() => Bindings.Update();
}
