using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class PricesPage : ScreenPage
{
    public PricesPage() => InitializeComponent();

    public PricesScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (PricesScreen)screen;

    protected override void Bind() => Bindings.Update();

    private void OnOpen(object sender, Microsoft.UI.Xaml.Controls.ItemClickEventArgs e) => ViewModel.OpenCommand.Execute((RowItem)e.ClickedItem);

    private void OnOpenRate(object sender, RoutedEventArgs e) => ViewModel.OpenRateCommand.Execute((RowItem)((FrameworkElement)sender).Tag);
}
