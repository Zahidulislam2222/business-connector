using BusinessConnector.Core.Data;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Sync;

/// <summary>What a form was opened on. After a restore the same version number can mean another content, so the
/// generation of the server and the content are remembered as well.</summary>
public sealed record OpenedOn(long Generation, string Shown)
{
    public static OpenedOn? Now(Store.Work w, string kind, Guid id) =>
        w.Find(kind, id)?.Shown is { } shown ? new(w.KeptNumber(Names.Generation) ?? 0, shown) : null;
}

/// <summary>Every change the owner makes: written to the local copy and to the outbox in one transaction.</summary>
public sealed class Edits(Store store, ServerClock clock)
{
    private static readonly string[] Decisions = ["changed_elsewhere", "removed_elsewhere", "already_issued"];

    // Records

    public void Save(CustomerOut value, OpenedOn? opened = null) => store.Write(w => Put(w, Kinds.Customer, value.Id, Json.Write(value), opened: opened));

    public void Save(TaxRateOut value, OpenedOn? opened = null) => store.Write(w => Put(w, Kinds.TaxRate, value.Id, Json.Write(value), opened: opened));

    public void Save(PriceOut value, OpenedOn? opened = null) => store.Write(w => Put(w, Kinds.Price, value.Id, Json.Write(value), opened: opened));

    public void Save(ProfileOut value, OpenedOn? opened = null) => store.Write(w => Put(w, Kinds.Profile, value.Id, Json.Write(value), opened: opened));

    /// <summary>A draft is saved while it is typed. It is sent when it is complete enough and nobody types.</summary>
    public void Save(DocumentOut value, bool finished, TimeSpan rest, OpenedOn? opened = null) => store.Write(w => Put(
        w, Kinds.Document, value.Id, Json.Write(Totals.Recount(value)), finished, rest > TimeSpan.Zero ? clock.Local + rest : default, opened));

    /// <summary>The draft was left: it does not have to wait any more.</summary>
    public void Release(string kind, Guid id) => store.Write(w =>
    {
        foreach (var entry in w.Entries(kind, id).Where(e => e is { State: EntryStates.Waiting, Tries: 0 } && e.NotBefore > clock.Local))
        {
            w.Change(entry with { NotBefore = default });
        }
    });

    public void Remove(string kind, Guid id) => store.Write(w =>
    {
        if (w.Find(kind, id) is not { } row)
        {
            return;
        }
        var entries = w.Entries(kind, id);
        foreach (var entry in entries.Where(e => e.Tries == 0))
        {
            w.Done(entry.Number); // what was never sent does not have to be sent any more
        }
        if (row.Body is null && entries.All(e => e.Tries == 0))
        {
            w.Drop(kind, id);
            return;
        }
        w.Put(row with { Hidden = true });
        w.Add(new Entry { Kind = kind, Id = id, Ask = Asks.Remove });
    });

    // Notes

    public Guid AddNote(string text, Guid? customer, bool wantsDraft)
    {
        var id = Guid.NewGuid();
        var at = clock.Now;
        var wanted = new CaptureIn(text, at, null, [], customer, wantsDraft);
        var shown = new CaptureOut(id, 0, "uploading", text, at, null, [], [], customer, "", "", null);
        store.Write(w =>
        {
            w.Put(new Row(Kinds.Capture, id, null, null, Json.Write(shown), false));
            w.Add(new Entry { Kind = Kinds.Capture, Id = id, Ask = Asks.Put, Body = Json.Write(wanted) });
        });
        return id;
    }

    public void TryNoteAgain(Guid id) => ChangeNote(id, Asks.Again, n => n with { State = "working", Problem = "" });

    public void StopNote(Guid id) => ChangeNote(id, Asks.Stop, n => n with { State = "kept" });

    // Documents

    public void Mark(Guid id, string mark) => store.Write(w =>
    {
        if (w.Find(Kinds.Document, id) is not { Shown: { } text } row)
        {
            return;
        }
        var shown = Json.Read<DocumentOut>(text) with { State = Can.After(mark), Expired = false };
        w.Put(row with { Mine = Json.Write(shown) });
        w.Add(new Entry { Kind = Kinds.Document, Id = id, Ask = Asks.Mark, Body = Json.Write(new MarkIn(Guid.NewGuid(), mark)) });
    });

    /// <summary>An invoice draft from an accepted quote. The server makes the lines, so it can be edited once it answered.</summary>
    public Guid MakeInvoice(DocumentOut quote)
    {
        var id = Guid.NewGuid();
        store.Write(w =>
        {
            var own = w.Profile();
            var shown = Copy(quote, id) with
            {
                Kind = DocumentKinds.Invoice, FromQuoteId = quote.Id, Notes = "", Days = own?.InvoiceDueDays ?? quote.Days, SupplyOn = null,
            };
            w.Put(new Row(Kinds.Document, id, null, null, Json.Write(shown), false));
            w.Add(new Entry { Kind = Kinds.Document, Id = id, Ask = Asks.Invoice, Target = quote.Id, Body = Json.Write(new NewId(id)) });
        });
        return id;
    }

    public Guid MakeCreditNote(DocumentOut invoice, string reason)
    {
        var id = Guid.NewGuid();
        store.Write(w =>
        {
            var shown = Copy(invoice, id) with
            {
                Kind = DocumentKinds.CreditNote, CorrectsId = invoice.Id, CorrectsNumber = invoice.Number, Reason = reason, Notes = "", Days = 0,
            };
            w.Put(new Row(Kinds.Document, id, null, null, Json.Write(shown), false));
            w.Add(new Entry { Kind = Kinds.Document, Id = id, Ask = Asks.Credit, Target = invoice.Id, Body = Json.Write(new CreditIn(id, reason)) });
        });
        return id;
    }

    public void SayWrong(Guid id) => store.Write(w => w.Add(new Entry { Kind = Kinds.Document, Id = id, Ask = Asks.Wrong }));

    public void AskPdfAgain(Guid id) => store.Write(w => w.Add(new Entry { Kind = Kinds.Document, Id = id, Ask = Asks.Pdf }));

    // Messages

    public Guid WriteMessage(Guid document, string purpose, bool byAi, string tone)
    {
        var id = Guid.NewGuid();
        store.Write(w =>
        {
            var shown = new MessageOut(id, 0, document, purpose, "writing", "", byAi ? "ai" : "template");
            w.Put(new Row(Kinds.Message, id, null, null, Json.Write(shown), false));
            w.Add(new Entry { Kind = Kinds.Message, Id = id, Ask = Asks.Write, Target = document, Body = Json.Write(new MessageIn(id, purpose, byAi, tone)) });
        });
        return id;
    }

    public void SayShared(Guid message) => store.Write(w =>
    {
        if (w.Find(Kinds.Message, message) is { Shown: { } text } row)
        {
            w.Put(row with { Mine = Json.Write(Json.Read<MessageOut>(text) with { State = "shared" }) });
            w.Add(new Entry { Kind = Kinds.Message, Id = message, Ask = Asks.Shared });
        }
    });

    public void SwitchAi(bool on) => store.Write(w =>
    {
        if (w.All(Kinds.Profile).FirstOrDefault() is { Shown: { } text } row)
        {
            var now = Json.Read<ProfileOut>(text);
            w.Put(row with { Mine = Json.Write(now with { AiOn = on, AiAgreed = now.AiAgreed || on }) });
            w.Add(new Entry { Kind = Kinds.Profile, Id = row.Id, Ask = Asks.Ai, Body = Json.Write(new Switch(on)) });
        }
    });

    // What needs the owner

    /// <summary>The owner's version wins: it is sent again, made on the version that the server has now.</summary>
    public void KeepMine(long number) => store.Write(w =>
    {
        if (w.Entry(number) is not { } entry || w.Find(entry.Kind, entry.Id) is not { } row)
        {
            return;
        }
        if (entry.Problem is "removed_elsewhere" or "not_found")
        {
            SaveAsNew(w, entry, row);
            return;
        }
        var theirs = Contents.EditableOf(entry.Kind, row.Body);
        w.Put(row with { Mine = row.Mine is { } mine ? Contents.WithApproved(entry.Kind, mine, theirs) : null });
        w.Change(Ready(entry with { Body = Contents.WithApproved(entry.Kind, entry.Body, theirs), Base = Contents.VersionOf(row.Body), Before = theirs, Tries = 0 }));
    });

    /// <summary>The server's version wins, or the change is dropped after a question.</summary>
    public void Discard(long number) => store.Write(w =>
    {
        if (w.Entry(number) is not { } entry)
        {
            return;
        }
        w.Done(entry.Number);
        // Later changes of the same record were made on top of this one.
        foreach (var later in w.Entries(entry.Kind, entry.Id).Where(e => e.Number > number && e.Tries == 0))
        {
            w.Done(later.Number);
        }
        if (w.Find(entry.Kind, entry.Id) is { } row && w.Entries(entry.Kind, entry.Id).Count == 0)
        {
            if (row.Body is null || entry.Problem is "removed_elsewhere")
            {
                w.Drop(entry.Kind, entry.Id);
            }
            else
            {
                w.Put(row with { Mine = null, Hidden = false });
            }
        }
    });

    public void TryAgain(long number) => store.Write(w =>
    {
        if (w.Entry(number) is { } entry)
        {
            w.Change(Ready(entry));
        }
    });

    /// <summary>The owner drops the protected details that the server lost.</summary>
    public void DropLostDetails() => store.Write(w => w.Keep(Names.LostDetails, null));

    /// <summary>Waits for its turn again, or for the owner when a line is not finished.</summary>
    internal static Entry Ready(Entry entry) => entry.Ask != Asks.Put || Contents.IsFinished(entry.Kind, entry.Body)
        ? entry with { State = EntryStates.Waiting, Problem = "", Words = "", NotBefore = default }
        : entry with { State = EntryStates.Unfinished, Problem = "unfinished", Words = Words.OfProblem("unfinished", ""), NotBefore = default };

    /// <summary>Whether two versions met and the owner has to choose between them.</summary>
    internal static bool IsDecision(string problem) => Decisions.Contains(problem);

    /// <summary>Whether the owner can choose "Keep mine" for this entry.</summary>
    public static bool CanKeep(Entry entry) => entry.Ask == Asks.Put && entry.Problem switch
    {
        "changed_elsewhere" => true,
        "removed_elsewhere" or "not_found" => entry.Kind is Kinds.Customer or Kinds.Price or Kinds.TaxRate or Kinds.Document,
        _ => false,
    };

    // The one way into the outbox for an edit

    internal static void Put(Store.Work w, string kind, Guid id, string shown, bool finished = true, DateTimeOffset notBefore = default, OpenedOn? opened = null)
    {
        var row = w.Find(kind, id) ?? new Row(kind, id, null, null, null, false);
        var isOtherCopy = false;
        if (opened is not null && opened.Generation != (w.KeptNumber(Names.Generation) ?? 0) && row.Body is not null)
        {
            // The server was restored while the form was open. Its version number says nothing any more, its content does.
            isOtherCopy = Contents.EditableOf(kind, opened.Shown) != Contents.EditableOf(kind, row.Shown);
            shown = isOtherCopy ? shown : Contents.WithVersion(shown, Contents.VersionOf(row.Shown));
        }
        var entries = w.Entries(kind, id);
        var last = entries.LastOrDefault();
        var (body, sent) = (Contents.EditableOf(kind, shown)!, Contents.BodyOf(kind, shown));
        var state = finished ? EntryStates.Waiting : EntryStates.Unfinished;
        var (problem, words) = finished ? ("", "") : ("unfinished", Words.OfProblem("unfinished", ""));

        // Only an entry whose fate is clear can take a new body. One that was sent without an answer may have
        // arrived, so the newer edit goes behind it and is then made on the version that comes back.
        if (last is { Ask: Asks.Put, Tries: 0 } && !(isOtherCopy && last.State == EntryStates.Waiting))
        {
            if (entries.Count == 1 && row.Body is not null && last.Problem.Length == 0 && body == Contents.EditableOf(kind, row.Body))
            {
                w.Done(last.Number);
                w.Put(row with { Mine = null });
                return;
            }
            w.Change(Decisions.Contains(last.Problem)
                ? last with { Body = sent } // the owner still has to choose between two versions
                : last with { Body = sent, State = state, Problem = problem, Words = words, NotBefore = notBefore });
        }
        else
        {
            if (entries.Count == 0 && row.Body is not null && body == Contents.EditableOf(kind, row.Body))
            {
                return; // nothing changed
            }
            if (isOtherCopy)
            {
                (state, problem, words) = (EntryStates.Parked, "changed_elsewhere", Words.OfProblem("changed_elsewhere", ""));
                shown = Contents.WithVersion(shown, 0); // no number of the old copy may pass for one of the new
            }
            // The change was made on the version that was on the screen, which can be older than the one that a sync
            // brought meanwhile. The server then says so, and the owner sees both.
            var (seen, there) = (Contents.VersionOf(shown), Contents.VersionOf(row.Body));
            if (w.Own(id) is { } own && own.To == there && seen >= own.From && seen < there)
            {
                seen = there; // typed in the moment between the answer and the screen that shows it
            }
            w.Add(new Entry
            {
                Kind = kind, Id = id, Ask = Asks.Put, Body = sent, Base = seen,
                Before = seen == Contents.VersionOf(row.Body) ? Contents.EditableOf(kind, row.Body) : null,
                State = state, Problem = problem, Words = words, NotBefore = notBefore,
            });
        }
        w.Put(row with { Mine = shown });
    }

    private void ChangeNote(Guid id, string ask, Func<CaptureOut, CaptureOut> change) => store.Write(w =>
    {
        if (w.Find(Kinds.Capture, id) is { Shown: { } text } row)
        {
            w.Put(row with { Mine = Json.Write(change(Json.Read<CaptureOut>(text))) });
            w.Add(new Entry { Kind = Kinds.Capture, Id = id, Ask = ask });
        }
    });

    private static DocumentOut Copy(DocumentOut source, Guid id) => source with
    {
        Id = id, Version = 0, State = States.Draft, Expired = false, MadeBy = "owner", Number = null, IssuedOn = null, DueOn = null,
        FromQuoteId = null, CorrectsId = null, CorrectsNumber = null, CaptureId = null, Heard = null, Suggestion = null, Fingerprint = "",
        Missing = [], PdfId = null, ChasedOn = null, Recovered = false,
        Lines = [.. source.Lines.Select(l => l with { Id = Guid.NewGuid(), NewerPrice = null })],
    };

    /// <summary>A removed id never comes back, so the owner's version gets a new one, and what points to it follows.</summary>
    private static void SaveAsNew(Store.Work w, Entry entry, Row row)
    {
        var id = Guid.NewGuid();
        var shown = (row.Mine ?? row.Body)!.Replace(entry.Id.ToString("D"), id.ToString("D"), StringComparison.Ordinal);
        if (entry.Kind == Kinds.Document)
        {
            var draft = Json.Read<DocumentOut>(shown);
            draft = KeptPrices.Of(draft, null, item => w.Find(Kinds.Price, item) is { Body: { } there, Shown: { } own } && Json.Read<PriceOut>(there) is var price
                && Json.Read<PriceOut>(own).Price == price.Price ? price.Price : null);
            shown = Json.Write(draft with { CaptureId = null, Lines = [.. draft.Lines.Select(l => l with { Id = Guid.NewGuid() })] });
        }
        var all = System.Text.Json.Nodes.JsonNode.Parse(shown)!.AsObject();
        all["version"] = 0;
        shown = all.ToJsonString(Json.Options);
        foreach (var later in w.Entries(entry.Kind, entry.Id).Where(e => e.Number != entry.Number))
        {
            w.Done(later.Number);
        }
        w.Drop(entry.Kind, entry.Id);
        w.Put(new Row(entry.Kind, id, null, null, shown, false));
        // It keeps its place in the queue, so it still goes before what points to it.
        w.Change(Ready(new Entry { Number = entry.Number, Kind = entry.Kind, Id = id, Ask = Asks.Put, Body = Contents.BodyOf(entry.Kind, shown) }));
        foreach (var other in w.Entries().Where(e => e.Body.Contains(entry.Id.ToString("D"), StringComparison.Ordinal)))
        {
            w.Change(other with { Body = other.Body.Replace(entry.Id.ToString("D"), id.ToString("D"), StringComparison.Ordinal) });
            if (w.Find(other.Kind, other.Id) is { Mine: { } mine } pointing)
            {
                w.Put(pointing with { Mine = mine.Replace(entry.Id.ToString("D"), id.ToString("D"), StringComparison.Ordinal) });
            }
        }
    }
}
