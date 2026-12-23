using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

/// <summary>After the server was restored from a backup it may hold an older state of what this PC has. Every test makes
/// the backup, changes something after it, restores, and looks at what goes back.</summary>
[TestClass]
public sealed class RestoreTests
{
    private static string Name(Bench bench, Guid id) => bench.Server.Find(id)!["name"]!.GetValue<string>();

    private static async Task<(Bench Bench, long Backup)> WithAsync(params (string Kind, Guid Id, object Body)[] records)
    {
        var bench = new Bench();
        foreach (var (kind, id, body) in records)
        {
            bench.Server.Put(kind, id, body);
        }
        await bench.SyncAsync();
        return (bench, bench.Server.Counter);
    }

    /// <summary>The backup comes back with these older states.</summary>
    private static void Restore(Bench bench, long backup, params (string Kind, Guid Id, object Body)[] older)
    {
        bench.Server.Restore(backup);
        foreach (var (kind, id, body) in older)
        {
            bench.Server.PutOld(kind, id, body);
        }
    }

    [TestMethod]
    public async Task OlderRecordsAreSentBackAsEdits()
    {
        var (c, p, r) = (Guid.NewGuid(), Guid.NewGuid(), Guid.NewGuid());
        (string, Guid, object)[] before =
        [
            (Kinds.TaxRate, r, new TaxRateOut(r, 1, "VAT", "17.5")), (Kinds.Customer, c, Samples.Customer("Anna", c)), (Kinds.Price, p, Samples.Price(price: 5000) with { Id = p }),
        ];
        var (bench, backup) = await WithAsync(before);
        using var _ = bench;
        bench.Server.Put(Kinds.TaxRate, r, new TaxRateOut(r, 2, "VAT", "20"));
        bench.Server.Put(Kinds.Customer, c, Samples.Customer("Anna Cole", c, 4));
        bench.Server.Put(Kinds.Price, p, Samples.Price(price: 8950) with { Id = p, Version = 3 });
        await bench.SyncAsync();
        Restore(bench, backup, before);
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual("Anna Cole", Name(bench, c));
        Assert.AreEqual(8950, bench.Server.Find(p)!["price"]!.GetValue<long>());
        Assert.AreEqual("20", bench.Server.Find(r)!["percent"]!.GetValue<string>());
        Assert.AreEqual("Anna Cole", bench.Shown<CustomerOut>(Kinds.Customer, c)!.Name);
    }

    [TestMethod]
    public async Task WhatSomebodyChangedSinceIsAConflict()
    {
        var id = Guid.NewGuid();
        var (bench, backup) = await WithAsync((Kinds.Customer, id, Samples.Customer("Anna", id)));
        using var _ = bench;
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Mine", id, 2));
        await bench.SyncAsync();
        bench.Server.Restore(backup);
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Theirs", id, 2)); // the same number, other words
        await bench.SyncAsync();
        var parked = bench.Entries.Single();
        Assert.AreEqual((EntryStates.Parked, "changed_elsewhere"), (parked.State, parked.Problem));
        Assert.AreEqual("Theirs", Name(bench, id));
        var needs = new NeedsYouScreen(bench.Parts);
        needs.Enter();
        Assert.AreEqual(new Difference("Name", "Mine", "Theirs"), needs.Items.Single().Differences.Single());
        needs.KeepMineCommand.Execute(needs.Items.Single());
        await bench.SyncAsync();
        Assert.AreEqual("Mine", Name(bench, id));
        needs.Left();
    }

    [TestMethod]
    public async Task WhatAnotherDeviceAlreadySentBackIsNotSentAgain()
    {
        var id = Guid.NewGuid();
        var (bench, backup) = await WithAsync((Kinds.Customer, id, Samples.Customer("Anna", id)));
        using var _ = bench;
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Newer", id, 2));
        await bench.SyncAsync();
        bench.Server.Restore(backup);
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Newer", id, 5));
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.IsFalse(bench.Server.Writes.Any());
    }

    [TestMethod]
    public async Task AWaitingEditOnTopOfALostOneGoesWithIt()
    {
        var id = Guid.NewGuid();
        var (bench, backup) = await WithAsync((Kinds.Customer, id, Samples.Customer("Anna", id)));
        using var _ = bench;
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna Cole", id, 2));
        await bench.SyncAsync();
        bench.Edits.Save(bench.Shown<CustomerOut>(Kinds.Customer, id)! with { Phone = "0113" });
        Restore(bench, backup, (Kinds.Customer, id, Samples.Customer("Anna", id)));
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual(("Anna Cole", "0113"), (Name(bench, id), bench.Server.Find(id)!["phone"]!.GetValue<string>()));
        Assert.AreEqual(1, bench.Server.Writes.Count());
    }

    [TestMethod]
    public async Task AnIssuedDocumentThatIsADraftOnTheServerGoesToTheOwner()
    {
        var (id, quote) = (Guid.NewGuid(), Guid.NewGuid());
        var draft = Totals.Recount(Samples.Quote(id) with { Kind = "invoice", Lines = [Samples.Line()] });
        var (bench, backup) = await WithAsync((Kinds.Document, id, draft));
        using var _ = bench;
        var issued = Samples.Issued("invoice", "INV-0007", "paid") with { Id = id, Version = 2, FromQuoteId = quote };
        bench.Server.Put(Kinds.Document, id, issued);
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Document, id, draft));
        await bench.SyncAsync();

        var sent = bench.Server.Writes.Single(w => w.Path == "/restore/documents");
        Assert.AreEqual((id, "INV-0007", quote), (Json.Read<LostDocument>(sent.Body).Id, Json.Read<LostDocument>(sent.Body).Number, Json.Read<LostDocument>(sent.Body).FromQuoteId));
        Assert.Contains($"\"from_quote_id\":\"{quote}\"", sent.Body);
        Assert.IsFalse(bench.Server.Writes.Any(w => w.Path == "/restore/marks")); // the mark waits until the document is back
        Assert.AreEqual(Asks.LostMark, bench.Entries.Single().Ask);
        Assert.AreEqual("INV-0007", bench.Shown<DocumentOut>(Kinds.Document, id)!.Number); // the owner still sees it

        bench.Server.Put(Kinds.Document, id, issued with { Version = 3, State = "issued" });
        await bench.SyncAsync();
        Assert.AreEqual(new LostMark(id, "paid"), Json.Read<LostMark>(bench.Server.Writes.Single(w => w.Path == "/restore/marks").Body));
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task ALostDocumentThatTheOwnerLeavesOutShowsTheServersDraftAgain()
    {
        var id = Guid.NewGuid();
        var draft = Totals.Recount(Samples.Quote(id) with { Lines = [Samples.Line()] });
        var (bench, backup) = await WithAsync((Kinds.Document, id, draft));
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, Samples.Issued("quote", "Q-0003", "accepted") with { Id = id, Version = 2 });
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Document, id, draft));
        await bench.SyncAsync();
        bench.Server.RestoredCounter = null; // the owner is done checking
        await bench.Parts.Engine.SyncAsync(withExtras: true);
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual(States.Draft, bench.Shown<DocumentOut>(Kinds.Document, id)!.State);
    }

    [TestMethod]
    public async Task AnOlderDraftIsSentBackWithThePriceTheOwnerSaw()
    {
        var (item, id) = (Guid.NewGuid(), Guid.NewGuid());
        var line = Samples.Line() with { PriceFrom = PriceFrom.List, Price = 5000, ItemId = item };
        var older = Totals.Recount(Samples.Quote(id) with { Lines = [line] });
        var (bench, backup) = await WithAsync((Kinds.Price, item, Samples.Price(price: 5000) with { Id = item }), (Kinds.Document, id, older));
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, Totals.Recount(older with { Version = 2, About = "Two taps", Lines = [line with { Price = 8950 }] }));
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Document, id, older));
        await bench.SyncAsync();
        var sent = Json.Read<DocumentIn>(bench.Server.Writes.Single().Body);
        Assert.AreEqual((1, "Two taps", "typed", (long?)8950), (sent.Version, sent.About, sent.Lines.Single().PriceFrom, sent.Lines.Single().Price));
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task AnOlderDraftThatSomebodyEditedSinceIsAConflict()
    {
        var id = Guid.NewGuid();
        var older = Samples.Quote(id) with { Lines = [Samples.Line()] };
        var (bench, backup) = await WithAsync((Kinds.Document, id, older));
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, older with { Version = 2, About = "Mine" });
        await bench.SyncAsync();
        bench.Server.Restore(backup);
        bench.Server.Put(Kinds.Document, id, older with { Version = 2, About = "Theirs" });
        await bench.SyncAsync();
        Assert.AreEqual("changed_elsewhere", bench.Entries.Single().Problem);
        Assert.AreEqual("Theirs", bench.Server.Find(id)!["about"]!.GetValue<string>());
        Assert.AreEqual("Mine", bench.Shown<DocumentOut>(Kinds.Document, id)!.About);
    }

    [TestMethod]
    public async Task AnUnfinishedDraftStaysUnfinishedAfterARestore()
    {
        var id = Guid.NewGuid();
        var older = Samples.Quote(id) with { Lines = [Samples.Line()] };
        var (bench, backup) = await WithAsync((Kinds.Customer, Guid.NewGuid(), Samples.Customer()));
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, older);
        await bench.SyncAsync();
        bench.Edits.Save(older with { Lines = [Samples.Line(name: "")] }, finished: false, TimeSpan.Zero);
        bench.Server.Restore(backup);
        await bench.SyncAsync();
        Assert.AreEqual(EntryStates.Unfinished, bench.Entries.Single().State);
        Assert.IsFalse(bench.Server.Writes.Any());
    }

    [TestMethod]
    public async Task OtherBusinessDetailsGoBackAndProtectedOnesOnlyWithTheOwner()
    {
        var older = Samples.Profile();
        var (bench, backup) = await WithAsync();
        using var _ = bench;
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, older with { Version = 3, PaymentWords = "The new account", SignOff = "Kind regards" });
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Profile, Samples.ProfileId, older));
        var answer = older with { Version = 2, SignOff = "Kind regards" };
        bench.Server.Next("PUT", "/profile", 200, Json.Write(answer));
        await bench.SyncAsync();
        var sent = Json.Read<ProfileSave>(bench.Server.Writes.Single().Body);
        Assert.AreEqual((1, "Bank transfer", "Kind regards", true), (sent.Version, sent.Profile.PaymentWords, sent.Profile.SignOff, sent.Approval is null));
        Assert.IsEmpty(bench.Entries);
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, answer);
        await bench.SyncAsync();

        // The owner sees both.
        bench.Server.IsDown = true;
        var needs = new NeedsYouScreen(bench.Parts);
        needs.Enter();
        var item = needs.Items.Single();
        Assert.AreEqual(new Difference("How to pay", "The new account", "Bank transfer"), item.Differences.Single());
        needs.OpenCommand.Execute(item);
        Assert.AreEqual(new Place.Business(BringsBack: true), bench.Platform.Places.Last());
        bench.Server.IsDown = false;

        var screen = new BusinessScreen(bench.Parts, bringsBack: true);
        screen.Enter();
        Assert.AreEqual("The new account", screen.PaymentWords);
        Assert.AreEqual(1, bench.Server.Writes.Count()); // typed in, not sent
        bench.Server.Next("PUT", "/profile", 428, $$"""{"error":"approval_needed","message":"","fingerprint":"{{new string('5', 64)}}","fields":["payment_words"]}""");
        screen.SaveCommand.Execute(null);
        bench.Server.Next("PUT", "/profile", 200, Json.Write(answer with { Version = 3, PaymentWords = "The new account" }));
        await screen.ApproveCommand.ExecuteAsync(null);
        Assert.IsNotNull(Json.Read<ProfileSave>(bench.Server.Writes.Last().Body).Approval);
        Assert.IsNull(bench.Parts.Store.Read(Names.DetailsLost));
        screen.Left();
        needs.Left();
    }

    [TestMethod]
    public async Task LostDetailsThatCameBackFromAnotherDeviceAreNotAskedAboutLater()
    {
        var older = Samples.Profile();
        var (bench, backup) = await WithAsync();
        using var _ = bench;
        var held = older with { Version = 2, PaymentWords = "The new account" };
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, held);
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Profile, Samples.ProfileId, older));
        await bench.SyncAsync();
        Assert.IsNotNull(bench.Parts.Store.Read(Names.DetailsLost));
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, held); // typed again on the phone
        await bench.SyncAsync();
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, held with { Version = 3, PaymentWords = "A third account" });
        await bench.SyncAsync();
        Assert.IsNull(bench.Parts.Store.Read(Names.DetailsLost));
    }

    [TestMethod]
    public async Task LostDetailsAreCountedAndHoldTheNextIssue()
    {
        var id = Guid.NewGuid();
        var (bench, backup) = await WithAsync((Kinds.Document, id, Totals.Recount(Samples.Quote(id) with { Lines = [Samples.Line()] })));
        using var _ = bench;
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, Samples.Profile() with { Version = 2, PaymentWords = "The new account" });
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Profile, Samples.ProfileId, Samples.Profile()));
        await bench.SyncAsync();
        var issue = new IssueScreen(bench.Parts, id);
        issue.Enter();
        Assert.IsFalse(issue.CanIssue);
        Assert.Contains("older payment words", issue.Notice);
        bench.Edits.DropLostDetails();
        await issue.LookAgainCommand.ExecuteAsync(null);
        Assert.IsTrue(issue.CanIssue, issue.Notice);
        issue.Left();

        bench.Parts.Store.Write(w => w.Keep(Names.LostDetails, Json.Write(new LostDetails("Hill Plumbing Ltd", "GB1", "The new account"))));
        bench.Server.IsDown = true;
        var shell = new ShellScreen(bench.Parts);
        shell.Enter();
        Assert.AreEqual(1, shell.NeedsYou);
        shell.Left();
    }

    [TestMethod]
    public async Task LostDetailsCanBeDropped()
    {
        var (bench, backup) = await WithAsync();
        using var _ = bench;
        bench.Server.Put(Kinds.Profile, Samples.ProfileId, Samples.Profile() with { Version = 2, TaxNumber = "GB2" });
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Profile, Samples.ProfileId, Samples.Profile()));
        await bench.SyncAsync();
        Assert.IsFalse(bench.Server.Writes.Any());
        var needs = new NeedsYouScreen(bench.Parts);
        needs.Enter();
        bench.Platform.Answers.Enqueue(0);
        await needs.DiscardCommand.ExecuteAsync(needs.Items.Single());
        Assert.IsEmpty(needs.Items);
        Assert.AreEqual("GB1", bench.Parts.Store.Read(w => w.Profile())!.TaxNumber);
        needs.Left();
    }

    [TestMethod]
    public async Task ALostCustomerGoesBeforeTheDraftThatNeedsIt()
    {
        var (customer, id) = (Guid.NewGuid(), Guid.NewGuid());
        var older = Samples.Quote(id) with { Lines = [Samples.Line()] };
        var (bench, backup) = await WithAsync((Kinds.Document, id, older));
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, older with { Version = 2, About = "Newer" });
        await bench.SyncAsync();
        bench.Edits.Save(Samples.Customer("Not sent yet", customer, 0));
        bench.Edits.Save(bench.Shown<DocumentOut>(Kinds.Document, id)! with { CustomerId = customer }, true, TimeSpan.Zero);
        Restore(bench, backup, (Kinds.Document, id, older));
        await bench.SyncAsync();
        CollectionAssert.AreEqual(new[] { $"/customers/{customer}", $"/documents/{id}" }, bench.Server.Writes.Select(w => w.Path).ToList());
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task ALostInvoiceDraftNamesItsQuoteWhenItIsSentAgain()
    {
        var (id, quote) = (Guid.NewGuid(), Guid.NewGuid());
        var (bench, backup) = await WithAsync();
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, Totals.Recount(Samples.Quote(id) with { Kind = "invoice", FromQuoteId = quote, Version = 3, Lines = [Samples.Line()] }));
        await bench.SyncAsync();
        // An ordinary edit does not name it: the server knows it.
        bench.Edits.Save(bench.Shown<DocumentOut>(Kinds.Document, id)! with { About = "Edited" }, true, TimeSpan.Zero);
        await bench.SyncAsync();
        Assert.DoesNotContain("from_quote_id", bench.Server.Writes.Single().Body);

        bench.Server.Restore(backup);
        bench.Server.Next("PUT", "/documents", Lost.Before);
        await bench.SyncAsync();
        // An edit behind the one that waits, and a refusal: the one entry that is left still names the quote.
        bench.Edits.Save(bench.Shown<DocumentOut>(Kinds.Document, id)! with { About = "Edited again" }, true, TimeSpan.Zero);
        bench.Server.Next("PUT", "/documents", 409, """{"error":"has_an_invoice","message":""}""");
        await bench.SyncAsync();
        var parked = bench.Entries.Single();
        Assert.AreEqual((EntryStates.Parked, "This quote already has an invoice."), (parked.State, parked.Words));
        bench.Edits.TryAgain(parked.Number);
        await bench.SyncAsync();
        var sent = Json.Read<DocumentIn>(bench.Server.Writes.Last().Body);
        Assert.AreEqual((0, "Edited again", quote), (sent.Version, sent.About, sent.FromQuoteId));
        Assert.IsEmpty(bench.Entries);
    }

    /// <summary>A lost invoice draft is back on the server, which does not have its quote yet.</summary>
    private static async Task<(Bench Bench, Guid Id, DocumentOut Joined)> WithADraftWithoutItsQuoteAsync()
    {
        var (id, quote) = (Guid.NewGuid(), Guid.NewGuid());
        var (bench, backup) = await WithAsync();
        bench.Server.Put(Kinds.Document, id, Totals.Recount(Samples.Quote(id) with { Kind = "invoice", FromQuoteId = quote, Lines = [Samples.Line()] }));
        await bench.SyncAsync();
        bench.Server.Restore(backup);
        bench.Server.HasNotTheQuoteYet = true;
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        var there = bench.Shown<DocumentOut>(Kinds.Document, id)!;
        Assert.IsNull(there.FromQuoteId);
        bench.Server.HasNotTheQuoteYet = false;
        return (bench, id, there with { Version = there.Version + 1, FromQuoteId = quote });
    }

    [TestMethod]
    public async Task AQuoteThatJoinsItsInvoiceDraftLaterMakesNoConflictWithAWaitingEdit()
    {
        var (bench, id, joined) = await WithADraftWithoutItsQuoteAsync();
        using var _ = bench;
        bench.Edits.Save(bench.Shown<DocumentOut>(Kinds.Document, id)! with { About = "Mine" }, true, TimeSpan.Zero);
        bench.Server.Put(Kinds.Document, id, joined);
        await bench.SyncAsync();
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries, bench.Entries.FirstOrDefault()?.Problem);
        var now = bench.Shown<DocumentOut>(Kinds.Document, id)!;
        Assert.AreEqual(("Mine", joined.FromQuoteId), (now.About, now.FromQuoteId));
    }

    [TestMethod]
    public async Task AQuoteThatJoinsItsInvoiceDraftLaterMakesNoConflictWithAnOpenDraft()
    {
        var (bench, id, joined) = await WithADraftWithoutItsQuoteAsync();
        using var _ = bench;
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        screen.Notes = "Typed here";
        bench.Server.Put(Kinds.Document, id, joined);
        await bench.SyncAsync();
        Assert.IsTrue(screen.ClosesQuietly()); // saves
        var waiting = bench.Entries.Single();
        Assert.AreEqual(joined.Version, waiting.Base); // made on the newest version
        Assert.AreEqual(joined.FromQuoteId, bench.Shown<DocumentOut>(Kinds.Document, id)!.FromQuoteId);
        screen.Left();
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual("Typed here", bench.Server.Find(id)!["notes"]!.GetValue<string>());
    }

    [TestMethod]
    [DataRow("invoice", "INV-0004", "paid")]
    [DataRow("quote", "Q-0004", "accepted")]
    [DataRow("quote", "Q-0004", "declined")]
    public async Task AMarkThatWasTakenBackIsTakenBackAgainAfterARestore(string kind, string number, string state)
    {
        var id = Guid.NewGuid();
        var marked = Samples.Issued(kind, number, state) with { Id = id };
        var (bench, backup) = await WithAsync((Kinds.Document, id, marked));
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, marked with { State = "issued", Version = 2 });
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Document, id, marked));
        await bench.SyncAsync();
        var sent = bench.Server.Writes.Single();
        Assert.AreEqual(("/restore/marks", new LostMark(id, "undo")), (sent.Path, Json.Read<LostMark>(sent.Body)));
        Assert.IsEmpty(bench.Entries);

        var check = new CheckOut(Guid.NewGuid(), "mark", id, number, "Some other sentence", "", null, [], "undo");
        bench.Parts.Store.Write(w => w.Keep(Names.Restore, Json.Write(new RestoreState(backup, true, [], [check]))));
        var needs = new NeedsYouScreen(bench.Parts);
        bench.Server.IsDown = true;
        needs.Enter();
        var item = needs.Checks.Single();
        Assert.AreEqual((number, "Yes, take the mark back", "No, keep the mark"), (item.Title, item.Take, item.Leave));
        Assert.Contains($"marked as {state}", item.Says);
        needs.Left();
    }

    [TestMethod]
    [DataRow("accepted", "declined", "declined")]
    [DataRow("declined", "accepted", "accepted")]
    [DataRow("declined", "invoiced", "accepted")]
    public async Task AMarkThatWasChangedIsSentAgainAfterARestore(string before, string after, string mark)
    {
        var id = Guid.NewGuid();
        var quote = Samples.Issued("quote", "Q-0004", before) with { Id = id };
        var (bench, backup) = await WithAsync((Kinds.Document, id, quote));
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, quote with { State = after, Version = 3 });
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Document, id, quote));
        await bench.SyncAsync();
        var sent = bench.Server.Writes.Single();
        Assert.AreEqual(("/restore/marks", new LostMark(id, mark)), (sent.Path, Json.Read<LostMark>(sent.Body)));
        Assert.IsEmpty(bench.Entries);

        var check = new CheckOut(Guid.NewGuid(), "mark", id, "Q-0004", $"A device says: {mark}", "", null, [], mark);
        bench.Parts.Store.Write(w => w.Keep(Names.Restore, Json.Write(new RestoreState(backup, true, [], [check]))));
        var needs = new NeedsYouScreen(bench.Parts);
        bench.Server.IsDown = true;
        needs.Enter();
        var item = needs.Checks.Single();
        Assert.AreEqual($"Since the restore this quote is marked as {before} on the server. One of your devices says that it was {mark}. Is that right?", item.Says);
        Assert.AreEqual(($"Yes, it was {mark}", "No, keep the mark"), (item.Take, item.Leave));
        needs.Left();
    }

    [TestMethod]
    public async Task AMarkThatSomebodyChangedAfterTheRestoreStays()
    {
        var id = Guid.NewGuid();
        var quote = Samples.Issued("quote", "Q-0004", "declined") with { Id = id };
        var (bench, backup) = await WithAsync();
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, quote);
        await bench.SyncAsync();
        bench.Server.Restore(backup);
        bench.Server.Put(Kinds.Document, id, quote with { State = "accepted", Version = 2 });
        await bench.SyncAsync();
        Assert.IsFalse(bench.Server.Writes.Any());
    }

    [TestMethod]
    public async Task AMarkFromAfterTheRestoreIsNotTakenBack()
    {
        var id = Guid.NewGuid();
        var issued = Samples.Issued("invoice", "INV-0004") with { Id = id };
        var (bench, backup) = await WithAsync();
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, issued);
        await bench.SyncAsync();
        bench.Server.Restore(backup);
        bench.Server.Put(Kinds.Document, id, issued with { State = "paid", Version = 2 }); // another device brought it back and marked it
        await bench.SyncAsync();
        Assert.IsFalse(bench.Server.Writes.Any());
        Assert.AreEqual("paid", bench.Shown<DocumentOut>(Kinds.Document, id)!.State);
    }

    [TestMethod]
    public void OtherMarksKeepTheirWords()
    {
        var item = CheckItem.Of(new CheckOut(Guid.NewGuid(), "mark", Guid.NewGuid(), "INV-0001", "A device says: paid", "", null, [], "paid"), "issued");
        Assert.AreEqual(("A device says: paid", "Yes, that is right", "Leave it out"), (item.Says, item.Take, item.Leave));
        // The sentence of the server decides nothing, and a server from before the field gets no wrong words.
        var old = CheckItem.Of(new CheckOut(Guid.NewGuid(), "mark", Guid.NewGuid(), "INV-0001", "A device says that you took this mark back", "", null, []), "paid");
        Assert.AreEqual(("A device says that you took this mark back", "Yes, that is right"), (old.Says, old.Take));
    }

    [TestMethod]
    [DataRow("restore_check_open")]
    [DataRow("numbers_not_confirmed")]
    public async Task AnIssueThatWaitsForADecisionShowsTheWayThere(string code)
    {
        var id = Guid.NewGuid();
        var draft = Totals.Recount(Samples.Quote(id) with { Lines = [Samples.Line()], Missing = [code] });
        var (bench, _) = await WithAsync((Kinds.Document, id, draft));
        using var __ = bench;
        var issue = new IssueScreen(bench.Parts, id);
        issue.Enter();
        Assert.IsTrue(issue is { CanIssue: false, MustDecide: true });
        Assert.Contains("under Needs you", issue.Missing.Single());
        issue.DecideCommand.Execute(null);
        Assert.IsInstanceOfType<Place.NeedsYou>(bench.Platform.Places.Last());
        issue.Left();
        var open = new DraftScreen(bench.Parts, id);
        open.Enter();
        Assert.IsTrue(open.MustDecide);
        open.Left();
        bench.Server.Put(Kinds.Document, id, draft with { Version = 2, Missing = ["no_customer"] });
        await bench.SyncAsync();
        await issue.LookAgainCommand.ExecuteAsync(null);
        Assert.IsFalse(issue.MustDecide);
    }

    /// <summary>A form is opened on version 2, version 3 arrives from another device, and the backup has version 1. This
    /// PC sends version 3 back, which gets the number 2 again.</summary>
    private static async Task<(Bench Bench, FormScreen Screen)> WithAnOpenFormAsync(
        string kind, Guid id, Func<int, string, object> record, Func<Parts, FormScreen> open, Action<FormScreen> type, bool isAnswerLost = false)
    {
        var (bench, backup) = await WithAsync((kind, id, record(1, "First")));
        bench.Server.Put(kind, id, record(2, "Second"));
        await bench.SyncAsync();
        var screen = open(bench.Parts);
        screen.Enter();
        type(screen);
        bench.Server.Put(kind, id, record(3, "Third"));
        await bench.SyncAsync();
        Restore(bench, backup, (kind, id, record(1, "First")));
        if (kind == Kinds.Profile)
        {
            bench.Server.Next("PUT", "/profile", 200, Json.Write(record(2, "Third")));
        }
        else if (isAnswerLost)
        {
            bench.Server.Next("PUT", "/", Lost.Before);
        }
        await bench.SyncAsync();
        if (kind == Kinds.Profile)
        {
            bench.Server.Put(kind, id, record(2, "Third"));
        }
        screen.SaveCommand.Execute(null);
        return (bench, screen);
    }

    private static void AssertConflict(Bench bench, string mine, string theirs)
    {
        var parked = bench.Entries.Single();
        Assert.AreEqual((EntryStates.Parked, "changed_elsewhere"), (parked.State, parked.Problem));
        Assert.Contains(mine, parked.Body);
        var needs = new NeedsYouScreen(bench.Parts);
        needs.Enter();
        Assert.IsTrue(needs.Items.Single().Differences.Any(d => d.Theirs.Contains(theirs, StringComparison.Ordinal)));
        needs.Left();
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task ACustomerFormThatWasOpenDuringARestoreOverwritesNothing(bool isAnswerLost)
    {
        var id = Guid.NewGuid();
        var (bench, screen) = await WithAnOpenFormAsync(Kinds.Customer, id, (v, name) => Samples.Customer(name, id, v),
            parts => new CustomerScreen(parts, id, null), s => ((CustomerScreen)s).Phone = "0113", isAnswerLost);
        using var _ = bench;
        await bench.SyncAsync();
        Assert.AreEqual("Third", Name(bench, id));
        AssertConflict(bench, "0113", "Third");
        bench.Edits.KeepMine(bench.Entries.Single().Number);
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual(("Second", "0113"), (Name(bench, id), bench.Server.Find(id)!["phone"]!.GetValue<string>()));
        screen.Left();
    }

    [TestMethod]
    public async Task AFormSavedBeforeTheRestoredOneWasSentOverwritesNothing()
    {
        // The server asks for a pause at the tax rate, so the customer still waits when the form is saved.
        var (id, rate) = (Guid.NewGuid(), Guid.NewGuid());
        var (bench, backup) = await WithAsync((Kinds.Customer, id, Samples.Customer("First", id)));
        using var _ = bench;
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Second", id, 2));
        await bench.SyncAsync();
        var screen = new CustomerScreen(bench.Parts, id, null);
        screen.Enter();
        screen.Phone = "0113";
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Third", id, 3));
        bench.Server.Put(Kinds.TaxRate, rate, new TaxRateOut(rate, 1, "VAT", "20"));
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Customer, id, Samples.Customer("First", id)));
        bench.Server.Next("PUT", "/tax-rates", 503, """{"error":"busy","message":""}""");
        await bench.SyncAsync();
        Assert.IsTrue(bench.Entries.Any(e => e.Id == id && e.Tries == 0));
        screen.SaveCommand.Execute(null);
        bench.Time.Now += TimeSpan.FromMinutes(2);
        await bench.SyncAsync();
        Assert.AreEqual("Third", Name(bench, id));
        AssertConflict(bench, "0113", "Third");
        screen.Left();
    }

    [TestMethod]
    public async Task APriceFormThatWasOpenDuringARestoreOverwritesNothing()
    {
        var id = Guid.NewGuid();
        var (bench, screen) = await WithAnOpenFormAsync(Kinds.Price, id, (v, name) => Samples.Price(name) with { Id = id, Version = v },
            parts => new PriceScreen(parts, id), s => ((PriceScreen)s).Price = "12.00");
        using var _ = bench;
        await bench.SyncAsync();
        Assert.AreEqual("Third", Name(bench, id));
        AssertConflict(bench, "1200", "Third");
        screen.Left();
    }

    [TestMethod]
    public async Task ATaxRateFormThatWasOpenDuringARestoreOverwritesNothing()
    {
        var id = Guid.NewGuid();
        var (bench, screen) = await WithAnOpenFormAsync(Kinds.TaxRate, id, (v, name) => new TaxRateOut(id, v, name, "20"),
            parts => new TaxRateScreen(parts, id), s => ((TaxRateScreen)s).Percent = "5");
        using var _ = bench;
        await bench.SyncAsync();
        Assert.AreEqual("Third", Name(bench, id));
        AssertConflict(bench, "\"5\"", "Third");
        screen.Left();
    }

    [TestMethod]
    public async Task TheBusinessFormThatWasOpenDuringARestoreOverwritesNothing()
    {
        var (bench, screen) = await WithAnOpenFormAsync(Kinds.Profile, Samples.ProfileId, (v, terms) => Samples.Profile() with { Version = v, Terms = terms },
            parts => new BusinessScreen(parts), s => ((BusinessScreen)s).Phone = "0113");
        using var _ = bench;
        var writes = bench.Server.Writes.Count();
        await bench.SyncAsync();
        Assert.AreEqual(writes, bench.Server.Writes.Count());
        AssertConflict(bench, "0113", "Third");
        screen.Left();
    }

    [TestMethod]
    public async Task ADraftThatWasOpenDuringARestoreOverwritesNothing()
    {
        var id = Guid.NewGuid();
        var draft = Totals.Recount(Samples.Quote(id) with { Lines = [Samples.Line()] });
        var (bench, backup) = await WithAsync((Kinds.Document, id, draft with { About = "First" }));
        using var _ = bench;
        bench.Server.Put(Kinds.Document, id, draft with { About = "Second", Version = 2 });
        await bench.SyncAsync();
        var screen = new DraftScreen(bench.Parts, id);
        screen.Enter();
        screen.Notes = "Typed here";
        bench.Server.Put(Kinds.Document, id, draft with { About = "Third", Version = 3 });
        await bench.SyncAsync();
        Restore(bench, backup, (Kinds.Document, id, draft with { About = "First" }));
        await bench.SyncAsync();
        Assert.IsTrue(screen.ClosesQuietly()); // saves
        screen.Left();
        await bench.SyncAsync();
        Assert.AreEqual("Third", bench.Server.Find(id)!["about"]!.GetValue<string>());
        AssertConflict(bench, "Typed here", "Third");
    }

    [TestMethod]
    public async Task AnOpenFormWhoseContentCameBackIsSavedWithoutAQuestion()
    {
        var id = Guid.NewGuid();
        var (bench, backup) = await WithAsync((Kinds.Customer, id, Samples.Customer("First", id)));
        using var _ = bench;
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Second", id, 7));
        await bench.SyncAsync();
        var screen = new CustomerScreen(bench.Parts, id, null);
        screen.Enter();
        screen.Phone = "0113";
        Restore(bench, backup, (Kinds.Customer, id, Samples.Customer("First", id)));
        await bench.SyncAsync();
        screen.SaveCommand.Execute(null);
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual(("Second", "0113"), (Name(bench, id), bench.Server.Find(id)!["phone"]!.GetValue<string>()));
        screen.Left();
    }

    [TestMethod]
    public void TheSignedPaperNamesItsQuote()
    {
        using var bench = new Bench();
        var quote = Samples.Issued("quote", "Q-0004");
        var lost = Restoring.ToLost(Samples.Issued("invoice", "INV-0002") with { FromQuoteId = quote.Id })!;
        Assert.Contains("From quote Q-0004", PaperView.Of(lost, quote.Number).Dates);
        Assert.Contains("Made from a quote", PaperView.Of(lost).Dates);
        Assert.DoesNotContain("quote", PaperView.Of(lost with { FromQuoteId = null }).Dates);
        var check = new CheckOut(Guid.NewGuid(), "document", null, "INV-0002", "", new string('7', 64), lost, []);
        bench.Server.Next("GET", "/restore", 200, Json.Write(new RestoreState(4, true, [], [check])));
        bench.Parts.Store.Write(w => w.Put(new Row(Kinds.Document, quote.Id, 1, Json.Write(quote), null, false)));
        var screen = new TakeBackScreen(bench.Parts, check.Id);
        screen.Enter();
        Assert.Contains("From quote Q-0004", screen.Paper!.Dates);
        screen.Left();
    }

    [TestMethod]
    [DataRow("quote_missing", "quote first")]
    [DataRow("other_draft", "Discard that draft first")]
    [DataRow("unsupported_currency", "currency")]
    public async Task ARefusedTakeBackSaysWhatToDo(string code, string words)
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var lost = Restoring.ToLost(Samples.Issued("invoice", "INV-0002"))!;
        var check = new CheckOut(Guid.NewGuid(), "document", null, "INV-0002", "", new string('7', 64), lost, []);
        bench.Server.Next("GET", "/restore", 200, Json.Write(new RestoreState(4, true, [], [check])));
        var screen = new TakeBackScreen(bench.Parts, check.Id);
        screen.Enter();
        bench.Server.Next("POST", "/restore/checks", 409, $$"""{"error":"{{code}}","message":"server words"}""");
        await screen.TakeCommand.ExecuteAsync(null);
        Assert.Contains(words, screen.Notice);
        screen.Left();
    }
}
