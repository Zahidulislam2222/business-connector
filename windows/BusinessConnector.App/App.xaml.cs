using BusinessConnector.App.Services;
using BusinessConnector.Core.Data;
using Microsoft.UI.Xaml;
using Microsoft.Windows.AppLifecycle;

namespace BusinessConnector.App;

public partial class App : Application
{
    private MainWindow? _window;

    public App(AppInstance instance)
    {
        InitializeComponent();
        UnhandledException += (_, e) =>
        {
            ProblemLog.Write(e.Exception);
            if (Store.IsStorageProblem(e.Exception) && _window is not null)
            {
                // The disk is full or busy. What is typed is still on the screen, so the app stays open and says so.
                e.Handled = true;
                _window.Shell.CouldNotSave(e.Exception);
            }
        };
        AppDomain.CurrentDomain.UnhandledException += (_, e) =>
        {
            if (e.ExceptionObject is Exception problem)
            {
                ProblemLog.Write(problem);
            }
        };
        instance.Activated += (_, _) => _window?.DispatcherQueue.TryEnqueue(() => _window.ComeToFront());
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
#if DEBUG
        Testing.Hooks.Prepare(this);
#endif
        _window = new MainWindow();
        _window.Open();
    }
}
