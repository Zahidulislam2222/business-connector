#if !DEBUG
#error This file belongs to Debug builds only. The project file leaves it out of every other build.
#endif
using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using BusinessConnector.App.Services;
using BusinessConnector.App.Views;
using BusinessConnector.Core;
using BusinessConnector.Core.Keys;
using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Windows.Graphics;

namespace BusinessConnector.App.Testing;

/// <summary>Lets a script look at the real window without touching the owner's keyboard, browser or Windows Hello.
/// It works only when BC_TEST_FOLDER is set, and only in Debug builds.
/// Files in that folder: "offline" (exists: no connection), "command.txt" (one command, removed when done),
/// "seen.txt" (what the app would have opened, shared or notified), "answer.txt" (the answer of a command).</summary>
internal static partial class Hooks
{
    private const int ExtendedStyle = -20;
    private const nint NoActivate = 0x08000000;

    private static readonly string? Folder = Environment.GetEnvironmentVariable("BC_TEST_FOLDER");
    private static Microsoft.UI.Dispatching.DispatcherQueueTimer? _timer; // kept, or it is collected and stops

    public static string? DataFolder => Folder is null ? null : Path.Combine(Folder, "data");

    public static WindowPlatform? Platform(Window window) => Folder is null ? null : new QuietPlatform(window, Folder);

    public static Parts? Parts(IPlatform platform)
    {
        if (Folder is null)
        {
            return null;
        }
        var settings = AppSettings.OfThisBuild();
        if (Environment.GetEnvironmentVariable("BC_TEST_VERSION") is { } version)
        {
            settings = settings with { VersionNumber = int.Parse(version, CultureInfo.InvariantCulture) };
        }
        if (Environment.GetEnvironmentVariable("BC_TEST_SERVER") is { } server)
        {
            settings = settings with { Server = AppSettings.CheckedServer(server) };
        }
        var keys = new FileKeyring(Folder, canApprove: Environment.GetEnvironmentVariable("BC_TEST_KEY") != "none");
        return new Parts(settings, DataFolder!, platform, keys, new Switch(new SocketsHttpHandler { AllowAutoRedirect = false, UseCookies = false }, Path.Combine(Folder, "offline")));
    }

    /// <summary>Shows the contrast colors although Windows is not set to them, as near as an app can.</summary>
    public static void Prepare(Application app)
    {
        if (Folder is not null)
        {
            AppDomain.CurrentDomain.FirstChanceException += (_, e) =>
            {
                if (e.Exception is Microsoft.UI.Xaml.Markup.XamlParseException or NullReferenceException or InvalidCastException or ArgumentException)
                {
                    File.AppendAllText(Path.Combine(Folder, "broken.txt"), $"first: {e.Exception.Message}{Environment.NewLine}{e.Exception.StackTrace}{Environment.NewLine}");
                }
            };
            app.UnhandledException += (_, e) => File.AppendAllText(Path.Combine(Folder, "broken.txt"), $"{e.Message}{Environment.NewLine}{e.Exception}{Environment.NewLine}");
        }
        if (Folder is not null && Environment.GetEnvironmentVariable("BC_TEST_CONTRAST") == "1")
        {
            Swap(app.Resources);
        }
    }

    /// <summary>Shows the window behind the others and without the focus. False when there is no test.</summary>
    public static bool Show(MainWindow window, Parts parts)
    {
        if (Folder is null)
        {
            return false;
        }
        if (Environment.GetEnvironmentVariable("BC_TEST_PLACE")?.Split(',') is [var x, var y])
        {
            window.AppWindow.Move(new PointInt32(int.Parse(x, CultureInfo.InvariantCulture), int.Parse(y, CultureInfo.InvariantCulture)));
        }
        // UI Automation must not take the focus from whoever works on this PC.
        var handle = WinRT.Interop.WindowNative.GetWindowHandle(window);
        SetWindowLongPtr(handle, ExtendedStyle, GetWindowLongPtr(handle, ExtendedStyle) | NoActivate);
        window.AppWindow.Show(activateWindow: false);
        window.AppWindow.MoveInZOrderAtBottom();
        var timer = _timer = window.DispatcherQueue.CreateTimer();
        timer.Interval = TimeSpan.FromMilliseconds(150);
        timer.Tick += (_, _) => Obey(window, parts);
        timer.Start();
        return true;
    }

    private static void Obey(MainWindow window, Parts parts)
    {
        var file = Path.Combine(Folder!, "command.txt");
        if (!File.Exists(file))
        {
            return;
        }
        string[] words;
        try
        {
            words = File.ReadAllText(file).Trim().Split(' ');
            File.Delete(file);
        }
        catch (IOException)
        {
            return; // still being written
        }
        var root = (FrameworkElement)window.Content;
        var answer = "ok";
        switch (words)
        {
            case ["size", var width, var height]:
                var scale = root.XamlRoot.RasterizationScale;
                window.AppWindow.Resize(new SizeInt32((int)(Number(width) * scale), (int)(Number(height) * scale)));
                break;
            case ["theme", var name]:
                root.RequestedTheme = Enum.Parse<ElementTheme>(name, ignoreCase: true);
                break;
            case ["text", var factor]:
                Controls.Room.Tried = Number(factor);
                Grow(root, Number(factor));
                break;
            case ["tab", var times]:
                answer = Walk(root, int.Parse(times, CultureInfo.InvariantCulture));
                break;
            case ["go", var place]:
                window.Go(place switch
                {
                    "customers" => new Place.Customers(),
                    "prices" => new Place.Prices(),
                    "notes" => new Place.Notes(),
                    "reminders" => new Place.Reminders(),
                    "requests" => new Place.Requests(),
                    "activity" => new Place.Activity(),
                    "needsyou" => new Place.NeedsYou(),
                    "business" => new Place.Business(),
                    "settings" => new Place.Settings(),
                    "licences" => new Place.Licences(),
                    _ => new Place.Documents(place),
                });
                break;
            case ["back"]:
                window.Back();
                break;
            case ["sync"]:
                parts.Engine.Nudge();
                break;
            case ["names"]:
                answer = Nameless(root);
                break;
            default:
                answer = "unknown";
                break;
        }
        File.WriteAllText(Path.Combine(Folder!, "answer.txt"), answer);
    }

    [System.Runtime.InteropServices.LibraryImport("user32.dll", EntryPoint = "GetWindowLongPtrW")]
    private static partial nint GetWindowLongPtr(nint window, int index);

    [System.Runtime.InteropServices.LibraryImport("user32.dll", EntryPoint = "SetWindowLongPtrW")]
    private static partial nint SetWindowLongPtr(nint window, int index, nint value);

    private static double Number(string text) => double.Parse(text, CultureInfo.InvariantCulture);

    /// <summary>Moves the focus as the Tab key does and tells where it went.</summary>
    private static string Walk(FrameworkElement root, int times)
    {
        var seen = new StringBuilder();
        for (var i = 0; i < times; i++)
        {
            FocusManager.TryMoveFocus(FocusNavigationDirection.Next, new FindNextElementOptions { SearchRoot = root });
            if (FocusManager.GetFocusedElement(root.XamlRoot) is not UIElement at)
            {
                seen.AppendLine("(nowhere)");
                continue;
            }
            var bounds = at.TransformToVisual(root).TransformBounds(new Windows.Foundation.Rect(0, 0, at.ActualSize.X, at.ActualSize.Y));
            seen.AppendLine(CultureInfo.InvariantCulture, $"{at.GetType().Name} \"{NameOf(at)}\" {(at as Control)?.FocusState} {bounds.X:0},{bounds.Y:0} {bounds.Width:0}x{bounds.Height:0}");
        }
        return seen.ToString();
    }

    private static string NameOf(UIElement element) => FrameworkElementAutomationPeer.CreatePeerForElement(element)?.GetName() ?? AutomationProperties.GetName(element);

    private static string Nameless(DependencyObject root)
    {
        var found = new StringBuilder();
        foreach (var one in Tree(root).OfType<Control>().Where(c => c is { IsTabStop: true, Visibility: Visibility.Visible, ActualWidth: > 0 } and (Microsoft.UI.Xaml.Controls.Primitives.ButtonBase or TextBox or ComboBox or CalendarDatePicker)))
        {
            if (string.IsNullOrWhiteSpace(NameOf(one)))
            {
                found.AppendLine(CultureInfo.InvariantCulture, $"{one.GetType().Name} {one.Name}");
            }
        }
        return found.Length == 0 ? "every control has a name" : found.ToString();
    }

    /// <summary>Larger text as Windows makes it with its text size setting: the letters grow, the boxes do not.</summary>
    private static void Grow(DependencyObject root, double factor)
    {
        foreach (var text in Tree(root).OfType<TextBlock>().Where(t => t.Tag is not "grown"))
        {
            (text.FontSize, text.LineHeight, text.Tag) = (text.FontSize * factor, text.LineHeight * factor, "grown");
        }
        foreach (var box in Tree(root).OfType<TextBox>().Where(t => t.FontSize < 20))
        {
            box.FontSize *= factor;
        }
    }

    private static IEnumerable<DependencyObject> Tree(DependencyObject from)
    {
        for (var i = 0; i < VisualTreeHelper.GetChildrenCount(from); i++)
        {
            var child = VisualTreeHelper.GetChild(from, i);
            yield return child;
            foreach (var deeper in Tree(child))
            {
                yield return deeper;
            }
        }
    }

    private static void Swap(ResourceDictionary resources)
    {
        foreach (var inner in resources.MergedDictionaries)
        {
            Swap(inner);
        }
        if (resources.ThemeDictionaries.TryGetValue("HighContrast", out var contrast))
        {
            resources.ThemeDictionaries.Remove("HighContrast");
            resources.ThemeDictionaries.Remove("Light");
            resources.ThemeDictionaries["Light"] = contrast;
        }
        else
        {
            resources.ThemeDictionaries.Remove("Light");
        }
    }

    /// <summary>Writes down what would leave the app, and touches nothing else on this PC.</summary>
    private sealed class QuietPlatform(Window window, string folder) : WindowPlatform(window)
    {
        public override Task OpenAsync(Uri page) => Note("page", page.AbsoluteUri);

        public override Task OpenFileAsync(string path) => Note("file", path);

        public override Task<string?> ChoosePlaceAsync(string name, string ending, string about)
        {
            var place = Path.Combine(folder, "saved");
            Directory.CreateDirectory(place);
            return Task.FromResult<string?>(Path.Combine(place, name));
        }

        public override Task ShareAsync(string title, string text, string? file) => Note("share", $"{title} | {text.ReplaceLineEndings(" ")} | {file}");

        public override void Copy(string text) => Note("copy", text.ReplaceLineEndings(" "));

        public override void Front() => Note("front", "");

        public override void Notify(string title, string text) => Note("notify", $"{title} | {text}");

        public override void StartNotifications()
        {
        }

        private Task Note(string what, string text)
        {
            File.AppendAllText(Path.Combine(folder, "seen.txt"), $"{what} {text}{Environment.NewLine}");
            return Task.CompletedTask;
        }
    }

    private sealed class Switch(HttpMessageHandler inner, string offline) : DelegatingHandler(inner)
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) =>
            File.Exists(offline) ? throw new HttpRequestException("off") : base.SendAsync(request, cancellationToken);
    }

    /// <summary>The same signatures as Windows Hello without its prompt. The key lies in the test folder.</summary>
    private sealed class FileKeyring(string folder, bool canApprove) : IKeyring
    {
        public IRequestKey MakeRequestKey(string name) => CngRequestKey.Make(name);

        public IRequestKey? FindRequestKey(string name) => CngRequestKey.Find(name);

        public Task<bool> CanApproveAsync() => Task.FromResult(canApprove);

        public Task<IApprovalKey?> MakeApprovalKeyAsync(string name)
        {
            using var key = RSA.Create(2048);
            File.WriteAllBytes(PathOf(name), key.ExportPkcs8PrivateKey());
            return FindApprovalKeyAsync(name);
        }

        public Task<IApprovalKey?> FindApprovalKeyAsync(string name) =>
            Task.FromResult<IApprovalKey?>(canApprove && File.Exists(PathOf(name)) ? new FileKey(File.ReadAllBytes(PathOf(name))) : null);

        public Task RemoveAsync(string name)
        {
            CngRequestKey.Remove(name);
            File.Delete(PathOf(name));
            return Task.CompletedTask;
        }

        private string PathOf(string name) => Path.Combine(folder, "approval-" + string.Concat(name.Where(char.IsLetterOrDigit)));
    }

    private sealed class FileKey : IApprovalKey
    {
        private readonly RSA _key = RSA.Create();

        public FileKey(byte[] kept) => _key.ImportPkcs8PrivateKey(kept, out _);

        public byte[] PublicKey => _key.ExportSubjectPublicKeyInfo();

        public Task<byte[]> SignAsync(byte[] text) => Task.FromResult(_key.SignData(text, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1));
    }
}
