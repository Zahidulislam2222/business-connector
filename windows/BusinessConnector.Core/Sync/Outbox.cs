using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Sync;

/// <summary>Sends the waiting changes in order. Each one ends as saved, for later, or parked for the owner.</summary>
public sealed partial class Outbox(Store store, Api api, ServerClock clock, AppSettings settings)
{
    private static readonly Dictionary<string, string> Paths = new()
    {
        [Kinds.Customer] = "customers", [Kinds.TaxRate] = "tax-rates", [Kinds.Price] = "prices", [Kinds.Capture] = "captures",
        [Kinds.Document] = "documents", [Kinds.Message] = "messages",
    };

    [GeneratedRegex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")]
    private static partial Regex Ids();

    /// <summary>Sends all that can be sent now. Returns how many were saved.</summary>
    public async Task<int> SendAsync(CancellationToken stop)
    {
        for (var saved = 0; ; saved++)
        {
            Entry? next;
            while ((next = Take()) is not null)
            {
                if (await SendOneAsync(next, stop).ConfigureAwait(false))
                {
                    break;
                }
            }
            if (next is null)
            {
                return saved;
            }
        }
    }

    /// <summary>Chooses the next entry and marks it as sent in one step. An edit made at the same moment is then either in
    /// the body that goes out, or in an entry of its own behind it. The mark also tells after a crash that it may have arrived.</summary>
    private Entry? Take()
    {
        if (store.Read(Next) is null)
        {
            return null;
        }
        return store.Write(w =>
        {
            var next = Next(w);
            if (next is not null)
            {
                w.Change(next with { Tries = next.Tries + 1 });
            }
            return next;
        });
    }

    /// <summary>The first entry that can go. One that is stuck holds back only what depends on it: later changes of
    /// the same record, commands about it, and records that point to it while the server does not have it.</summary>
    internal Entry? Next(Store.Work w)
    {
        HashSet<Guid> stuck = [], unknown = [];
        foreach (var entry in w.Entries())
        {
            var waitsForOther = stuck.Contains(entry.Id) || (entry.Target is { } target && stuck.Contains(target))
                || Ids().Matches(entry.Body).Any(m => unknown.Contains(Guid.Parse(m.Value)))
                || (entry.Ask == Asks.LostMark && !IsIssuedThere(w, entry.Id)); // the document itself comes back first
            if (!waitsForOther && entry.State == EntryStates.Waiting && entry.IsDue(clock.Local, settings.LongestPause))
            {
                return entry;
            }
            stuck.Add(entry.Id);
            if (w.Find(entry.Kind, entry.Id)?.Body is null)
            {
                unknown.Add(entry.Id);
            }
        }
        return null;
    }

    internal static bool IsIssuedThere(Store.Work w, Guid document) =>
        w.Find(Kinds.Document, document)?.Body is { } there && Json.Read<DocumentOut>(there).State != States.Draft;

    private async Task<bool> SendOneAsync(Entry entry, CancellationToken stop)
    {
        var (method, path, body) = Request(entry);
        try
        {
            var answer = await api.SendAsync(method, path, body, stop).ConfigureAwait(false);
            store.Write(w => Saved(w, entry, answer));
            return true;
        }
        catch (RefusedException refused) when (refused.Problem.IsForLater)
        {
            var pause = Pace.After(entry.Tries, settings);
            store.Write(w => w.Change(entry with { Tries = entry.Tries + 1, NotBefore = clock.Local + pause }));
            if (refused.Problem.Status is 429 or 503)
            {
                throw new NoSignalException(refused.Problem.Code, refused); // the whole server asks for a pause
            }
            return false;
        }
        catch (RefusedException refused)
        {
            store.Write(w => Refused(w, entry, refused.Problem));
            return false;
        }
        catch (Exception problem) when (problem is SignedOutException or UpdateNeededException or RenewalException)
        {
            store.Write(w => w.Change(entry)); // it was not even looked at
            throw;
        }
    }

    internal static (HttpMethod Method, string Path, string? Body) Request(Entry entry)
    {
        var own = entry.Kind == Kinds.Profile ? "/profile" : $"/{Paths[entry.Kind]}/{entry.Id:D}";
        var target = $"/documents/{entry.Target:D}";
        return entry.Ask switch
        {
            Asks.Put => (HttpMethod.Put, own, WithVersion(entry)),
            Asks.Remove => (HttpMethod.Post, own + "/remove", null),
            Asks.Mark => (HttpMethod.Post, own + "/mark", entry.Body),
            Asks.Invoice => (HttpMethod.Post, target + "/invoice", entry.Body),
            Asks.Credit => (HttpMethod.Post, target + "/credit", entry.Body),
            Asks.Write => (HttpMethod.Post, target + "/message", entry.Body),
            Asks.Ai => (HttpMethod.Post, own + "/ai", entry.Body),
            Asks.LostDocument => (HttpMethod.Post, "/restore/documents", entry.Body),
            Asks.LostMark => (HttpMethod.Post, "/restore/marks", entry.Body),
            Asks.Wrong or Asks.Pdf or Asks.Again or Asks.Stop or Asks.Shared => (HttpMethod.Post, $"{own}/{entry.Ask}", null),
            _ => throw new InvalidOperationException(entry.Ask),
        };
    }

    private static string WithVersion(Entry entry)
    {
        if (entry.Kind == Kinds.Capture)
        {
            return entry.Body; // a note has no versions
        }
        var body = JsonNode.Parse(entry.Body)!.AsObject();
        var whole = entry.Kind == Kinds.Profile ? new JsonObject { ["profile"] = body } : body;
        whole["version"] = entry.Base;
        if (entry.Base != 0 || whole["from_quote_id"] is null)
        {
            whole.Remove("from_quote_id"); // only a new draft names it; the server knows it of all others
        }
        return whole.ToJsonString(Json.Options);
    }

    /// <summary>The server said yes. Its copy replaces ours, and later changes of this record are made on it.</summary>
    internal static void Saved(Store.Work w, Entry entry, string answer)
    {
        w.Done(entry.Number);
        var rest = w.Entries(entry.Kind, entry.Id);
        switch (entry.Ask)
        {
            case Asks.Remove:
                if (rest.Count == 0)
                {
                    w.Drop(entry.Kind, entry.Id);
                }
                return;
            case Asks.LostDocument or Asks.LostMark:
                w.Keep(Names.Restore, answer);
                return;
            case Asks.Wrong or Asks.Pdf:
                return;
        }
        var row = w.Find(entry.Kind, entry.Id) ?? new Row(entry.Kind, entry.Id, null, null, null, false);
        // The number of this change is not in the answer; the next sync brings it.
        w.Put(row with { Change = null, Body = answer, Mine = rest.Count > 0 && row.Mine is { } mine ? Contents.WithApproved(entry.Kind, mine, answer) : null, Hidden = rest.Any(e => e.Ask == Asks.Remove) });
        var version = Contents.VersionOf(answer);
        if (entry.Ask == Asks.Put)
        {
            w.KeepOwn(entry.Id, entry.Base, version);
        }
        foreach (var later in rest.Where(e => e is { Ask: Asks.Put, Tries: 0 }))
        {
            w.Change(later with { Body = Contents.WithApproved(entry.Kind, later.Body, answer), Base = version, Before = Contents.EditableOf(entry.Kind, answer) });
        }
    }

    /// <summary>The server said no for good.</summary>
    internal static void Refused(Store.Work w, Entry entry, Problem problem)
    {
        var isGone = problem.Status is 404 or 410;
        if ((entry.Ask == Asks.Remove && isGone) || (entry.Ask == Asks.LostDocument && problem.Code == "already_there") || problem.Code == "no_restore")
        {
            w.Done(entry.Number); // what we wanted is already so
            if (entry.Ask == Asks.Remove && w.Entries(entry.Kind, entry.Id).Count == 0)
            {
                w.Drop(entry.Kind, entry.Id);
            }
            return;
        }
        if (entry.Ask == Asks.Put && w.Entries(entry.Kind, entry.Id).Where(e => e.Number > entry.Number).ToList() is { Count: > 0 } behind)
        {
            if (behind.Any(e => e.Ask == Asks.Remove))
            {
                w.Done(entry.Number); // the record goes away anyway, so there is nothing to correct
                return;
            }
            if (behind.LastOrDefault(e => e.Ask == Asks.Put) is { } newest)
            {
                // What was refused never counted. One entry stays, with what the owner typed last, so that correcting it,
                // trying again and discarding all mean the same record as the owner sees it.
                foreach (var later in behind.Where(e => e.Ask == Asks.Put))
                {
                    w.Done(later.Number);
                }
                entry = entry with { Body = newest.Body };
            }
        }
        if (problem.Current is { Body: { } theirs } current && current.Id == entry.Id && w.Find(entry.Kind, entry.Id) is { } row)
        {
            w.Put(row with { Body = theirs, Change = current.ChangeNumber });
            var words = Contents.EditableOf(entry.Kind, theirs)!;
            var sameWords = entry.Before is not null && Contents.WithApproved(entry.Kind, entry.Before, words) == words;
            if (entry.Ask == Asks.Put && problem.Code == "changed_elsewhere" && sameWords)
            {
                // Only the number went up, for example because a suggestion arrived, or fields changed that this entry
                // never changes. Nothing of anybody is lost.
                w.Change(Edits.Ready(entry with { Body = Contents.WithApproved(entry.Kind, entry.Body, words), Before = words, Base = Contents.VersionOf(theirs), Tries = 0 }));
                w.Put(row with { Body = theirs, Change = current.ChangeNumber, Mine = row.Mine is { } mine ? Contents.WithApproved(entry.Kind, mine, words) : null });
                return;
            }
        }
        if (!Contents.IsFinished(entry.Kind, entry.Body) && !Edits.IsDecision(problem.Code))
        {
            w.Change(entry with { State = EntryStates.Unfinished, Tries = 0, Problem = "unfinished", Words = Words.OfProblem("unfinished", "") });
            return;
        }
        var why = Words.Of(problem) + (problem is { Code: "check_fields", Fields.Count: > 0 } ? $" ({string.Join(", ", problem.Fields)})" : "");
        w.Change(entry with { State = EntryStates.Parked, Tries = 0, Problem = problem.Code, Words = why });
    }
}

/// <summary>Growing pauses: 5, 10, 20, 40, 60, 60 … seconds with the usual settings.</summary>
public static class Pace
{
    public static TimeSpan After(int tries, AppSettings settings)
    {
        var seconds = settings.ShortestPause.TotalSeconds * Math.Pow(2, Math.Min(tries, 10));
        return TimeSpan.FromSeconds(Math.Min(seconds, settings.LongestPause.TotalSeconds));
    }
}

/// <summary>Names of the small values in the local copy.</summary>
public static class Names
{
    public const string Business = "business", ClaimedBy = "claimed_by", Cursor = "cursor", Generation = "generation";
    public const string FreshCursor = "fresh_cursor", FreshGeneration = "fresh_generation";
    public const string Me = "me", Config = "config", Reminders = "reminders", Requests = "requests", Restore = "restore";
    public const string Activity = "activity", LastNumbers = "last_numbers", NotifiedOn = "notified_on", DueShownOn = "due_shown_on", SyncedAt = "synced_at";
    public const string LoadBegan = "load_began", TypedNote = "typed_note", MessageTexts = "message_text:", Own = "own:";
    public const string LostDetails = "lost_details", Suggestions = "suggestion:";

    public static string MessageText(Guid id) => MessageTexts + id.ToString("D");

    public static string Suggestion(Guid id) => Suggestions + id.ToString("D");

    /// <summary>The protected details that this PC held before a restore, while the server still has other ones.</summary>
    public static LostDetails? DetailsLost(Store.Work w) =>
        w.Kept<LostDetails>(LostDetails) is { } held && w.All(Kinds.Profile).FirstOrDefault()?.Body is { } body
            && Json.Read<ProfileOut>(body) is var there && held != new LostDetails(there.LegalName, there.TaxNumber, there.PaymentWords) ? held : null;

    /// <summary>Everything that is only on this PC: changes that were not sent, and words that are still being written.</summary>
    public static int OnlyHere(Store.Work w) => w.Entries().Count + (w.Kept(TypedNote) is null ? 0 : 1) + (DetailsLost(w) is null ? 0 : 1) + w.All(Kinds.Message)
        .Count(r => r.Shown is { } text && Json.Read<MessageOut>(text).State != "shared" && w.Kept(MessageText(r.Id)) is not null);
}
