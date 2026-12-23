using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class SettingsPage : ScreenPage
{
    public SettingsPage() => InitializeComponent();

    public SettingsScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (SettingsScreen)screen;

    protected override void Bind() => Bindings.Update();

    private void OnRemove(object sender, RoutedEventArgs e) => ViewModel.RemoveDeviceCommand.Execute((DeviceItem)((FrameworkElement)sender).Tag);
}
