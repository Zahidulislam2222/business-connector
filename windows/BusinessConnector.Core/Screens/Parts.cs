using BusinessConnector.Core.Data;
using BusinessConnector.Core.Keys;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Sync;

namespace BusinessConnector.Core.Screens;

/// <summary>The app put together, without a window.</summary>
public sealed class Parts : IDisposable
{
    private readonly HttpClient _http;

    public Parts(AppSettings settings, string folder, IPlatform platform, IKeyring keys, HttpMessageHandler? handler = null, TimeProvider? time = null)
    {
        (Settings, Platform, Keys) = (settings, platform, keys);
        Time = time ?? TimeProvider.System;
        Clock = new ServerClock(Time);
        Directory.CreateDirectory(folder);
        Folder = folder;
        _http = Http.Make(handler ?? Http.Handler());
        Store = OpenStore(Path.Combine(folder, "copy.db"));
        var tokens = new TokenAddress(settings, _http, Clock);
        Session = new Session(settings, new ProtectedSessionStore(Path.Combine(folder, "session.bin")), keys, tokens, Clock);
        Api = new Api(settings, _http, Session, Clock, () => Store.Read(w => w.IsClaimedBy(Session.Data)));
        SignIn = new SignIn(settings, tokens, Session, keys, platform, Clock);
        Edits = new Edits(Store, Clock);
        Engine = new Engine(Store, Api, Session, new Puller(Store, Api, Clock, settings), new Outbox(Store, Api, Clock, settings), Clock, settings);
        Approvals = new Approvals(Store, Api, Session, keys, platform, Engine, settings);
        Engine.Broke += platform.Report;
        Files = new Files(Path.Combine(folder, "files"), Api);
        Files.RemoveOthers(Store.Read(w => w.Shown<Wire.DocumentOut>(Wire.Kinds.Document)).Select(d => d.PdfId).OfType<Guid>().ToHashSet());
    }

    public AppSettings Settings { get; }
    public string Folder { get; }
    public IPlatform Platform { get; }
    public IKeyring Keys { get; }
    public TimeProvider Time { get; }
    public ServerClock Clock { get; }
    public Store Store { get; }
    public Session Session { get; }
    public Api Api { get; }
    public SignIn SignIn { get; }
    public Edits Edits { get; }
    public Engine Engine { get; }
    public Approvals Approvals { get; }
    public Files Files { get; }

    /// <summary>A damaged copy could not be opened. It was put aside, and a new one is loaded from the server.</summary>
    public bool CopyWasDamaged { get; private set; }

    /// <summary>Bytes that are free where the copy lies. Tests put their own number in place.</summary>
    internal Func<string, long> FreeSpace { get; set; } = folder => new DriveInfo(Path.GetPathRoot(Path.GetFullPath(folder))!).AvailableFreeSpace;

    public bool IsStorageLow
    {
        get
        {
            try
            {
                return FreeSpace(Folder) < Settings.LowSpace;
            }
            catch (Exception problem) when (problem is IOException or UnauthorizedAccessException or ArgumentException)
            {
                return false; // a folder in the network does not tell
            }
        }
    }

    /// <summary>Set by the window before the first screen opens.</summary>
    public INavigator Navigator { get; set; } = null!;

    public void Dispose()
    {
        Engine.Dispose();
        Session.Dispose();
        Store.Dispose();
        _http.Dispose();
    }

    private Store OpenStore(string path)
    {
        try
        {
            return new Store(path);
        }
        catch (Microsoft.Data.Sqlite.SqliteException problem) when (problem.SqliteErrorCode is 11 or 26)
        {
            // SQLITE_CORRUPT or SQLITE_NOTADB. Unsent work may still be saved from the file by hand, so it is kept.
            var aside = $"{path}.damaged-{Clock.Local:yyyyMMddHHmmss}";
            foreach (var ending in (string[])["", "-wal", "-shm"])
            {
                if (File.Exists(path + ending))
                {
                    File.Move(path + ending, aside + ending);
                }
            }
            CopyWasDamaged = true;
            return new Store(path);
        }
    }
}

/// <summary>PDFs that were opened once stay on this PC, so they open again without a connection.</summary>
public sealed class Files(string folder, Api api)
{
    public async Task<string> PdfAsync(Wire.DocumentOut document, CancellationToken stop = default)
    {
        var place = Path.Combine(folder, document.PdfId!.Value.ToString("N"));
        var path = Path.Combine(place, NameOf(document));
        if (!File.Exists(path))
        {
            Directory.CreateDirectory(place);
            await api.DownloadAsync($"/files/{document.PdfId:D}", path, stop);
        }
        return path;
    }

    public static string NameOf(Wire.DocumentOut document)
    {
        var number = new string([.. (document.Number ?? "").Where(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_')]);
        return $"{Words.Kind(document.Kind)} {number}.pdf";
    }

    public void RemoveAll() => RemoveOthers(new HashSet<Guid>());

    /// <summary>Removes every PDF that no document here points to. One that is open in another app cannot go now; it is
    /// removed at the next start.</summary>
    public void RemoveOthers(IReadOnlySet<Guid> known)
    {
        foreach (var place in Directory.Exists(folder) ? Directory.GetDirectories(folder) : [])
        {
            if (Guid.TryParseExact(Path.GetFileName(place), "N", out var id) && known.Contains(id))
            {
                continue;
            }
            try
            {
                Directory.Delete(place, recursive: true);
            }
            catch (Exception problem) when (problem is IOException or UnauthorizedAccessException)
            {
                // At the next start.
            }
        }
    }
}
