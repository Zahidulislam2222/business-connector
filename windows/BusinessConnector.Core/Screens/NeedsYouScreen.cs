using System.Collections.ObjectModel;
using System.Globalization;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

public sealed record Difference(string Name, string Mine, string Theirs);

public sealed record NeedItem(long Number, string Title, string Words, bool CanKeep, bool HasTheirs, bool CanTry, Place? Where, string Drop, string Shown) : IItem
{
    public Guid Id { get; } = new((int)(Number >> 32), 0, 0, BitConverter.GetBytes(Number));
    public IReadOnlyList<Difference> Differences { get; init; } = [];
    public bool HasDifferences => Differences.Count > 0;
    public bool CanOpen => Where is not null;
    public string Look { get; init; } = "Open and correct";
    public bool HasShown => Shown.Length > 0;

    public bool Equals(NeedItem? other) => other is not null && (Number, Title, Words, CanKeep, HasTheirs, CanTry, Shown)
        == (other.Number, other.Title, other.Words, other.CanKeep, other.HasTheirs, other.CanTry, other.Shown) && Differences.SequenceEqual(other.Differences);

    public override int GetHashCode() => Number.GetHashCode();
}

public sealed record CheckItem(Guid Id, string Title, string Says, bool IsDocument) : IItem
{
    public string Take { get; init; } = IsDocument ? "Look and take it back" : "Yes, that is right";
    public string Leave { get; init; } = "Leave it out";

    /// <param name="state">The state of the document on the server, when this PC knows it.</param>
    public static CheckItem Of(CheckOut check, string? state)
    {
        var item = new CheckItem(check.Id, check.Number, check.Says, check.Kind == "document");
        return (check.Mark, state) switch
        {
            (Can.Undo, _) => item with
            {
                Says = $"Since the restore this document {(state is States.Accepted or States.Declined or States.Paid ? $"is marked as {state}" : "has an old mark")} on the server again. "
                    + "One of your devices says that you had taken that mark back. Is that right?",
                Take = "Yes, take the mark back", Leave = "No, keep the mark",
            },
            (States.Accepted, States.Declined) or (States.Declined, States.Accepted) => item with
            {
                Says = $"Since the restore this quote is marked as {state} on the server. One of your devices says that it was {check.Mark}. Is that right?",
                Take = $"Yes, it was {check.Mark}", Leave = "No, keep the mark",
            },
            _ => item,
        };
    }
}

/// <summary>Everything that only the owner can decide.</summary>
public sealed partial class NeedsYouScreen(Parts parts) : Screen(parts)
{
    private const long LostDetailsNumber = 0; // the outbox counts from 1

    public ObservableCollection<NeedItem> Items { get; } = [];
    public ObservableCollection<CheckItem> Checks { get; } = [];

    [ObservableProperty]
    public partial bool IsEmpty { get; set; }

    [ObservableProperty]
    public partial bool AsksNumbers { get; set; }

    [ObservableProperty]
    public partial bool ChecksOpen { get; set; }

    [ObservableProperty]
    public partial string LastQuote { get; set; } = "";

    [ObservableProperty]
    public partial string LastInvoice { get; set; } = "";

    [ObservableProperty]
    public partial string LastCreditNote { get; set; } = "";

    [ObservableProperty]
    public partial string NumbersHelp { get; set; } = "";

    [RelayCommand]
    private void KeepMine(NeedItem item) => Do(() => Parts.Edits.KeepMine(item.Number));

    [RelayCommand]
    private void TryAgain(NeedItem item) => Do(() => Parts.Edits.TryAgain(item.Number));

    [RelayCommand]
    private async Task DiscardAsync(NeedItem item)
    {
        var (title, words, yes) = item.HasTheirs
            ? ("Take the other version?", "Your version on this PC is dropped for good.", "Take theirs")
            : ("Drop this change?", "It was never saved on the server, and it is dropped for good.", "Discard it");
        if (await AskAsync(title, words, yes, "Go back") == 0)
        {
            Do(() =>
            {
                if (item.Number == LostDetailsNumber)
                {
                    Parts.Edits.DropLostDetails();
                }
                else
                {
                    Parts.Edits.Discard(item.Number);
                }
            });
        }
    }

    [RelayCommand]
    private void Open(NeedItem item)
    {
        if (item.Where is { } place)
        {
            Parts.Navigator.Go(place);
        }
    }

    [RelayCommand]
    private Task ConfirmNumbersAsync() => TryAsync(async () =>
    {
        if (Number(LastQuote) is not { } quote || Number(LastInvoice) is not { } invoice || Number(LastCreditNote) is not { } creditNote)
        {
            Say("Type a whole number in each field, or 0 when you never used one.", Tone.Bad);
            return;
        }
        await SendAsync("/restore/numbers", new LastNumbers(quote, invoice, creditNote));
        Say("Your last numbers are confirmed. You can issue again.", Tone.Good);
    });

    [RelayCommand]
    private Task ApplyAsync(CheckItem item)
    {
        if (item.IsDocument)
        {
            Parts.Navigator.Go(new Place.TakeBack(item.Id)); // all of it is shown before the unlock
            return Task.CompletedTask;
        }
        return DecideAsync(item, true);
    }

    [RelayCommand]
    private Task LeaveOutAsync(CheckItem item) => DecideAsync(item, false);

    [RelayCommand]
    private Task CloseChecksAsync() => TryAsync(async () =>
    {
        if (await AskAsync("Are you done checking?", "What you did not decide on is dropped. Other devices cannot send lost documents after this.", "I am done", "Not yet") == 0)
        {
            await SendAsync("/restore/close", null);
            Parts.Engine.Nudge();
        }
    });

    protected override void Load()
    {
        var (entries, checks, restore, last) = Parts.Store.Read(w => (
            LostDetailsItem(w).Concat(w.Entries().Where(e => e.State != EntryStates.Waiting).Select(e => Item(e, w.Find(e.Kind, e.Id), id => Rate(w, id)))).ToList(),
            (w.Kept<RestoreState>(Names.Restore)?.Checks ?? []).Select(c => CheckItem.Of(c, StateOf(w, c.DocumentId))).ToList(),
            w.Kept<RestoreState>(Names.Restore), w.Kept<LastNumbers>(Names.LastNumbers)));
        Items.Update(entries);
        ChecksOpen = restore is { ChecksOpen: true };
        Checks.Update(ChecksOpen ? checks : []);
        var open = restore?.Numbers.Where(n => !n.Confirmed).ToList() ?? [];
        if (open.Count > 0 && !AsksNumbers)
        {
            string Best(string kind, long? known) =>
                Math.Max(known ?? 0, (restore!.Numbers.FirstOrDefault(n => n.Kind == kind)?.Next ?? 1) - 1).ToString(CultureInfo.InvariantCulture);
            LastQuote = Best(DocumentKinds.Quote, last?.Quote);
            LastInvoice = Best(DocumentKinds.Invoice, last?.Invoice);
            LastCreditNote = Best(DocumentKinds.CreditNote, last?.CreditNote);
            NumbersHelp = "The server was restored from a backup and may have forgotten the newest numbers. These are the highest ones that this PC and the server know. "
                + "Compare them with the last documents you sent, then confirm.";
        }
        AsksNumbers = open.Count > 0;
        IsEmpty = Items.Count == 0 && !AsksNumbers && !ChecksOpen;
    }

    protected override void Opened() => _ = Parts.Engine.SyncAsync(withExtras: true);

    private static long? Number(string typed)
    {
        var text = typed.Trim();
        var digits = text[(text.LastIndexOf('-') + 1)..];
        return long.TryParse(digits, NumberStyles.None, CultureInfo.InvariantCulture, out var number) && number <= 10_000_000 ? number : null;
    }

    private Task DecideAsync(CheckItem item, bool apply) => TryAsync(async () =>
    {
        await SendAsync($"/restore/checks/{item.Id:D}", new Choice(apply));
        Parts.Engine.Nudge();
    });

    private async Task SendAsync(string path, object? body)
    {
        var asker = Parts.Session.Data;
        var state = await Parts.Api.SendAsync<RestoreState>(HttpMethod.Post, path, body);
        Parts.Engine.KeepFor(asker, w => w.Keep(Names.Restore, Json.Write(state)));
    }

    private void Do(Action work)
    {
        work();
        Parts.Engine.Nudge();
    }

    /// <summary>Payment words, tax number and legal name that the server lost. They are never sent without the approval.</summary>
    private static IEnumerable<NeedItem> LostDetailsItem(Store.Work w)
    {
        if (Names.DetailsLost(w) is { } held && w.All(Kinds.Profile).First().Body is { } there)
        {
            var now = Json.Read<ProfileOut>(there);
            var mine = now with { LegalName = held.LegalName, TaxNumber = held.TaxNumber, PaymentWords = held.PaymentWords };
            yield return new NeedItem(
                LostDetailsNumber, "Business details after a restore", Words.OfProblem("details_lost", ""), false, true, false, new Place.Business(BringsBack: true), "Take theirs", "")
            {
                Look = "Open and approve mine", Differences = Describe.Differences(Kinds.Profile, Json.Write(mine), there),
            };
        }
    }

    private static string? StateOf(Store.Work w, Guid? document) =>
        document is { } id && w.Find(Kinds.Document, id)?.Body is { } there ? Json.Read<DocumentOut>(there).State : null;

    private static string Rate(Store.Work w, Guid id) => w.Shown<TaxRateOut>(Kinds.TaxRate, id) is { } rate ? $"{rate.Name} {rate.Percent}%" : "A tax rate that is no longer in your list";

    private static NeedItem Item(Entry entry, Row? row, Func<Guid, string> rate)
    {
        var mine = row?.Mine ?? row?.Body;
        var hasTheirs = entry.Problem is "changed_elsewhere" or "already_issued" && row?.Body is not null;
        var isUnfinished = entry.State == EntryStates.Unfinished;
        return new NeedItem(
            entry.Number, $"{Words.Kind(entry.Kind)}: {Describe.Name(entry.Kind, mine)}", entry.Words, Edits.CanKeep(entry), hasTheirs,
            !isUnfinished && !hasTheirs && !Edits.CanKeep(entry), WhereOf(entry, row), hasTheirs ? "Take theirs" : "Discard",
            entry is { Kind: Kinds.Capture, Ask: Asks.Put } && mine is not null ? Json.Read<CaptureOut>(mine).Text : "")
        {
            Differences = hasTheirs && row?.Mine is { } own ? Describe.Differences(entry.Kind, Contents.WithApproved(entry.Kind, own, row.Body), row.Body!, rate) : [],
        };
    }

    private static Place? WhereOf(Entry entry, Row? row) => entry.Problem is "removed_elsewhere" or "changed_elsewhere" || row?.Shown is null ? null : entry.Kind switch
    {
        Kinds.Customer => new Place.Customer(entry.Id),
        Kinds.Price => new Place.Price(entry.Id),
        Kinds.TaxRate => new Place.TaxRate(entry.Id),
        Kinds.Profile => new Place.Business(),
        Kinds.Document when Json.Read<DocumentOut>(row.Shown).State == States.Draft => new Place.Draft(entry.Id),
        Kinds.Document => new Place.Document(entry.Id),
        _ => null,
    };
}

/// <summary>Records in plain words, to compare two versions.</summary>
public static class Describe
{
    public static string Name(string kind, string? body) => body is null ? "removed" : kind switch
    {
        Kinds.Customer => Json.Read<CustomerOut>(body).Name,
        Kinds.Price => Json.Read<PriceOut>(body).Name,
        Kinds.TaxRate => Json.Read<TaxRateOut>(body).Name,
        Kinds.Profile => Json.Read<ProfileOut>(body).LegalName,
        Kinds.Document => DocumentName(Json.Read<DocumentOut>(body)),
        Kinds.Capture => Words.Moment(Json.Read<CaptureOut>(body).RecordedAt),
        Kinds.Message => Words.Purpose(Json.Read<MessageOut>(body).Purpose),
        _ => "",
    };

    /// <param name="rate">The words for a tax rate, which a price only points to.</param>
    public static IReadOnlyList<Difference> Differences(string kind, string mine, string theirs, Func<Guid, string>? rate = null)
    {
        var (one, two) = (Lines(kind, mine, rate), Lines(kind, theirs, rate));
        return [.. one.Keys.Union(two.Keys).Where(k => one.GetValueOrDefault(k, "") != two.GetValueOrDefault(k, ""))
            .Select(k => new Difference(k, Or(one.GetValueOrDefault(k, "")), Or(two.GetValueOrDefault(k, ""))))];
    }

    private static string Or(string text) => text.Length > 0 ? text : "empty";

    private static string DocumentName(DocumentOut d) =>
        $"{Words.Kind(d.Kind).ToLowerInvariant()} {d.Number ?? "draft"}{(d.Customer is { } c ? $" for {c.Name}" : "")}";

    private static Dictionary<string, string> Lines(string kind, string body, Func<Guid, string>? rate)
    {
        switch (kind)
        {
            case Kinds.Customer:
                var c = Json.Read<CustomerOut>(body);
                return new() { ["Name"] = c.Name, ["Company"] = c.Company, ["Email"] = c.Email, ["Phone"] = c.Phone, ["Address"] = c.Address, ["Notes"] = c.Notes };
            case Kinds.Price:
                var p = Json.Read<PriceOut>(body);
                return new() { ["Name"] = p.Name, ["Unit"] = p.Unit, ["Price"] = Amounts.WritePlain(p.Price), ["Also called"] = p.AlsoCalled, ["Tax"] = p.TaxRateId is not { } id ? "No tax" : rate?.Invoke(id) ?? "With tax" };
            case Kinds.TaxRate:
                var t = Json.Read<TaxRateOut>(body);
                return new() { ["Name"] = t.Name, ["Percent"] = t.Percent };
            case Kinds.Document:
                var d = Json.Read<DocumentOut>(body);
                return new()
                {
                    ["State"] = Words.State(d), ["Customer"] = d.Customer?.Name ?? "", ["For"] = d.About, ["Notes"] = d.Notes,
                    ["Days"] = d.Days.ToString(CultureInfo.InvariantCulture), ["Day of the work"] = Words.Day(d.SupplyOn),
                    ["Lines"] = string.Join("\n", d.Lines.Select(l => $"{Words.Quantity(l.Quantity, l.Unit)} × {l.Name}, {(l.Price is { } price ? Amounts.Write(price, d.Currency) : "no price")}{(l.TaxPercent is null ? "" : $", {l.TaxName} {l.TaxPercent}%")}")),
                    ["Total"] = Amounts.Write(d.Total, d.Currency),
                };
            case Kinds.Profile:
                return Json.Object(Json.Read<ProfileOut>(body).ToIn()).ToDictionary(
                    x => BusinessScreen.FieldName(x.Key), x => x.Value is System.Text.Json.Nodes.JsonObject o ? string.Join("\n", o.Select(m => $"{Words.Purpose(m.Key)}: {m.Value}")) : x.Value?.ToString() ?? "");
            default:
                return [];
        }
    }
}
