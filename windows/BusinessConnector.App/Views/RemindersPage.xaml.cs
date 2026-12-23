using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class RemindersPage : ScreenPage
{
    public RemindersPage() => InitializeComponent();

    public RemindersScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (RemindersScreen)screen;

    protected override void Bind() => Bindings.Update();

    private void OnWrite(object sender, RoutedEventArgs e) => ViewModel.WriteCommand.Execute((ReminderItem)((FrameworkElement)sender).Tag);

    private void OnOpen(object sender, RoutedEventArgs e) => ViewModel.OpenCommand.Execute((ReminderItem)((FrameworkElement)sender).Tag);
}
