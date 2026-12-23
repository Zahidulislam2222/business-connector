using System.IO.Compression;
using System.Text;
using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

/// <summary>The whole app without a window against the real server on this PC. Skipped when it is not running.
/// The approval key is a software RSA key; the prompt of Windows Hello itself is checked by the owner.</summary>
[TestClass]
[DoNotParallelize]
public sealed class EndToEndTests
{
    private const string Email = "windows@example.test";
    private static Pc? _desk;
    private static Pc? _plain;
    private static bool _isRunning;

    public TestContext TestContext { get; set; } = null!;

    private static Pc Desk => _desk!;

    /// <summary>A second PC of the same owner, without Windows Hello.</summary>
    private static Pc Plain => _plain!;

    [ClassInitialize]
    public static async Task StartAsync(TestContext _)
    {
        _isRunning = await LocalSite.IsRunningAsync();
        if (_isRunning)
        {
            _desk = await Pc.SignedInAsync("Test desk", canApprove: true, Email);
            _plain = await Pc.SignedInAsync("Test PC without Hello", canApprove: false, Email);
            await Desk.ReadyAsync();
        }
    }

    [ClassCleanup]
    public static async Task EndAsync()
    {
        if (_desk is not null)
        {
            await Desk.CleanAsync();
            Desk.Dispose();
        }
        _plain?.Dispose();
    }

    [TestInitialize]
    public void OnlyWithTheServer()
    {
        if (!_isRunning)
        {
            Assert.Inconclusive("The local server is not running (manual-tests/run_apps.py).");
        }
    }

    [TestMethod]
    public async Task FromADraftToAPaidAndCreditedInvoice()
    {
        var draft = Desk.Draft("quote", Desk.ListLine("1.5"), Samples.Line("Old pipe", "2", 999) with { TaxRateId = Desk.Rate.Id, TaxName = "VAT", TaxPercent = "20" });
        var preview = Totals.Recount(draft).Total;
        Desk.Edits.Save(draft, true, TimeSpan.Zero);
        await Desk.SyncAsync();
        Assert.AreEqual(preview, Desk.Document(draft.Id).Total, "the preview and the server agree");

        var quote = await Desk.IssueAsync(draft.Id);
        Assert.StartsWith("Q-", quote.Number!);
        quote = await Desk.UntilAsync(quote.Id, d => d.PdfId is not null);
        var pdf = await Desk.Parts.Files.PdfAsync(quote);
        Assert.AreEqual("%PDF", Encoding.ASCII.GetString(File.ReadAllBytes(pdf), 0, 4));
        Assert.AreEqual($"Quote {quote.Number}.pdf", Path.GetFileName(pdf));

        var message = Desk.Edits.WriteMessage(quote.Id, "send_quote", byAi: false, "friendly");
        await Desk.SyncAsync();
        var text = Desk.Parts.Store.Read(w => w.Shown<MessageOut>(Kinds.Message, message))!;
        Assert.AreEqual("ready", text.State);
        Assert.Contains(quote.Number!, text.Text);
        Desk.Edits.SayShared(message);
        await Desk.SyncAsync();
        Assert.IsNotNull(Desk.Document(quote.Id).ChasedOn);

        Desk.Edits.Mark(quote.Id, "accepted");
        var invoiceId = Desk.Edits.MakeInvoice(Desk.Document(quote.Id));
        await Desk.SyncAsync();
        Assert.AreEqual(quote.Total, Desk.Document(invoiceId).Total);
        var invoice = await Desk.IssueAsync(invoiceId);
        Assert.StartsWith("INV-", invoice.Number!);
        Assert.AreEqual("invoiced", Desk.Document(quote.Id).State);

        foreach (var (mark, state) in ((string, string)[])[("paid", "paid"), ("undo", "issued"), ("paid", "paid")])
        {
            Desk.Edits.Mark(invoiceId, mark);
            await Desk.SyncAsync();
            Assert.AreEqual(state, Desk.Document(invoiceId).State);
        }
        var creditId = Desk.Edits.MakeCreditNote(Desk.Document(invoiceId), "Wrong customer");
        await Desk.SyncAsync();
        var credit = await Desk.IssueAsync(creditId);
        Assert.StartsWith("CN-", credit.Number!);
        Assert.AreEqual("credited", Desk.Document(invoiceId).State);
        Assert.IsEmpty(Desk.Entries);
    }

    [TestMethod]
    public async Task AnIssueWhoseAnswerWasLostGivesOneNumber()
    {
        var draft = Desk.Draft("quote", Desk.ListLine("1"));
        Desk.Edits.Save(draft, true, TimeSpan.Zero);
        await Desk.SyncAsync();
        Desk.Net.LoseAnswersOf("/issue", 1);
        var before = Desk.Net.Sent;
        var issued = await Desk.IssueAsync(draft.Id);
        Assert.IsGreaterThan(before + 1, Desk.Net.Sent);
        await Desk.SyncAsync();
        Assert.AreEqual(issued.Number, Desk.Document(draft.Id).Number);
        Assert.AreEqual(1, Desk.Parts.Store.Read(w => w.Shown<DocumentOut>(Kinds.Document)).Count(d => d.Number == issued.Number));
    }

    [TestMethod]
    public async Task WorkWithoutAConnectionArrivesLater()
    {
        Desk.Net.IsOff = true;
        var customer = new CustomerOut(Guid.NewGuid(), 0, "Offline Olive", "", "", "", "1 Dark Lane", "");
        Desk.Edits.Save(customer);
        var draft = Desk.Draft("quote", Desk.ListLine("3")) with { CustomerId = customer.Id, Customer = Drafts.WordsOf(customer) };
        Desk.Edits.Save(draft, true, TimeSpan.Zero);
        Assert.AreEqual(Phase.NoSignal, (await Desk.Parts.Engine.SyncAsync(false)).Phase);
        Desk.Restart();
        Assert.HasCount(2, Desk.Entries);
        Desk.Net.IsOff = false;
        await Desk.SyncAsync();
        Assert.IsEmpty(Desk.Entries);
        Assert.AreEqual("Offline Olive", Desk.Document(draft.Id).Customer!.Name);
        Desk.Edits.Remove(Kinds.Document, draft.Id);
        Desk.Edits.Remove(Kinds.Customer, customer.Id);
        await Desk.SyncAsync();
    }

    [TestMethod]
    public async Task LostAnswersOfEditsNeverMakeAFalseConflict()
    {
        var customer = new CustomerOut(Guid.NewGuid(), 0, "Lost Lucy", "", "", "", "", "");
        Desk.Edits.Save(customer);
        Desk.Net.LoseAnswersOf("/customers/", 1);
        await Desk.Parts.Engine.SyncAsync(false);
        Desk.Edits.Save(customer with { Phone = "0113 1" });
        await Desk.SyncAsync();
        Desk.Edits.Save(Desk.Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer, customer.Id))! with { Phone = "0113 2" });
        Desk.Net.LoseAnswersOf("/customers/", 1);
        await Desk.Parts.Engine.SyncAsync(false);
        await Desk.SyncAsync();
        Assert.IsEmpty(Desk.Entries);
        Assert.AreEqual((3, "0113 2"), Desk.Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer, customer.Id)) is { } c ? (c.Version, c.Phone) : default);
        Desk.Edits.Remove(Kinds.Customer, customer.Id);
        await Desk.SyncAsync();
    }

    [TestMethod]
    public async Task TwoPcsAndOneDraft()
    {
        var draft = Desk.Draft("quote", Desk.ListLine("1"));
        Desk.Edits.Save(draft, true, TimeSpan.Zero);
        await Desk.SyncAsync();
        await Plain.SyncAsync();
        Plain.Edits.Save(Plain.Document(draft.Id) with { About = "From the other PC" }, true, TimeSpan.Zero);
        await Plain.SyncAsync();
        Desk.Edits.Save(Desk.Document(draft.Id) with { About = "From the desk" }, true, TimeSpan.Zero);
        await Desk.Parts.Engine.SyncAsync(false);
        var parked = Desk.Entries.Single();
        Assert.AreEqual("changed_elsewhere", parked.Problem);
        var needs = new NeedsYouScreen(Desk.Parts);
        needs.Enter();
        Assert.AreEqual(new Difference("For", "From the desk", "From the other PC"), needs.Items.Single(i => i.Number == parked.Number).Differences.Single());
        needs.Left();
        Desk.Edits.KeepMine(parked.Number);
        await Desk.SyncAsync();
        await Plain.SyncAsync();
        Assert.AreEqual("From the desk", Plain.Document(draft.Id).About);
        Desk.Edits.Remove(Kinds.Document, draft.Id);
        await Desk.SyncAsync();
        await Plain.SyncAsync();
        Assert.IsNull(Plain.Parts.Store.Read(w => w.Find(Kinds.Document, draft.Id)));
    }

    [TestMethod]
    public async Task ATypedNoteBecomesADraftWithTheOwnersPrices()
    {
        Desk.Edits.SwitchAi(true);
        var note = Desk.Edits.AddNote($"Two {Desk.Price.Name}, and one old pipe to take away", null, wantsDraft: true);
        await Desk.SyncAsync();
        CaptureOut? seen = null;
        for (var i = 0; i < 40 && seen?.DocumentId is null; i++)
        {
            await Task.Delay(1000);
            await Desk.SyncAsync();
            seen = Desk.Parts.Store.Read(w => w.Shown<CaptureOut>(Kinds.Capture, note));
        }
        var draft = Desk.Document(seen!.DocumentId!.Value);
        Assert.AreEqual("ai", draft.MadeBy);
        Assert.IsTrue(draft.Lines.Any(l => l.ItemId == Desk.Price.Id && l.Price == Desk.Price.Price && l.Quantity == "2"));
        Assert.IsTrue(draft.Heard!.Lines.Any(l => !l.Matched));
        Assert.Contains("line_without_price", draft.Missing);
        Desk.Edits.SayWrong(draft.Id);
        Desk.Edits.Remove(Kinds.Document, draft.Id);
        Desk.Edits.Remove(Kinds.Capture, note);
        await Desk.SyncAsync();
        Assert.IsEmpty(Desk.Entries);
    }

    [TestMethod]
    public async Task APcWithoutAKeyIssuesOnTheWebPage()
    {
        await Plain.SyncAsync();
        var draft = Desk.Draft("quote", Desk.ListLine("1"));
        Plain.Edits.Save(draft, true, TimeSpan.Zero);
        await Plain.SyncAsync();
        var screen = new IssueScreen(Plain.Parts, draft.Id);
        screen.Enter();
        await Plain.UntilTrueAsync(() => screen is { IsBusy: false, HasPaper: true });
        Assert.IsTrue(screen.CanIssue, screen.Notice);
        Plain.Platform.Browser = null;
        await screen.IssueCommand.ExecuteAsync(null);
        Assert.IsTrue(screen.WaitsForPage, screen.Notice);
        var page = Plain.Platform.Pages.Last();

        // The owner in the browser: web sign-in, look, Issue.
        using var web = await LocalSite.SignedInAsync(Email);
        var shown = await web.GetAsync(page);
        Assert.IsTrue(shown.IsSuccessStatusCode);
        await LocalSite.PostAsync(web, shown, page.AbsolutePath + "/issue", []);

        await Plain.SyncAsync();
        Assert.AreEqual("issued", Plain.Document(draft.Id).State);
        Assert.IsInstanceOfType<Place.Document>(Plain.Platform.Places.Last());
        screen.Left();

        // The same for what Claude asks for: the page of the request, not one of a document.
        var request = Guid.NewGuid();
        var tap = await Plain.Parts.Approvals.UnlockAsync(Approving.Request, request.ToString("D"), new string('0', 64));
        Assert.AreEqual(Outcome.WebPage, (await Plain.Parts.Approvals.ApproveRequestAsync(tap!)).Outcome);
        Assert.AreEqual($"/actions/{request}", Plain.Platform.Pages.Last().AbsolutePath);
    }

    [TestMethod]
    public async Task PaymentWordsChangeOnlyWithTheUnlockAndAreShownAtTheNextIssue()
    {
        await Desk.SyncAsync();
        var own = Desk.Parts.Store.Read(w => w.Profile())!;
        var screen = new BusinessScreen(Desk.Parts);
        screen.Enter();
        screen.PaymentWords = own.PaymentWords == "Bank transfer, one" ? "Bank transfer, two" : "Bank transfer, one";
        screen.SaveCommand.Execute(null);
        await Desk.UntilTrueAsync(() => !screen.IsBusy);
        Assert.IsTrue(screen.AsksApproval, screen.Notice);
        await screen.ApproveCommand.ExecuteAsync(null);
        Assert.IsFalse(screen.AsksApproval, screen.Notice);
        screen.Left();

        var draft = Desk.Draft("quote", Desk.ListLine("1"));
        Desk.Edits.Save(draft, true, TimeSpan.Zero);
        await Desk.SyncAsync();
        var issue = new IssueScreen(Desk.Parts, draft.Id);
        issue.Enter();
        await Desk.UntilTrueAsync(() => issue is { IsBusy: false, HasPaper: true });
        Assert.IsTrue(issue.DetailsChanged);
        Assert.IsFalse(issue.CanIssue);
        Assert.Contains(screen.PaymentWords, issue.Details);
        issue.DetailsConfirmed = true;
        await issue.IssueCommand.ExecuteAsync(null);
        Assert.AreEqual("issued", Desk.Document(draft.Id).State, issue.Notice);
        issue.Left();
    }

    [TestMethod]
    public async Task TheOtherAnswersFitTheScreens()
    {
        Assert.AreEqual(Phase.Idle, (await Desk.Parts.Engine.SyncAsync(withExtras: true)).Phase);
        Desk.Parts.Store.Read(w =>
        {
            Assert.AreEqual("Test desk", w.Kept<Me>(Names.Me)!.Device.Name);
            Assert.IsNotNull(w.Kept<Config>(Names.Config));
            Assert.IsNotNull(w.Kept<Reminders>(Names.Reminders));
            Assert.IsNotNull(w.Kept<Requests>(Names.Requests));
            Assert.HasCount(3, w.Kept<RestoreState>(Names.Restore)!.Numbers);
            return 0;
        });
        var page = await Desk.Parts.Api.GetAsync<ActivityPage>("/activity");
        Assert.IsGreaterThan(0, page.Lines.Count);
        var devices = await Desk.Parts.Api.GetAsync<Devices>("/devices");
        Assert.IsTrue(devices.List.Single(d => d.ThisOne).CanApprove);

        var place = Path.Combine(Desk.Folder, "export.zip");
        await Desk.Parts.Api.DownloadAsync("/export", place);
        using var zip = ZipFile.OpenRead(place);
        Assert.IsTrue(zip.Entries.Any(e => e.FullName.EndsWith(".csv", StringComparison.Ordinal)));
    }

    [TestMethod]
    public async Task AClockThatIsHoursOffStillWorks()
    {
        Desk.Time.Difference = TimeSpan.FromHours(-5);
        try
        {
            await Desk.SyncAsync();
            Assert.IsGreaterThan(4.9, Desk.Parts.Clock.Offset.TotalHours);
        }
        finally
        {
            Desk.Time.Difference = TimeSpan.Zero;
            await Desk.SyncAsync(); // and it is corrected back
        }
    }

    [TestMethod]
    public async Task ARemovedPcIsSignedOutAndKeepsItsWork()
    {
        using var third = await Pc.SignedInAsync("Lost PC", canApprove: false, Email);
        await third.SyncAsync();
        third.Edits.Save(Samples.Customer("Not sent", version: 0));
        await Desk.Parts.Api.SendAsync(HttpMethod.Post, $"/devices/{third.Parts.Session.Data!.DeviceId}/remove", null, default);
        Assert.AreEqual(Phase.SignedOut, (await third.Parts.Engine.SyncAsync(false)).Phase);
        Assert.IsFalse(third.Parts.Session.SignedIn);
        Assert.HasCount(1, third.Entries);
    }
}

/// <summary>One PC with this app, signed in at the real server.</summary>
internal sealed class Pc : IDisposable
{
    private readonly SoftKeys _keys;

    private Pc(bool canApprove)
    {
        _keys = new SoftKeys(canApprove);
        Folder = Path.Combine(LocalSite.Root, ".local", "windows", "end-to-end", Guid.NewGuid().ToString("N"));
        Parts = Make();
    }

    public string Folder { get; }
    public Wire Net { get; } = new();
    public ShiftedTime Time { get; } = new();
    public TestPlatform Platform { get; } = new();
    public Parts Parts { get; private set; }
    public Edits Edits => Parts.Edits;
    public IReadOnlyList<Entry> Entries => Parts.Store.Read(w => w.Entries());
    public TaxRateOut Rate { get; private set; } = null!;
    public PriceOut Price { get; private set; } = null!;
    public CustomerOut Customer { get; private set; } = null!;

    public static async Task<Pc> SignedInAsync(string name, bool canApprove, string email)
    {
        var pc = new Pc(canApprove);
        pc.Platform.Browser = page =>
        {
            _ = Task.Run(() => LocalSite.AllowAsync(page, email));
            return Task.CompletedTask;
        };
        Assert.AreEqual(SignInResult.Done, await pc.Parts.SignIn.RunAsync(name, canApprove, new CancellationTokenSource(TimeSpan.FromMinutes(4)).Token));
        var isIn = false;
        var welcome = new WelcomeScreen(pc.Parts, () => isIn = true);
        welcome.Enter();
        await pc.UntilTrueAsync(() => isIn);
        welcome.Left();
        return pc;
    }

    public async Task ReadyAsync()
    {
        await SyncAsync();
        var own = Parts.Store.Read(w => w.Profile())!;
        if (own.LegalName.Length == 0 || own.TaxNumber.Length == 0)
        {
            var wanted = own with { LegalName = "Dale Repairs Ltd", Address = "4 Dale Road\nLeeds LS3 1AA", TaxNumber = "GB123456789", PaymentWords = "Bank transfer, one" };
            var asked = await Parts.Approvals.AskDetailsAsync(wanted);
            var tap = await Parts.Approvals.UnlockAsync(Approving.Details, Approving.ProfileTarget, asked!.Fingerprint!);
            Assert.AreEqual(Outcome.Done, (await Parts.Approvals.SaveDetailsAsync(wanted, tap!)).Outcome);
        }
        Rate = new TaxRateOut(Guid.NewGuid(), 0, "VAT", "20");
        Price = new PriceOut(Guid.NewGuid(), 0, "Garden tap " + Guid.NewGuid().ToString("N")[..6], "each", 8950, Rate.Id, "");
        Customer = new CustomerOut(Guid.NewGuid(), 0, "Test Tina", "", "", "", "9 High Street\nLeeds", "");
        Edits.Save(Rate);
        Edits.Save(Price);
        Edits.Save(Customer);
        await SyncAsync();
        Assert.IsEmpty(Entries, string.Join(", ", Entries.Select(e => e.Problem)));
    }

    public async Task CleanAsync()
    {
        Net.IsOff = false;
        Edits.Remove(Kinds.Price, Price.Id);
        Edits.Remove(Kinds.Customer, Customer.Id);
        await SyncAsync();
        Edits.Remove(Kinds.TaxRate, Rate.Id);
        await SyncAsync();
        foreach (var other in (await Parts.Api.GetAsync<Devices>("/devices")).List.Where(d => d.Name.StartsWith("Test ", StringComparison.Ordinal) || d.Name == "Lost PC").OrderBy(d => d.ThisOne))
        {
            await Parts.Api.SendAsync(HttpMethod.Post, $"/devices/{other.Id}/remove", null, default);
        }
    }

    public DocumentOut Draft(string kind, params LineOut[] lines) =>
        Drafts.New(Parts.Store, kind)! with { CustomerId = Customer.Id, Customer = Drafts.WordsOf(Customer), About = "End-to-end check", Lines = lines };

    public LineOut ListLine(string quantity) => Drafts.Line(Price, Rate) with { Quantity = quantity };

    public DocumentOut Document(Guid id) => Parts.Store.Read(w => w.Shown<DocumentOut>(Kinds.Document, id))!;

    public async Task SyncAsync()
    {
        for (var i = 0; i < 4; i++)
        {
            if ((await Parts.Engine.SyncAsync(false)).Phase == Phase.Idle && Entries.All(e => e.State != EntryStates.Waiting))
            {
                return;
            }
            await Task.Delay(TimeSpan.FromSeconds(3));
        }
        Assert.Fail($"not synced: {Parts.Engine.State}, {string.Join(", ", Entries.Select(e => $"{e.Ask} {e.Kind} {e.State}"))}");
    }

    /// <summary>Through the real screen: look, tick when it is asked, tap.</summary>
    public async Task<DocumentOut> IssueAsync(Guid id)
    {
        var screen = new IssueScreen(Parts, id);
        screen.Enter();
        await UntilTrueAsync(() => screen is { IsBusy: false } && (screen.HasPaper || screen.HasNotice));
        screen.DetailsConfirmed = screen.DetailsChanged;
        Assert.IsTrue(screen.CanIssue, $"{screen.Notice} {string.Join(" ", screen.Missing)}");
        await screen.IssueCommand.ExecuteAsync(null);
        screen.Left();
        await SyncAsync();
        Assert.AreEqual("issued", Document(id).State, screen.Notice);
        return Document(id);
    }

    public async Task<DocumentOut> UntilAsync(Guid id, Func<DocumentOut, bool> good)
    {
        // A PC that is busy with other work can need two minutes for one PDF.
        for (var i = 0; i < 180 && !good(Document(id)); i++)
        {
            await Task.Delay(1000);
            await SyncAsync();
        }
        Assert.IsTrue(good(Document(id)));
        return Document(id);
    }

    public async Task UntilTrueAsync(Func<bool> good)
    {
        for (var i = 0; i < 300 && !good(); i++)
        {
            await Task.Delay(100);
        }
        Assert.IsTrue(good());
    }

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
        new AppSettings { Server = new Uri(LocalSite.Origin), VersionNumber = 1 }, Folder, Platform, _keys, new Kept(Net), Time) { Navigator = Platform };

    private sealed class Kept(HttpMessageHandler inner) : DelegatingHandler(inner)
    {
        protected override void Dispose(bool disposing)
        {
        }
    }

    internal sealed class ShiftedTime : TimeProvider
    {
        public TimeSpan Difference { get; set; }

        public override DateTimeOffset GetUtcNow() => DateTimeOffset.UtcNow + Difference;
    }

    /// <summary>The real network, which can be off or lose an answer after the server did the work.</summary>
    internal sealed class Wire() : DelegatingHandler(new SocketsHttpHandler { UseCookies = false, AllowAutoRedirect = false })
    {
        private string _part = "";
        private int _times;

        public bool IsOff { get; set; }
        public int Sent { get; private set; }

        public void LoseAnswersOf(string part, int times) => (_part, _times) = (part, times);

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            if (IsOff)
            {
                throw new HttpRequestException("off");
            }
            Sent++;
            var answer = await base.SendAsync(request, cancellationToken);
            if (_times > 0 && request.RequestUri!.AbsolutePath.Contains(_part, StringComparison.Ordinal))
            {
                _times--;
                answer.Dispose();
                throw new HttpRequestException("the answer was lost");
            }
            return answer;
        }
    }
}
