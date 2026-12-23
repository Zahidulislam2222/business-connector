using System.Collections.ObjectModel;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

public sealed record DocumentItem(Guid Id, string Title, string Customer, string About, string Total, string State, Tone Tone, string Day) : IItem
{
    /// <summary>The whole line for Narrator.</summary>
    public string Spoken => string.Join(", ", new[] { Title, Customer, About, Total, State, Day }.Where(t => t.Length > 0));
}

public sealed partial class DocumentsScreen(Parts parts, string filter) : Screen(parts)
{
    public ObservableCollection<DocumentItem> Items { get; } = [];

    /// <summary>open, drafts, unpaid or all.</summary>
    [ObservableProperty]
    public partial string Filter { get; set; } = filter;

    [ObservableProperty]
    public partial string Search { get; set; } = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsEmpty))]
    public partial string Empty { get; set; } = "";

    [ObservableProperty]
    public partial string Sum { get; set; } = "";

    public bool IsEmpty => Empty.Length > 0;

    [RelayCommand]
    private void NewQuote() => New(DocumentKinds.Quote);

    [RelayCommand]
    private void NewInvoice() => New(DocumentKinds.Invoice);

    [RelayCommand]
    private void Open(DocumentItem item) => Parts.Navigator.Go(PlaceOf(Parts, item.Id));

    /// <summary>A draft opens in the editor, everything else as paper.</summary>
    public static Place PlaceOf(Parts parts, Guid id) =>
        parts.Store.Read(w => w.Shown<DocumentOut>(Kinds.Document, id)) is { State: States.Draft } ? new Place.Draft(id) : new Place.Document(id);

    protected override void Load()
    {
        var (all, waiting, state) = Parts.Store.Read(w => (
            w.Shown<DocumentOut>(Kinds.Document), w.Entries().Where(e => e.Kind == Kinds.Document).ToLookup(e => e.Id), w.KeptNumber(Names.Generation)));
        var wanted = all.Where(Fits).Where(d => Lists.Has($"{d.Number} {Words.Kind(d.Kind)} {CustomerOf(d)} {d.About}", Search.Trim()))
            .OrderByDescending(d => d.State == States.Draft).ThenByDescending(d => d.IssuedOn).ThenByDescending(d => d.Number, StringComparer.Ordinal).ToList();
        Items.Update([.. wanted.Select(d => Item(d, waiting[d.Id]))]);
        var unpaid = wanted.Where(d => d is { Kind: DocumentKinds.Invoice, State: States.Issued }).ToList();
        Sum = Filter == "unpaid" && unpaid.Count > 0
            ? $"{Words.Count(unpaid.Count, "invoice", "invoices")}, {Amounts.Write(unpaid.Sum(d => d.Total), unpaid[0].Currency)} in all" : "";
        Empty = Items.Count > 0 ? "" : state is null ? "Loading from the server." : Search.Trim().Length > 0 ? "Nothing fits this search." : Filter switch
        {
            "drafts" => "No drafts. Start with New quote, or write a note.",
            "unpaid" => "No unpaid invoices.",
            "open" => "Nothing is open. Start with New quote.",
            _ => "No quotes or invoices yet. Start with New quote.",
        };
    }

    internal static DocumentItem Item(DocumentOut d, IEnumerable<Entry> waiting)
    {
        var entries = waiting.ToList();
        var (words, tone) = (Words.State(d), ToneOf(d));
        if (entries.Any(e => e.State == EntryStates.Parked))
        {
            (words, tone) = ("Needs you", Tone.Bad);
        }
        else if (entries.Any(e => e.State == EntryStates.Unfinished))
        {
            (words, tone) = ("Not finished, " + "saved on this PC", Tone.Wait);
        }
        else if (entries.Count > 0)
        {
            words += ", " + "saved on this PC";
        }
        return new DocumentItem(
            d.Id, d.Number is null ? $"{Words.Kind(d.Kind)} draft" : $"{Words.Kind(d.Kind)} {d.Number}", CustomerOf(d), d.About,
            Amounts.Write(d.Total, d.Currency), words, tone, DayOf(d));
    }

    /// <summary>The cases are in <c>contract/rules/tones.json</c>, so that both apps show the same color.</summary>
    internal static Tone ToneOf(DocumentOut d) => d.State switch
    {
        States.Paid or States.Accepted or States.Invoiced => Tone.Good,
        States.Issued when d.Kind == DocumentKinds.CreditNote => Tone.Good,
        States.Issued or States.Draft => Tone.Wait,
        _ => Tone.Plain,
    };

    private static string CustomerOf(DocumentOut d) => d.Customer?.Name ?? "No customer yet";

    private static string DayOf(DocumentOut d) => (d.Kind, d.DueOn) switch
    {
        (_, null) => d.IssuedOn is null ? "" : Words.Day(d.IssuedOn),
        (DocumentKinds.Quote, _) => "Valid until " + Words.Day(d.DueOn),
        _ => "Due " + Words.Day(d.DueOn),
    };

    private bool Fits(DocumentOut d) => Filter switch
    {
        "drafts" => d.State == States.Draft,
        "unpaid" => d is { Kind: DocumentKinds.Invoice, State: States.Issued },
        "open" => d.State == States.Draft || (d.State is States.Issued && d.Kind != DocumentKinds.CreditNote) || d is { Kind: DocumentKinds.Quote, State: States.Accepted },
        _ => true,
    };

    private void New(string kind)
    {
        if (Drafts.New(Parts.Store, kind) is { } draft)
        {
            Parts.Edits.Save(draft, finished: false, TimeSpan.Zero);
            Parts.Navigator.Go(new Place.Draft(draft.Id));
        }
        else
        {
            Say("Your business details have not arrived yet. Connect once, then start.", Tone.Wait);
        }
    }

    partial void OnFilterChanged(string value) => Reload();

    partial void OnSearchChanged(string value) => Reload();

    private void Reload()
    {
        if (IsOpen)
        {
            Load();
        }
    }
}

/// <summary>Making and checking drafts on this PC.</summary>
public static class Drafts
{
    public static DocumentOut? New(Store store, string kind) => store.Read(w => w.Profile() is not { } own ? null : new DocumentOut(
        Guid.NewGuid(), 0, kind, States.Draft, false, "owner", null, null, null, WordsOf(own), "", "",
        kind == DocumentKinds.Quote ? own.QuoteValidDays : own.InvoiceDueDays, null, "", own.Currency, own.PricesIncludeTax, [], [], 0, 0, 0,
        true, null, null, null, null, null, null, null, null, "", [], [], false, null, null, false));

    public static BusinessWords WordsOf(ProfileOut p) => new(
        p.LegalName, p.TradingName, p.Address, p.LegalAddress, p.Email, p.Phone, p.TaxLabel, p.TaxNumber, p.PaymentWords, p.Terms);

    public static CustomerWords WordsOf(CustomerOut c) => new(c.Name, c.Company, c.Address, c.Email, c.Phone);

    public static LineOut Line(PriceOut item, TaxRateOut? rate) => new(
        Guid.NewGuid(), item.Name, item.Unit, "1", PriceFrom.List, item.Price, item.Id, rate?.Id, rate?.Name ?? "", rate?.Percent, null, null, null);

    public static LineOut Line(TaxRateOut? rate) => new(
        Guid.NewGuid(), "", "", "1", PriceFrom.None, null, null, rate?.Id, rate?.Name ?? "", rate?.Percent, null, null, null);
}
