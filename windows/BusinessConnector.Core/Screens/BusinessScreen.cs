using System.Collections.ObjectModel;
using System.Globalization;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

/// <summary>What stands on every paper. Payment words, tax number and legal name need the owner's unlock.</summary>
public sealed partial class BusinessScreen(Parts parts, bool bringsBack = false) : FormScreen(parts)
{
    private readonly bool _bringsBack = bringsBack;
    private bool _isTypedIn;
    private static readonly Dictionary<string, string> FieldNames = new()
    {
        ["legal_name"] = "Legal name", ["trading_name"] = "Trading name", ["address"] = "Address", ["legal_address"] = "Registered address",
        ["email"] = "Email", ["phone"] = "Phone", ["tax_label"] = "Name of the tax number", ["tax_number"] = "Tax number", ["currency"] = "Currency",
        ["prices_include_tax"] = "Prices include tax", ["payment_words"] = "How to pay", ["terms"] = "Terms", ["sign_off"] = "Greeting under messages",
        ["quote_valid_days"] = "Quotes are valid for (days)", ["invoice_due_days"] = "Invoices are due after (days)",
        ["remind_quote_days"] = "Remind of quotes after (days)", ["remind_invoice_days"] = "Remind of invoices after (days)",
        ["messages"] = "Own message texts", ["customer_source"] = "Customers come from",
    };

    private ProfileOut? _read;
    private OpenedOn? _opened;
    private ProfileOut? _wanted;
    private object[] _sent = []; // the fields as they were when the owner pressed Save
    private Problem? _asked;
    private Tap? _open;

    public static string FieldName(string field) => FieldNames.GetValueOrDefault(field, field);

    public ObservableCollection<string> Currencies { get; } = [];
    public ObservableCollection<Difference> Changes { get; } = [];

    [ObservableProperty]
    public partial string LegalName { get; set; } = "";

    [ObservableProperty]
    public partial string TradingName { get; set; } = "";

    [ObservableProperty]
    public partial string Address { get; set; } = "";

    [ObservableProperty]
    public partial string LegalAddress { get; set; } = "";

    [ObservableProperty]
    public partial string Email { get; set; } = "";

    [ObservableProperty]
    public partial string Phone { get; set; } = "";

    [ObservableProperty]
    public partial string TaxLabel { get; set; } = "";

    [ObservableProperty]
    public partial string TaxNumber { get; set; } = "";

    [ObservableProperty]
    public partial string Currency { get; set; } = "";

    [ObservableProperty]
    public partial bool PricesIncludeTax { get; set; }

    [ObservableProperty]
    public partial string PaymentWords { get; set; } = "";

    [ObservableProperty]
    public partial string Terms { get; set; } = "";

    [ObservableProperty]
    public partial string SignOff { get; set; } = "";

    [ObservableProperty]
    public partial string QuoteValidDays { get; set; } = "";

    [ObservableProperty]
    public partial string InvoiceDueDays { get; set; } = "";

    [ObservableProperty]
    public partial string RemindQuoteDays { get; set; } = "";

    [ObservableProperty]
    public partial string RemindInvoiceDays { get; set; } = "";

    [ObservableProperty]
    public partial string SendQuote { get; set; } = "";

    [ObservableProperty]
    public partial string SendInvoice { get; set; } = "";

    [ObservableProperty]
    public partial string ChaseQuote { get; set; } = "";

    [ObservableProperty]
    public partial string ChaseInvoice { get; set; } = "";

    [ObservableProperty]
    public partial bool FromHubSpot { get; set; }

    /// <summary>The card with exactly what will be approved.</summary>
    [ObservableProperty]
    public partial bool AsksApproval { get; set; }

    [ObservableProperty]
    public partial bool CanRepeat { get; set; }

    [ObservableProperty]
    public partial bool IsLoaded { get; set; }

    public string ApproveWords => Parts.Approvals.CanApproveHere ? "Approve with Windows Hello" : "Change it on the web page";

    protected override string Typed => string.Join('\u001f', LegalName, TradingName, Address, LegalAddress, Email, Phone, TaxLabel, TaxNumber, Currency,
        PricesIncludeTax, PaymentWords, Terms, SignOff, QuoteValidDays, InvoiceDueDays, RemindQuoteDays, RemindInvoiceDays, SendQuote, SendInvoice,
        ChaseQuote, ChaseInvoice, FromHubSpot);

    [RelayCommand]
    private Task ApproveAsync() => TryAsync(async () =>
    {
        if (_asked is not { Fingerprint: { } fingerprint } || _wanted is not { } wanted)
        {
            return;
        }
        if (!Parts.Approvals.CanApproveHere)
        {
            await OpenPageAsync(wanted);
            return;
        }
        if (await Parts.Approvals.UnlockAsync(Approving.Details, Approving.ProfileTarget, fingerprint) is { } tap)
        {
            await SendAsync(wanted, tap);
        }
        else
        {
            Say(Words.NotUnlocked, Tone.Wait);
        }
    });

    [RelayCommand]
    private Task RepeatAsync() => TryAsync(async () =>
    {
        if (_open is { } tap && _wanted is { } wanted)
        {
            await SendAsync(wanted, tap);
        }
    });

    [RelayCommand]
    private void DoNotApprove()
    {
        (AsksApproval, CanRepeat, _asked) = (false, false, null);
        Say("Nothing was changed on the server yet.");
    }

    protected override void AfterSave()
    {
        if (!AsksApproval)
        {
            Say(_wanted is null ? "Saved." : "", Tone.Good);
        }
    }

    protected override void Load()
    {
        var ((now, opened), config) = Parts.Store.Read(w => (Read(w), w.Kept<Config>(Names.Config)));
        Title = "Business details";
        if (now is null)
        {
            return;
        }
        IsLoaded = true;
        foreach (var currency in (config?.Currencies ?? []).Append(now.Currency).Distinct().Where(c => !Currencies.Contains(c)))
        {
            Currencies.Add(currency);
        }
        if (IsTouched || AsksApproval || IsBusy)
        {
            return;
        }
        (_read, _opened) = (now, opened);
        Show(now);
        Remember();
        if (_bringsBack && !_isTypedIn && Parts.Store.Read(Names.DetailsLost) is { } held)
        {
            // Typed in for the owner, but nothing is sent before Save and the approval.
            (LegalName, TaxNumber, PaymentWords) = (held.LegalName, held.TaxNumber, held.PaymentWords);
            Say("These are the payment words, tax number and legal name from before the restore. Check them, then press Save and approve.", Tone.Wait);
        }
        _isTypedIn = true;
    }

    private static (ProfileOut? Now, OpenedOn? Opened) Read(Store.Work w) => w.Profile() is { } now ? (now, OpenedOn.Now(w, Kinds.Profile, now.Id)) : (null, null);

    protected override bool Keep()
    {
        if (_read is not { } read || Build(read) is not { } wanted)
        {
            return false;
        }
        var isSensitive = wanted.LegalName != read.LegalName || wanted.TaxNumber != read.TaxNumber || wanted.PaymentWords != read.PaymentWords;
        if (!isSensitive)
        {
            _wanted = null;
            Parts.Edits.Save(wanted, _opened);
            return true;
        }
        var sent = Values;
        _ = TryAsync(() =>
        {
            _sent = sent; // not when an earlier save still waits for its answer
            return AskAsync(wanted);
        });
        return false; // it stays typed until it is approved
    }

    /// <summary>The server names what needs the unlock. Nothing is saved by asking.</summary>
    private async Task AskAsync(ProfileOut wanted)
    {
        await Parts.Engine.SyncAsync(withExtras: false);
        if (Parts.Store.Read(w => w.Entries(Kinds.Profile, wanted.Id).Count) > 0)
        {
            Say("An earlier change of these details is not on the server yet. Connect, or look under Needs you, then save again.", Tone.Wait);
            return;
        }
        if (Parts.Store.Read(w => w.Profile()) is not { } body)
        {
            return; // signed out meanwhile
        }
        if (Contents.EditableOf(Kinds.Profile, Json.Write(body)) != Contents.EditableOf(Kinds.Profile, Json.Write(_read!)))
        {
            ShowNewer();
            return;
        }
        _wanted = wanted with { Version = body.Version };
        try
        {
            _asked = await Parts.Approvals.AskDetailsAsync(_wanted);
        }
        catch (RefusedException refused) when (refused.Problem.Code == "changed_elsewhere")
        {
            await Parts.Engine.SyncAsync(withExtras: false);
            ShowNewer();
            return;
        }
        if (_asked is null)
        {
            Finish();
            return;
        }
        var (old, fresh) = (Json.Object(body.ToIn()), Json.Object(_wanted.ToIn()));
        Changes.Clear();
        foreach (var field in _asked.Fields)
        {
            string Text(string? text) => string.IsNullOrEmpty(text) ? "empty" : text;
            Changes.Add(new Difference(FieldName(field), Text(fresh[field]?.ToString()), Text(old[field]?.ToString())));
        }
        AsksApproval = true;
        Say("");
    }

    internal void ShowNewer()
    {
        var typed = Values;
        Show(_read!);
        var before = Values;
        Values = typed;
        (AsksApproval, CanRepeat, _asked, _open) = (false, false, null, null);
        Renew(before);
        Say("These details were changed on another device. The new ones are shown, and what you typed is still here. Look at it, then save again.", Tone.Wait);
    }

    /// <summary>Shows what is in the copy now. What was typed since <paramref name="before"/> stays, also a number that is not right yet.</summary>
    private void Renew(object[] before)
    {
        var (now, opened) = Parts.Store.Read(Read);
        if (now is null)
        {
            return; // signed out meanwhile, the copy is empty
        }
        var typed = Values;
        (_read, _opened) = (now, opened);
        Show(now);
        Remember();
        Values = [.. Values.Select((shown, i) => IsSame(typed[i], before[i]) ? shown : typed[i])];
    }

    private async Task SendAsync(ProfileOut wanted, Tap tap)
    {
        _open = tap;
        var result = await Parts.Approvals.SaveDetailsAsync(wanted, tap);
        CanRepeat = result.Outcome == Outcome.NoAnswer;
        switch (result.Outcome)
        {
            case Outcome.Done:
                Finish();
                break;
            case Outcome.Changed:
                // Never repeat an old signature: ask for the newest fingerprint and show the change again.
                (AsksApproval, CanRepeat, _asked, _open) = (false, false, null, null);
                await AskAsync(wanted);
                break;
            default:
                Say(result.Words, result.Outcome == Outcome.Refused ? Tone.Bad : Tone.Wait);
                break;
        }
    }

    /// <summary>A PC without an approval key: everything else is saved here, and these three are typed on the web page.</summary>
    private async Task OpenPageAsync(ProfileOut wanted)
    {
        Parts.Edits.Save(wanted with { LegalName = _read!.LegalName, TaxNumber = _read.TaxNumber, PaymentWords = _read.PaymentWords }, _opened);
        AsksApproval = false;
        await Parts.Platform.OpenAsync(new Uri(Parts.Settings.Origin + "/business"));
        Renew(_sent);
        Parts.Engine.Watch();
        Say("Your browser is open. Change the legal name, tax number or payment words there. Everything else is saved.", Tone.Wait);
    }

    private void Finish()
    {
        (AsksApproval, CanRepeat, _asked, _open, _wanted) = (false, false, null, null, null);
        if (_bringsBack)
        {
            Parts.Edits.DropLostDetails(); // all three were on the screen, so the owner decided about them just now
        }
        Renew(_sent);
        Parts.Engine.Nudge();
        if (IsTouched)
        {
            Say("Saved. What you typed after that is not saved yet.", Tone.Wait);
        }
        else
        {
            Say("Saved. The next document shows these details once more before it is issued.", Tone.Good);
        }
    }

    private static bool IsSame(object one, object other) =>
        one is string text && other is string old ? text.ReplaceLineEndings("\n") == old.ReplaceLineEndings("\n") : Equals(one, other);

    /// <summary>Every field of this page as it stands there.</summary>
    private object[] Values
    {
        get =>
        [
            LegalName, TradingName, Address, LegalAddress, Email, Phone, TaxLabel, TaxNumber, Currency, PaymentWords, Terms, SignOff,
            QuoteValidDays, InvoiceDueDays, RemindQuoteDays, RemindInvoiceDays, SendQuote, SendInvoice, ChaseQuote, ChaseInvoice, PricesIncludeTax, FromHubSpot,
        ];
        set
        {
            var text = value.OfType<string>().ToArray();
            (LegalName, TradingName, Address, LegalAddress, Email, Phone, TaxLabel, TaxNumber) = (text[0], text[1], text[2], text[3], text[4], text[5], text[6], text[7]);
            (Currency, PaymentWords, Terms, SignOff) = (text[8], text[9], text[10], text[11]);
            (QuoteValidDays, InvoiceDueDays, RemindQuoteDays, RemindInvoiceDays) = (text[12], text[13], text[14], text[15]);
            (SendQuote, SendInvoice, ChaseQuote, ChaseInvoice) = (text[16], text[17], text[18], text[19]);
            (PricesIncludeTax, FromHubSpot) = ((bool)value[20], (bool)value[21]);
        }
    }

    private void Show(ProfileOut p)
    {
        (LegalName, TradingName, Address, LegalAddress, Email, Phone) = (p.LegalName, p.TradingName, p.Address, p.LegalAddress, p.Email, p.Phone);
        (TaxLabel, TaxNumber, Currency, PricesIncludeTax) = (p.TaxLabel, p.TaxNumber, p.Currency, p.PricesIncludeTax);
        (PaymentWords, Terms, SignOff) = (p.PaymentWords, p.Terms, p.SignOff);
        string Text(int number) => number.ToString(CultureInfo.InvariantCulture);
        (QuoteValidDays, InvoiceDueDays) = (Text(p.QuoteValidDays), Text(p.InvoiceDueDays));
        (RemindQuoteDays, RemindInvoiceDays) = (Text(p.RemindQuoteDays), Text(p.RemindInvoiceDays));
        string Own(string purpose) => p.Messages.GetValueOrDefault(purpose, "");
        (SendQuote, SendInvoice, ChaseQuote, ChaseInvoice) = (Own("send_quote"), Own("send_invoice"), Own("chase_quote"), Own("chase_invoice"));
        FromHubSpot = p.CustomerSource == "hubspot";
    }

    private ProfileOut? Build(ProfileOut read)
    {
        int? Number(string typed, int least, int most) =>
            int.TryParse(typed.Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out var number) && number >= least && number <= most ? number : null;
        var (valid, due) = (Number(QuoteValidDays, 1, Limits.Days), Number(InvoiceDueDays, 0, Limits.Days));
        var (remindQuote, remindInvoice) = (Number(RemindQuoteDays, 0, Limits.RemindDays), Number(RemindInvoiceDays, 0, Limits.RemindDays));
        Problem = valid is null || due is null ? "Type the days as whole numbers, up to 365."
            : remindQuote is null || remindInvoice is null ? "Type the reminder days as whole numbers, 0 to 90. 0 switches them off."
            : TaxLabel.Trim().Length == 0 ? "Type a name for the tax number, for example VAT number."
            : "";
        if (HasProblem)
        {
            return null;
        }
        string Clean(string text) => text.Trim().ReplaceLineEndings("\n");
        var messages = new[] { ("send_quote", SendQuote), ("send_invoice", SendInvoice), ("chase_quote", ChaseQuote), ("chase_invoice", ChaseInvoice) }
            .Where(m => m.Item2.Trim().Length > 0).ToDictionary(m => m.Item1, m => Clean(m.Item2));
        return read with
        {
            LegalName = Clean(LegalName), TradingName = Clean(TradingName), Address = Clean(Address), LegalAddress = Clean(LegalAddress), Email = Clean(Email),
            Phone = Clean(Phone), TaxLabel = Clean(TaxLabel), TaxNumber = Clean(TaxNumber), Currency = Currency, PricesIncludeTax = PricesIncludeTax,
            PaymentWords = Clean(PaymentWords), Terms = Clean(Terms), SignOff = Clean(SignOff), QuoteValidDays = valid!.Value, InvoiceDueDays = due!.Value,
            RemindQuoteDays = remindQuote!.Value, RemindInvoiceDays = remindInvoice!.Value, Messages = messages, CustomerSource = FromHubSpot ? "hubspot" : "own",
        };
    }
}
