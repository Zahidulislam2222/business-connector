namespace BusinessConnector.App.Services;

/// <summary>Where the app keeps its things on this PC. Installed from the Store, Windows keeps this folder inside the
/// package's own data and removes it with the app.</summary>
internal static class Places
{
#if DEBUG
    public static string Data { get; } = Testing.Hooks.DataFolder ?? Usual;
#else
    public static string Data { get; } = Usual;
#endif

    public static string Licences { get; } = Path.Combine(AppContext.BaseDirectory, "Assets", "Licences.txt");

    public static string Icon { get; } = Path.Combine(AppContext.BaseDirectory, "Assets", "App.ico");

    private static string Usual => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BusinessConnector");
}
