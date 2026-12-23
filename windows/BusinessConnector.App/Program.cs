using BusinessConnector.App.Services;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.Windows.AppLifecycle;

namespace BusinessConnector.App;

/// <summary>Starts the app once per user. A second start brings the first window to the front, because two
/// processes must not send the same outbox.</summary>
public static class Program
{
    [STAThread]
    private static void Main()
    {
        WinRT.ComWrappersSupport.InitializeComWrappers();
        var first = AppInstance.FindOrRegisterForKey(Places.Data);
        if (!first.IsCurrent)
        {
            var activation = AppInstance.GetCurrent().GetActivatedEventArgs();
            Task.Run(() => first.RedirectActivationToAsync(activation).AsTask()).Wait();
            return;
        }
        Application.Start(start =>
        {
            SynchronizationContext.SetSynchronizationContext(new DispatcherQueueSynchronizationContext(DispatcherQueue.GetForCurrentThread()));
            _ = new App(first);
        });
    }
}
