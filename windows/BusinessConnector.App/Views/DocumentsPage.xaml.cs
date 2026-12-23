using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class DocumentsPage : ScreenPage
{
    public DocumentsPage() => InitializeComponent();

    public DocumentsScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (DocumentsScreen)screen;

    protected override void Bind()
    {
        Bindings.Update();
        Filter.SelectedItem = Filter.Items.FirstOrDefault(i => (string)i.Tag == ViewModel.Filter);
    }

    private void OnFilter(Microsoft.UI.Xaml.Controls.SelectorBar sender, Microsoft.UI.Xaml.Controls.SelectorBarSelectionChangedEventArgs e)
    {
        if (sender.SelectedItem?.Tag is string chosen)
        {
            ViewModel.Filter = chosen;
        }
    }

    private void OnOpen(object sender, Microsoft.UI.Xaml.Controls.ItemClickEventArgs e) => ViewModel.OpenCommand.Execute((DocumentItem)e.ClickedItem);
}
