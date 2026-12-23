using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

[TestClass]
public sealed class OutboxTests
{
    [TestMethod]
    public async Task ChangesAreSentInOrderWithTheirVersions()
    {
        using var bench = new Bench();
        var rate = new TaxRateOut(Guid.NewGuid(), 0, "VAT", "20");
        var price = Samples.Price(rate: rate.Id) with { Version = 0 };
        bench.Edits.Save(rate);
        bench.Edits.Save(price);
        Assert.AreEqual(Phase.Idle, (await bench.SyncAsync()).Phase);
        CollectionAssert.AreEqual(new[] { $"/tax-rates/{rate.Id}", $"/prices/{price.Id}" }, bench.Server.Writes.Select(w => w.Path).ToList());
        Assert.Contains("\"version\":0", bench.Server.Writes.First().Body);
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual(1, bench.Shown<PriceOut>(Kinds.Price, price.Id)!.Version);
        Assert.IsNotNull(bench.Row(Kinds.Price, price.Id)!.Change); // the sync after it brought the number
    }

    [TestMethod]
    public void ANewerEditReplacesTheBodyOfOneThatWaits()
    {
        using var bench = new Bench();
        var customer = Samples.Customer("A", version: 0);
        bench.Edits.Save(customer);
        bench.Edits.Save(customer with { Name = "B" });
        var entry = bench.Entries.Single();
        Assert.Contains("\"B\"", entry.Body);
        Assert.AreEqual("B", bench.Shown<CustomerOut>(Kinds.Customer, customer.Id)!.Name);
    }

    [TestMethod]
    public async Task AnEditWithoutAnAnswerIsRepeatedAsItWasAndTheNewerOneFollows()
    {
        using var bench = new Bench();
        var customer = Samples.Customer("A", version: 0);
        bench.Edits.Save(customer);
        await bench.SyncAsync();

        customer = bench.Shown<CustomerOut>(Kinds.Customer, customer.Id)!;
        bench.Edits.Save(customer with { Name = "B" });
        bench.Server.Next("PUT", "/customers", Lost.After); // the server has B now, and we do not know it
        Assert.AreEqual(Phase.NoSignal, (await bench.SyncAsync()).Phase);
        bench.Edits.Save(customer with { Name = "C" });
        Assert.HasCount(2, bench.Entries);

        bench.Restart();
        Assert.AreEqual(Phase.Idle, (await bench.SyncAsync()).Phase);
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual("C", bench.Server.Find(customer.Id)!["name"]!.GetValue<string>());
        Assert.AreEqual(3, bench.Server.Find(customer.Id)!["version"]!.GetValue<int>());
        Assert.AreEqual("C", bench.Shown<CustomerOut>(Kinds.Customer, customer.Id)!.Name);
    }

    [TestMethod]
    public async Task AServerErrorIsTriedLaterAndHoldsNobodyElse()
    {
        using var bench = new Bench();
        var (one, two) = (Samples.Customer("One", version: 0), Samples.Customer("Two", version: 0));
        bench.Edits.Save(one);
        bench.Edits.Save(two);
        bench.Server.Next("PUT", $"/customers/{one.Id}", 500, """{"error":"our_side","message":""}""");
        await bench.SyncAsync();
        Assert.AreEqual(one.Id, bench.Entries.Single().Id);
        Assert.AreEqual(EntryStates.Waiting, bench.Entries.Single().State);
        var sent = bench.Server.Writes.Count();
        await bench.SyncAsync();
        Assert.AreEqual(sent, bench.Server.Writes.Count()); // its pause is not over
        bench.Time.Now += TimeSpan.FromSeconds(6);
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    [DataRow(429)]
    [DataRow(503)]
    public async Task ABusyServerStopsTheWholeRound(int status)
    {
        using var bench = new Bench();
        bench.Edits.Save(Samples.Customer("One", version: 0));
        bench.Edits.Save(Samples.Customer("Two", version: 0));
        bench.Server.Next("PUT", "/customers", status, """{"error":"too_many_requests","message":""}""");
        Assert.AreEqual(Phase.NoSignal, (await bench.SyncAsync()).Phase);
        Assert.AreEqual(1, bench.Server.Writes.Count());
        Assert.HasCount(2, bench.Entries);
    }

    [TestMethod]
    public void PausesGrowAndEnd()
    {
        var settings = new AppSettings { Server = new Uri("http://localhost"), VersionNumber = 1 };
        CollectionAssert.AreEqual(new double[] { 5, 10, 20, 40, 60, 60 }, Enumerable.Range(0, 6).Select(n => Pace.After(n, settings).TotalSeconds).ToList());
        Assert.AreEqual(60, Pace.After(100_000, settings).TotalSeconds);
    }

    [TestMethod]
    public async Task ARefusedChangeIsParkedAndOnlyItsDependantsWait()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var bad = Samples.Customer("Bad", version: 0);
        var good = Samples.Customer("Good", version: 0);
        var draft = Samples.Quote() with { Version = 0, CustomerId = bad.Id };
        bench.Edits.Save(bad);
        bench.Edits.Save(draft, true, TimeSpan.Zero);
        bench.Edits.Save(good);
        bench.Server.Next("PUT", $"/customers/{bad.Id}", 422, """{"error":"check_fields","message":"","fields":[{"field":"email","problem":"value_error"}]}""");
        Assert.AreEqual(Phase.Idle, (await bench.SyncAsync()).Phase);
        CollectionAssert.AreEqual(new[] { bad.Id, draft.Id }, bench.Entries.Select(e => e.Id).ToList());
        Assert.AreEqual(EntryStates.Parked, bench.Entries[0].State);
        Assert.Contains("email", bench.Entries[0].Words);
        Assert.IsFalse(bench.Server.Writes.Any(w => w.Path.Contains(draft.Id.ToString(), StringComparison.Ordinal)));

        bench.Edits.Save(bad with { Name = "Corrected" });
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.IsNotNull(bench.Server.Find(draft.Id));
    }

    /// <summary>One edit was sent without an answer, a newer one waits behind it, and then the server refuses the first.</summary>
    private static async Task<(Bench Bench, CustomerOut Customer)> RefusedWithANewerEditAsync(int status = 422, string answer = """{"error":"check_fields","message":""}""")
    {
        var bench = new Bench();
        var customer = Samples.Customer("Anna", Guid.NewGuid());
        bench.Server.Put(Kinds.Customer, customer.Id, customer);
        await bench.SyncAsync();
        bench.Edits.Save(customer with { Name = "First", Email = "wrong" });
        bench.Server.Next("PUT", "/customers", Lost.Before);
        await bench.SyncAsync();
        bench.Edits.Save(customer with { Name = "Second", Email = "wrong" });
        Assert.HasCount(2, bench.Entries);
        bench.Server.Next("PUT", "/customers", status, answer);
        await bench.SyncAsync();
        return (bench, customer);
    }

    [TestMethod]
    public async Task ARefusedEditAndTheNewerOneBehindItBecomeOneWithTheNewestContent()
    {
        var (bench, customer) = await RefusedWithANewerEditAsync();
        using var _ = bench;
        var parked = bench.Entries.Single();
        Assert.AreEqual(EntryStates.Parked, parked.State);
        Assert.Contains("Second", parked.Body);
        bench.Edits.TryAgain(parked.Number);
        await bench.SyncAsync();
        Assert.Contains("Second", bench.Server.Writes.Last().Body);
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual("Second", bench.Server.Find(customer.Id)!["name"]!.GetValue<string>());
    }

    [TestMethod]
    public async Task CorrectingARefusedEditIsEnough()
    {
        var (bench, customer) = await RefusedWithANewerEditAsync();
        using var _ = bench;
        bench.Edits.Save(bench.Shown<CustomerOut>(Kinds.Customer, customer.Id)! with { Email = "anna@example.test" });
        var writes = bench.Server.Writes.Count();
        await bench.SyncAsync();
        Assert.AreEqual(writes + 1, bench.Server.Writes.Count());
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual("anna@example.test", bench.Server.Find(customer.Id)!["email"]!.GetValue<string>());
    }

    [TestMethod]
    public async Task ARefusedEditOfSomethingRemovedMeanwhileDoesNotHoldTheRemoval()
    {
        using var bench = new Bench();
        var customer = Samples.Customer("Anna", Guid.NewGuid());
        bench.Server.Put(Kinds.Customer, customer.Id, customer);
        await bench.SyncAsync();
        bench.Edits.Save(customer with { Email = "wrong" });
        bench.Server.Next("PUT", "/customers", Lost.Before);
        await bench.SyncAsync();
        bench.Edits.Remove(Kinds.Customer, customer.Id);
        bench.Server.Next("PUT", "/customers", 422, """{"error":"check_fields","message":""}""");
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.IsNull(bench.Server.Find(customer.Id));
    }

    [TestMethod]
    public async Task ANewerEditThatIsNotFinishedIsNotSentByTryAgain()
    {
        using var bench = new Bench();
        var draft = Samples.Quote() with { Version = 0, Lines = [Samples.Line()] };
        bench.Edits.Save(draft, true, TimeSpan.Zero);
        bench.Server.Next("PUT", "/documents", Lost.Before);
        await bench.SyncAsync();
        bench.Edits.Save(draft with { Lines = [Samples.Line(quantity: "1,125")] }, false, TimeSpan.Zero);
        bench.Server.Next("PUT", "/documents", 422, """{"error":"check_fields","message":""}""");
        await bench.SyncAsync();
        Assert.AreEqual(EntryStates.Unfinished, bench.Entries.Single().State);
        bench.Edits.TryAgain(bench.Entries.Single().Number);
        await bench.SyncAsync();
        Assert.AreEqual(2, bench.Server.Writes.Count());
    }

    [TestMethod]
    public async Task AnInvoiceDraftKeptAsNewStillNamesItsQuote()
    {
        using var bench = new Bench();
        var (id, quote) = (Guid.NewGuid(), Guid.NewGuid());
        var draft = Totals.Recount(Samples.Quote(id) with { Kind = "invoice", FromQuoteId = quote, Lines = [Samples.Line()] });
        bench.Server.Put(Kinds.Document, id, draft);
        await bench.SyncAsync();
        bench.Edits.Save(draft with { About = "Mine" }, true, TimeSpan.Zero);
        bench.Server.Remove(id);
        await bench.SyncAsync();
        bench.Server.Next("PUT", "/documents", 409, """{"error":"has_an_invoice","message":""}""");
        bench.Edits.KeepMine(bench.Entries.Single().Number);
        await bench.SyncAsync();
        var sent = Json.Read<DocumentIn>(bench.Server.Writes.Last().Body);
        Assert.AreEqual((0, "Mine", quote), (sent.Version, sent.About, sent.FromQuoteId));
        var parked = bench.Entries.Single();
        Assert.AreEqual((EntryStates.Parked, "This quote already has an invoice."), (parked.State, parked.Words));
        bench.Edits.TryAgain(parked.Number); // the other invoice is gone
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual(quote, bench.Shown<DocumentOut>(Kinds.Document, parked.Id)!.FromQuoteId);
    }

    [TestMethod]
    public async Task ANewDraftSaysNothingAboutAQuote()
    {
        using var bench = new Bench();
        bench.Edits.Save(Samples.Quote() with { Version = 0, Lines = [Samples.Line()] }, true, TimeSpan.Zero);
        await bench.SyncAsync();
        Assert.DoesNotContain("from_quote_id", bench.Server.Writes.Single().Body); // a server from before this field refuses it
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task ADraftSavedAsNewKeepsThePriceItHad()
    {
        using var bench = new Bench();
        var (item, gone, id) = (Guid.NewGuid(), Guid.NewGuid(), Guid.NewGuid());
        bench.Server.Put(Kinds.Price, item, Samples.Price(price: 5000) with { Id = item });
        var draft = Totals.Recount(Samples.Quote(id) with
        {
            Lines = [Samples.Line() with { PriceFrom = PriceFrom.List, Price = 8950, ItemId = item }, Samples.Line() with { PriceFrom = PriceFrom.List, Price = 700, ItemId = gone }],
        });
        bench.Server.Put(Kinds.Document, id, draft);
        await bench.SyncAsync();
        bench.Edits.Save(draft with { About = "Mine" }, true, TimeSpan.Zero);
        bench.Server.Remove(id);
        await bench.SyncAsync();
        bench.Edits.KeepMine(bench.Entries.Single().Number);
        await bench.SyncAsync();
        var sent = Json.Read<DocumentIn>(bench.Server.Writes.Last().Body);
        CollectionAssert.AreEqual(new long?[] { 8950, 700 }, sent.Lines.Select(l => l.Price).ToList());
        Assert.IsTrue(sent.Lines.All(l => l is { PriceFrom: "typed", ItemId: null }));
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task TwoVersionsAreKeptUntilTheOwnerChooses()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id));
        await bench.SyncAsync();
        bench.Edits.Save(bench.Shown<CustomerOut>(Kinds.Customer, id)! with { Name = "Mine" });
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Theirs", id, 2));
        await bench.SyncAsync();
        var parked = bench.Entries.Single();
        Assert.AreEqual("changed_elsewhere", parked.Problem);
        var row = bench.Row(Kinds.Customer, id)!;
        Assert.Contains("Theirs", row.Body!);
        Assert.Contains("Mine", row.Mine!);

        bench.Edits.KeepMine(parked.Number);
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual("Mine", bench.Server.Find(id)!["name"]!.GetValue<string>());
    }

    [TestMethod]
    public async Task TakeTheirsDropsMine()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id));
        await bench.SyncAsync();
        bench.Edits.Save(bench.Shown<CustomerOut>(Kinds.Customer, id)! with { Name = "Mine" });
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Theirs", id, 2));
        await bench.SyncAsync();
        bench.Edits.Discard(bench.Entries.Single().Number);
        Assert.AreEqual("Theirs", bench.Shown<CustomerOut>(Kinds.Customer, id)!.Name);
        Assert.IsFalse(bench.Row(Kinds.Customer, id)!.Waits);
    }

    [TestMethod]
    public async Task ANewVersionWithTheSameWordsIsNoConflict()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Document, id, Samples.Quote(id));
        await bench.SyncAsync();
        var draft = bench.Shown<DocumentOut>(Kinds.Document, id)!;
        bench.Edits.Save(draft with { About = "Mine" }, true, TimeSpan.Zero);
        // An AI suggestion arrives on the same draft: the version goes up, the words stay.
        bench.Server.Put(Kinds.Document, id, draft with { Version = 2, Suggestion = new Heard("note", "", "x", [], []) });
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual("Mine", bench.Server.Find(id)!["about"]!.GetValue<string>());
    }

    [TestMethod]
    public async Task AnEditOfAnOldScreenDoesNotOverwriteANewerCopy()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id));
        await bench.SyncAsync();
        var onScreen = bench.Shown<CustomerOut>(Kinds.Customer, id)!;
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Theirs", id, 2));
        await bench.SyncAsync(); // arrives while the form is open
        bench.Edits.Save(onScreen with { Name = "Mine" });
        await bench.SyncAsync();
        Assert.AreEqual("changed_elsewhere", bench.Entries.Single().Problem);
        Assert.AreEqual("Theirs", bench.Server.Find(id)!["name"]!.GetValue<string>());
    }

    [TestMethod]
    public async Task WhatWasRemovedElsewhereCanBeSavedAsNewWithEverythingThatPointsToIt()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id));
        await bench.SyncAsync();
        var draft = Samples.Quote() with { Version = 0, CustomerId = id };
        bench.Edits.Save(bench.Shown<CustomerOut>(Kinds.Customer, id)! with { Name = "Mine" });
        bench.Server.Remove(id);
        await bench.SyncAsync();
        var parked = bench.Entries.Single();
        Assert.AreEqual("removed_elsewhere", parked.Problem);
        Assert.IsTrue(Edits.CanKeep(parked));
        bench.Edits.Save(draft, true, TimeSpan.Zero);
        bench.Edits.KeepMine(parked.Number);
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        var customer = bench.Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer)).Single();
        Assert.AreNotEqual(id, customer.Id);
        Assert.AreEqual(customer.Id, bench.Shown<DocumentOut>(Kinds.Document, draft.Id)!.CustomerId);
    }

    [TestMethod]
    public async Task RemovingWhatWasNeverSentSendsNothing()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var customer = Samples.Customer(version: 0);
        bench.Edits.Save(customer);
        bench.Edits.Remove(Kinds.Customer, customer.Id);
        Assert.IsEmpty(bench.Entries);
        Assert.IsNull(bench.Row(Kinds.Customer, customer.Id));
        await bench.SyncAsync();
        Assert.IsFalse(bench.Server.Writes.Any());
    }

    [TestMethod]
    public async Task ARemovedRecordDisappearsAtOnceAndThenOnTheServer()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, id, Samples.Customer("Anna", id));
        await bench.SyncAsync();
        bench.Edits.Remove(Kinds.Customer, id);
        Assert.IsNull(bench.Shown<CustomerOut>(Kinds.Customer, id));
        await bench.SyncAsync();
        Assert.IsNull(bench.Server.Find(id));
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task ARefusedRemovalComesBackWhenItIsDiscarded()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.TaxRate, id, new TaxRateOut(id, 1, "VAT", "20"));
        await bench.SyncAsync();
        bench.Edits.Remove(Kinds.TaxRate, id);
        bench.Server.Next("POST", "/tax-rates", 409, """{"error":"in_use","message":""}""");
        await bench.SyncAsync();
        Assert.AreEqual("in_use", bench.Entries.Single().Problem);
        bench.Edits.Discard(bench.Entries.Single().Number);
        Assert.IsNotNull(bench.Shown<TaxRateOut>(Kinds.TaxRate, id));
    }

    [TestMethod]
    public async Task AMarkKeepsItsKeyWhenItIsRepeated()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Document, id, Samples.Issued("quote", "Q-0001") with { Id = id });
        await bench.SyncAsync();
        bench.Edits.Mark(id, "accepted");
        Assert.AreEqual("accepted", bench.Shown<DocumentOut>(Kinds.Document, id)!.State);
        bench.Server.Next("POST", $"/documents/{id}/mark", Lost.After);
        await bench.SyncAsync();
        await bench.SyncAsync();
        var sent = bench.Server.Writes.Select(w => w.Body).ToList();
        Assert.HasCount(2, sent);
        Assert.AreEqual(sent[0], sent[1]);
        Assert.IsEmpty(bench.Entries);
    }

    [TestMethod]
    public async Task AnUnfinishedDraftStaysHereAndGoesWhenItIsComplete()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        var draft = Samples.Quote() with { Version = 0, Lines = [Samples.Line(name: "")] };
        bench.Edits.Save(draft, finished: false, TimeSpan.Zero);
        await bench.SyncAsync();
        Assert.IsFalse(bench.Server.Writes.Any());
        Assert.AreEqual(EntryStates.Unfinished, bench.Entries.Single().State);
        bench.Edits.Save(draft with { Lines = [Samples.Line()] }, finished: true, TimeSpan.FromSeconds(15));
        await bench.SyncAsync();
        Assert.IsFalse(bench.Server.Writes.Any()); // somebody may still be typing
        bench.Edits.Release(Kinds.Document, draft.Id);
        await bench.SyncAsync();
        Assert.IsNotNull(bench.Server.Find(draft.Id));
    }

    [TestMethod]
    public void TypingBackToTheServersWordsLeavesNothingToSend()
    {
        using var bench = new Bench();
        var customer = Samples.Customer();
        bench.Parts.Store.Write(w => w.Put(new Row(Kinds.Customer, customer.Id, 1, Json.Write(customer), null, false)));
        bench.Edits.Save(customer with { Name = "Other" });
        Assert.HasCount(1, bench.Entries);
        bench.Edits.Save(customer);
        Assert.IsEmpty(bench.Entries);
        Assert.IsFalse(bench.Row(Kinds.Customer, customer.Id)!.Waits);
    }
}
