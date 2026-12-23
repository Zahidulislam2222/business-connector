using System.Collections.ObjectModel;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

/// <summary>"Look and issue": the whole paper from the server's own copy, and the one button that freezes it.</summary>
public sealed partial class IssueScreen(Parts parts, Guid id) : Screen(parts)
{
    private DocumentOut? _shown;
    private Tap? _open;

    public ObservableCollection<string> Missing { get; } = [];

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasPaper))]
    public partial PaperView? Paper { get; set; }

    /// <summary>Payment or tax details changed since the last document.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanIssue))]
    public partial bool DetailsChanged { get; set; }

    [ObservableProperty]
    public partial string Details { get; set; } = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanIssue))]
    public partial bool DetailsConfirmed { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanIssue))]
    public partial bool IsReady { get; set; }

    /// <summary>The answer to a tap was lost; the same tap can be sent again.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanIssue))]
    public partial bool CanRepeat { get; set; }

    [ObservableProperty]
    public partial bool WaitsForPage { get; set; }

    public bool HasPaper => Paper is not null;
    public bool HasMissing => Missing.Count > 0;

    /// <summary>Something that is missing is decided under Needs you.</summary>
    [ObservableProperty]
    public partial bool MustDecide { get; set; }

    public bool CanIssue => IsReady && !CanRepeat && (!DetailsChanged || DetailsConfirmed) && IsFree;
    public string IssueWords => Parts.Approvals.CanApproveHere ? "Issue" : "Issue on the web page";
    public string HowWords => Parts.Approvals.CanApproveHere
        ? "Windows Hello asks for you. After that the number is given and nothing can be changed."
        : "This PC has no approval key, so your browser opens the page where you issue it.";

    [RelayCommand]
    private Task LookAgainAsync() => TryAsync(LookAsync);

    [RelayCommand]
    private Task IssueAsync() => TryAsync(async () =>
    {
        if (_shown is not { } shown || !IsReady)
        {
            return;
        }
        Say("");
        if (await Parts.Approvals.UnlockAsync(Approving.Issue, id.ToString("D"), shown.Fingerprint, DetailsConfirmed) is { } tap)
        {
            await SendAsync(tap);
        }
        else
        {
            Say(Words.NotUnlocked, Tone.Wait);
        }
    });

    [RelayCommand]
    private Task RepeatAsync() => TryAsync(async () =>
    {
        if (_open is { } tap)
        {
            await SendAsync(tap);
        }
    });

    [RelayCommand]
    private void Decide() => Parts.Navigator.Go(new Place.NeedsYou());

    [RelayCommand]
    private void BackToDraft() => Parts.Navigator.Back();

    protected override void Load()
    {
        // The web page or another device issued it.
        if (Parts.Store.Read(w => w.Shown<DocumentOut>(Kinds.Document, id)) is { State: not States.Draft })
        {
            Parts.Navigator.Replace(new Place.Document(id));
        }
    }

    protected override void Opened() => _ = LookAgainAsync();

    protected override void OnPropertyChanged(System.ComponentModel.PropertyChangedEventArgs e)
    {
        base.OnPropertyChanged(e);
        if (e.PropertyName == nameof(IsBusy))
        {
            OnPropertyChanged(nameof(CanIssue));
        }
    }

    private async Task LookAsync()
    {
        IsReady = false;
        // What was typed on this PC has to be on the server first.
        for (var round = 0; round < 2 && Waiting().Count > 0; round++)
        {
            Parts.Edits.Release(Kinds.Document, id);
            var state = await Parts.Engine.SyncAsync(withExtras: false);
            if (state.Phase != Phase.Idle && Waiting().Count > 0)
            {
                Say(state.Phase == Phase.NoSignal ? "The draft is saved on this PC. Issuing needs a connection." : state.Words, Tone.Wait);
                return;
            }
        }
        if (Waiting().FirstOrDefault() is { } stuck)
        {
            Say(stuck.Kind != Kinds.Document ? $"{Words.Kind(stuck.Kind)}: a change is not on the server yet, so this paper could be wrong. Look under Needs you."
                : stuck.Words.Length > 0 ? stuck.Words : "This draft is not on the server yet. Look under Needs you.", Tone.Wait);
            return;
        }
        if (Parts.Store.Read(Names.DetailsLost) is not null)
        {
            Say("The server has older payment words, tax number or legal name since the restore. Decide on them under Needs you first.", Tone.Wait);
            return;
        }
        var answer = await Parts.Api.SendAsync(HttpMethod.Get, $"/documents/{id:D}", null, default);
        Parts.Store.Write(w =>
        {
            if (w.Entries(Kinds.Document, id).Count == 0)
            {
                w.Put(new Row(Kinds.Document, id, w.Find(Kinds.Document, id)?.Change, answer, null, false));
            }
        });
        Show(Json.Read<DocumentOut>(answer));
    }

    /// <summary>What is not on the server yet and would stand on this paper: the draft, its customer, the prices and tax
    /// rates of its lines, and the business details.</summary>
    private IReadOnlyList<Entry> Waiting() => Parts.Store.Read(w =>
    {
        HashSet<Guid> used = [id];
        if (w.Shown<DocumentOut>(Kinds.Document, id) is { } draft)
        {
            used.UnionWith(new[] { draft.CustomerId }.Concat(draft.Lines.SelectMany(l => new[] { l.ItemId, l.TaxRateId })).OfType<Guid>());
        }
        return w.Entries().Where(e => used.Contains(e.Id) || (e.Kind == Kinds.Profile && e.Ask == Asks.Put)).ToList();
    });

    private void Show(DocumentOut now)
    {
        var b = now.Business;
        var details = $"Legal name: {b.LegalName}\n{(b.TaxLabel.Length > 0 ? b.TaxLabel : "Tax number")}: {(b.TaxNumber.Length > 0 ? b.TaxNumber : "none")}\nHow to pay: {(b.PaymentWords.Length > 0 ? b.PaymentWords : "nothing written")}";
        if (!now.DetailsChanged || now.Fingerprint != _shown?.Fingerprint || details != Details)
        {
            DetailsConfirmed = false; // the tick counts only for the paper and the details it was set on
        }
        _shown = now;
        Paper = PaperView.Of(now);
        ShowMissing(now.Missing, now.CannotPrint);
        DetailsChanged = now.DetailsChanged;
        Details = details;
        IsReady = now is { State: States.Draft, Complete: true } && now.Missing.Count == 0;
    }

    private void ShowMissing(IReadOnlyList<string> codes, IReadOnlyList<string>? letters)
    {
        Missing.Clear();
        foreach (var code in codes)
        {
            Missing.Add(Words.Missing(code, letters));
        }
        OnPropertyChanged(nameof(HasMissing));
        MustDecide = Words.IsDecidedElsewhere(codes);
    }

    private async Task SendAsync(Tap tap)
    {
        _open = tap;
        var result = await Parts.Approvals.IssueAsync(tap);
        CanRepeat = result.Outcome == Outcome.NoAnswer;
        WaitsForPage = result.Outcome == Outcome.WebPage;
        switch (result.Outcome)
        {
            case Outcome.Done:
                Parts.Navigator.Replace(new Place.Document(id));
                break;
            case Outcome.Changed or Outcome.ConfirmDetails:
                // Never sign a fingerprint that was not on the screen: load, show, and wait for a new tap.
                DetailsConfirmed = false;
                await LookAsync();
                Say(result.Words, Tone.Wait);
                break;
            default:
                if (result.Missing is { Count: > 0 })
                {
                    await LookAsync(); // the fresh copy says what is missing, and names the letters
                }
                Say(result.Words, result.Outcome == Outcome.Refused ? Tone.Bad : Tone.Wait);
                break;
        }
    }
}
