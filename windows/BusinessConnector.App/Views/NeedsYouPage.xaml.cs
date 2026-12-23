using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class NeedsYouPage : ScreenPage
{
    public NeedsYouPage() => InitializeComponent();

    public NeedsYouScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (NeedsYouScreen)screen;

    protected override void Bind() => Bindings.Update();

    private void OnApply(object sender, RoutedEventArgs e) => ViewModel.ApplyCommand.Execute((CheckItem)((FrameworkElement)sender).Tag);

    private void OnLeaveOut(object sender, RoutedEventArgs e) => ViewModel.LeaveOutCommand.Execute((CheckItem)((FrameworkElement)sender).Tag);

    private void OnKeep(object sender, RoutedEventArgs e) => ViewModel.KeepMineCommand.Execute((NeedItem)((FrameworkElement)sender).Tag);

    private void OnOpen(object sender, RoutedEventArgs e) => ViewModel.OpenCommand.Execute((NeedItem)((FrameworkElement)sender).Tag);

    private void OnTry(object sender, RoutedEventArgs e) => ViewModel.TryAgainCommand.Execute((NeedItem)((FrameworkElement)sender).Tag);

    private void OnDrop(object sender, RoutedEventArgs e) => ViewModel.DiscardCommand.Execute((NeedItem)((FrameworkElement)sender).Tag);
}
