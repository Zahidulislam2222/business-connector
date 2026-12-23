using System.Collections.ObjectModel;
using System.Globalization;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

public sealed record PickItem(Guid Id, string Name, string More = "") : IItem
{
    public static readonly PickItem Nothing = new(Guid.Empty, "None");

    public override string ToString() => More.Length > 0 ? $"{Name}, {More}" : Name;
}

public sealed record SumRow(string Name, string Amount);

/// <summary>One line of a draft, always open for editing.</summary>
public sealed partial class LineEditor : ObservableObject, IItem
{
    private readonly DraftScreen _draft;
    private bool _loading;

    public LineEditor(DraftScreen draft, LineOut line)
    {
        _draft = draft;
        Line = line;
        Show(line);
    }

    /// <summary>The line as it was last read or edited.</summary>
    public LineOut Line { get; private set; }

    public Guid Id => Line.Id;

    [ObservableProperty]
    public partial string Name { get; set; } = "";

    [ObservableProperty]
    public partial string Quantity { get; set; } = "";

    [ObservableProperty]
    public partial string Unit { get; set; } = "";

    [ObservableProperty]
    public partial string Price { get; set; } = "";

    [ObservableProperty]
    public partial PickItem? Rate { get; set; }

    [ObservableProperty]
    public partial string Amount { get; set; } = "";

    /// <summary>What is wrong with this line, or empty.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasProblem))]
    public partial string Problem { get; set; } = "";

    /// <summary>For an AI draft: what was said, and whether it was sure.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasHeard))]
    public partial string Heard { get; set; } = "";

    [ObservableProperty]
    public partial Tone HeardTone { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasNewer))]
    public partial string Newer { get; set; } = "";

    [ObservableProperty]
    public partial string Source { get; set; } = "";

    public ObservableCollection<PickItem> Rates => _draft.Rates;
    public bool HasProblem => Problem.Length > 0;
    public bool HasHeard => Heard.Length > 0;
    public bool HasNewer => Newer.Length > 0;
    public bool CanEdit => _draft.CanEdit;

    internal void CanEditChanged() => OnPropertyChanged(nameof(CanEdit));

    /// <summary>For Narrator, so that every field says which line it belongs to.</summary>
    public string SpokenName => Name.Length > 0 ? Name : "New line";

    [RelayCommand]
    private void Remove() => _draft.RemoveLine(this);

    [RelayCommand]
    private void TakeNewer()
    {
        if (Line.NewerPrice is { } price)
        {
            Line = Line with { Price = price, NewerPrice = null, TakeListPrice = true };
            Show(Line);
            _draft.Edited();
        }
    }

    internal void Read(LineOut line)
    {
        Line = line;
        Show(line);
    }

    /// <summary>Takes over what the server or the rule worked out, without touching what is typed.</summary>
    internal void ReadResults(LineOut line)
    {
        Line = Line with { Amount = line.Amount, Net = line.Net, NewerPrice = line.NewerPrice, TakeListPrice = line.TakeListPrice };
        ShowResults();
    }

    /// <summary>The list of rates changed, and the box may have lost its choice.</summary>
    internal void ShowRate()
    {
        _loading = true;
        Rate = _draft.Rates.Pick(Line.TaxRateId);
        _loading = false;
    }

    internal void ShowHeard(HeardLine? heard)
    {
        Heard = heard is null ? "" : (heard.Unsure ? "Not sure. " : "") + (heard.Matched ? "From your price list. " : "Not in your price list. ") + $"Heard: “{heard.Said}”";
        HeardTone = heard is { Unsure: true } or { Matched: false } ? Tone.Wait : Tone.Plain;
    }

    private void Show(LineOut line)
    {
        _loading = true;
        (Name, Quantity, Unit, Price) = (line.Name, line.Quantity, line.Unit, Amounts.WritePlain(line.Price));
        Rate = _draft.Rates.Pick(line.TaxRateId);
        _loading = false;
        ShowResults();
    }

    private void ShowResults()
    {
        Amount = Line.Amount is { } amount ? Amounts.Write(amount, _draft.Currency) : "";
        Newer = Line.NewerPrice is { } newer && !Line.TakeListPrice ? $"The list price is now {Amounts.Write(newer, _draft.Currency)}." : "";
        Source = Line.PriceFrom switch { PriceFrom.List => "Price from your list", PriceFrom.Typed => "Price typed by you", _ => "" };
        Problem = Check();
        OnPropertyChanged(nameof(SpokenName));
    }

    private string Check() =>
        Name.Trim().Length == 0 ? "Say what this line is for."
        : Quantity.Trim().Length == 0 ? "Type a quantity above 0, for example 1.5."
        : Amounts.ReadQuantity(Quantity) is null ? "This quantity cannot be read. Type a number above 0, like 1.5 or 1250."
        : Price.Trim().Length > 0 && ReadPrice(Price) is null ? "This price cannot be read. Type it like 45.00 or 1,250.00."
        : Line.Price is null ? "This line still needs a price."
        : "";

    /// <summary>A line without a price can be saved on the server; other gaps cannot.</summary>
    internal bool CanBeSent => Name.Trim().Length > 0 && Amounts.ReadQuantity(Quantity) is not null && (Price.Trim().Length == 0 || ReadPrice(Price) is not null);

    private long? ReadPrice(string typed) => Amounts.ReadMoney(typed, _draft.Currency);

    private void Typed(Func<LineOut, LineOut> change)
    {
        if (!_loading)
        {
            Line = change(Line);
            _draft.Edited();
            ShowResults();
        }
    }

    partial void OnNameChanged(string value) => Typed(l => l with { Name = value });

    partial void OnUnitChanged(string value) => Typed(l => l with { Unit = value });

    partial void OnQuantityChanged(string value) => Typed(l => l with { Quantity = Amounts.ReadQuantity(value) ?? value.Trim() }); // what cannot be read stays as typed and is not sent

    partial void OnPriceChanged(string value) => Typed(l =>
    {
        var price = ReadPrice(value);
        // Typing the same amount again does not cut the line off from the price list.
        return price == l.Price && l.PriceFrom == PriceFrom.List ? l : l with
        {
            Price = price, PriceFrom = price is null ? PriceFrom.None : PriceFrom.Typed, ItemId = null, NewerPrice = null, TakeListPrice = false,
        };
    });

    // Without a value nobody chose anything: the box lost its item because the list changed. The tax stays.
    partial void OnRateChanged(PickItem? value)
    {
        if (value is not null)
        {
            Typed(l => _draft.WithRate(l, value.Id == Guid.Empty ? null : value.Id));
        }
    }
}

/// <summary>A quote or invoice before it is issued. Everything typed is saved on this PC at once.</summary>
public sealed partial class DraftScreen : Screen
{
    private static readonly TimeSpan SaveAfter = TimeSpan.FromMilliseconds(400);
    private readonly Guid _id;
    private readonly ITimer _saveTimer;
    private readonly ITimer _sendTimer;
    private DocumentOut? _document;
    private IReadOnlyList<TaxRateOut> _rates = [];
    private bool _loading;
    private bool _dirty;
    private bool _comesBack;

    public DraftScreen(Parts parts, Guid id)
        : base(parts)
    {
        _id = id;
        _saveTimer = parts.Time.CreateTimer(_ => parts.Platform.Post(SaveNow), null, Timeout.InfiniteTimeSpan, Timeout.InfiniteTimeSpan);
        _sendTimer = parts.Time.CreateTimer(_ => parts.Engine.Nudge(), null, Timeout.InfiniteTimeSpan, Timeout.InfiniteTimeSpan);
    }

    public ObservableCollection<PickItem> Customers { get; } = [];
    public ObservableCollection<PickItem> PriceItems { get; } = [];
    public ObservableCollection<PickItem> Rates { get; } = [];
    public ObservableCollection<LineEditor> Lines { get; } = [];
    public ObservableCollection<SumRow> Sums { get; } = [];
    public ObservableCollection<string> Missing { get; } = [];
    public ObservableCollection<string> Doubts { get; } = [];
    public ObservableCollection<string> SuggestedLines { get; } = [];

    public string Currency => _document?.Currency ?? "GBP";

    [ObservableProperty]
    public partial string Title { get; set; } = "";

    [ObservableProperty]
    public partial PickItem? Customer { get; set; }

    [ObservableProperty]
    public partial string About { get; set; } = "";

    [ObservableProperty]
    public partial string Notes { get; set; } = "";

    [ObservableProperty]
    public partial string Days { get; set; } = "";

    [ObservableProperty]
    public partial string DaysLabel { get; set; } = "";

    [ObservableProperty]
    public partial DateTimeOffset? SupplyOn { get; set; }

    [ObservableProperty]
    public partial bool ShowsSupplyDay { get; set; }

    [ObservableProperty]
    public partial string Total { get; set; } = "";

    /// <summary>The sum was worked out on this PC and the server has not confirmed it.</summary>
    [ObservableProperty]
    public partial bool IsNotFinal { get; set; }

    [ObservableProperty]
    public partial bool IsByAi { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasHeardText))]
    public partial string HeardText { get; set; } = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasHeardCustomer))]
    public partial string HeardCustomer { get; set; } = "";

    [ObservableProperty]
    public partial bool HasSuggestion { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasProblem))]
    public partial string Problem { get; set; } = "";

    /// <summary>Two versions met; the owner chooses under "Needs you".</summary>
    [ObservableProperty]
    public partial bool HasTwoVersions { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsReadOnly))]
    public partial bool CanEdit { get; set; } = true;

    [ObservableProperty]
    public partial bool CanIssue { get; set; }

    [ObservableProperty]
    public partial string Saved { get; set; } = "";

    [ObservableProperty]
    public partial PickItem? PickedItem { get; set; }

    public bool IsReadOnly => !CanEdit;
    public bool HasProblem => Problem.Length > 0;
    public bool HasHeardText => HeardText.Length > 0;
    public bool HasHeardCustomer => HeardCustomer.Length > 0;
    public bool HasMissing => Missing.Count > 0;

    /// <summary>Something that is missing is decided under Needs you.</summary>
    [ObservableProperty]
    public partial bool MustDecide { get; set; }

    public bool HasNoLines => Lines.Count == 0;
    public bool HasDoubts => Doubts.Count > 0;

    // Editing

    [RelayCommand]
    private void AddFromList()
    {
        if (PickedItem is { } picked && Parts.Store.Read(w => w.Shown<PriceOut>(Kinds.Price, picked.Id)) is { } item)
        {
            AddLine(Drafts.Line(item, _rates.FirstOrDefault(r => r.Id == item.TaxRateId)));
            PickedItem = null;
        }
    }

    [RelayCommand]
    private void AddByHand() => AddLine(Drafts.Line(_rates.Count == 1 ? _rates[0] : null));

    [RelayCommand]
    private void NewCustomer()
    {
        SaveNow();
        _comesBack = true;
        Parts.Navigator.Go(new Place.Customer(null, _id));
    }

    [RelayCommand]
    private void UseSuggestion()
    {
        if (_document?.Suggestion is not { } suggested)
        {
            return;
        }
        var lines = Parts.Store.Read(w => suggested.Lines.Select(l =>
        {
            var item = l.ItemId is { } id ? w.Shown<PriceOut>(Kinds.Price, id) : null;
            var rate = _rates.FirstOrDefault(r => r.Id == (l.TaxRateId ?? item?.TaxRateId));
            return new LineOut(
                l.Line, l.Name ?? item?.Name ?? l.Said, l.Unit ?? item?.Unit ?? "", string.IsNullOrEmpty(l.Quantity) ? "1" : l.Quantity,
                item is null ? PriceFrom.None : PriceFrom.List, item?.Price, item?.Id, rate?.Id, rate?.Name ?? "", rate?.Percent, null, null, null);
        }).ToList());
        if (About.Trim().Length == 0)
        {
            About = suggested.About ?? "";
        }
        // They are added. Nothing that the owner typed disappears.
        foreach (var line in lines.Where(l => Lines.All(own => own.Id != l.Id)))
        {
            Lines.Add(new LineEditor(this, line));
        }
        Edited();
        SaveNow();
        CloseSuggestion(suggested);
        Say("The lines of the AI suggestion were added to yours. Check every line.");
    }

    [RelayCommand]
    private void LeaveSuggestion()
    {
        if (_document?.Suggestion is { } suggested)
        {
            CloseSuggestion(suggested);
        }
    }

    // The server keeps the suggestion with the draft, so this PC remembers which one was answered.
    private void CloseSuggestion(Heard suggested)
    {
        KeepTyped(Names.Suggestion(_id), MarkOf(suggested));
        HasSuggestion = false;
    }

    private static string MarkOf(Heard suggested) => string.Join(",", suggested.Lines.Select(l => l.Line.ToString("D")));

    [RelayCommand]
    private void SayWrong()
    {
        Parts.Edits.SayWrong(_id);
        Parts.Engine.Nudge();
        Say("Thank you. It was counted, and no content was passed on.");
    }

    [RelayCommand]
    private async Task DiscardAsync()
    {
        if (await AskAsync("Remove this draft?", "It is removed on all your devices. This cannot be undone.", "Remove the draft", "Keep it") == 0)
        {
            StopTimers();
            _dirty = false;
            Parts.Edits.Remove(Kinds.Document, _id);
            Parts.Engine.Nudge();
            Parts.Navigator.Back();
        }
    }

    [RelayCommand]
    private void LookAndIssue()
    {
        SaveNow();
        Parts.Edits.Release(Kinds.Document, _id);
        Parts.Navigator.Go(new Place.Issue(_id));
    }

    [RelayCommand]
    private void Decide() => Parts.Navigator.Go(new Place.NeedsYou());

    internal void RemoveLine(LineEditor line)
    {
        Lines.Remove(line);
        Edited();
    }

    internal LineOut WithRate(LineOut line, Guid? id)
    {
        if (id is not null && id == line.TaxRateId)
        {
            return line; // also a rate that is no longer in the list
        }
        var rate = _rates.FirstOrDefault(r => r.Id == id);
        return line with { TaxRateId = rate?.Id, TaxName = rate?.Name ?? "", TaxPercent = rate?.Percent };
    }

    /// <summary>Works out the preview at once and saves shortly after the last key.</summary>
    internal void Edited()
    {
        if (_loading || _document is null || !CanEdit)
        {
            return;
        }
        _dirty = true;
        _document = Build(_document);
        for (var i = 0; i < Lines.Count; i++)
        {
            Lines[i].ReadResults(_document.Lines[i]);
        }
        ShowSums(_document, isNotFinal: true);
        OnPropertyChanged(nameof(HasNoLines));
        _saveTimer.Change(SaveAfter, Timeout.InfiniteTimeSpan);
    }

    protected override void Opened() => _comesBack = false;

    public override bool ClosesQuietly()
    {
        SaveNow();
        return !_dirty;
    }

    public override async Task<bool> LeaveAsync() =>
        ClosesQuietly() || await AskAsync("Leave without saving?", Words.NotSaved, "Leave and lose the last words", "Stay here") == 0;

    public override void Flush()
    {
        SaveNow();
        StopTimers();
        if (_dirty)
        {
            return;
        }
        if (!_comesBack && _document is { Version: 0, Lines.Count: 0, CustomerId: null, About.Length: 0, Notes.Length: 0 }
            && Parts.Store.Read(w => w.Find(Kinds.Document, _id)) is { Body: null })
        {
            Parts.Edits.Remove(Kinds.Document, _id); // it was opened and left empty
            return;
        }
        Parts.Edits.Release(Kinds.Document, _id);
        Parts.Engine.Nudge();
    }

    protected override void Load()
    {
        var (row, entries, customers, items, rates, generation) = Parts.Store.Read(w => (
            w.Find(Kinds.Document, _id), w.Entries(Kinds.Document, _id), w.Shown<CustomerOut>(Kinds.Customer), w.Shown<PriceOut>(Kinds.Price), w.Shown<TaxRateOut>(Kinds.TaxRate),
            w.KeptNumber(Names.Generation) ?? 0));
        if (row?.Shown is not { } text)
        {
            if (_document is not null || row is null)
            {
                (CanEdit, CanIssue) = (false, false);
                Problem = "This draft was removed on another device.";
            }
            return;
        }
        var now = Json.Read<DocumentOut>(text);
        if (now.State != States.Draft)
        {
            Parts.Navigator.Replace(new Place.Document(_id));
            return;
        }
        _loading = true;
        ShowChoices(now, customers, items, rates);
        var parked = entries.FirstOrDefault(e => e.State == EntryStates.Parked);
        HasTwoVersions = parked is { Problem: "changed_elsewhere" };
        Problem = parked?.Words ?? "";
        var isProvisional = row.Body is null && entries.Any(e => e.Ask is Asks.Invoice or Asks.Credit);
        CanEdit = now.Kind != DocumentKinds.CreditNote && !isProvisional;
        if (isProvisional && parked is null)
        {
            Say(NotMadeYet, Tone.Wait);
        }
        else if (Notice is "" or NotMadeYet)
        {
            Say(now.Kind == DocumentKinds.CreditNote ? "A credit note takes back the whole invoice as it was. Its lines cannot be changed." : "");
        }

        var isSame = _document is not null && Editable(now) == Editable(_document);
        if (_dirty)
        {
            // Somebody types. What arrived is compared when it is sent.
            if (isSame || Editable(now) == _seen)
            {
                _document = _document! with { Version = now.Version, FromQuoteId = now.FromQuoteId ?? _document.FromQuoteId, Suggestion = now.Suggestion, Heard = now.Heard };
                _opened = new(generation, text);
            }
        }
        else
        {
            (_document, _opened) = (now, new(generation, text));
            _seen = Editable(now);
            if (!isSame || Lines.Count != now.Lines.Count)
            {
                ShowFields(now);
            }
            for (var i = 0; i < Lines.Count; i++)
            {
                Lines[i].ReadResults(now.Lines[i]);
            }
            ShowSums(now, isNotFinal: row.Waits);
        }
        ShowHeard(_document!);
        _loading = false;

        Missing.Clear();
        foreach (var code in row.Waits ? [] : now.Missing)
        {
            Missing.Add(Words.Missing(code, now.CannotPrint));
        }
        OnPropertyChanged(nameof(HasMissing));
        MustDecide = !row.Waits && Words.IsDecidedElsewhere(now.Missing);
        OnPropertyChanged(nameof(HasNoLines));
        Saved = entries.Count == 0 ? "Saved on the server"
            : entries.Any(e => e.State == EntryStates.Unfinished) ? Words.SavedHere + ". Finish the marked lines to send it."
            : Words.SavedHere;
        CanIssue = !entries.Any(e => e.State == EntryStates.Unfinished) && parked is null;
        Title = isProvisional || row.Body is not null || now.Lines.Count > 0 ? $"{Words.Kind(now.Kind)} draft" : $"New {Words.Kind(now.Kind).ToLowerInvariant()}";
    }

    private const string NotMadeYet = "Saved on this PC. You can change it when the server has made it.";

    partial void OnCanEditChanged(bool value)
    {
        foreach (var line in Lines)
        {
            line.CanEditChanged();
        }
    }

    private string? _seen;
    private OpenedOn? _opened;

    private static string Editable(DocumentOut document) => Contents.EditableOf(Kinds.Document, Json.Write(document))!;

    private void AddLine(LineOut line)
    {
        Lines.Add(new LineEditor(this, line));
        Edited();
    }

    private DocumentOut Build(DocumentOut now)
    {
        var chosen = Customer?.Id ?? now.CustomerId ?? Guid.Empty;
        var customer = chosen == Guid.Empty ? null : Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer, chosen));
        return Totals.Recount(now with
        {
            CustomerId = customer?.Id,
            Customer = customer is null ? null : Drafts.WordsOf(customer),
            About = About, Notes = Notes,
            Days = DaysNumber ?? now.Days,
            SupplyOn = SupplyOn is { } day ? DateOnly.FromDateTime(day.Date) : null,
            Lines = [.. Lines.Select(l => l.Line)],
        });
    }

    private int? DaysNumber =>
        int.TryParse(Days.Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out var days) && days <= Limits.Days ? days : null;

    private void SaveNow()
    {
        if (!_dirty || _document is null)
        {
            return;
        }
        _saveTimer.Change(Timeout.InfiniteTimeSpan, Timeout.InfiniteTimeSpan);
        try
        {
            Parts.Edits.Save(_document, Lines.All(l => l.CanBeSent) && DaysNumber is not null, Parts.Settings.TypingRest, _opened);
        }
        catch (Exception problem) when (Store.IsStorageProblem(problem))
        {
            Parts.Platform.Report(problem);
            Say(Words.NotSaved, Tone.Bad);
            _saveTimer.Change(Parts.Settings.ShortestPause, Timeout.InfiniteTimeSpan); // it stays typed, and is tried again
            return;
        }
        if (Notice == Words.NotSaved)
        {
            Say("");
        }
        _dirty = false;
        _seen = Editable(_document);
        _sendTimer.Change(Parts.Settings.TypingRest + TimeSpan.FromMilliseconds(200), Timeout.InfiniteTimeSpan);
    }

    private void StopTimers()
    {
        _saveTimer.Change(Timeout.InfiniteTimeSpan, Timeout.InfiniteTimeSpan);
        _sendTimer.Change(Timeout.InfiniteTimeSpan, Timeout.InfiniteTimeSpan);
    }

    private void ShowChoices(DocumentOut now, IReadOnlyList<CustomerOut> customers, IReadOnlyList<PriceOut> items, IReadOnlyList<TaxRateOut> rates)
    {
        _rates = rates;
        var used = Lines.Select(l => l.Line).Concat(now.Lines).Where(l => l.TaxRateId is { } id && rates.All(r => r.Id != id)).DistinctBy(l => l.TaxRateId);
        Rates.Update([new PickItem(Guid.Empty, "No tax"), .. rates.OrderBy(r => r.Name, StringComparer.CurrentCulture).Select(r => new PickItem(r.Id, $"{r.Name} {r.Percent}%")),
            .. used.Select(l => new PickItem(l.TaxRateId!.Value, $"{l.TaxName} {l.TaxPercent}%, removed from your list"))]);
        foreach (var line in Lines)
        {
            line.ShowRate();
        }
        Customers.Update([new PickItem(Guid.Empty, "No customer yet"), .. customers.OrderBy(c => c.Name, StringComparer.CurrentCulture).Select(c => new PickItem(c.Id, c.Name, c.Company))]);
        Customer = Customers.Pick((_document ?? now).CustomerId);
        PriceItems.Update([.. items.OrderBy(i => i.Name, StringComparer.CurrentCulture).Select(i => new PickItem(i.Id, i.Name, $"{Amounts.Write(i.Price, now.Currency)} {i.Unit}"))]);
    }

    private void ShowFields(DocumentOut now)
    {
        Customer = Customers.Pick(now.CustomerId);
        (About, Notes, Days) = (now.About, now.Notes, now.Days.ToString(CultureInfo.InvariantCulture));
        DaysLabel = now.Kind == DocumentKinds.Quote ? "Valid for (days)" : "To be paid within (days)";
        ShowsSupplyDay = now.Kind == DocumentKinds.Invoice;
        SupplyOn = now.SupplyOn is { } day ? new DateTimeOffset(day.ToDateTime(TimeOnly.MinValue)) : null;
        while (Lines.Count > now.Lines.Count)
        {
            Lines.RemoveAt(Lines.Count - 1);
        }
        for (var i = 0; i < now.Lines.Count; i++)
        {
            if (i == Lines.Count)
            {
                Lines.Add(new LineEditor(this, now.Lines[i]));
            }
            else
            {
                Lines[i].Read(now.Lines[i]);
            }
        }
    }

    private void ShowHeard(DocumentOut now)
    {
        IsByAi = now.MadeBy == "ai";
        HeardText = now.Heard?.Text ?? "";
        HeardCustomer = now.Heard is { Customer.Length: > 0 } heard ? $"Customer heard: {heard.Customer}" : "";
        Doubts.Clear();
        foreach (var doubt in now.Heard?.Doubts ?? [])
        {
            Doubts.Add(doubt);
        }
        OnPropertyChanged(nameof(HasDoubts));
        foreach (var line in Lines)
        {
            line.ShowHeard(now.Heard?.Lines.FirstOrDefault(h => h.Line == line.Id));
        }
        HasSuggestion = CanEdit && now.Suggestion is { Lines.Count: > 0 } suggested && !suggested.Lines.All(s => Lines.Any(l => l.Id == s.Line))
            && Parts.Store.Read(w => w.Kept(Names.Suggestion(_id))) != MarkOf(suggested);
        SuggestedLines.Clear();
        foreach (var line in now.Suggestion?.Lines ?? [])
        {
            SuggestedLines.Add($"{Words.Quantity(line.Quantity ?? "1", line.Unit ?? "")} × {line.Name}" + (line.Unsure || !line.Matched ? " (not sure)" : ""));
        }
    }

    private void ShowSums(DocumentOut now, bool isNotFinal)
    {
        List<SumRow> rows = now.Taxes.Count == 0 ? [] : [new("Without tax", Amounts.Write(now.Net, now.Currency))];
        rows.AddRange(now.Taxes.Select(t => new SumRow($"Tax {t.Percent}%", Amounts.Write(t.Tax, now.Currency))));
        if (!rows.SequenceEqual(Sums))
        {
            Sums.Clear();
            foreach (var row in rows)
            {
                Sums.Add(row);
            }
        }
        Total = Amounts.Write(now.Total, now.Currency);
        IsNotFinal = isNotFinal;
    }

    partial void OnCustomerChanged(PickItem? value)
    {
        if (value is not null)
        {
            Edited();
        }
    }

    partial void OnAboutChanged(string value) => Edited();

    partial void OnNotesChanged(string value) => Edited();

    partial void OnDaysChanged(string value) => Edited();

    partial void OnSupplyOnChanged(DateTimeOffset? value) => Edited();
}
