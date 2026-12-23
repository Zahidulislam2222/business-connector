using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

/// <summary>What must never be lost, sent twice or shown to somebody else.</summary>
[TestClass]
public sealed class KeepingTests
{
    private static string Hash(char digit) => new(digit, 64);

    private static CheckOut LostCheck(Guid id, string number = "INV-0002", string[]? letters = null)
    {
        var document = Restoring.ToLost(Samples.Issued("invoice", number))!;
        return new CheckOut(id, "document", null, number, "A device still has this document for Anna Cole", Hash('7'), document, letters ?? []);
    }

    private static string Restore(params CheckOut[] checks) => Json.Write(new RestoreState(4, true, [], checks));

    // The first load

    [TestMethod]
    public async Task AFirstLoadThatTakesLongerThanADayStartsAgain()
    {
        using var bench = new Bench();
        bench.Server.PageSize = 1;
        var gone = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, gone, Samples.Customer("Gone", gone));
        bench.Server.Put(Kinds.Customer, Guid.NewGuid(), Samples.Customer("Stays"));
        bench.Server.Next("GET", "/changes?after=-2&", Lost.Before);
        await bench.SyncAsync();
        Assert.IsNotNull(bench.Row(Kinds.Customer, gone));

        bench.Server.Remove(gone);
        bench.Time.Now += TimeSpan.FromHours(25);
        await bench.SyncAsync();
        Assert.AreEqual(2, bench.Server.Requests.Count(r => r.Path.StartsWith("/changes?after=0", StringComparison.Ordinal)));
        Assert.IsNull(bench.Row(Kinds.Customer, gone)); // its removal was never told, because the server forgets old ones
        Assert.HasCount(1, bench.Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer)));
        Assert.IsNull(bench.Parts.Store.Read(w => w.Kept(Names.LoadBegan)));

        bench.Time.Now += TimeSpan.FromDays(40); // a finished load never starts again by itself
        await bench.SyncAsync();
        Assert.AreEqual(2, bench.Server.Requests.Count(r => r.Path.StartsWith("/changes?after=0", StringComparison.Ordinal)));
    }

    // The outbox

    [TestMethod]
    public async Task EditsAtTheMomentOfSendingAllArrive()
    {
        using var bench = new Bench();
        var customer = Samples.Customer(version: 0);
        bench.Edits.Save(customer);
        var typing = Task.Run(() =>
        {
            for (var i = 1; i <= 150; i++)
            {
                var now = bench.Shown<CustomerOut>(Kinds.Customer, customer.Id)!;
                bench.Edits.Save(now with { Phone = $"0113 {i}" });
            }
        });
        while (!typing.IsCompleted)
        {
            await bench.SyncAsync();
        }
        await typing;
        await bench.SyncAsync();
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries, string.Join("; ", bench.Entries.Select(e => $"{e.State} {e.Problem} base {e.Base} tries {e.Tries}")));
        Assert.AreEqual("0113 150", bench.Server.Find(customer.Id)!["phone"]!.GetValue<string>());
        Assert.AreEqual("0113 150", bench.Shown<CustomerOut>(Kinds.Customer, customer.Id)!.Phone);
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task AnEditOnTopOfTheOwnEarlierOneIsNoConflict()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id));
        await bench.SyncAsync();
        var onTheScreen = bench.Shown<CustomerOut>(Kinds.Customer, id)!;
        bench.Edits.Save(onTheScreen with { Phone = "1" });
        await bench.SyncAsync();
        bench.Edits.Save(onTheScreen with { Phone = "12" }); // typed before the screen heard of the new version
        await bench.SyncAsync();
        bench.Edits.Save(onTheScreen with { Phone = "123" });
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual("123", bench.Server.Find(id)!["phone"]!.GetValue<string>());

        // As soon as another device saved something in between, the owner is asked.
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id, 5) with { Email = "new@example.test" });
        await bench.SyncAsync();
        bench.Edits.Save(onTheScreen with { Phone = "1234" });
        await bench.SyncAsync();
        Assert.AreEqual("changed_elsewhere", bench.Entries.Single().Problem);
    }

    [TestMethod]
    public async Task ARefusedRenewalParksNothing()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Edits.Save(Samples.Customer(version: 0));
        bench.Time.Now += TimeSpan.FromMinutes(20);
        bench.Server.Next("GET", "/changes", 401, """{"error":"sign_in_again","message":""}""");
        bench.Server.Next("POST", "/app/token", 400, """{"error":"invalid_dpop_proof","message":"x"}""");
        Assert.AreEqual(Phase.Trouble, (await bench.SyncAsync()).Phase);
        Assert.AreEqual((EntryStates.Waiting, 0), (bench.Entries.Single().State, bench.Entries.Single().Tries));
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task PaymentWordsApprovedElsewhereStayAndTheOwnChangeIsSent()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Edits.Save(bench.Parts.Store.Read(w => w.Profile())! with { SignOff = "Kind regards" });
        var theirs = Samples.Profile() with { Version = 2, PaymentWords = "The new account" };
        var body = Json.Object(new { change = 9, kind = "profile", id = theirs.Id, removed = false });
        body["profile"] = Json.Object(theirs);
        bench.Server.Next("PUT", "/profile", 409, $$"""{"error":"changed_elsewhere","message":"","current":{{body.ToJsonString()}}}""");
        bench.Server.Next("PUT", "/profile", 200, Json.Write(theirs with { Version = 3, SignOff = "Kind regards" }));
        await bench.SyncAsync();
        var sent = Json.Read<ProfileSave>(bench.Server.Writes.Last().Body);
        Assert.AreEqual((2, "The new account", "Kind regards"), (sent.Version, sent.Profile.PaymentWords, sent.Profile.SignOff));
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task KeepMineNeverTakesBackPaymentWordsOfAnotherDevice()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Edits.Save(bench.Parts.Store.Read(w => w.Profile())! with { SignOff = "Mine" });
        var theirs = Samples.Profile() with { Version = 2, PaymentWords = "The new account", SignOff = "Theirs" };
        var body = Json.Object(new { change = 9, kind = "profile", id = theirs.Id, removed = false });
        body["profile"] = Json.Object(theirs);
        bench.Server.Next("PUT", "/profile", 409, $$"""{"error":"changed_elsewhere","message":"","current":{{body.ToJsonString()}}}""");
        await bench.SyncAsync();
        var screen = new NeedsYouScreen(bench.Parts);
        bench.Server.IsDown = true;
        screen.Enter();
        Assert.AreEqual(1, screen.Items.Single().Differences.Count); // the payment words are not up for a choice
        bench.Server.IsDown = false;
        bench.Server.Next("PUT", "/profile", 200, Json.Write(theirs with { Version = 3, SignOff = "Mine" }));
        screen.KeepMineCommand.Execute(screen.Items.Single());
        await bench.SyncAsync();
        var sent = Json.Read<ProfileSave>(bench.Server.Writes.Last().Body);
        Assert.AreEqual((2, "The new account", "Mine"), (sent.Version, sent.Profile.PaymentWords, sent.Profile.SignOff));
    }

    [TestMethod]
    public async Task EverySecondWaitingChangeTakesTheApprovedWordsToo()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Edits.Save(bench.Parts.Store.Read(w => w.Profile())! with { SignOff = "First" });
        var theirs = Samples.Profile() with { Version = 2, PaymentWords = "The new account" };
        bench.Server.OnTheWay = what =>
        {
            if (what == "PUT /profile")
            {
                bench.Server.OnTheWay = null;
                bench.Edits.Save(bench.Parts.Store.Read(w => w.Profile())! with { SignOff = "Second" }); // typed while the first one is on its way
            }
            return Task.CompletedTask;
        };
        bench.Server.Next("PUT", "/profile", 200, Json.Write(theirs with { Version = 3, SignOff = "First" }));
        bench.Server.Next("PUT", "/profile", 200, Json.Write(theirs with { Version = 4, SignOff = "Second" }));
        await bench.SyncAsync();
        var sent = Json.Read<ProfileSave>(bench.Server.Writes.Last().Body);
        Assert.HasCount(2, bench.Server.Writes.ToList());
        Assert.AreEqual((3, "The new account", "Second"), (sent.Version, sent.Profile.PaymentWords, sent.Profile.SignOff));
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public void AnotherOrderOfTheMessagesIsNoChange()
    {
        var one = Samples.Profile() with { Messages = new Dictionary<string, string> { ["send_quote"] = "a", ["chase_quote"] = "b" } };
        var other = one with { Messages = new Dictionary<string, string> { ["chase_quote"] = "b", ["send_quote"] = "a" } };
        Assert.AreEqual(Contents.EditableOf(Kinds.Profile, Json.Write(one)), Contents.EditableOf(Kinds.Profile, Json.Write(other)));
    }

    // Whose copy it is

    [TestMethod]
    public async Task NothingReachesTheServerBeforeItIsClearWhoseCopyThisIs()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Parts.Store.Write(w => w.Keep(Names.ClaimedBy, "earlier")); // tokens came, and then the app ended
        bench.Edits.Save(Samples.Customer(version: 0));
        bench.Server.Requests.Clear();
        bench.Restart();
        bench.Server.IsDown = true;
        var shell = new ShellScreen(bench.Parts);
        shell.Enter();
        Assert.IsTrue(shell.ShowsWelcome);

        await Assert.ThrowsExactlyAsync<SignedOutException>(() => bench.Parts.Api.GetAsync<Requests>("/requests"));
        Assert.AreEqual(Phase.SignedOut, (await bench.SyncAsync()).Phase);
        Assert.IsEmpty(bench.Server.Writes.ToList());

        // Looking at the copy is possible, and the frame says that nothing is sent.
        var welcome = new WelcomeScreen(bench.Parts, shell.SignedIn);
        welcome.Enter();
        Assert.IsTrue(welcome.CanGoBack);
        welcome.GoBackCommand.Execute(null);
        Assert.IsFalse(shell.ShowsWelcome);
        Assert.AreEqual("Sign in", shell.BannerButton);

        // The same button finishes it without another round through the browser.
        bench.Server.IsDown = false;
        bench.Server.Next("GET", "/profile", 200, Json.Write(Samples.Profile()));
        await welcome.SignInCommand.ExecuteAsync(null);
        while (welcome.IsBusy) // it may already have started by itself
        {
            await Task.Delay(5);
        }
        Assert.IsEmpty(bench.Platform.Pages);
        var state = await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries, $"{state} {string.Join("; ", bench.Entries)} {string.Join("; ", bench.Server.Requests.Select(r => r.Method + r.Path))}");
    }

    [TestMethod]
    public async Task ALateAnswerIsNotWrittenIntoAnEmptiedCopy()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Server.Put(Kinds.Customer, Guid.NewGuid(), Samples.Customer("Of the first business"));
        var (isAsked, goOn) = (new TaskCompletionSource(), new TaskCompletionSource());
        bench.Server.OnTheWay = async what =>
        {
            if (what.StartsWith("GET /changes", StringComparison.Ordinal))
            {
                isAsked.TrySetResult();
                await goOn.Task;
            }
        };
        var sync = bench.SyncAsync();
        await isAsked.Task;
        var settings = new SettingsScreen(bench.Parts, () => { });
        bench.Platform.Answers.Enqueue(0);
        var signOut = settings.SignOutCommand.ExecuteAsync(null);
        goOn.SetResult();
        await Task.WhenAll(sync, signOut);
        Assert.IsEmpty(bench.Parts.Store.Read(w => w.All()));
        Assert.IsNull(bench.Parts.Store.Read(w => w.Kept(Names.Cursor)));
    }

    [TestMethod]
    public async Task ALateActivityListIsNotShownToTheNextBusiness()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var asker = bench.Parts.Session.Data;
        bench.Platform.Answers.Enqueue(0);
        await new SettingsScreen(bench.Parts, () => { }).SignOutCommand.ExecuteAsync(null);
        bench.Parts.Engine.KeepFor(asker, w => w.Keep(Names.Activity, "old"));
        bench.Parts.Store.Write(w => w.Keep(Names.ClaimedBy, "the key of the next business"));
        bench.Parts.Engine.KeepFor(asker, w => w.Keep(Names.Activity, "old"));
        Assert.IsNull(bench.Parts.Store.Read(w => w.Kept(Names.Activity)));
    }

    [TestMethod]
    public void RowsThatNobodyOwnsAreRemovedAtTheNextSignIn()
    {
        using var bench = new Bench();
        bench.Parts.Store.Write(w =>
        {
            w.Put(new Row(Kinds.Customer, Guid.NewGuid(), 1, Json.Write(Samples.Customer("Of somebody else")), null, false));
            w.Keep(Names.Business, null);
            w.Keep(Names.ClaimedBy, null);
        });
        bench.Server.Next("GET", "/profile", 200, Json.Write(Samples.Profile()));
        new WelcomeScreen(bench.Parts, () => { }).Enter();
        Assert.IsEmpty(bench.Parts.Store.Read(w => w.All()));
    }

    [TestMethod]
    public async Task APdfThatIsOpenIsRemovedAtTheNextStart()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var place = Directory.CreateDirectory(Path.Combine(bench.Folder, "files", Guid.NewGuid().ToString("N"))).FullName;
        var file = Path.Combine(place, "Quote Q-0001.pdf");
        await File.WriteAllTextAsync(file, "x");
        var isOut = false;
        using (new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read)) // open in a reader
        {
            bench.Platform.Answers.Enqueue(0);
            await new SettingsScreen(bench.Parts, () => isOut = true).SignOutCommand.ExecuteAsync(null);
            Assert.IsTrue(isOut);
            Assert.IsTrue(File.Exists(file));
        }
        bench.Restart();
        Assert.IsFalse(Directory.Exists(place));
    }

    [TestMethod]
    public async Task WordsThatAreStillTypedCountAsUnsent()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        new NotesScreen(bench.Parts).Text = "half a note";
        var isOut = false;
        await new SettingsScreen(bench.Parts, () => isOut = true).SignOutCommand.ExecuteAsync(null);
        Assert.IsFalse(isOut);
        Assert.HasCount(3, bench.Platform.Asked.Single().Answers);
        Assert.Contains("1 change is only on this PC", bench.Platform.Asked.Single().Text);
    }

    // Storage

    /// <summary>No free byte is left, also not inside the file.</summary>
    private static void Fill(Bench bench)
    {
        bench.Parts.Store.LimitPages(true);
        for (var size = 2000; size > 0; size /= 4)
        {
            try
            {
                for (var i = 0; i < 5000; i++)
                {
                    bench.Parts.Store.Write(w => w.Keep($"filler {size} {i}", new string('x', size)));
                }
            }
            catch (Exception problem) when (Store.IsFull(problem))
            {
                // Smaller pieces still fit.
            }
        }
    }

    [TestMethod]
    public async Task AFullDiskDoesNotStopTheStartAndNotifiesOnce()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Parts.Store.Write(w => w.Keep(Names.Reminders, """{"reminders":[{"document_id":"11111111-1111-4111-8111-111111111112","kind":"invoice_unpaid","number":"INV-0001","customer":"Anna","total":100,"currency":"GBP","days":3}],"marks_may_be_missing":false}"""));
        bench.Parts.Store.Write(w => w.Keep(Names.NotifiedOn, null));
        Fill(bench);
        var shell = new ShellScreen(bench.Parts);
        shell.Enter();
        Assert.AreEqual(new Place.Reminders(), shell.StartPlace());
        shell.Opens(new Place.Documents());
        Assert.HasCount(1, bench.Platform.Notes);
        Assert.IsFalse(shell.HasNotice);
        shell.Left();
    }

    [TestMethod]
    public async Task ATypedNoteAndMessageStayWhenTheDiskIsFull()
    {
        using var bench = new Bench();
        var paper = Samples.Issued("invoice", "INV-0001");
        bench.Server.Put(Kinds.Document, paper.Id, paper);
        await bench.SyncAsync();
        var message = new MessageScreen(bench.Parts, paper.Id, "send_invoice");
        message.Enter();
        message.UseOwnWordsCommand.Execute(null);
        await bench.SyncAsync();
        var ready = bench.Parts.Store.Read(w => w.All(Kinds.Message)).Single();
        var written = Json.Read<MessageOut>(ready.Shown!) with { State = "ready", Text = "Hello" };
        bench.Parts.Store.Write(w =>
        {
            w.Done(w.Entries().Single().Number);
            w.Put(ready with { Body = Json.Write(written), Mine = null });
        });
        Assert.AreEqual("Hello", message.Text);
        var note = new NotesScreen(bench.Parts);
        note.Enter();
        Fill(bench);
        message.Text = "Hello Anna, " + new string('a', 9000);
        note.Text = new string('n', 7000);
        await bench.SyncAsync(); // the page reads again
        Assert.StartsWith("Hello Anna", message.Text);
        Assert.AreEqual(Words.NotSaved, message.Notice);
        Assert.IsFalse(message.ClosesQuietly());
        Assert.IsFalse(await message.LeaveAsync());
        Assert.IsFalse(note.ClosesQuietly());
        bench.Parts.Store.LimitPages(false);
        Assert.IsTrue(message.ClosesQuietly());
        Assert.IsTrue(note.ClosesQuietly());
        Assert.AreEqual(note.Text, bench.Parts.Store.Read(w => w.Kept(Names.TypedNote)));
    }

    [TestMethod]
    public async Task AClockThatIsSetBackDoesNotEndTheSync()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var customer = Samples.Customer();
        bench.Edits.Save(customer);
        bench.Server.Next("PUT", "/customers", 200, Json.Write(customer));
        bench.Parts.Store.Write(w => w.Change(w.Entries().Single() with { NotBefore = bench.Parts.Clock.Local.AddDays(60) }));
        Assert.IsNull(bench.Parts.Engine.PauseOrLongest());
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries); // it does not wait for sixty days
    }

    [TestMethod]
    public async Task WhatCannotBeWrittenStaysTypedAndIsTriedAgain()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Document, id, Totals.Recount(Samples.Quote(id) with { Lines = [Samples.Line()] }));
        await bench.SyncAsync();
        var draft = new DraftScreen(bench.Parts, id);
        draft.Enter();
        var customer = new CustomerScreen(bench.Parts, null, null);
        customer.Enter();
        customer.Name = "Ben Shaw";
        bench.Parts.Store.LimitPages(true); // as on a full disk
        draft.Notes = new string('x', 3000) + "important";
        Assert.IsFalse(draft.ClosesQuietly());
        Assert.AreEqual((Words.NotSaved, Tone.Bad), (draft.Notice, draft.NoticeTone));
        Assert.IsFalse(await draft.LeaveAsync()); // "stay here" is the answer that loses nothing
        customer.Notes = new string('y', 1900);
        customer.SaveCommand.Execute(null);
        Assert.AreEqual(Words.NotSaved, customer.Problem);
        Assert.IsTrue(bench.Platform.Broken.All(Store.IsFull));

        bench.Parts.Store.LimitPages(false);
        Assert.IsTrue(draft.ClosesQuietly());
        Assert.EndsWith("important", bench.Shown<DocumentOut>(Kinds.Document, id)!.Notes);
        customer.SaveCommand.Execute(null);
        Assert.HasCount(1, bench.Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer)));
    }

    [TestMethod]
    public async Task ABrokenRoundIsReportedAndTheNextOneWorks()
    {
        using var bench = new Bench();
        for (var i = 0; i < 40; i++)
        {
            bench.Server.Put(Kinds.Customer, Guid.NewGuid(), Samples.Customer() with { Notes = new string('z', 1900) });
        }
        bench.Parts.Store.LimitPages(true);
        var state = await bench.SyncAsync();
        Assert.AreEqual((Phase.Trouble, Words.StorageLow), (state.Phase, state.Words));
        Assert.HasCount(1, bench.Platform.Broken);
        bench.Parts.Store.LimitPages(false);
        Assert.AreEqual(Phase.Idle, (await bench.SyncAsync()).Phase);
        Assert.HasCount(40, bench.Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer)));
    }

    [TestMethod]
    public async Task AnAlmostFullDiskIsSaidBeforeSavingFails()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Parts.FreeSpace = _ => 10 * 1024 * 1024;
        var shell = new ShellScreen(bench.Parts);
        bench.Server.IsDown = true;
        shell.Enter();
        Assert.AreEqual(Words.StorageLow, shell.Banner);
    }

    // Forms and boxes

    [TestMethod]
    public void AHalfTypedFormHoldsTheWindowOpen()
    {
        using var bench = new Bench();
        var screen = new CustomerScreen(bench.Parts, null, null);
        screen.Enter();
        Assert.IsTrue(screen.ClosesQuietly());
        screen.Name = "Ben";
        Assert.IsFalse(screen.ClosesQuietly());
    }

    [TestMethod]
    public async Task ABoxThatLosesItsItemTakesNoTaxAndNoCustomerAway()
    {
        using var bench = new Bench();
        var (id, rate, customer) = (Guid.NewGuid(), Guid.NewGuid(), Guid.NewGuid());
        bench.Server.Put(Kinds.TaxRate, rate, new TaxRateOut(rate, 1, "VAT", "20"));
        bench.Server.Put(Kinds.Customer, customer, Samples.Customer("Anna Cole", customer));
        var line = Samples.Line() with { TaxRateId = rate, TaxName = "VAT", TaxPercent = "20" };
        bench.Server.Put(Kinds.Document, id, Totals.Recount(Samples.Quote(id) with { CustomerId = customer, Lines = [line] }));
        await bench.SyncAsync();
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        Assert.AreEqual(rate, screen.Lines[0].Rate!.Id);

        screen.Lines[0].Rate = null; // what the control does while the list under it changes
        screen.Customer = null;
        bench.Server.Put(Kinds.TaxRate, rate, new TaxRateOut(rate, 2, "VAT standard", "20"));
        bench.Server.Put(Kinds.Customer, customer, Samples.Customer("Anna Hill", customer, 2));
        await bench.SyncAsync();
        Assert.AreEqual(("VAT standard 20%", "Anna Hill"), (screen.Lines[0].Rate!.Name, screen.Customer!.Name));
        screen.Lines[0].Quantity = "2";
        screen.Flush();
        var saved = bench.Shown<DocumentOut>(Kinds.Document, id)!;
        Assert.AreEqual((rate, customer, 10800L), (saved.Lines[0].TaxRateId, saved.CustomerId, saved.Total));

        // A rate that left the list stays visible on the line until the owner chooses another one.
        bench.Server.Remove(rate);
        await bench.SyncAsync();
        Assert.EndsWith("removed from your list", screen.Lines[0].Rate!.Name);
        Assert.AreEqual("20", screen.Lines[0].Line.TaxPercent);
        screen.Lines[0].Rate = screen.Rates[0];
        Assert.IsNull(screen.Lines[0].Line.TaxRateId);
    }

    [TestMethod]
    public void ANewCustomerDoesNotSendAnUnfinishedDraft()
    {
        using var bench = new Bench();
        var draft = Samples.Quote() with { Version = 0, Lines = [Samples.Line(name: "")] };
        bench.Edits.Save(draft, finished: false, TimeSpan.Zero);
        var screen = new CustomerScreen(bench.Parts, null, draft.Id);
        screen.Enter();
        screen.Name = "Ben Shaw";
        screen.SaveCommand.Execute(null);
        Assert.AreEqual(EntryStates.Unfinished, bench.Entries.Single(e => e.Kind == Kinds.Document).State);
        Assert.AreEqual("Ben Shaw", bench.Shown<DocumentOut>(Kinds.Document, draft.Id)!.Customer!.Name);
    }

    // Approvals

    [TestMethod]
    public async Task TheNewestFingerprintOfTheDetailsIsSigned()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        void Ask(char digit) => bench.Server.Next("PUT", "/profile", 428, $$"""{"error":"approval_needed","message":"","fingerprint":"{{Hash(digit)}}","fields":["payment_words"]}""");
        var screen = new BusinessScreen(bench.Parts);
        screen.Enter();
        screen.PaymentWords = "The new account";
        Ask('3');
        screen.SaveCommand.Execute(null);
        // The details moved on before the unlock: the server asks for another one, and the old signature is never repeated.
        Ask('4');
        Ask('4');
        await screen.ApproveCommand.ExecuteAsync(null);
        Assert.IsTrue(screen.AsksApproval);
        Assert.AreEqual("The new account", screen.PaymentWords);
        bench.Server.Next("PUT", "/profile", 200, Json.Write(Samples.Profile() with { Version = 3, PaymentWords = "The new account" }));
        await screen.ApproveCommand.ExecuteAsync(null);
        var signed = bench.Server.Writes.Select(w => Json.Read<ProfileSave>(w.Body).Approval?.Fingerprint).OfType<string>().ToList();
        CollectionAssert.AreEqual(new[] { Hash('3'), Hash('4') }, signed);
        Assert.IsFalse(screen.AsksApproval);
    }

    [TestMethod]
    public async Task WhatIsTypedWhileTheApprovalWaitsStays()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Server.Next("PUT", "/profile", 428, $$"""{"error":"approval_needed","message":"","fingerprint":"{{Hash('3')}}","fields":["tax_number"]}""");
        var screen = new BusinessScreen(bench.Parts);
        screen.Enter();
        screen.TaxNumber = "GB999";
        screen.SaveCommand.Execute(null);
        Assert.IsTrue(screen.AsksApproval);
        screen.Terms = "Typed later";
        bench.Server.Next("PUT", "/profile", 200, Json.Write(Samples.Profile() with { Version = 2, TaxNumber = "GB999" }));
        await screen.ApproveCommand.ExecuteAsync(null);
        Assert.AreEqual(("GB999", "Typed later", false), (screen.TaxNumber, screen.Terms, screen.ClosesQuietly()));
        Assert.Contains("not saved yet", screen.Notice);
        Assert.AreEqual("", bench.Parts.Store.Read(w => w.Profile())!.Terms);
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task ASlowSaveNeitherLosesLaterWordsNorBreaksAfterSigningOut(bool signsOut)
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Server.Next("PUT", "/profile", 428, $$"""{"error":"approval_needed","message":"","fingerprint":"{{Hash('3')}}","fields":["tax_number"]}""");
        var screen = new BusinessScreen(bench.Parts);
        screen.Enter();
        screen.TaxNumber = "GB999";
        screen.SaveCommand.Execute(null);
        var goOn = new TaskCompletionSource();
        bench.Server.OnTheWay = what => what == "PUT /profile" ? goOn.Task : Task.CompletedTask;
        bench.Server.Next("PUT", "/profile", 200, Json.Write(Samples.Profile() with { Version = 2, TaxNumber = "GB999" }));
        var approve = screen.ApproveCommand.ExecuteAsync(null);
        screen.Terms = "Typed later";
        screen.SaveCommand.Execute(null); // the first one is not done yet
        if (signsOut)
        {
            screen.Left();
            bench.Platform.Answers.Enqueue(0);
            await new SettingsScreen(bench.Parts, () => { }).SignOutCommand.ExecuteAsync(null);
        }
        goOn.SetResult();
        await approve;
        Assert.AreEqual("Typed later", screen.Terms);
        Assert.AreEqual(signsOut, bench.Parts.Store.Read(w => w.Profile()) is null);
    }

    [TestMethod]
    public async Task WhatWasTypedStaysWhenTheDetailsChangedElsewhere()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var screen = new BusinessScreen(bench.Parts);
        screen.Enter();
        screen.PaymentWords = "The new account";
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, Samples.Profile() with { Version = 2, Phone = "0113 555" });
        screen.SaveCommand.Execute(null);
        Assert.AreEqual(("The new account", "0113 555", false), (screen.PaymentWords, screen.Phone, screen.AsksApproval));
        Assert.IsFalse(screen.ClosesQuietly());
        Assert.IsTrue(screen.HasNotice);

        // The four messages one by one, and a number that is not right yet.
        screen.SendQuote = "My own words";
        screen.QuoteValidDays = "3o";
        var theirs = Samples.Profile() with { Version = 3, Phone = "0113 556", Messages = new Dictionary<string, string> { ["chase_quote"] = "Theirs" } };
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, theirs);
        await bench.SyncAsync();
        screen.ShowNewer();
        Assert.AreEqual(("My own words", "Theirs", "3o", "0113 556", "The new account"),
            (screen.SendQuote, screen.ChaseQuote, screen.QuoteValidDays, screen.Phone, screen.PaymentWords));
    }

    [TestMethod]
    public async Task TakingALostDocumentBackShowsAllOfItAndSignsIt()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var check = LostCheck(Guid.NewGuid(), letters: ["\u2603"]);
        bench.Parts.Store.Write(w => w.Keep(Names.Restore, Restore(check)));
        var needs = new NeedsYouScreen(bench.Parts);
        bench.Server.IsDown = true;
        needs.Enter();
        bench.Server.IsDown = false;
        await needs.ApplyCommand.ExecuteAsync(needs.Checks.Single());
        Assert.AreEqual(new Place.TakeBack(check.Id), bench.Platform.Places.Single());
        Assert.IsEmpty(bench.Server.Writes.ToList()); // nothing is decided from the list alone

        bench.Server.Next("GET", "/restore", 200, Restore(check));
        var screen = new TakeBackScreen(bench.Parts, check.Id);
        screen.Enter();
        Assert.AreEqual(("Invoice INV-0002", "£45.00"), (screen.Paper!.Title, screen.Paper.Total));
        Assert.Contains("GB1", screen.Paper.From);
        Assert.Contains("9 High Street", screen.Paper.To);
        Assert.Contains("\u2603", screen.Letters);
        Assert.IsTrue(screen.CanTake);
        bench.Server.Next("POST", $"/restore/checks/{check.Id}", Lost.After);
        bench.Server.Next("POST", $"/restore/checks/{check.Id}", 200, Restore());
        await screen.TakeCommand.ExecuteAsync(null);
        var sent = bench.Server.Writes.Select(w => Json.Read<Choice>(w.Body)).ToList();
        Assert.HasCount(2, sent);
        Assert.AreEqual(sent[0], sent[1]);
        var approval = sent[0].Approval!;
        Assert.AreEqual((true, Hash('7'), 1), (sent[0].Apply, approval.Fingerprint, bench.Keys.Approvals["k"].Used));
        Assert.IsTrue(bench.Keys.Approvals["k"].Key.VerifyData(
            Approving.Text("restore", check.Id.ToString(), approval.Fingerprint, approval.Key), Base64Url.Read(approval.Signature),
            System.Security.Cryptography.HashAlgorithmName.SHA256, System.Security.Cryptography.RSASignaturePadding.Pkcs1));
        Assert.AreEqual(1, bench.Platform.Backs);
    }

    [TestMethod]
    public async Task WithoutAKeyALostDocumentIsTakenBackOnTheWebPage()
    {
        using var bench = new Bench(canApprove: false);
        await bench.SyncAsync();
        var check = LostCheck(Guid.NewGuid());
        bench.Server.Next("GET", "/restore", 200, Restore(check));
        var screen = new TakeBackScreen(bench.Parts, check.Id);
        screen.Enter();
        bench.Server.Next("POST", "/restore/checks", 403, $$"""{"error":"use_web_page","message":"","page":"http://localhost:8400/restored/{{check.Id}}"}""");
        await screen.TakeCommand.ExecuteAsync(null);
        Assert.AreEqual($"/restored/{check.Id}", bench.Platform.Pages.Single().AbsolutePath);
        bench.Parts.Store.Write(w => w.Keep(Names.Restore, Restore())); // the next look at the server
        Assert.AreEqual(1, bench.Platform.Backs);
    }

    [TestMethod]
    public async Task AMarkIsConfirmedWithoutTheUnlock()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var check = new CheckOut(Guid.NewGuid(), "mark", Guid.NewGuid(), "INV-0001", "A device says: paid", "", null, []);
        var screen = new NeedsYouScreen(bench.Parts);
        bench.Server.Next("POST", "/restore/checks", 200, Restore());
        await screen.ApplyCommand.ExecuteAsync(new CheckItem(check.Id, check.Number, check.Says, false));
        Assert.AreEqual(new Choice(true), Json.Read<Choice>(bench.Server.Writes.Single().Body));
        Assert.AreEqual(0, bench.Keys.Approvals["k"].Used);
    }

    [TestMethod]
    public async Task ASlowLookDoesNotBringBackWhatWasJustDecided()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var mark = new CheckOut(Guid.NewGuid(), "mark", Guid.NewGuid(), "INV-0001", "A device says: paid", "", null, []);
        bench.Parts.Store.Write(w => w.Keep(Names.Restore, Restore(mark)));
        var (isAsked, goOn) = (new TaskCompletionSource(), new TaskCompletionSource());
        bench.Server.Next("GET", "/restore", 200, Restore(mark)); // made before the decision
        bench.Server.OnTheWay = async what =>
        {
            if (what == "GET /restore")
            {
                isAsked.TrySetResult();
                await goOn.Task;
            }
        };
        var look = bench.Parts.Engine.SyncAsync(withExtras: true);
        await isAsked.Task;
        bench.Server.Next("POST", "/restore/checks", 200, Restore());
        await new NeedsYouScreen(bench.Parts).ApplyCommand.ExecuteAsync(new CheckItem(mark.Id, mark.Number, mark.Says, false));
        goOn.SetResult();
        await look;
        Assert.IsEmpty(bench.Parts.Store.Read(w => w.Kept<RestoreState>(Names.Restore))!.Checks);
    }

    // The paper

    [TestMethod]
    public void ThePaperShowsEverythingThatIsFixed()
    {
        var business = new BusinessWords("Hill Plumbing Ltd", "Hill's", "2 Mill Lane", "Unit 9, Leeds", "hill@example.test", "0113 1", "VAT number", "GB123", "Bank 12-34", "Pay in time");
        var line = Samples.Line("Tap", "2", 4500) with { TaxRateId = Guid.NewGuid(), TaxName = "VAT", TaxPercent = "20" };
        var paper = PaperView.Of(Totals.Recount(Samples.Quote() with
        {
            Kind = "invoice", Days = 14, SupplyOn = new DateOnly(2026, 12, 20), Business = business, About = "New tap", Notes = "Side door", Lines = [line],
            Customer = new CustomerWords("Anna Cole", "Cole & Co", "9 High Street", "anna@example.test", "0113 2"),
        }));
        foreach (var words in (string[])["Hill Plumbing Ltd", "Hill's", "2 Mill Lane", "Unit 9, Leeds", "hill@example.test", "0113 1", "VAT number GB123"])
        {
            Assert.Contains(words, paper.From);
        }
        foreach (var words in (string[])["Anna Cole", "Cole & Co", "9 High Street", "anna@example.test", "0113 2"])
        {
            Assert.Contains(words, paper.To);
        }
        Assert.Contains("20 December 2026", paper.Dates);
        Assert.Contains("within 14 days", paper.Dates);
        Assert.AreEqual(("New tap", "Side door", "Bank 12-34", "Pay in time"), (paper.About, paper.Notes, paper.Payment, paper.Terms));
        Assert.AreEqual("Tap, 2 hour, £45.00, VAT 20%, £90.00", paper.Lines.Single().Spoken);
        CollectionAssert.AreEqual(new[] { "£90.00", "£18.00" }, paper.Sums.Select(s => s.Amount).ToList());
        Assert.AreEqual(("£108.00", "The prices are without tax."), (paper.Total, paper.Basis));
    }

    [TestMethod]
    public async Task LettersThatCannotBePrintedAreNamed()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Document, id, Totals.Recount(Samples.Quote(id) with
        {
            Lines = [Samples.Line()], Fingerprint = Hash('1'), Missing = ["letters_not_printable"], CannotPrint = ["\u2603", "\u0416"],
        }));
        await bench.SyncAsync();
        var draft = new DraftScreen(bench.Parts, id);
        draft.Enter();
        Assert.AreEqual("The PDF cannot print these letters: \u2603 \u0416. Take them out.", draft.Missing.Single());
        var issue = new IssueScreen(bench.Parts, id);
        issue.Enter();
        Assert.Contains("\u2603 \u0416", issue.Missing.Single());
        Assert.IsFalse(issue.CanIssue);
    }
}
