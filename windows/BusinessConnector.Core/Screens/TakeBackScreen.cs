using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

/// <summary>After a restore: one lost document, all of it, and the unlock that takes it back. This is like issuing.</summary>
public sealed partial class TakeBackScreen(Parts parts, Guid id) : Screen(parts)
{
    private CheckOut? _shown;
    private Tap? _open;
    private bool _isDone;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasPaper))]
    public partial PaperView? Paper { get; set; }

    /// <summary>Letters that the new PDF would show as a box. The old paper is not changed because of them.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasLetters))]
    public partial string Letters { get; set; } = "";

    /// <summary>The answer to a tap was lost; the same tap can be sent again.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CanTake))]
    public partial bool CanRepeat { get; set; }

    public bool HasPaper => Paper is not null;
    public bool HasLetters => Letters.Length > 0;
    public bool CanTake => HasPaper && !CanRepeat && IsFree;
    public string TakeWords => Parts.Approvals.CanApproveHere ? "Take it back" : "Take it back on the web page";
    public string HowWords => Parts.Approvals.CanApproveHere
        ? "Compare it with the paper you sent. Windows Hello asks for you, and then it counts as issued again."
        : "This PC has no approval key, so your browser opens the page where you decide.";

    [RelayCommand]
    private Task LookAgainAsync() => TryAsync(LookAsync);

    [RelayCommand]
    private Task TakeAsync() => TryAsync(async () =>
    {
        if (_shown?.Fingerprint is not { Length: > 0 } fingerprint)
        {
            return;
        }
        Say("");
        if (await Parts.Approvals.UnlockAsync(Approving.Restore, id.ToString("D"), fingerprint) is { } tap)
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
    private void GoBack() => Parts.Navigator.Back();

    protected override void Load()
    {
        // Decided here, on the web page or on another device.
        if (_shown is not null && !_isDone && Find() is null)
        {
            _isDone = true;
            Parts.Engine.Nudge();
            Parts.Navigator.Back();
        }
    }

    protected override void Opened() => _ = LookAgainAsync();

    protected override void OnPropertyChanged(System.ComponentModel.PropertyChangedEventArgs e)
    {
        base.OnPropertyChanged(e);
        if (e.PropertyName is nameof(IsBusy) or nameof(Paper))
        {
            OnPropertyChanged(nameof(CanTake));
        }
    }

    private CheckOut? Find() => Parts.Store.Read(w => w.Kept<RestoreState>(Names.Restore))?.Checks.FirstOrDefault(c => c.Id == id);

    private async Task LookAsync()
    {
        var state = await Parts.Engine.LookAsync<RestoreState>("/restore", Names.Restore);
        var now = state.Checks.FirstOrDefault(c => c.Id == id);
        _shown = now ?? _shown;
        if (now?.Document is { } document)
        {
            var quote = document.FromQuoteId is { } from
                ? state.Checks.FirstOrDefault(c => c.Document?.Id == from)?.Number ?? Parts.Store.Read(w => w.Shown<DocumentOut>(Kinds.Document, from))?.Number : null;
            Paper = PaperView.Of(document, quote);
            Letters = now.CannotPrint is { Count: > 0 } letters ? $"A new PDF cannot print {Words.Letters(letters)}. It shows a box there." : "";
        }
        else if (now is null && _shown is null)
        {
            Say("This was already decided.", Tone.Wait);
        }
    }

    private async Task SendAsync(Tap tap)
    {
        _open = tap;
        var result = await Parts.Approvals.TakeBackAsync(tap);
        CanRepeat = result.Outcome == Outcome.NoAnswer;
        if (result.Outcome == Outcome.Changed)
        {
            await LookAsync(); // never sign what was not on the screen
        }
        if (result.Outcome != Outcome.Done)
        {
            Say(result.Words, result.Outcome == Outcome.Refused ? Tone.Bad : Tone.Wait);
        }
    }
}
