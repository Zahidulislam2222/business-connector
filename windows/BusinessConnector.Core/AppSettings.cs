using System.Reflection;

namespace BusinessConnector.Core;

/// <summary>Every value that can change without a change of the code's logic. The address and the version come
/// from the build (Directory.Build.props); limits of the server come from /config.</summary>
public sealed record AppSettings
{
    public required Uri Server { get; init; }
    public required int VersionNumber { get; init; }
    public string VersionName { get; init; } = "";
    public string Client { get; init; } = "windows";
    public string BackPath { get; init; } = "/back";

    public TimeSpan RequestTime { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan FileTime { get; init; } = TimeSpan.FromMinutes(10);
    public TimeSpan SignInTime { get; init; } = TimeSpan.FromMinutes(10);

    /// <summary>A token is renewed this long before its end.</summary>
    public TimeSpan RenewBefore { get; init; } = TimeSpan.FromMinutes(1);

    /// <summary>The pauses between two tries, and between two looks for something that is being made.</summary>
    public TimeSpan ShortestPause { get; init; } = TimeSpan.FromSeconds(5);
    public TimeSpan LongestPause { get; init; } = TimeSpan.FromSeconds(60);

    /// <summary>An open draft is sent when nobody typed for this long, or when it is left.</summary>
    public TimeSpan TypingRest { get; init; } = TimeSpan.FromSeconds(15);

    /// <summary>A first load that is not finished within this time starts again from the beginning.</summary>
    public TimeSpan FirstLoadTime { get; init; } = TimeSpan.FromDays(1);

    /// <summary>With less free space than this on the disk, the owner is told before saving fails.</summary>
    public long LowSpace { get; init; } = 200L * 1024 * 1024;

    /// <summary>How long the app keeps looking after a page was opened for an approval.</summary>
    public TimeSpan WatchPage { get; init; } = TimeSpan.FromMinutes(10);

    /// <summary>The same issue request is repeated this often when its answer is lost.</summary>
    public int IssueTries { get; init; } = 3;

    public static AppSettings OfThisBuild()
    {
        var own = typeof(AppSettings).Assembly;
        var values = own.GetCustomAttributes<AssemblyMetadataAttribute>().ToDictionary(a => a.Key, a => a.Value ?? "");
        return new AppSettings
        {
            Server = CheckedServer(values["ServerAddress"]),
            VersionNumber = int.Parse(values["AppVersionNumber"], System.Globalization.CultureInfo.InvariantCulture),
            VersionName = own.GetName().Version?.ToString(3) ?? "",
        };
    }

    /// <summary>Only an encrypted address, except on this PC itself.</summary>
    public static Uri CheckedServer(string text)
    {
        var address = new Uri(text, UriKind.Absolute);
        var good = address.AbsolutePath == "/" && address.Query.Length == 0 && address.UserInfo.Length == 0
            && (address.Scheme == Uri.UriSchemeHttps || (address.Scheme == Uri.UriSchemeHttp && address.IsLoopback));
        return good ? address : throw new InvalidOperationException("The server address of this build is not usable.");
    }

    /// <summary>The address as the server writes it, without a slash at the end.</summary>
    public string Origin => Server.GetLeftPart(UriPartial.Authority);

    /// <summary>A page that the server named is opened only when it is on the server itself.</summary>
    public Uri? OwnPage(string? text) =>
        Uri.TryCreate(text, UriKind.Absolute, out var page) && page.GetLeftPart(UriPartial.Authority) == Origin ? page : null;
}
