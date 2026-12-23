using System.Globalization;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Sync;

/// <summary>The moment when a newly loaded copy takes the place of the old one. After a restore of a backup this PC
/// may hold what the server lost, or a newer state of what it still has. Both are sent back, and the owner decides about
/// issued documents, about what somebody changed since, and about the protected business details.</summary>
public static class Restoring
{
    public static void TakeOver(Store.Work w, long generation, long? restoredCounter)
    {
        var old = w.All();
        var fresh = w.Fresh().ToDictionary(r => (r.Kind, r.Id));
        var waiting = w.Entries();
        var back = new Comparison(old, fresh, waiting, restoredCounter ?? 0);
        if (restoredCounter is not null && w.KeptNumber(Names.Generation) is { } before && before != generation)
        {
            RememberLastNumbers(w, old);
            back.Compare();
            if (back.Details is { } details)
            {
                w.Keep(Names.LostDetails, Json.Write(details));
            }
        }

        // What others point to goes first: rates and customers, then prices, notes, and the documents in the order they had.
        List<Entry> entries = [.. back.Entries.Concat(waiting.Where(e => !back.Replaced.Contains(e.Number))).OrderBy(Rank)];
        w.DropAll();
        w.ForgetOwn(); // after a restore the same number can mean another version
        foreach (var row in fresh.Values)
        {
            w.Put(row);
        }
        foreach (var row in old)
        {
            var key = (row.Kind, row.Id);
            var mine = back.Mine.GetValueOrDefault(key) ?? row.Mine;
            if ((mine is not null || row.Hidden) && entries.Any(e => e.Kind == row.Kind && e.Id == row.Id))
            {
                w.Put(fresh.GetValueOrDefault(key, row with { Body = null, Change = null }) with { Mine = mine, Hidden = row.Hidden });
            }
        }
        w.DropAllEntries();
        foreach (var entry in entries)
        {
            w.Add(entry);
        }
        w.DropAllFresh();
        w.Keep(Names.Cursor, w.KeptNumber(Names.FreshCursor) ?? 0);
        w.Keep(Names.Generation, generation);
        w.Keep(Names.FreshCursor, null);
        w.Keep(Names.FreshGeneration, null);
    }

    private static int Rank(Entry entry) => entry.Ask != Asks.Put ? 4 : entry.Kind switch
    {
        Kinds.TaxRate => 0,
        Kinds.Customer => 1,
        Kinds.Price => 2,
        Kinds.Capture => 3,
        _ => 4,
    };

    /// <summary>The old copy beside the new one. Only what this PC got after the backup can be lost or older on the
    /// server. What is older and missing was removed on purpose.</summary>
    private sealed class Comparison(IReadOnlyList<Row> old, Dictionary<(string Kind, Guid Id), Row> fresh, IReadOnlyList<Entry> waiting, long restoredCounter)
    {
        public List<Entry> Entries { get; } = [];
        public HashSet<long> Replaced { get; } = [];
        public Dictionary<(string Kind, Guid Id), string> Mine { get; } = [];
        public LostDetails? Details { get; private set; }

        public void Compare()
        {
            List<(Row Row, DocumentOut Held)> issued = [];
            foreach (var row in old.Where(r => !r.Hidden && r.Shown is not null && !(r.Change <= restoredCounter)))
            {
                switch (row.Kind)
                {
                    case Kinds.Customer or Kinds.TaxRate or Kinds.Price when IsOrWasThere(row):
                        Edit(row, row.Shown!, row.Body);
                        break;
                    case Kinds.Profile when row.Body is not null && fresh.ContainsKey((row.Kind, row.Id)):
                        Profile(row);
                        break;
                    case Kinds.Capture when row.Body is not null && !fresh.ContainsKey((row.Kind, row.Id)):
                        Note(row);
                        break;
                    case Kinds.Document when Json.Read<DocumentOut>(row.Body ?? row.Shown!) is { State: not States.Draft } held:
                        issued.Add((row, held));
                        break;
                    case Kinds.Document when IsOrWasThere(row):
                        Draft(row);
                        break;
                }
            }
            // A quote before the invoice that was made from it, and an invoice before the credit note that corrects it.
            foreach (var (row, held) in issued.OrderBy(i => i.Held.Kind switch { DocumentKinds.Quote => 0, DocumentKinds.Invoice => 1, _ => 2 }).ThenBy(i => i.Held.IssuedOn))
            {
                Issued(row, held);
            }
        }

        private Row? There(Row row) => fresh.GetValueOrDefault((row.Kind, row.Id));

        private List<Entry> Waiting(Row row) => [.. waiting.Where(e => e.Kind == row.Kind && e.Id == row.Id)];

        private bool IsNewer(Row there) => there.Change > restoredCounter;

        // What was never confirmed here is not lost: its own entry makes it. What another device removed is a matter only
        // when the server has it again and the owner's edit still waits.
        private bool IsOrWasThere(Row row) =>
            row.Body is not null || (row.Change is not null && There(row) is not null && Waiting(row).Any(e => e.Ask == Asks.Put));

        /// <param name="shown">What the owner sees here, with changes that still wait.</param>
        /// <param name="held">What the server had confirmed to this PC.</param>
        private void Edit(Row row, string shown, string? held)
        {
            var there = There(row);
            var puts = Waiting(row).Where(e => e.Ask == Asks.Put).ToList();
            var last = puts.LastOrDefault();
            var now = Contents.EditableOf(row.Kind, there?.Body);
            shown = Contents.WithApproved(row.Kind, shown, there?.Body);
            var body = Contents.EditableOf(row.Kind, shown)!;
            Replaced.UnionWith(puts.Select(e => e.Number));
            if (body == now)
            {
                return;
            }
            var entry = (last ?? new Entry { Kind = row.Kind, Id = row.Id, Ask = Asks.Put }) with { Body = Contents.BodyOf(row.Kind, shown), Base = Contents.VersionOf(there?.Body), Before = now, Tries = 0 };
            var isDecided = there is null || (!Edits.IsDecision(last?.Problem ?? "")
                && (!IsNewer(there) || now == Contents.WithApprovedOrNull(row.Kind, Contents.EditableOf(row.Kind, held), there.Body)));
            if (!isDecided)
            {
                // Somebody changed it since. Neither version may disappear without a word.
                entry = entry with { State = EntryStates.Parked, Problem = "changed_elsewhere", Words = Words.OfProblem("changed_elsewhere", ""), NotBefore = default };
            }
            Entries.Add(entry);
            Mine[(row.Kind, row.Id)] = isDecided && there is not null ? Contents.WithVersion(shown, Contents.VersionOf(there.Body)) : shown;
        }

        private void Profile(Row row)
        {
            var (held, there) = (Json.Read<ProfileOut>(row.Body!), Json.Read<ProfileOut>(There(row)!.Body!));
            var details = new LostDetails(held.LegalName, held.TaxNumber, held.PaymentWords);
            if (details != new LostDetails(there.LegalName, there.TaxNumber, there.PaymentWords))
            {
                Details = details; // shown to the owner, and never sent without the approval
            }
            Edit(row, row.Shown!, row.Body);
            if (held.AiOn != there.AiOn && !IsNewer(There(row)!) && !Waiting(row).Any(e => e.Ask == Asks.Ai))
            {
                Entries.Add(new Entry { Kind = row.Kind, Id = row.Id, Ask = Asks.Ai, Body = Json.Write(new Switch(held.AiOn)) });
            }
            Mine.TryAdd((row.Kind, row.Id), Contents.WithApproved(row.Kind, row.Shown!, There(row)!.Body));
        }

        private void Note(Row row)
        {
            var note = Json.Read<CaptureOut>(row.Shown!);
            if (note.Text.Length > 0)
            {
                Replaced.UnionWith(Waiting(row).Select(e => e.Number));
                // Its draft comes back from this PC as well, so the server does not have to make another one.
                Entries.Add(new Entry
                {
                    Kind = row.Kind, Id = row.Id, Ask = Asks.Put,
                    Body = Json.Write(new CaptureIn(note.Text, note.RecordedAt, note.VoiceId, note.PhotoIds, note.CustomerId, note.DocumentId is null)),
                });
                Mine[(row.Kind, row.Id)] = row.Shown!;
            }
        }

        private void Draft(Row row)
        {
            var there = There(row)?.Body is { } body ? Json.Read<DocumentOut>(body) : null;
            var draft = Json.Read<DocumentOut>(row.Shown!);
            if (there is not null && (there.State != States.Draft || there.Kind == DocumentKinds.CreditNote))
            {
                return; // it was issued since, or it is a copy of its invoice that nobody edits
            }
            if (draft.Kind == DocumentKinds.CreditNote)
            {
                Replaced.UnionWith(Waiting(row).Select(e => e.Number));
                Entries.Add(new Entry { Kind = row.Kind, Id = row.Id, Ask = Asks.Credit, Target = draft.CorrectsId, Body = Json.Write(new CreditIn(row.Id, draft.Reason)) });
                Mine[(row.Kind, row.Id)] = row.Shown!;
                return;
            }
            Edit(row, Kept(row.Shown!, there), row.Body is null ? null : Kept(row.Body, there));
        }

        private string Kept(string draft, DocumentOut? there) => Json.Write(KeptPrices.Of(Json.Read<DocumentOut>(draft), there, ListPrice));

        /// <summary>The list price after everything was sent back. Null when the server would not know the item.</summary>
        private long? ListPrice(Guid item) =>
            fresh.GetValueOrDefault((Kinds.Price, item))?.Body is { } there ? Json.Read<PriceOut>(there).Price
                : old.FirstOrDefault(r => r.Kind == Kinds.Price && r.Id == item && !r.Hidden && r.Body is not null && !(r.Change <= restoredCounter)) is { } lost
                    ? Json.Read<PriceOut>(lost.Shown!).Price : null;

        private void Issued(Row row, DocumentOut held)
        {
            var there = There(row)?.Body is { } body ? Json.Read<DocumentOut>(body) : null;
            var shown = Json.Read<DocumentOut>(row.Shown!) is { State: not States.Draft } own ? own : held;
            if (there is { State: not States.Draft })
            {
                // The server has the document but not the mark that it had confirmed to this PC.
                if (there.State == States.Issued && row.Body is not null && MarkOf(held) is { } lost)
                {
                    Entries.Add(LostMark(row.Id, lost));
                }
                // Or the backup still has a mark that the owner had taken back or changed since.
                if (!IsNewer(There(row)!) && row.Body is not null && MarkOf(shown) == MarkOf(held))
                {
                    var changed = (there.State, held.State) switch
                    {
                        (States.Accepted or States.Declined or States.Paid, States.Issued) => Can.Undo,
                        (States.Accepted, States.Declined) or (States.Declined, States.Accepted or States.Invoiced) => MarkOf(held),
                        _ => null,
                    };
                    if (changed is not null)
                    {
                        Entries.Add(LostMark(row.Id, changed));
                    }
                }
                return;
            }
            if (Waiting(row).Any(e => e.Ask == Asks.LostDocument) || ToLost(shown) is not { } claimed)
            {
                return;
            }
            Replaced.UnionWith(Waiting(row).Where(e => e.Ask != Asks.Put).Select(e => e.Number));
            Entries.Add(new Entry { Kind = row.Kind, Id = row.Id, Ask = Asks.LostDocument, Body = Json.Write(claimed) });
            if (MarkOf(shown) is { } mark)
            {
                Entries.Add(LostMark(row.Id, mark)); // goes when the owner has taken the document back
            }
            Mine[(row.Kind, row.Id)] = Json.Write(shown);
        }
    }

    private static Entry LostMark(Guid id, string mark) => new()
    {
        Kind = Kinds.Document, Id = id, Ask = Asks.LostMark, Body = Json.Write(new LostMark(id, mark)),
    };

    private static string? MarkOf(DocumentOut document) => (document.Kind, document.State) switch
    {
        (DocumentKinds.Quote, States.Accepted or States.Invoiced) => States.Accepted,
        (DocumentKinds.Quote, States.Declined) => States.Declined,
        (DocumentKinds.Invoice, States.Paid) => States.Paid,
        _ => null,
    };

    internal static LostDocument? ToLost(DocumentOut d)
    {
        if (d.Number is not { } number || d.IssuedOn is not { } issuedOn || d.Customer is null || d.Lines.Any(l => l.Price is null))
        {
            return null;
        }
        return new LostDocument(
            d.Id, d.Kind, number, issuedOn, d.DueOn, d.SupplyOn, d.About, d.Notes, d.Days, d.Reason, d.CorrectsNumber, d.Currency,
            d.PricesIncludeTax, d.Customer, d.Business,
            [.. d.Lines.Select(l => new LostLine(l.Name, l.Unit, l.Quantity, l.Price!.Value, l.TaxName, l.TaxPercent))],
            [d.Net, d.Tax, d.Total], d.Kind == DocumentKinds.Invoice ? d.FromQuoteId : null);
    }

    /// <summary>The highest numbers this PC has seen, as a help for "confirm your last numbers".</summary>
    private static void RememberLastNumbers(Store.Work w, IReadOnlyList<Row> old)
    {
        var known = w.Kept<LastNumbers>(Names.LastNumbers) ?? new LastNumbers(0, 0, 0);
        foreach (var body in old.Where(r => r.Kind == Kinds.Document).Select(r => r.Body).OfType<string>())
        {
            var document = Json.Read<DocumentOut>(body);
            var digits = document.Number is { } number ? number[(number.LastIndexOf('-') + 1)..] : "";
            if (!long.TryParse(digits, NumberStyles.None, CultureInfo.InvariantCulture, out var last))
            {
                continue;
            }
            known = document.Kind switch
            {
                DocumentKinds.Quote => known with { Quote = Math.Max(known.Quote, last) },
                DocumentKinds.Invoice => known with { Invoice = Math.Max(known.Invoice, last) },
                _ => known with { CreditNote = Math.Max(known.CreditNote, last) },
            };
        }
        w.Keep(Names.LastNumbers, Json.Write(known));
    }
}
