namespace BusinessConnector.Core.Tests.Help;

/// <summary>The whole app without a window, signed in at the small server in memory.</summary>
internal sealed class Bench : IDisposable
{
    public Bench(bool canApprove = true, bool signedIn = true)
    {
        Folder = Path.Combine(Path.GetTempPath(), "bc-tests", Guid.NewGuid().ToString("N"));
        Server = new FakeServer(Time);
        Keys = new SoftKeys(canApprove);
        Parts = Make();
        if (signedIn)
        {
            var key = Keys.MakeRequestKey("k");
            if (canApprove)
            {
                _ = Keys.MakeApprovalKeyAsync("k");
            }
            Parts.Session.Begin(new SessionData("k", Server.GoodToken, Time.Now.AddMinutes(10), "renewal", Guid.NewGuid(), canApprove), key);
            Parts.Store.Write(w => w.Keep(Names.ClaimedBy, "k"));
            Parts.Store.Write(w => w.Keep(Names.Business, Samples.ProfileId.ToString("D")));
            Server.Put(Kinds.Profile, Samples.ProfileId, Samples.Profile());
        }
    }

    public string Folder { get; }
    public TestTime Time { get; } = new();
    public FakeServer Server { get; }
    public SoftKeys Keys { get; }
    public TestPlatform Platform { get; } = new();
    public Parts Parts { get; private set; }
    public Edits Edits => Parts.Edits;

    public IReadOnlyList<Entry> Entries => Parts.Store.Read(w => w.Entries());

    public Task<SyncState> SyncAsync() => Parts.Engine.SyncAsync(withExtras: false);

    public T? Shown<T>(string kind, Guid id)
        where T : class => Parts.Store.Read(w => w.Shown<T>(kind, id));

    public Row? Row(string kind, Guid id) => Parts.Store.Read(w => w.Find(kind, id));

    /// <summary>The app was closed, or killed, and starts again with what is on the disk.</summary>
    public void Restart()
    {
        Parts.Dispose();
        Parts = Make();
    }

    public void Dispose()
    {
        Parts.Dispose();
        Directory.Delete(Folder, recursive: true);
    }

    private Parts Make() => new(
        new AppSettings { Server = new Uri("http://localhost:8400"), VersionNumber = 1 }, Folder, Platform, Keys, new Kept(Server), Time) { Navigator = Platform };

    /// <summary>The server lives longer than one start of the app.</summary>
    private sealed class Kept(HttpMessageHandler inner) : DelegatingHandler(inner)
    {
        protected override void Dispose(bool disposing)
        {
        }
    }
}
