using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using BusinessConnector.Core.Screens;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.AppNotifications;
using Microsoft.Windows.AppNotifications.Builder;
using Microsoft.Windows.Storage.Pickers;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;

namespace BusinessConnector.App.Services;

/// <summary>What the view models need from Windows.</summary>
internal class WindowPlatform(Window window) : IPlatform
{
    private readonly DispatcherQueue _queue = window.DispatcherQueue;
    private readonly SemaphoreSlim _oneQuestion = new(1, 1);
    private bool _notifies;

    /// <summary>The owner clicked a notification.</summary>
    public event Action? NotificationOpened;

    public void Post(Action work) => _queue.TryEnqueue(() => work());

    public virtual async Task OpenAsync(Uri page)
    {
        try
        {
            using var _ = Process.Start(new ProcessStartInfo(page.AbsoluteUri) { UseShellExecute = true });
        }
        catch (Win32Exception)
        {
            Copy(page.AbsoluteUri);
            await AskAsync(new Question("The browser did not open", "The address was copied. Open your browser and paste it there.", "Close"));
        }
    }

    public async Task<int> AskAsync(Question question)
    {
        await _oneQuestion.WaitAsync(); // Windows shows only one at a time
        try
        {
            var last = question.Answers.Length - 1;
            var dialog = new ContentDialog
            {
                XamlRoot = window.Content.XamlRoot,
                Title = question.Title,
                Content = new ScrollViewer { Content = new TextBlock { Text = question.Text, TextWrapping = TextWrapping.Wrap } },
                CloseButtonText = question.Answers[last],
                DefaultButton = ContentDialogButton.Close,
                PrimaryButtonText = last > 0 ? question.Answers[0] : "",
                SecondaryButtonText = last > 1 ? question.Answers[1] : "",
            };
            return await dialog.ShowAsync() switch
            {
                ContentDialogResult.Primary => 0,
                ContentDialogResult.Secondary => 1,
                _ => last,
            };
        }
        finally
        {
            _oneQuestion.Release();
        }
    }

    public virtual async Task OpenFileAsync(string path)
    {
        try
        {
            using var _ = Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
        }
        catch (Win32Exception)
        {
            await AskAsync(new Question("The file did not open", "Windows has no app for this file. Save it, then choose an app for it.", "Close"));
        }
    }

    public virtual async Task<string?> ChoosePlaceAsync(string name, string ending, string about)
    {
        var picker = new FileSavePicker(window.AppWindow.Id)
        {
            SuggestedFileName = Path.GetFileNameWithoutExtension(name),
            DefaultFileExtension = ending,
            SuggestedStartLocation = PickerLocationId.DocumentsLibrary,
        };
        picker.FileTypeChoices.Add(about, [ending]);
        return (await picker.PickSaveFileAsync())?.Path;
    }

    public virtual async Task ShareAsync(string title, string text, string? file)
    {
        var added = file is null ? null : await StorageFile.GetFileFromPathAsync(file);
        var handle = WinRT.Interop.WindowNative.GetWindowHandle(window);
        var manager = DataTransferManagerInterop.GetForWindow(handle);
        void Fill(DataTransferManager sender, DataRequestedEventArgs e)
        {
            manager.DataRequested -= Fill;
            e.Request.Data.Properties.Title = title;
            if (text.Length > 0)
            {
                e.Request.Data.SetText(text);
            }
            if (added is not null)
            {
                e.Request.Data.SetStorageItems([added]);
            }
        }
        manager.DataRequested += Fill;
        DataTransferManagerInterop.ShowShareUIForWindow(handle);
    }

    public virtual void Copy(string text)
    {
        var data = new DataPackage();
        data.SetText(text);
        try
        {
            Clipboard.SetContent(data);
            Clipboard.Flush();
        }
        catch (COMException)
        {
            // Another app holds the clipboard for a moment. The text is still on the screen.
        }
    }

    public virtual void Front()
    {
        if (window.AppWindow.Presenter is OverlappedPresenter { State: OverlappedPresenterState.Minimized } presenter)
        {
            presenter.Restore();
        }
        window.Activate();
    }

    public void Report(Exception problem) => ProblemLog.Write(problem);

    public virtual void Notify(string title, string text)
    {
        if (_notifies)
        {
            AppNotificationManager.Default.Show(new AppNotificationBuilder().AddText(title).AddText(text).BuildNotification());
        }
    }

    public virtual void StartNotifications()
    {
        try
        {
            if (AppNotificationManager.IsSupported())
            {
                AppNotificationManager.Default.NotificationInvoked += (_, _) => Post(() => NotificationOpened?.Invoke());
                AppNotificationManager.Default.Register();
                _notifies = true;
            }
        }
        catch (COMException problem)
        {
            ProblemLog.Write(problem); // the list in the app shows the same
        }
    }

    public void StopNotifications()
    {
        if (_notifies)
        {
            AppNotificationManager.Default.Unregister();
        }
    }
}
