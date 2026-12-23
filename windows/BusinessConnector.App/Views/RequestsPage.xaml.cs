using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class RequestsPage : ScreenPage
{
    public RequestsPage() => InitializeComponent();

    public RequestsScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (RequestsScreen)screen;

    protected override void Bind() => Bindings.Update();

    private void OnApprove(object sender, RoutedEventArgs e) => ViewModel.ApproveCommand.Execute((RequestItem)((FrameworkElement)sender).Tag);

    private void OnRefuse(object sender, RoutedEventArgs e) => ViewModel.RefuseCommand.Execute((RequestItem)((FrameworkElement)sender).Tag);
}
