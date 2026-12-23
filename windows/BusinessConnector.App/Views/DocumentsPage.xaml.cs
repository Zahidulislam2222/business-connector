using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class DocumentsPage : ScreenPage
{
    public DocumentsPage() => InitializeComponent();

    public DocumentsScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (DocumentsScreen)screen;

    protected override void Bind() => Bindings.Update();

    private void OnOpen(object sender, Microsoft.UI.Xaml.Controls.ItemClickEventArgs e) => ViewModel.OpenCommand.Execute((DocumentItem)e.ClickedItem);
}
