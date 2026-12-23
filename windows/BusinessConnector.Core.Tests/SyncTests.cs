using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

[TestClass]
public sealed class SyncTests
{
    [TestMethod]
    public async Task PagesAreReadUntilThereAreNoMore()
    {
        using var bench = new Bench();
        bench.Server.PageSize = 3;
        for (var i = 0; i < 10; i++)
        {
            bench.Server.Put(Kinds.Customer, Guid.NewGuid(), Samples.Customer($"C{i}"));
        }
        await bench.SyncAsync();
        Assert.HasCount(10, bench.Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer)));
        Assert.AreEqual(4, bench.Server.Requests.Count(r => r.Path.StartsWith("/changes", StringComparison.Ordinal)));
        Assert.AreEqual(bench.Server.Counter, bench.Parts.Store.Read(w => w.KeptNumber(Names.Cursor)));
    }

    [TestMethod]
    public async Task ABrokenPageIsAskedAgainFromTheSamePlace()
    {
        using var bench = new Bench();
        bench.Server.PageSize = 2;
        for (var i = 0; i < 5; i++)
        {
            bench.Server.Put(Kinds.Customer, Guid.NewGuid(), Samples.Customer($"C{i}"));
        }
        bench.Server.Next("GET", "/changes?after=-2&", Lost.After); // negative while the first load runs, and sent back as it came
        Assert.AreEqual(Phase.NoSignal, (await bench.SyncAsync()).Phase);
        Assert.AreEqual(Phase.Idle, (await bench.SyncAsync()).Phase);
        Assert.HasCount(5, bench.Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer)));
        Assert.AreEqual(2, bench.Server.Requests.Count(r => r.Path.StartsWith("/changes?after=-2&", StringComparison.Ordinal)));
    }

    [TestMethod]
    public async Task ARemovalMarkTakesTheRecordAway()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Customer, id, Samples.Customer());
        await bench.SyncAsync();
        bench.Server.Remove(id);
        await bench.SyncAsync();
        Assert.IsNull(bench.Row(Kinds.Customer, id));
    }

    [TestMethod]
    public async Task AWaitingEditIsNotOverwritten()
    {
        using var bench = new Bench();
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Document, id, Samples.Quote(id));
        await bench.SyncAsync();
        // Being typed: held back, while the phone saves another version.
        bench.Edits.Save(bench.Shown<DocumentOut>(Kinds.Document, id)! with { About = "Mine" }, true, TimeSpan.FromMinutes(1));
        bench.Server.Put(Kinds.Document, id, Samples.Quote(id) with { Version = 2, About = "Phone" });
        await bench.SyncAsync();
        Assert.AreEqual("Mine", bench.Shown<DocumentOut>(Kinds.Document, id)!.About);
        Assert.Contains("Phone", bench.Row(Kinds.Document, id)!.Body!);
    }

    [TestMethod]
    public async Task AnOldCursorLoadsEverythingIntoANewCopy()
    {
        using var bench = new Bench();
        var (kept, gone) = (Guid.NewGuid(), Guid.NewGuid());
        bench.Server.Put(Kinds.Customer, kept, Samples.Customer("Kept", kept));
        bench.Server.Put(Kinds.Customer, gone, Samples.Customer("Gone", gone));
        await bench.SyncAsync();
        var edited = bench.Shown<CustomerOut>(Kinds.Customer, kept)! with { Name = "Mine" };
        bench.Edits.Save(edited);
        bench.Server.Remove(gone); // its mark is purged, so the server says reload without a restore
        bench.Server.PageSize = 1;
        bench.Server.Next("GET", "/changes", 200, """{"generation":1,"reload":true,"cursor":0,"more":false,"changes":[],"restored_counter":null}""");
        bench.Server.Next("GET", "/changes?after=-1&", Lost.After); // broken in the middle
        Assert.AreEqual(Phase.NoSignal, (await bench.SyncAsync()).Phase);
        Assert.IsNotNull(bench.Row(Kinds.Customer, gone)); // the old copy is whole until the new one is
        bench.Restart();
        await bench.SyncAsync();
        Assert.IsNull(bench.Row(Kinds.Customer, gone));
        Assert.AreEqual("Mine", bench.Server.Find(kept)!["name"]!.GetValue<string>());
        Assert.IsEmpty(bench.Entries);
        Assert.IsFalse(bench.Server.Writes.Any(w => w.Path.Contains(gone.ToString(), StringComparison.Ordinal)));
    }

    [TestMethod]
    public async Task AfterARestoreWhatTheServerLostIsSentBack()
    {
        using var bench = new Bench();
        var ids = Enumerable.Range(0, 8).Select(_ => Guid.NewGuid()).ToArray();
        var (oldCustomer, removed, paid, lostCustomer, lostPrice, lostDraft, lostInvoice, lostAccepted) = (ids[0], ids[1], ids[2], ids[3], ids[4], ids[5], ids[6], ids[7]);
        bench.Server.Put(Kinds.Customer, oldCustomer, Samples.Customer("Old", oldCustomer));
        bench.Server.Put(Kinds.Customer, removed, Samples.Customer("Removed on purpose", removed));
        bench.Server.Put(Kinds.Document, paid, Samples.Issued("invoice", "INV-0001") with { Id = paid });
        await bench.SyncAsync();
        var backup = bench.Server.Counter;
        var paidBody = bench.Shown<DocumentOut>(Kinds.Document, paid)!;

        bench.Server.Put(Kinds.Document, paid, paidBody with { State = "paid", Version = 2 });
        bench.Server.Put(Kinds.Customer, lostCustomer, Samples.Customer("New", lostCustomer));
        bench.Server.Put(Kinds.Price, lostPrice, Samples.Price());
        bench.Server.Put(Kinds.Document, lostDraft, Samples.Quote(lostDraft) with { CustomerId = lostCustomer, Lines = [Samples.Line()] });
        bench.Server.Put(Kinds.Document, lostInvoice, Samples.Issued("invoice", "INV-0002") with { Id = lostInvoice });
        bench.Server.Put(Kinds.Document, lostAccepted, Samples.Issued("quote", "Q-0009", "accepted") with { Id = lostAccepted });
        await bench.SyncAsync();
        bench.Edits.Save(bench.Shown<CustomerOut>(Kinds.Customer, lostCustomer)! with { Phone = "0113" }); // not sent yet

        // The backup: the mark and everything after it is gone, and the removal after the backup was repeated.
        bench.Server.Restore(backup);
        bench.Server.Put(Kinds.Document, paid, paidBody);
        bench.Server.Remove(removed);
        await bench.SyncAsync();

        var writes = bench.Server.Writes.Select(w => w.Path).ToList();
        Assert.IsNotNull(bench.Server.Find(lostCustomer));
        Assert.AreEqual("0113", bench.Server.Find(lostCustomer)!["phone"]!.GetValue<string>());
        Assert.IsNotNull(bench.Server.Find(lostPrice));
        Assert.IsNotNull(bench.Server.Find(lostDraft));
        Assert.IsLessThan(writes.IndexOf($"/documents/{lostDraft}"), writes.IndexOf($"/customers/{lostCustomer}"));
        CollectionAssert.AreEquivalent(
            new[] { "INV-0002", "Q-0009" },
            bench.Server.Writes.Where(w => w.Path == "/restore/documents").Select(w => Json.Read<LostDocument>(w.Body).Number).ToList());
        var marks = bench.Server.Writes.Where(w => w.Path == "/restore/marks").Select(w => Json.Read<LostMark>(w.Body)).ToList();
        Assert.AreEqual(new LostMark(paid, "paid"), marks.Single()); // the mark of Q-0009 waits until the document is back
        Assert.AreEqual((Asks.LostMark, lostAccepted), (bench.Entries.Single().Ask, bench.Entries.Single().Id));
        Assert.IsFalse(writes.Any(p => p.Contains(removed.ToString(), StringComparison.Ordinal)));
        Assert.IsNull(bench.Row(Kinds.Customer, removed));
        Assert.AreEqual(new LastNumbers(9, 2, 0), bench.Parts.Store.Read(w => w.Kept<LastNumbers>(Names.LastNumbers)));

        // The owner took it back: now its mark goes too.
        bench.Server.Put(Kinds.Document, lostAccepted, Samples.Issued("quote", "Q-0009") with { Id = lostAccepted });
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Entries);
        Assert.AreEqual(2, bench.Server.Writes.Count(w => w.Path == "/restore/marks"));
    }

    [TestMethod]
    public async Task ALostDraftKeepsThePriceThatTheOwnerSaw()
    {
        using var bench = new Bench();
        var (item, draft) = (Guid.NewGuid(), Guid.NewGuid());
        bench.Server.Put(Kinds.Price, item, Samples.Price(price: 5000));
        await bench.SyncAsync();
        var backup = bench.Server.Counter;
        var line = Samples.Line() with { PriceFrom = PriceFrom.List, Price = 8950, ItemId = item };
        bench.Server.Put(Kinds.Document, draft, Totals.Recount(Samples.Quote(draft) with { Lines = [line] }));
        await bench.SyncAsync();
        bench.Server.Restore(backup);
        await bench.SyncAsync();
        var sent = Json.Read<DocumentIn>(bench.Server.Writes.Single().Body).Lines.Single();
        Assert.AreEqual(("typed", (long?)8950), (sent.PriceFrom, sent.Price));
    }

    [TestMethod]
    public async Task NothingIsSentBeforeTheCopyIsClaimed()
    {
        using var bench = new Bench();
        bench.Edits.Save(Samples.Customer(version: 0));
        bench.Parts.Store.Write(w => w.Keep(Names.ClaimedBy, "an earlier sign-in"));
        await bench.SyncAsync();
        Assert.IsEmpty(bench.Server.Requests);
    }

    [TestMethod]
    public async Task TheAppLooksOftenOnlyWhileSomethingIsBeingMade()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        Assert.IsNull(bench.Parts.Engine.NextPause());
        var id = Guid.NewGuid();
        bench.Server.Put(Kinds.Document, id, Samples.Issued("quote", "Q-0001") with { Id = id, PdfId = null });
        await bench.SyncAsync();
        Assert.AreEqual(TimeSpan.FromSeconds(5), bench.Parts.Engine.NextPause());
        bench.Server.Put(Kinds.Document, id, Samples.Issued("quote", "Q-0001") with { Id = id, Version = 2 });
        await bench.SyncAsync();
        Assert.IsNull(bench.Parts.Engine.NextPause());
        bench.Server.IsDown = true;
        await bench.SyncAsync();
        Assert.AreEqual(TimeSpan.FromSeconds(5), bench.Parts.Engine.NextPause());
    }

    [TestMethod]
    public void ADamagedCopyIsPutAsideAndNotDeleted()
    {
        using var bench = new Bench();
        bench.Parts.Dispose();
        var path = Path.Combine(bench.Folder, "copy.db");
        File.WriteAllBytes(path, [.. Enumerable.Repeat((byte)7, 8192)]);
        File.Delete(path + "-wal");
        bench.Restart();
        Assert.IsTrue(bench.Parts.CopyWasDamaged);
        Assert.HasCount(1, Directory.GetFiles(bench.Folder, "copy.db.damaged-*").Where(f => !f.EndsWith("-wal", StringComparison.Ordinal) && !f.EndsWith("-shm", StringComparison.Ordinal)));
    }

    [TestMethod]
    public void AnEditAndItsEntryAreWrittenTogetherOrNotAtAll()
    {
        using var bench = new Bench();
        var customer = Samples.Customer(version: 0);
        Assert.ThrowsExactly<InvalidOperationException>(() => bench.Parts.Store.Write(w =>
        {
            Edits.Put(w, Kinds.Customer, customer.Id, Json.Write(customer));
            throw new InvalidOperationException("power cut");
        }));
        bench.Restart();
        Assert.IsEmpty(bench.Entries);
        Assert.IsNull(bench.Row(Kinds.Customer, customer.Id));
    }
}
