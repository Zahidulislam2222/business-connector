using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class CustomersPage : ScreenPage
{
    public CustomersPage() => InitializeComponent();

    public CustomersScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (CustomersScreen)screen;

    protected override void Bind() => Bindings.Update();

    private void OnOpen(object sender, Microsoft.UI.Xaml.Controls.ItemClickEventArgs e) => ViewModel.OpenCommand.Execute((RowItem)e.ClickedItem);
}
