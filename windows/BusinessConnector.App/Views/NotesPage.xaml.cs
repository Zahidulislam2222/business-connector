using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;

namespace BusinessConnector.App.Views;

public sealed partial class NotesPage : ScreenPage
{
    public NotesPage() => InitializeComponent();

    public NotesScreen ViewModel { get; private set; } = null!;

    protected override void Take(Screen screen) => ViewModel = (NotesScreen)screen;

    protected override void Bind() => Bindings.Update();

    private void OnOpen(object sender, RoutedEventArgs e) => ViewModel.OpenDraftCommand.Execute((NoteItem)((FrameworkElement)sender).Tag);

    private void OnTry(object sender, RoutedEventArgs e) => ViewModel.TryAgainCommand.Execute((NoteItem)((FrameworkElement)sender).Tag);

    private void OnStop(object sender, RoutedEventArgs e) => ViewModel.StopCommand.Execute((NoteItem)((FrameworkElement)sender).Tag);

    private void OnRemove(object sender, RoutedEventArgs e) => ViewModel.RemoveCommand.Execute((NoteItem)((FrameworkElement)sender).Tag);
}
