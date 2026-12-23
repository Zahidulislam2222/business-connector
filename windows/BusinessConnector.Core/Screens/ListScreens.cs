using System.Collections.ObjectModel;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

public sealed record RowItem(Guid Id, string Name, string More, string Right, string State, Tone Tone) : IItem
{
    public bool HasMore => More.Length > 0;
    public bool HasState => State.Length > 0;
    public string Spoken => string.Join(", ", new[] { Name, More, Right, State }.Where(t => t.Length > 0));

    internal static (string, Tone) StateOf(IEnumerable<Entry> entries)
    {
        var all = entries.ToList();
        return all.Any(e => e.State == EntryStates.Parked) ? ("Needs you", Tone.Bad) : all.Count > 0 ? (Words.SavedHere, Tone.Wait) : ("", Tone.Plain);
    }
}

public sealed partial class CustomersScreen(Parts parts) : Screen(parts)
{
    public ObservableCollection<RowItem> Items { get; } = [];

    [ObservableProperty]
    public partial string Search { get; set; } = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsEmpty))]
    public partial string Empty { get; set; } = "";

    public bool IsEmpty => Empty.Length > 0;

    [RelayCommand]
    private void Add() => Parts.Navigator.Go(new Place.Customer(null));

    [RelayCommand]
    private void Open(RowItem item) => Parts.Navigator.Go(new Place.Customer(item.Id));

    protected override void Load()
    {
        var (all, waiting) = Parts.Store.Read(w => (w.Shown<CustomerOut>(Kinds.Customer), w.Entries().Where(e => e.Kind == Kinds.Customer).ToLookup(e => e.Id)));
        Items.Update([.. all.Where(c => Lists.Has($"{c.Name} {c.Company} {c.Email} {c.Phone} {c.Address}", Search.Trim()))
            .OrderBy(c => c.Name, StringComparer.CurrentCultureIgnoreCase).Select(c =>
            {
                var (state, tone) = RowItem.StateOf(waiting[c.Id]);
                return new RowItem(c.Id, c.Name, string.Join("  ·  ", new[] { c.Company, c.Phone, c.Email }.Where(t => t.Length > 0)), "", state, tone);
            })]);
        Empty = Items.Count > 0 ? "" : all.Count == 0 ? "No customers yet. Add the first one." : "Nobody fits this search.";
    }

    partial void OnSearchChanged(string value) => Load();
}

/// <summary>A form with its own Save button. What was typed is never lost without a question.</summary>
public abstract partial class FormScreen(Parts parts) : Screen(parts)
{
    private string? _saved;

    [ObservableProperty]
    public partial string Title { get; set; } = "";

    [ObservableProperty]
    public partial bool IsNew { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasProblem))]
    public partial string Problem { get; set; } = "";

    public bool HasProblem => Problem.Length > 0;
    public bool CanRemove => !IsNew;

    /// <summary>Everything typed, as one text to compare.</summary>
    protected abstract string Typed { get; }

    protected bool IsTouched => _saved is not null && Typed != _saved;

    protected void Remember() => _saved = Typed;

    protected override void Opened()
    {
        if (_saved is null)
        {
            Remember();
        }
    }

    /// <summary>Writes the form to this PC. False when something in it is not right.</summary>
    protected abstract bool Keep();

    private bool KeepOrSay()
    {
        try
        {
            return Keep();
        }
        catch (Exception problem) when (Store.IsStorageProblem(problem))
        {
            Parts.Platform.Report(problem);
            Problem = Words.NotSaved; // it stays typed
            return false;
        }
    }

    [RelayCommand]
    private void Save()
    {
        if (KeepOrSay())
        {
            Remember();
            Parts.Engine.Nudge();
            AfterSave();
        }
    }

    protected virtual void AfterSave() => Parts.Navigator.Back();

    public override bool ClosesQuietly() => !IsTouched;

    public override async Task<bool> LeaveAsync()
    {
        if (!IsTouched)
        {
            return true;
        }
        switch (await AskAsync("Save your changes?", "You typed something that is not saved yet.", "Save", "Do not save", "Stay here"))
        {
            case 0:
                if (!KeepOrSay())
                {
                    return false;
                }
                Remember();
                Parts.Engine.Nudge();
                return true;
            case 1:
                Remember();
                return true;
            default:
                return false;
        }
    }

    protected async Task RemoveAsync(string kind, Guid id, string what)
    {
        if (await AskAsync($"Remove this {what}?", "It goes from the list on all your devices. Issued documents keep their own copy.", $"Remove the {what}", "Keep it") == 0)
        {
            Remember();
            Parts.Edits.Remove(kind, id);
            Parts.Engine.Nudge();
            Parts.Navigator.Back();
        }
    }
}

public sealed partial class CustomerScreen(Parts parts, Guid? id, Guid? forDraft) : FormScreen(parts)
{
    private readonly Guid _id = id ?? Guid.NewGuid();
    private CustomerOut? _read;
    private OpenedOn? _opened;

    [ObservableProperty]
    public partial string Name { get; set; } = "";

    [ObservableProperty]
    public partial string Company { get; set; } = "";

    [ObservableProperty]
    public partial string Email { get; set; } = "";

    [ObservableProperty]
    public partial string Phone { get; set; } = "";

    [ObservableProperty]
    public partial string Address { get; set; } = "";

    [ObservableProperty]
    public partial string Notes { get; set; } = "";

    protected override string Typed => string.Join('\u001f', Name, Company, Email, Phone, Address, Notes);

    [RelayCommand]
    private Task RemoveThisAsync() => RemoveAsync(Kinds.Customer, _id, "customer");

    protected override void Load()
    {
        var (now, opened) = Parts.Store.Read(w => (w.Shown<CustomerOut>(Kinds.Customer, _id), OpenedOn.Now(w, Kinds.Customer, _id)));
        IsNew = id is null && now is null;
        Title = IsNew ? "New customer" : now?.Name ?? "Customer";
        if (now is null)
        {
            Problem = IsNew ? "" : "This customer was removed on another device.";
            return;
        }
        if (!IsTouched)
        {
            (Name, Company, Email, Phone, Address, Notes) = (now.Name, now.Company, now.Email, now.Phone, now.Address, now.Notes);
            (_read, _opened) = (now, opened);
            Remember();
        }
    }

    protected override bool Keep()
    {
        Problem = Name.Trim().Length == 0 ? "Type the customer's name."
            : Email.Trim().Length > 0 && !System.Text.RegularExpressions.Regex.IsMatch(Email.Trim(), @"^[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+$") ? "This is not an email address."
            : "";
        if (HasProblem)
        {
            return false;
        }
        Parts.Edits.Save(new CustomerOut(
            _id, _read?.Version ?? 0, Name.Trim(), Company.Trim(), Email.Trim(), Phone.Trim(), Address.Trim().ReplaceLineEndings("\n"), Notes.Trim().ReplaceLineEndings("\n")), _opened);
        if (forDraft is { } draftId)
        {
            // The customer was made for a draft, so the draft gets it.
            var draft = Parts.Store.Read(w => w.Shown<DocumentOut>(Kinds.Document, draftId));
            var customer = Parts.Store.Read(w => w.Shown<CustomerOut>(Kinds.Customer, _id));
            if (draft is { State: States.Draft } && customer is not null)
            {
                // A line that was not finished before is not finished now.
                var isFinished = Parts.Store.Read(w => w.Entries(Kinds.Document, draftId).All(e => e.State != EntryStates.Unfinished));
                Parts.Edits.Save(draft with { CustomerId = _id, Customer = Drafts.WordsOf(customer) }, isFinished, TimeSpan.Zero);
            }
        }
        return true;
    }
}

public sealed partial class PricesScreen(Parts parts) : Screen(parts)
{
    public ObservableCollection<RowItem> Items { get; } = [];
    public ObservableCollection<RowItem> Rates { get; } = [];

    [ObservableProperty]
    public partial string Search { get; set; } = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsEmpty))]
    public partial string Empty { get; set; } = "";

    [ObservableProperty]
    public partial string TaxWords { get; set; } = "";

    public bool IsEmpty => Empty.Length > 0;

    [RelayCommand]
    private void Add() => Parts.Navigator.Go(new Place.Price(null));

    [RelayCommand]
    private void AddRate() => Parts.Navigator.Go(new Place.TaxRate(null));

    [RelayCommand]
    private void Open(RowItem item) => Parts.Navigator.Go(new Place.Price(item.Id));

    [RelayCommand]
    private void OpenRate(RowItem item) => Parts.Navigator.Go(new Place.TaxRate(item.Id));

    protected override void Load()
    {
        var (items, rates, own, waiting) = Parts.Store.Read(w => (w.Shown<PriceOut>(Kinds.Price), w.Shown<TaxRateOut>(Kinds.TaxRate), w.Profile(), w.Entries().ToLookup(e => e.Id)));
        var currency = own?.Currency ?? "GBP";
        Items.Update([.. items.Where(i => Lists.Has($"{i.Name} {i.AlsoCalled}", Search.Trim()))
            .OrderBy(i => i.Name, StringComparer.CurrentCultureIgnoreCase).Select(i =>
            {
                var (state, tone) = RowItem.StateOf(waiting[i.Id]);
                var rate = rates.FirstOrDefault(r => r.Id == i.TaxRateId);
                return new RowItem(i.Id, i.Name, rate is null ? "No tax" : $"{rate.Name} {rate.Percent}%", i.Unit.Length == 0 ? Amounts.Write(i.Price, currency) : $"{Amounts.Write(i.Price, currency)} / {i.Unit}", state, tone);
            })]);
        Rates.Update([.. rates.OrderBy(r => r.Name, StringComparer.CurrentCultureIgnoreCase).Select(r =>
        {
            var (state, tone) = RowItem.StateOf(waiting[r.Id]);
            return new RowItem(r.Id, r.Name, "", r.Percent + "%", state, tone);
        })]);
        Empty = Items.Count > 0 ? "" : items.Count == 0 ? "No prices yet. Add what you sell or do." : "Nothing fits this search.";
        TaxWords = own?.PricesIncludeTax == true ? "Prices include tax." : "Prices are without tax.";
    }

    partial void OnSearchChanged(string value) => Load();
}

public sealed partial class PriceScreen(Parts parts, Guid? id) : FormScreen(parts)
{
    private readonly Guid _id = id ?? Guid.NewGuid();
    private PriceOut? _read;
    private OpenedOn? _opened;
    private Guid _rate;
    private bool _started;

    public ObservableCollection<PickItem> Rates { get; } = [];

    [ObservableProperty]
    public partial string Name { get; set; } = "";

    [ObservableProperty]
    public partial string Unit { get; set; } = "each";

    [ObservableProperty]
    public partial string Price { get; set; } = "";

    [ObservableProperty]
    public partial PickItem? Rate { get; set; }

    [ObservableProperty]
    public partial string AlsoCalled { get; set; } = "";

    protected override string Typed => string.Join('\u001f', Name, Unit, Price, _rate, AlsoCalled);

    // A list that changes under an open box takes its choice away for a moment. That is not the owner's choice.
    partial void OnRateChanged(PickItem? value) => _rate = value?.Id ?? _rate;

    [RelayCommand]
    private Task RemoveThisAsync() => RemoveAsync(Kinds.Price, _id, "price");

    protected override void Load()
    {
        var (now, rates, opened) = Parts.Store.Read(w => (w.Shown<PriceOut>(Kinds.Price, _id), w.Shown<TaxRateOut>(Kinds.TaxRate), OpenedOn.Now(w, Kinds.Price, _id)));
        var wasTouched = IsTouched && _read is not null;
        Rates.Update([new PickItem(Guid.Empty, "No tax"), .. rates.OrderBy(r => r.Name, StringComparer.CurrentCulture).Select(r => new PickItem(r.Id, $"{r.Name} {r.Percent}%"))]);
        Rate = Rates.Pick(_rate);
        IsNew = id is null && now is null;
        Title = IsNew ? "New price" : now?.Name ?? "Price";
        if (now is null)
        {
            Problem = IsNew ? "" : "This price was removed on another device.";
            if (IsNew && !_started)
            {
                _started = true;
                Rate = Rates.Count == 2 ? Rates[1] : Rates[0];
                Remember();
            }
            return;
        }
        if (!wasTouched)
        {
            (Name, Unit, Price, AlsoCalled) = (now.Name, now.Unit, Amounts.WritePlain(now.Price), now.AlsoCalled);
            Rate = Rates.Pick(now.TaxRateId);
            (_read, _opened) = (now, opened);
            Remember();
        }
    }

    protected override bool Keep()
    {
        var price = Amounts.ReadMoney(Price, Parts.Store.Read(w => w.Profile())?.Currency ?? "GBP");
        Problem = Name.Trim().Length == 0 ? "Type a name." : Unit.Trim().Length == 0 ? "Type a unit, for example each or hour."
            : Price.Trim().Length == 0 ? "Type a price like 45.00."
            : price is null ? "This price cannot be read. Type it like 45.00 or 1,250.00." : "";
        if (HasProblem)
        {
            return false;
        }
        Parts.Edits.Save(new PriceOut(
            _id, _read?.Version ?? 0, Name.Trim(), Unit.Trim(), price!.Value, _rate == Guid.Empty ? null : _rate, AlsoCalled.Trim()), _opened);
        return true;
    }
}

public sealed partial class TaxRateScreen(Parts parts, Guid? id) : FormScreen(parts)
{
    private readonly Guid _id = id ?? Guid.NewGuid();
    private TaxRateOut? _read;
    private OpenedOn? _opened;

    [ObservableProperty]
    public partial string Name { get; set; } = "";

    [ObservableProperty]
    public partial string Percent { get; set; } = "";

    protected override string Typed => string.Join('\u001f', Name, Percent);

    [RelayCommand]
    private Task RemoveThisAsync() => RemoveAsync(Kinds.TaxRate, _id, "tax rate");

    protected override void Load()
    {
        var (now, opened) = Parts.Store.Read(w => (w.Shown<TaxRateOut>(Kinds.TaxRate, _id), OpenedOn.Now(w, Kinds.TaxRate, _id)));
        IsNew = id is null && now is null;
        Title = IsNew ? "New tax rate" : now?.Name ?? "Tax rate";
        if (now is null)
        {
            Problem = IsNew ? "" : "This tax rate was removed on another device.";
        }
        else if (!IsTouched)
        {
            (Name, Percent) = (now.Name, now.Percent);
            (_read, _opened) = (now, opened);
            Remember();
        }
    }

    protected override bool Keep()
    {
        var percent = Amounts.ReadPercent(Percent);
        Problem = Name.Trim().Length == 0 ? "Type a name, for example VAT." : percent is null ? "This percentage cannot be read. Type a number from 0 to 100, like 20 or 17.5." : "";
        if (HasProblem)
        {
            return false;
        }
        Parts.Edits.Save(new TaxRateOut(_id, _read?.Version ?? 0, Name.Trim(), percent!), _opened);
        return true;
    }
}

public sealed record NoteItem(Guid Id, string Text, string When, string State, Tone Tone, bool CanTry, bool CanStop, Guid? Draft, string Heard, bool HasFiles) : IItem
{
    public bool HasDraft => Draft is not null;
    public bool HasHeard => Heard.Length > 0;
    public string Spoken => $"Note from {When}: {Text}. {State}";
}

/// <summary>Typed notes, and the notes that came from the phone. A note can become a draft with AI.</summary>
public sealed partial class NotesScreen(Parts parts) : Screen(parts)
{
    public ObservableCollection<NoteItem> Items { get; } = [];
    public ObservableCollection<PickItem> Customers { get; } = [];

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanSave))]
    public partial string Text { get; set; } = "";

    [ObservableProperty]
    public partial PickItem? Customer { get; set; }

    [ObservableProperty]
    public partial bool WantsDraft { get; set; } = true;

    [ObservableProperty]
    public partial bool CanUseAi { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasAiWords))]
    public partial string AiWords { get; set; } = "";

    [ObservableProperty]
    public partial bool IsEmpty { get; set; }

    public bool CanSave => Text.Trim().Length > 0;
    public bool HasAiWords => AiWords.Length > 0;

    [RelayCommand]
    private void Save()
    {
        if (CanSave)
        {
            Parts.Edits.AddNote(Text.Trim().ReplaceLineEndings("\n"), _customer == Guid.Empty ? null : _customer, WantsDraft && CanUseAi);
            Parts.Store.Write(w => w.Keep(Names.TypedNote, null));
            Text = "";
            Customer = Customers.FirstOrDefault();
            Parts.Engine.Nudge();
            Say("The note is saved on this PC.", Tone.Good);
        }
    }

    [RelayCommand]
    private void OpenDraft(NoteItem item)
    {
        if (item.Draft is { } draft)
        {
            Parts.Navigator.Go(DocumentsScreen.PlaceOf(Parts, draft));
        }
    }

    [RelayCommand]
    private void TryAgain(NoteItem item)
    {
        Parts.Edits.TryNoteAgain(item.Id);
        Parts.Engine.Nudge();
    }

    [RelayCommand]
    private void Stop(NoteItem item)
    {
        Parts.Edits.StopNote(item.Id);
        Parts.Engine.Nudge();
    }

    [RelayCommand]
    private async Task RemoveAsync(NoteItem item)
    {
        if (await AskAsync("Remove this note?", "The note goes with its voice and photos on all your devices. A draft made from it stays.", "Remove the note", "Keep it") == 0)
        {
            Parts.Edits.Remove(Kinds.Capture, item.Id);
            Parts.Engine.Nudge();
        }
    }

    private Guid _customer;

    partial void OnCustomerChanged(PickItem? value) => _customer = value?.Id ?? _customer;

    protected override void Load()
    {
        var (notes, customers, config, own, waiting, documents, typed) = Parts.Store.Read(w => (
            w.Shown<CaptureOut>(Kinds.Capture), w.Shown<CustomerOut>(Kinds.Customer), w.Kept<Config>(Names.Config), w.Profile(),
            w.Entries().Where(e => e.Kind == Kinds.Capture).ToLookup(e => e.Id),
            w.All(Kinds.Document).Where(r => r.Shown is not null).Select(r => r.Id).ToHashSet(), w.Kept(Names.TypedNote)));
        if (Text.Length == 0 && typed is not null && !_isUnsaved)
        {
            Text = typed;
        }
        Customers.Update([new PickItem(Guid.Empty, "No customer"), .. customers.OrderBy(c => c.Name, StringComparer.CurrentCulture).Select(c => new PickItem(c.Id, c.Name, c.Company))]);
        Customer = Customers.Pick(_customer);
        // The owner's own switch counts at once; the server's reasons come with the settings.
        var why = own is { AiAgreed: false } ? "ai_not_agreed" : own is { AiOn: false } ? "ai_switched_off"
            : config is null || config.Ai.WhyNot is "ai_not_agreed" or "ai_switched_off" ? "" : config.Ai.WhyNot;
        (CanUseAi, AiWords) = (why.Length == 0, why.Length == 0 ? "" : Words.Ai(why));
        Items.Update([.. notes.OrderByDescending(n => n.RecordedAt).Select(n =>
        {
            var entries = waiting[n.Id].ToList();
            var parked = entries.FirstOrDefault(e => e.State == EntryStates.Parked);
            var words = parked?.Words ?? (entries.Count > 0 ? Words.SavedHere : Words.Note(n));
            var tone = parked is not null ? Tone.Bad : n.State is "drafted" ? Tone.Good : n.State is "kept" ? Tone.Plain : Tone.Wait;
            return new NoteItem(
                n.Id, n.Text.Length > 0 ? n.Text : n.VoiceId is not null ? "Voice note from the phone" : "Photos from the phone", Words.Moment(n.RecordedAt), words, tone,
                entries.Count == 0 && n.State is "paused" or "failed" or "kept" && (n.Text.Length > 0 || n.VoiceId is not null), n.State == "working",
                n.DocumentId is { } d && documents.Contains(d) ? d : null, n.Heard, n.VoiceId is not null || n.PhotoIds.Count > 0);
        })]);
        IsEmpty = Items.Count == 0;
    }

    private bool _isUnsaved;

    partial void OnTextChanged(string value) => _isUnsaved = !KeepTyped(Names.TypedNote, value.Length == 0 ? null : value);

    public override bool ClosesQuietly() => !_isUnsaved || !(_isUnsaved = !KeepTyped(Names.TypedNote, Text.Length == 0 ? null : Text));

    public override Task<bool> LeaveAsync() => LeaveTypedAsync();
}

public sealed record ReminderItem(Guid Id, string Title, string About, string Total, string Purpose) : IItem
{
    public string Spoken => $"{Title}, {About}, {Total}";
}

public sealed partial class RemindersScreen(Parts parts) : Screen(parts)
{
    public ObservableCollection<ReminderItem> Items { get; } = [];

    [ObservableProperty]
    public partial bool IsEmpty { get; set; }

    [ObservableProperty]
    public partial bool MarksMayBeMissing { get; set; }

    [RelayCommand]
    private void Open(ReminderItem item) => Parts.Navigator.Go(new Place.Document(item.Id));

    [RelayCommand]
    private void Write(ReminderItem item) => Parts.Navigator.Go(new Place.Message(item.Id, item.Purpose));

    protected override void Load()
    {
        var (all, shown) = Parts.Store.Read(w => (w.Kept<Reminders>(Names.Reminders), w.Shown<DocumentOut>(Kinds.Document).ToDictionary(d => d.Id)));
        // A document that was marked on this PC a moment ago needs no reminder, also before the server says so.
        var due = (all?.List ?? []).Where(r => !shown.TryGetValue(r.DocumentId, out var d) || d.State == States.Issued);
        Items.Update([.. due.Select(r =>
        {
            var isQuote = r.Kind == "quote_unanswered";
            var days = Words.Count(r.Days, "day", "days");
            return new ReminderItem(
                r.DocumentId, $"{(isQuote ? "Quote" : "Invoice")} {r.Number}, {r.Customer}", isQuote ? $"No answer for {days}" : $"{days} late",
                Amounts.Write(r.Total, r.Currency), isQuote ? "chase_quote" : "chase_invoice");
        })]);
        IsEmpty = Items.Count == 0;
        MarksMayBeMissing = all?.MarksMayBeMissing == true;
    }
}

public sealed record ActivityItem(long Number, string When, string Who, string What, string Outcome) : IItem
{
    public Guid Id { get; } = new((int)(Number >> 32), 0, 0, BitConverter.GetBytes(Number));
    public string Spoken => $"{When}, {Who}: {What}, {Outcome}";
}

public sealed partial class ActivityScreen(Parts parts) : Screen(parts)
{
    private long? _older;

    public ObservableCollection<ActivityItem> Items { get; } = [];

    [ObservableProperty]
    public partial bool HasOlder { get; set; }

    [ObservableProperty]
    public partial bool IsEmpty { get; set; }

    [RelayCommand]
    private Task OlderAsync() => TryAsync(async () =>
    {
        if (_older is { } before)
        {
            Add(await Parts.Api.GetAsync<ActivityPage>(string.Create(System.Globalization.CultureInfo.InvariantCulture, $"/activity?before={before}")));
        }
    });

    [RelayCommand]
    private Task RefreshAsync() => TryAsync(async () =>
    {
        var page = await Parts.Engine.LookAsync<ActivityPage>("/activity", Names.Activity);
        Items.Clear();
        Add(page);
    });

    protected override void Load()
    {
        if (Items.Count == 0 && Parts.Store.Read(w => w.Kept<ActivityPage>(Names.Activity)) is { } page)
        {
            Add(page);
        }
        IsEmpty = Items.Count == 0 && !IsBusy;
    }

    protected override void Opened() => _ = RefreshAsync();

    private void Add(ActivityPage page)
    {
        foreach (var line in page.Lines)
        {
            Items.Add(new ActivityItem(line.Id, Words.Moment(line.At), line.Who, line.What, line.Outcome));
        }
        _older = page.Older;
        HasOlder = page.Older is not null;
        IsEmpty = Items.Count == 0;
    }
}
