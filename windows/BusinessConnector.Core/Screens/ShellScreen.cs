using BusinessConnector.Core.Data;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

/// <summary>The frame around every page: who is signed in, what waits, and what needs the owner.</summary>
public sealed partial class ShellScreen(Parts parts) : Screen(parts)
{
    private bool _remindersSeen;
    private string _notifiedOn = ""; // when the disk is full, only this remembers it
    private Place? _place;
    private SyncState? _settled;

    /// <summary>Set by the window: asks the open page before the welcome page covers it.</summary>
    public Func<Task<bool>>? MayLeave { get; set; }

    [ObservableProperty]
    public partial bool HasData { get; set; }

    [ObservableProperty]
    public partial string Business { get; set; } = "";

    [ObservableProperty]
    public partial string Email { get; set; } = "";

    [ObservableProperty]
    public partial int NeedsYou { get; set; }

    [ObservableProperty]
    public partial int RequestsWaiting { get; set; }

    [ObservableProperty]
    public partial int RemindersDue { get; set; }

    /// <summary>One line that always says whether the work is safe on the server.</summary>
    [ObservableProperty]
    public partial string Status { get; set; } = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasBanner))]
    public partial string Banner { get; set; } = "";

    [ObservableProperty]
    public partial Tone BannerTone { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasBannerButton))]
    public partial string BannerButton { get; set; } = "";

    [ObservableProperty]
    public partial bool IsSyncing { get; set; }

    public bool HasBanner => Banner.Length > 0;
    public bool HasBannerButton => BannerButton.Length > 0;

    /// <summary>The window shows the welcome page while this is true.</summary>
    [ObservableProperty]
    public partial bool ShowsWelcome { get; set; }

    [RelayCommand]
    private async Task SyncNowAsync()
    {
        var state = await Parts.Engine.SyncAsync(withExtras: true);
        if (state.Phase == Phase.Idle)
        {
            Parts.Engine.Nudge();
        }
    }

    [RelayCommand]
    private async Task BannerActionAsync()
    {
        switch (Parts.Engine.State.Phase)
        {
            case Phase.SignedOut:
                ShowsWelcome = MayLeave is not { } ask || await ask();
                break;
            case Phase.UpdateNeeded:
                break;
            default:
                Parts.Navigator.Go(NeedsYou > 0 ? new Place.NeedsYou() : new Place.Reminders());
                break;
        }
    }

    /// <summary>The first page. What is due now comes first, once a day.</summary>
    public Place StartPlace()
    {
        if (RemindersDue == 0 || Parts.Store.Read(w => w.Kept(Names.DueShownOn)) == Today)
        {
            return new Place.Documents();
        }
        KeepTyped(Names.DueShownOn, Today, isQuiet: true);
        return new Place.Reminders();
    }

    /// <summary>The window tells which page is open, so that the frame does not repeat what that page says.</summary>
    public void Opens(Place place)
    {
        _place = place;
        _remindersSeen |= place is Place.Reminders;
        Load();
    }

    /// <summary>Something could not be written to this PC, and no page said so.</summary>
    public void CouldNotSave(Exception problem) => Say(Words.OfStorage(problem), Tone.Bad);

    /// <summary>The welcome page is done.</summary>
    public void SignedIn()
    {
        ShowsWelcome = false;
        Load();
        Parts.Engine.Nudge();
    }

    protected override void Opened()
    {
        // Also when tokens came but the app ended before it knew whose they were.
        ShowsWelcome = Parts.Session.SignedIn ? !Parts.Store.Read(w => w.IsClaimedBy(Parts.Session.Data)) : !HasData;
        if (Parts.CopyWasDamaged)
        {
            Say("The copy on this PC was damaged and was put aside. Everything that the server has is loaded again. Changes that were not sent yet may be missing.", Tone.Bad);
        }
        Parts.Engine.Start();
    }

    protected override void Load()
    {
        var (state, seen) = (Parts.Engine.State, Parts.Store.Read(Look));
        HasData = seen.HasData;
        Business = seen.Name.Length > 0 ? seen.Name : Parts.Session.Data?.Business ?? "";
        Email = Parts.Session.Data?.Email ?? "";
        IsSyncing = state.Phase == Phase.Working;
        (NeedsYou, RequestsWaiting, RemindersDue) = (seen.NeedsYou, seen.Requests, seen.Reminders);
        // During the short time of one round the words of the last one stay, so that nothing flickers.
        _settled = state.Phase == Phase.Working ? _settled ?? new SyncState(Phase.Idle) : state;
        state = _settled;
        Status = state.Phase switch
        {
            Phase.SignedOut => seen.Waiting == 0 ? "Signed out" : $"Signed out. {Changes(seen.Waiting)} saved on this PC",
            Phase.UpdateNeeded => "Update needed",
            Phase.NoSignal => seen.Waiting == 0 ? "No connection" : $"No connection. {Changes(seen.Waiting)} saved on this PC",
            Phase.Trouble => state.Words,
            _ when seen.Waiting > 0 => $"{Changes(seen.Waiting)} saved on this PC, being sent",
            _ when seen.Unfinished > 0 => $"{Words.Count(seen.Unfinished, "draft is", "drafts are")} not finished and only on this PC",
            _ when seen.Parked > 0 => "Everything else is saved on the server",
            _ => "Everything is saved on the server",
        };
        (BannerTone, Banner, BannerButton) = state.Phase switch
        {
            Phase.SignedOut when !ShowsWelcome => (Tone.Wait, Words.SignedOut, "Sign in"),
            Phase.UpdateNeeded => (Tone.Wait, Words.UpdateNeeded, ""),
            _ when seen.MustConfirmNumbers && _place is not (Place.NeedsYou or Place.TakeBack) => (Tone.Wait, "The server was restored from a backup. Confirm your last numbers before you issue anything.", "Look"),
            _ when seen.NeedsYou > 0 && _place is not (Place.NeedsYou or Place.TakeBack) => (Tone.Wait, seen.NeedsYou == 1 ? "One thing needs you." : $"{seen.NeedsYou} things need you.", "Look"),
            _ when Parts.IsStorageLow => (Tone.Wait, Words.StorageLow, ""),
            Phase.NoSignal => (Tone.Plain, Words.NoSignal, ""),
            _ when seen.Reminders > 0 && !_remindersSeen => (Tone.Plain, Due(seen.Reminders), "Look"),
            _ => (Tone.Plain, "", ""),
        };
        NotifyOnce(seen.Reminders);
    }

    private static string Changes(int count) => Words.Count(count, "change", "changes");

    private static (bool HasData, string Name, int Waiting, int NeedsYou, int Parked, int Unfinished, int Requests, int Reminders, bool MustConfirmNumbers) Look(Store.Work w)
    {
        var entries = w.Entries();
        var profile = w.Profile();
        var restore = w.Kept<RestoreState>(Names.Restore);
        var checks = (restore is { ChecksOpen: true } ? 1 + restore.Checks.Count : 0) + (Names.DetailsLost(w) is null ? 0 : 1);
        return (
            profile is not null,
            profile is null ? "" : profile.TradingName.Length > 0 ? profile.TradingName : profile.LegalName,
            entries.Count(e => e.State == EntryStates.Waiting),
            entries.Count(e => e.State == EntryStates.Parked) + checks,
            entries.Count(e => e.State == EntryStates.Parked),
            entries.Count(e => e.State == EntryStates.Unfinished),
            w.Kept<Requests>(Names.Requests)?.List.Count(r => r.Waiting) ?? 0,
            w.Kept<Reminders>(Names.Reminders)?.List.Count ?? 0,
            restore?.Numbers.Any(n => !n.Confirmed) == true);
    }

    /// <summary>One notification a day, without names or amounts. The list is in the app.</summary>
    private void NotifyOnce(int due)
    {
        if (due == 0 || _notifiedOn == Today || Parts.Store.Read(w => w.Kept(Names.NotifiedOn)) == Today)
        {
            return;
        }
        _notifiedOn = Today;
        KeepTyped(Names.NotifiedOn, Today, isQuiet: true);
        Parts.Platform.Notify(Words.AppName, Due(due));
    }

    private string Today => Parts.Clock.Local.ToLocalTime().ToString("yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture);

    private static string Due(int count) => count == 1 ? "One quote or invoice waits for a reminder." : $"{count} quotes or invoices wait for a reminder.";
}
