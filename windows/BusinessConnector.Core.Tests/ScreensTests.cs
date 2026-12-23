using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

[TestClass]
public sealed class ScreensTests
{
    private static async Task<(Bench Bench, Guid Id)> WithDraftAsync(Func<DocumentOut, DocumentOut>? change = null, bool canApprove = true)
    {
        var bench = new Bench(canApprove);
        var id = Guid.NewGuid();
        var draft = Samples.Quote(id) with { Lines = [Samples.Line()], Fingerprint = new string('1', 64) };
        bench.Server.Put(Kinds.Document, id, Totals.Recount(change?.Invoke(draft) ?? draft));
        await bench.SyncAsync();
        return (bench, id);
    }

    [TestMethod]
    public async Task TypingInADraftShowsASumThatIsNotFinalAndSavesHere()
    {
        var (bench, id) = await WithDraftAsync();
        using var _ = bench;
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        Assert.AreEqual(("£45.00", false, "Saved on the server"), (screen.Total, screen.IsNotFinal, screen.Saved));
        screen.Lines[0].Quantity = "2.5";
        screen.Lines[0].Price = "10.10";
        Assert.AreEqual(("£25.25", true), (screen.Total, screen.IsNotFinal));
        Assert.AreEqual("Price typed by you", screen.Lines[0].Source);
        screen.Flush(); // the window closes, or the page is left
        Assert.AreEqual(2525, bench.Shown<DocumentOut>(Kinds.Document, id)!.Total);
        await bench.SyncAsync();
        Assert.AreEqual((false, "Saved on the server"), (screen.IsNotFinal, screen.Saved));
        Assert.AreEqual(2525, bench.Server.Find(id)!["total"]!.GetValue<long>());
    }

    [TestMethod]
    public async Task ALineWithAGapStaysHereAndSaysWhy()
    {
        var (bench, id) = await WithDraftAsync();
        using var _ = bench;
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        screen.AddByHandCommand.Execute(null);
        Assert.AreEqual("Say what this line is for.", screen.Lines[1].Problem);
        screen.Flush();
        await bench.SyncAsync();
        Assert.IsFalse(bench.Server.Writes.Any());
        Assert.IsFalse(screen.CanIssue);
        screen.Lines[1].Name = "Pipe";
        Assert.AreEqual("This line still needs a price.", screen.Lines[1].Problem);
        screen.Lines[1].Price = "abc";
        Assert.Contains("cannot be read", screen.Lines[1].Problem);
        screen.Lines[1].Price = "5";
        Assert.IsFalse(screen.Lines[1].HasProblem);
        screen.Flush();
        await bench.SyncAsync();
        Assert.IsTrue(screen.CanIssue);
        Assert.AreEqual(5000, bench.Server.Find(id)!["total"]!.GetValue<long>());
    }

    [TestMethod]
    public async Task TheNewerListPriceIsTakenOnlyWhenTheOwnerSaysSo()
    {
        var item = Guid.NewGuid();
        var (bench, id) = await WithDraftAsync(d => d with { Lines = [Samples.Line() with { PriceFrom = "list", ItemId = item, NewerPrice = 5000 }] });
        using var _ = bench;
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        Assert.AreEqual("The list price is now £50.00.", screen.Lines[0].Newer);
        Assert.AreEqual("£45.00", screen.Total);
        screen.Lines[0].TakeNewerCommand.Execute(null);
        Assert.AreEqual("£50.00", screen.Total);
        screen.Lines[0].Name = "Labour, one hour"; // a later edit does not forget the choice
        screen.Flush();
        await bench.SyncAsync();
        Assert.Contains("\"take_list_price\":true", bench.Server.Writes.Last().Body);
    }

    [TestMethod]
    public async Task AnAiDraftShowsWhatWasHeardAndWhatIsUnsure()
    {
        var (bench, id) = await WithDraftAsync(d => d with
        {
            MadeBy = "ai",
            Heard = new Heard("a tap and an old pipe", "Anna", "x", [new HeardLine(d.Lines[0].Id, "old pipe", false, true, null, null, null, null, null)], ["No price for the pipe."]),
        });
        using var _ = bench;
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        Assert.IsTrue(screen.IsByAi);
        Assert.AreEqual("a tap and an old pipe", screen.HeardText);
        Assert.StartsWith("Not sure.", screen.Lines[0].Heard);
        CollectionAssert.AreEqual(new[] { "No price for the pipe." }, screen.Doubts);
    }

    [TestMethod]
    public async Task ASuggestionIsAddedAfterATapAndNothingTypedDisappears()
    {
        var line = Guid.NewGuid();
        var (bench, id) = await WithDraftAsync(d => d with
        {
            Suggestion = new Heard("note", "", "Tap", [new HeardLine(line, "a tap", false, false, "Tap", "each", "2", null, null)], []),
        });
        using var _ = bench;
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        Assert.IsTrue(screen.HasSuggestion);
        Assert.AreEqual("Labour", screen.Lines[0].Name);
        screen.Lines[0].Name = "Labour, two hours";
        screen.About = "My words";
        screen.UseSuggestionCommand.Execute(null);
        CollectionAssert.AreEqual(new[] { "Labour, two hours", "Tap" }, screen.Lines.Select(l => l.Name).ToList());
        Assert.AreEqual(("2", "My words", false), (screen.Lines[1].Quantity, screen.About, screen.HasSuggestion));
        Assert.HasCount(2, bench.Shown<DocumentOut>(Kinds.Document, id)!.Lines);
        screen.RemoveLine(screen.Lines[1]);
        screen.Left();
        var again = new DraftScreen(bench.Parts, id);
        again.Enter();
        Assert.IsFalse(again.HasSuggestion); // it was answered
        again.Left();
    }

    [TestMethod]
    public async Task ASuggestionCanBeTurnedDown()
    {
        var (bench, id) = await WithDraftAsync(d => d with { Suggestion = new Heard("note", "", "Tap", [new HeardLine(Guid.NewGuid(), "a tap", false, false, "Tap", "each", "2", null, null)], []) });
        using var _ = bench;
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        screen.LeaveSuggestionCommand.Execute(null);
        Assert.IsFalse(screen.HasSuggestion);
        await bench.SyncAsync();
        Assert.IsFalse(screen.HasSuggestion);
        Assert.HasCount(1, screen.Lines);
        screen.Left();
    }

    [TestMethod]
    public async Task TypedNumbersInADraftAreReadOrRefusedAndNeverChanged()
    {
        var (bench, id) = await WithDraftAsync();
        using var _ = bench;
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        var line = screen.Lines[0];
        (line.Quantity, line.Price) = ("1,5", "89,50");
        Assert.AreEqual(("1.5", (long?)8950, "", "£134.25"), (line.Line.Quantity, line.Line.Price, line.Problem, screen.Total));
        Assert.AreEqual("89,50", line.Price); // the field keeps what was typed
        screen.LookAndIssueCommand.Execute(null);
        await bench.SyncAsync();
        Assert.AreEqual("1.5", Json.Read<DocumentIn>(bench.Server.Writes.Last().Body).Lines.Single().Quantity);

        line.Quantity = "1,125";
        Assert.Contains("cannot be read", line.Problem);
        line.Quantity = "2";
        line.Price = "1.234";
        Assert.Contains("cannot be read", line.Problem);
        Assert.IsNull(line.Line.Price);
        screen.LookAndIssueCommand.Execute(null);
        Assert.AreEqual(EntryStates.Unfinished, bench.Entries.Single().State);
        screen.Left();
    }

    [TestMethod]
    public async Task TypedNumbersInThePriceListAreReadOrRefused()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var price = new PriceScreen(bench.Parts, null);
        price.Enter();
        (price.Name, price.Price) = ("Tap", "1.234");
        price.SaveCommand.Execute(null);
        Assert.Contains("cannot be read", price.Problem);
        Assert.IsEmpty(bench.Entries);
        price.Price = "89,50";
        price.SaveCommand.Execute(null);
        Assert.AreEqual(8950, Json.Read<PriceIn>(bench.Entries.Single().Body).Price);

        var rate = new TaxRateScreen(bench.Parts, null);
        rate.Enter();
        (rate.Name, rate.Percent) = ("VAT", "5,125");
        rate.SaveCommand.Execute(null);
        Assert.Contains("cannot be read", rate.Problem);
        rate.Percent = "17,5";
        rate.SaveCommand.Execute(null);
        Assert.AreEqual("17.5", Json.Read<TaxRateIn>(bench.Entries.Last().Body).Percent);
    }

    [TestMethod]
    public async Task ATaxRateInAConflictIsNamed()
    {
        using var bench = new Bench();
        var (id, one, two) = (Guid.NewGuid(), Guid.NewGuid(), Guid.NewGuid());
        bench.Server.Put(Kinds.TaxRate, one, new TaxRateOut(one, 1, "VAT", "20"));
        bench.Server.Put(Kinds.TaxRate, two, new TaxRateOut(two, 1, "VAT low", "5"));
        var price = Samples.Price(rate: one) with { Id = id };
        bench.Server.Put(Kinds.Price, id, price);
        await bench.SyncAsync();
        bench.Edits.Save(price with { TaxRateId = two });
        bench.Server.Put(Kinds.Price, id, price with { Version = 2, Name = "Other" });
        await bench.SyncAsync();
        var needs = new NeedsYouScreen(bench.Parts);
        needs.Enter();
        Assert.Contains(new Difference("Tax", "VAT low 5%", "VAT 20%"), needs.Items.Single().Differences);
        needs.Left();
    }

    [TestMethod]
    [DataRow(Kinds.Customer)]
    [DataRow(Kinds.Price)]
    [DataRow(Kinds.TaxRate)]
    [DataRow(Kinds.Profile)]
    public async Task APaperIsNotReadyWhileSomethingOnItIsNotOnTheServer(string kind)
    {
        var (customer, item, rate) = (Samples.Customer(), Samples.Price(), new TaxRateOut(Guid.NewGuid(), 1, "VAT", "20"));
        var (bench, id) = await WithDraftAsync(d => d with
        {
            CustomerId = customer.Id, Lines = [Samples.Line() with { ItemId = item.Id, TaxRateId = rate.Id, TaxName = "VAT", TaxPercent = "20" }],
        });
        using var _ = bench;
        bench.Server.Put(Kinds.Customer, customer.Id, customer);
        bench.Server.Put(Kinds.Price, item.Id, item);
        bench.Server.Put(Kinds.TaxRate, rate.Id, rate);
        bench.Server.Put(Kinds.Customer, Guid.NewGuid(), Samples.Customer("Somebody else"));
        await bench.SyncAsync();
        var path = kind switch { Kinds.Customer => "/customers", Kinds.Price => "/prices", Kinds.TaxRate => "/tax-rates", _ => "/profile" };
        bench.Server.Next("PUT", path, 422, """{"error":"check_fields","message":""}""");
        switch (kind)
        {
            case Kinds.Customer: bench.Edits.Save(customer with { Address = "New" }); break;
            case Kinds.Price: bench.Edits.Save(item with { Price = 1 }); break;
            case Kinds.TaxRate: bench.Edits.Save(rate with { Percent = "5" }); break;
            default: bench.Edits.Save(bench.Parts.Store.Read(w => w.Profile())! with { Terms = "New" }); break;
        }
        var screen = new IssueScreen(bench.Parts, id);
        screen.Enter();
        Assert.IsFalse(screen.CanIssue);
        Assert.Contains("not on the server yet", screen.Notice);
        bench.Edits.Discard(bench.Entries.Single().Number);
        bench.Edits.Save(Samples.Customer("Not on this paper"));
        bench.Server.Next("PUT", "/customers", 422, """{"error":"check_fields","message":""}""");
        await bench.SyncAsync();
        await screen.LookAgainCommand.ExecuteAsync(null);
        Assert.IsTrue(screen.CanIssue, screen.Notice);
    }

    [TestMethod]
    public async Task TheTickCountsOnlyForThePaperItWasSetOn()
    {
        var (bench, id) = await WithDraftAsync(d => d with { DetailsChanged = true });
        using var _ = bench;
        var screen = new IssueScreen(bench.Parts, id);
        screen.Enter();
        screen.DetailsConfirmed = true;
        await screen.LookAgainCommand.ExecuteAsync(null);
        Assert.IsTrue(screen.DetailsConfirmed); // nothing changed
        var now = bench.Shown<DocumentOut>(Kinds.Document, id)!;
        bench.Server.Put(Kinds.Document, id, now with { Version = 2, Fingerprint = new string('2', 64), Business = now.Business with { PaymentWords = "Another account" } });
        await screen.LookAgainCommand.ExecuteAsync(null);
        Assert.IsFalse(screen.DetailsConfirmed);
        Assert.IsFalse(screen.CanIssue);
        Assert.Contains("Another account", screen.Details);
    }

    [TestMethod]
    public async Task SigningOutWithoutAConnectionSaysThatTheDeviceMayStillBeListed()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Server.IsDown = true;
        bench.Platform.Answers.Enqueue(0);
        var asked = 0;
        await new SettingsScreen(bench.Parts, () => asked = bench.Platform.Asked.Count).SignOutCommand.ExecuteAsync(null);
        Assert.AreEqual(2, asked); // said before the welcome page takes its place
        Assert.Contains("/account", bench.Platform.Asked.Last().Text);
        Assert.IsFalse(bench.Parts.Session.SignedIn);
    }

    [TestMethod]
    public void AnEmptyDraftThatIsLeftDisappearsAndOneWithWordsStays()
    {
        using var bench = new Bench();
        bench.Parts.Store.Write(w => w.Put(new Row(Kinds.Profile, Samples.ProfileId, 1, Json.Write(Samples.Profile()), null, false)));
        var list = new DocumentsScreen(bench.Parts, "all");
        list.Enter();
        foreach (var about in (string[])["", "New tap"])
        {
            list.NewQuoteCommand.Execute(null);
            var draft = new DraftScreen(bench.Parts, ((Place.Draft)bench.Platform.Places.Last()).Id);
            draft.Enter();
            draft.About = about;
            draft.Left();
        }
        Assert.AreEqual("New tap", list.Items.Single().About);
        Assert.HasCount(1, bench.Entries);
    }

    [TestMethod]
    public async Task IssuingSignsExactlyWhatWasShown()
    {
        var (bench, id) = await WithDraftAsync();
        using var _ = bench;
        var screen = new IssueScreen(bench.Parts, id);
        screen.Enter();
        Assert.IsTrue(screen.CanIssue);
        Assert.AreEqual("£45.00", screen.Paper!.Total);
        bench.Server.Next("POST", $"/documents/{id}/issue", Lost.After); // the answer is lost; the same request follows by itself
        bench.Server.Next("POST", $"/documents/{id}/issue", 200, Json.Write(Samples.Issued("quote", "Q-0001") with { Id = id }));
        await screen.IssueCommand.ExecuteAsync(null);
        var sent = bench.Server.Writes.Select(w => Json.Read<IssueIn>(w.Body).Approval).ToList();
        Assert.HasCount(2, sent);
        Assert.AreEqual(sent[0], sent[1]);
        Assert.AreEqual(1, bench.Keys.Approvals["k"].Used);
        Assert.AreEqual(new string('1', 64), sent[0].Fingerprint);
        Assert.IsTrue(bench.Keys.Approvals["k"].Key.VerifyData(
            Approving.Text("issue", id.ToString(), sent[0].Fingerprint, sent[0].Key), Base64Url.Read(sent[0].Signature),
            System.Security.Cryptography.HashAlgorithmName.SHA256, System.Security.Cryptography.RSASignaturePadding.Pkcs1));
        Assert.IsInstanceOfType<Place.Document>(bench.Platform.Places.Last());
        Assert.AreEqual("Q-0001", bench.Shown<DocumentOut>(Kinds.Document, id)!.Number);
    }

    [TestMethod]
    public async Task WhatChangedMeanwhileIsShownAgainAndNotSigned()
    {
        var (bench, id) = await WithDraftAsync();
        using var _ = bench;
        var screen = new IssueScreen(bench.Parts, id);
        screen.Enter();
        var newer = Totals.Recount(Samples.Quote(id) with { Version = 2, Fingerprint = new string('2', 64), Lines = [Samples.Line(price: 9900)] });
        bench.Server.Next("POST", $"/documents/{id}/issue", 409, """{"error":"changed_elsewhere","message":""}""");
        bench.Server.Put(Kinds.Document, id, newer);
        await screen.IssueCommand.ExecuteAsync(null);
        Assert.AreEqual(1, bench.Server.Writes.Count());
        Assert.AreEqual("£99.00", screen.Paper!.Total);
        Assert.IsTrue(screen.HasNotice);
        Assert.IsEmpty(bench.Platform.Places);
    }

    [TestMethod]
    public async Task ChangedDetailsAreConfirmedFirst()
    {
        var (bench, id) = await WithDraftAsync(d => d with { DetailsChanged = true });
        using var _ = bench;
        var screen = new IssueScreen(bench.Parts, id);
        screen.Enter();
        Assert.IsTrue(screen.DetailsChanged);
        Assert.IsFalse(screen.CanIssue);
        Assert.Contains("Bank transfer", screen.Details);
        screen.DetailsConfirmed = true;
        Assert.IsTrue(screen.CanIssue);
        bench.Server.Next("POST", $"/documents/{id}/issue", 200, Json.Write(Samples.Issued("quote", "Q-0001") with { Id = id }));
        await screen.IssueCommand.ExecuteAsync(null);
        Assert.IsTrue(Json.Read<IssueIn>(bench.Server.Writes.Single().Body).DetailsConfirmed);
    }

    [TestMethod]
    public async Task WithoutAnApprovalKeyTheWebPageOpensAndItsResultIsShown()
    {
        var (bench, id) = await WithDraftAsync(canApprove: false);
        using var _ = bench;
        var screen = new IssueScreen(bench.Parts, id);
        screen.Enter();
        bench.Server.Next("POST", $"/documents/{id}/issue", 403, $$"""{"error":"use_web_page","message":"","page":"http://localhost:8400/documents/{{id}}"}""");
        await screen.IssueCommand.ExecuteAsync(null);
        Assert.AreEqual("", Json.Read<IssueIn>(bench.Server.Writes.Single().Body).Approval.Signature);
        Assert.AreEqual($"/documents/{id}", bench.Platform.Pages.Single().AbsolutePath);
        Assert.IsTrue(screen.WaitsForPage);
        bench.Server.Put(Kinds.Document, id, Samples.Issued("quote", "Q-0001") with { Id = id, Version = 2 });
        await bench.SyncAsync();
        Assert.IsInstanceOfType<Place.Document>(bench.Platform.Places.Last());

        bench.Server.Next("POST", $"/documents/{id}/issue", 403, """{"error":"use_web_page","message":"","page":"https://evil.example/x"}""");
        await screen.IssueCommand.ExecuteAsync(null);
        Assert.HasCount(1, bench.Platform.Pages);
    }

    [TestMethod]
    public async Task SayingNoAtTheUnlockSendsNothing()
    {
        var (bench, id) = await WithDraftAsync();
        using var _ = bench;
        bench.Keys.SaysNo = true;
        var screen = new IssueScreen(bench.Parts, id);
        screen.Enter();
        await screen.IssueCommand.ExecuteAsync(null);
        Assert.IsFalse(bench.Server.Writes.Any());
        Assert.AreEqual(Words.NotUnlocked, screen.Notice);
    }

    [TestMethod]
    public async Task IssuingNeverWaitsInTheOutbox()
    {
        var (bench, id) = await WithDraftAsync();
        using var _ = bench;
        bench.Server.IsDown = true;
        var screen = new IssueScreen(bench.Parts, id);
        screen.Enter();
        Assert.IsFalse(screen.CanIssue);
        Assert.AreEqual(Words.NeedsSignal, screen.Notice);
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task ButtonsFollowTheState()
    {
        var (bench, id) = await WithDraftAsync(d => Samples.Issued("quote", "Q-0001") with { Id = d.Id });
        using var _ = bench;
        var screen = new DocumentScreen(bench.Parts, id);
        screen.Enter();
        Assert.IsTrue(screen is { CanAccept: true, CanDecline: true, CanMessage: true, CanInvoice: false, CanUndo: false, CanPay: false });
        screen.MarkCommand.Execute("paid"); // not possible for a quote
        Assert.IsEmpty(bench.Entries);
        screen.MarkCommand.Execute("accepted");
        Assert.IsTrue(screen is { CanAccept: false, CanInvoice: true, CanUndo: true });
        screen.MakeInvoiceCommand.Execute(null);
        Assert.IsFalse(screen.CanInvoice);
        var draft = new DraftScreen(bench.Parts, ((Place.Draft)bench.Platform.Places.Last()).Id);
        draft.Enter();
        Assert.IsFalse(draft.CanEdit); // the server makes its lines
        Assert.IsFalse(draft.Lines[0].CanEdit);
        Assert.StartsWith("Saved on this PC.", draft.Notice);

        var told = 0;
        draft.Lines[0].PropertyChanged += (_, e) => told += e.PropertyName == nameof(LineEditor.CanEdit) ? 1 : 0;
        var draftId = ((Place.Draft)bench.Platform.Places.Last()).Id;
        bench.Parts.Store.Write(w =>
        {
            foreach (var entry in w.Entries())
            {
                w.Done(entry.Number);
            }
            var made = w.Shown<DocumentOut>(Kinds.Document, draftId)! with { Version = 1 };
            w.Put(new Row(Kinds.Document, draftId, 2, Json.Write(made), null, false));
        });
        Assert.IsTrue(draft.CanEdit); // it is there now
        Assert.IsTrue(draft.Lines[0].CanEdit);
        Assert.AreEqual(1, told);
        Assert.AreEqual("", draft.Notice);
    }

    [TestMethod]
    public void AFormIsNotLeftWithoutAQuestion()
    {
        using var bench = new Bench();
        var customer = Samples.Customer();
        bench.Parts.Store.Write(w => w.Put(new Row(Kinds.Customer, customer.Id, 1, Json.Write(customer), null, false)));
        var screen = new CustomerScreen(bench.Parts, customer.Id, null);
        screen.Enter();
        Assert.AreEqual("Anna Cole", screen.Name);
        Assert.IsTrue(screen.LeaveAsync().Result);
        Assert.IsEmpty(bench.Platform.Asked);
        screen.Email = "wrong";
        Assert.IsFalse(screen.LeaveAsync().Result);
        bench.Platform.Answers.Enqueue(0);
        Assert.IsFalse(screen.LeaveAsync().Result); // it cannot be saved like this
        Assert.AreEqual("This is not an email address.", screen.Problem);
        screen.Email = "anna@example.test";
        bench.Platform.Answers.Enqueue(0);
        Assert.IsTrue(screen.LeaveAsync().Result);
        Assert.AreEqual("anna@example.test", bench.Shown<CustomerOut>(Kinds.Customer, customer.Id)!.Email);
    }

    [TestMethod]
    public void ACustomerMadeForADraftIsPutIntoIt()
    {
        using var bench = new Bench();
        var draft = Samples.Quote() with { Version = 0 };
        bench.Edits.Save(draft, true, TimeSpan.Zero);
        var screen = new CustomerScreen(bench.Parts, null, draft.Id);
        screen.Enter();
        Assert.IsTrue(screen.IsNew);
        screen.Name = "Ben Shaw";
        screen.SaveCommand.Execute(null);
        Assert.AreEqual("Ben Shaw", bench.Shown<DocumentOut>(Kinds.Document, draft.Id)!.Customer!.Name);
        Assert.AreEqual(1, bench.Platform.Backs);
    }

    [TestMethod]
    public async Task PaymentWordsNeedTheUnlockAndShowOldAndNew()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var screen = new BusinessScreen(bench.Parts);
        screen.Enter();
        screen.PaymentWords = "Pay to a new account";
        bench.Server.Next("PUT", "/profile", 428, $$"""{"error":"approval_needed","message":"","fingerprint":"{{new string('3', 64)}}","fields":["payment_words"]}""");
        screen.SaveCommand.Execute(null);
        Assert.IsTrue(screen.AsksApproval);
        Assert.AreEqual(new Difference("How to pay", "Pay to a new account", "Bank transfer"), screen.Changes.Single());
        var saved = Samples.Profile() with { Version = 2, PaymentWords = "Pay to a new account" };
        bench.Server.Next("PUT", "/profile", 200, Json.Write(saved));
        await screen.ApproveCommand.ExecuteAsync(null);
        Assert.AreEqual(new string('3', 64), Json.Read<ProfileSave>(bench.Server.Writes.Last().Body).Approval!.Fingerprint);
        Assert.AreEqual("Pay to a new account", bench.Parts.Store.Read(w => w.Profile())!.PaymentWords);
        Assert.IsFalse(screen.AsksApproval);
        Assert.IsTrue(await screen.LeaveAsync());
    }

    [TestMethod]
    public async Task OtherDetailsAreSavedWithoutAConnection()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Server.IsDown = true;
        var screen = new BusinessScreen(bench.Parts);
        screen.Enter();
        screen.QuoteValidDays = "400";
        screen.SaveCommand.Execute(null);
        Assert.IsTrue(screen.HasProblem);
        screen.QuoteValidDays = "14";
        screen.SaveCommand.Execute(null);
        Assert.IsFalse(screen.HasProblem);
        Assert.AreEqual(14, bench.Parts.Store.Read(w => w.Profile())!.QuoteValidDays);
        Assert.AreEqual(Kinds.Profile, bench.Entries.Single().Kind);
    }

    [TestMethod]
    public async Task AnotherBusinessTakesThePcOnlyAfterAQuestion()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Edits.Save(Samples.Customer("Not sent", version: 0));
        bench.Parts.Store.Write(w => w.Keep(Names.ClaimedBy, "earlier"));
        var other = Samples.Profile() with { Id = Guid.NewGuid() };
        void Answer() => bench.Server.Next("GET", "/profile", 200, Json.Write(other));

        Answer();
        bench.Server.Next("POST", "/devices", 200, """{"done":true}""");
        var isIn = false;
        var screen = new WelcomeScreen(bench.Parts, () => isIn = true);
        screen.Enter(); // the default answer stops the sign-in
        Assert.IsFalse(isIn);
        Assert.HasCount(1, bench.Entries);
        Assert.IsFalse(bench.Parts.Session.SignedIn);

        var key = bench.Keys.MakeRequestKey("k2");
        bench.Parts.Session.Begin(new SessionData("k2", bench.Server.GoodToken, bench.Time.Now.AddMinutes(10), "renewal", Guid.NewGuid(), false), key);
        Answer();
        bench.Platform.Answers.Enqueue(0);
        screen.Left();
        screen.Enter();
        Assert.IsTrue(isIn);
        Assert.IsEmpty(bench.Entries);
        Assert.IsEmpty(bench.Parts.Store.Read(w => w.All()));
        Assert.AreEqual(other.Id.ToString(), bench.Parts.Store.Read(w => w.Kept(Names.Business)));
    }

    [TestMethod]
    public async Task TheSameBusinessKeepsItsCopyAndItsUnsentWork()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Edits.Save(Samples.Customer("Not sent", version: 0));
        bench.Parts.Store.Write(w => w.Keep(Names.ClaimedBy, "earlier"));
        bench.Server.Next("GET", "/profile", 200, Json.Write(Samples.Profile()));
        var isIn = false;
        new WelcomeScreen(bench.Parts, () => isIn = true).Enter();
        Assert.IsTrue(isIn);
        Assert.IsEmpty(bench.Platform.Asked);
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual(1, bench.Server.Writes.Count());
    }

    [TestMethod]
    public async Task NeedsYouShowsBothVersions()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id));
        await bench.SyncAsync();
        bench.Edits.Save(bench.Shown<CustomerOut>(Kinds.Customer, id)! with { Phone = "1" });
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id, 2) with { Phone = "2" });
        await bench.SyncAsync();
        var screen = new NeedsYouScreen(bench.Parts);
        screen.Enter();
        var item = screen.Items.Single();
        Assert.AreEqual(new Difference("Phone", "1", "2"), item.Differences.Single());
        Assert.IsTrue(item is { CanKeep: true, HasTheirs: true, CanTry: false });
        await screen.DiscardCommand.ExecuteAsync(item); // the default answer goes back
        Assert.HasCount(1, screen.Items);
        bench.Platform.Answers.Enqueue(0);
        await screen.DiscardCommand.ExecuteAsync(item);
        Assert.IsEmpty(screen.Items);
        Assert.AreEqual("2", bench.Shown<CustomerOut>(Kinds.Customer, id)!.Phone);
    }

    [TestMethod]
    public async Task AiIsAskedForOnlyAfterTheOwnerAgreed()
    {
        using var bench = new Bench();
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, Samples.Profile() with { AiAgreed = false, AiOn = false });
        await bench.Parts.Engine.SyncAsync(withExtras: true);
        var notes = new NotesScreen(bench.Parts);
        notes.Enter();
        Assert.IsFalse(notes.CanUseAi);
        Assert.IsTrue(notes.HasAiWords);
        notes.Text = "Two taps";
        notes.SaveCommand.Execute(null);
        Assert.DoesNotContain("\"wants_draft\":true", bench.Entries.Single().Body);

        var settings = new SettingsScreen(bench.Parts, () => { });
        settings.Enter();
        Assert.Contains("Writing Co", settings.AiCompanies);
        Assert.IsFalse(settings.AiIsOn);
        settings.AgreeToAiCommand.Execute(null);
        Assert.IsTrue(settings.AiIsOn);
        Assert.IsTrue(notes.CanUseAi);
    }

    [TestMethod]
    public void ATypedNoteSurvivesAClosedWindow()
    {
        using var bench = new Bench();
        var notes = new NotesScreen(bench.Parts);
        notes.Enter();
        notes.Text = "Half a sentence";
        bench.Restart();
        var again = new NotesScreen(bench.Parts);
        again.Enter();
        Assert.AreEqual("Half a sentence", again.Text);
    }

    [TestMethod]
    public async Task OneNotificationADayWithoutNames()
    {
        using var bench = new Bench();
        bench.Server.Next("GET", "/reminders", 200, $$"""{"reminders":[{"document_id":"{{Guid.NewGuid()}}","kind":"invoice_late","number":"INV-0001","customer":"Anna Cole","total":100,"currency":"GBP","days":3}],"marks_may_be_missing":false}""");
        var shell = new ShellScreen(bench.Parts);
        shell.Enter();
        await bench.Parts.Engine.SyncAsync(withExtras: true);
        await bench.Parts.Engine.SyncAsync(withExtras: false);
        Assert.AreEqual(1, shell.RemindersDue);
        Assert.DoesNotContain("Anna", bench.Platform.Notes.Single());
    }

    [TestMethod]
    public async Task TheShellSaysWhatWaitsAndWhatIsWrong()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var shell = new ShellScreen(bench.Parts);
        shell.Enter();
        await bench.SyncAsync();
        Assert.AreEqual("Everything is saved on the server", shell.Status);
        bench.Server.IsDown = true;
        bench.Edits.Save(Samples.Customer(version: 0));
        await bench.SyncAsync();
        Assert.AreEqual("No connection. 1 change saved on this PC", shell.Status);
        Assert.AreEqual(Words.NoSignal, shell.Banner);
        bench.Server.IsDown = false;
        bench.Server.Next("PUT", "/customers", 422, """{"error":"check_fields","message":""}""");
        await bench.SyncAsync();
        Assert.AreEqual((1, "One thing needs you.", "Look"), (shell.NeedsYou, shell.Banner, shell.BannerButton));
        Assert.AreEqual("Everything else is saved on the server", shell.Status);
        shell.Opens(new Place.NeedsYou());
        Assert.AreEqual("", shell.Banner);
    }

    [TestMethod]
    public async Task WhatIsDueComesFirstOnceADay()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var shell = new ShellScreen(bench.Parts);
        shell.Enter();
        Assert.AreEqual(new Place.Documents(), shell.StartPlace());
        bench.Parts.Store.Write(w => w.Keep(Names.Reminders, $$"""{"reminders":[{"document_id":"{{Guid.NewGuid()}}","kind":"invoice","number":"INV-0001","customer":"Anna","total":4500,"currency":"GBP","days":5}],"marks_may_be_missing":false}"""));
        Assert.AreEqual((1, "One quote or invoice waits for a reminder.", "Look"), (shell.RemindersDue, shell.Banner, shell.BannerButton));
        shell.BannerActionCommand.Execute(null);
        Assert.IsInstanceOfType<Place.Reminders>(bench.Platform.Places.Last());
        Assert.AreEqual(new Place.Reminders(), shell.StartPlace());
        Assert.AreEqual(new Place.Documents(), shell.StartPlace());
        shell.Opens(new Place.Reminders());
        Assert.AreEqual("", shell.Banner);
    }

    [TestMethod]
    public async Task ASearchFindsNumbersNamesAndWords()
    {
        var (bench, id) = await WithDraftAsync(d => Samples.Issued("invoice", "INV-0007") with { Id = d.Id });
        using var _ = bench;
        var list = new DocumentsScreen(bench.Parts, "all");
        list.Enter();
        foreach (var (search, count) in ((string, int)[])[("inv-0007", 1), ("anna", 1), ("ANNÁ", 1), ("tap", 1), ("zzz", 0)])
        {
            list.Search = search;
            Assert.HasCount(count, list.Items, search);
        }
        list.Search = "";
        list.Filter = "unpaid";
        Assert.AreEqual("1 invoice, £45.00 in all", list.Sum);
        Assert.AreEqual(id, list.Items.Single().Id);
        list.Filter = "drafts";
        Assert.IsTrue(list.IsEmpty);
    }

    [TestMethod]
    public async Task SigningOutWithUnsentWorkAsksWhatToDo()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Server.IsDown = true;
        bench.Edits.Save(Samples.Customer(version: 0));
        var isOut = false;
        var settings = new SettingsScreen(bench.Parts, () => isOut = true);
        settings.Enter();
        await settings.SignOutCommand.ExecuteAsync(null);
        Assert.IsFalse(isOut); // the default keeps everything
        bench.Platform.Answers.Enqueue(0);
        await settings.SignOutCommand.ExecuteAsync(null);
        Assert.IsTrue(isOut);
        Assert.HasCount(1, bench.Entries);
        Assert.IsNull(bench.Parts.Session.Data);
        Assert.IsEmpty(bench.Keys.Requests);
    }
}
