using System.Collections.ObjectModel;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

public sealed record DeviceItem(Guid Id, string Name, string More, bool CanRemove) : IItem
{
    public string Spoken => $"{Name}, {More}";
}

public sealed partial class SettingsScreen(Parts parts, Action signedOut) : Screen(parts)
{
    public ObservableCollection<DeviceItem> Devices { get; } = [];

    [ObservableProperty]
    public partial string Account { get; set; } = "";

    [ObservableProperty]
    public partial bool AiIsOn { get; set; }

    [ObservableProperty]
    public partial string AiState { get; set; } = "";

    /// <summary>What goes to which company. AI cannot be switched on before this is on the screen.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(KnowsCompanies))]
    public partial string AiCompanies { get; set; } = "";

    [ObservableProperty]
    public partial string Recovery { get; set; } = "";

    [ObservableProperty]
    public partial Tone RecoveryTone { get; set; }

    [ObservableProperty]
    public partial string Support { get; set; } = "";

    [ObservableProperty]
    public partial string Approving { get; set; } = "";

    public bool KnowsCompanies => AiCompanies.Length > 0;
    public string Version => $"Version {Parts.Settings.VersionName} for Windows. An independent build.";

    [RelayCommand]
    private void OpenBusiness() => Parts.Navigator.Go(new Place.Business());

    [RelayCommand]
    private void OpenLicences() => Parts.Navigator.Go(new Place.Licences());

    [RelayCommand]
    private void AgreeToAi() => SwitchAi(true);

    [RelayCommand]
    private void StopAi() => SwitchAi(false);

    [RelayCommand]
    private Task OpenAccountAsync() => OpenAsync(w => w.Kept<Me>(Names.Me)?.AccountPage, "/account");

    [RelayCommand]
    private Task OpenRemovalAsync() => OpenAsync(w => w.Kept<Config>(Names.Config)?.RemovalPage, "/account/remove");

    [RelayCommand]
    private Task OpenPrivacyAsync() => OpenAsync(w => w.Kept<Config>(Names.Config)?.PrivacyPage, "/privacy");

    [RelayCommand]
    private Task OpenHelpAsync() => OpenAsync(w => w.Kept<Config>(Names.Config)?.HelpPage, "/help");

    [RelayCommand]
    private Task ExportAsync() => TryAsync(async () =>
    {
        if (await Parts.Platform.ChoosePlaceAsync("business-connector-export.zip", ".zip", "ZIP") is { } place)
        {
            Say("Everything is being collected. This can take a while.", Tone.Wait);
            await Parts.Api.DownloadAsync("/export", place);
            Say("The export was saved. It has lists that open in Excel, and your PDFs.", Tone.Good);
        }
    });

    [RelayCommand]
    private Task RemoveDeviceAsync(DeviceItem item) => TryAsync(async () =>
    {
        if (await AskAsync("Remove this device?", $"“{item.Name}” is signed out at once, and so is every browser you signed in with.", "Remove the device", "Keep it") == 0)
        {
            await Parts.Api.SendAsync(HttpMethod.Post, $"/devices/{item.Id:D}/remove", null, default);
            await LoadDevicesAsync();
        }
    });

    [RelayCommand]
    private Task SignOutAsync() => TryAsync(async () =>
    {
        var waiting = Parts.Store.Read(Names.OnlyHere);
        var words = Words.Count(waiting, "change is", "changes are");
        var answer = waiting == 0
            ? await AskAsync("Sign out?", "The copy on this PC is removed. Everything stays on the server.", "Sign out", "Stay signed in") switch { 0 => 1, _ => 2 }
            : await AskAsync("Sign out?", $"{words} only on this PC and not on the server yet.", "Sign out and keep the copy here", "Sign out and remove everything from this PC", "Stay signed in");
        if (answer > 1)
        {
            return;
        }
        var mayBeListed = false;
        if (Parts.Session.Data is { } session)
        {
            try
            {
                await Parts.Api.BeforeClaimAsync(HttpMethod.Post, $"/devices/{session.DeviceId:D}/remove");
            }
            catch (Exception problem) when (problem is NoSignalException or SignedOutException or UpdateNeededException or RefusedException or RenewalException)
            {
                // The keys go from this PC anyway, so nobody can use this device's access. When the server did not say
                // that it ended, the device stays in the list until it is removed there.
                mayBeListed = problem is not SignedOutException;
            }
        }
        await Parts.Engine.AloneAsync(async () =>
        {
            await Parts.Session.ForgetAsync();
            if (answer == 1)
            {
                Parts.Store.RemoveEverything();
                Parts.Files.RemoveAll();
            }
        });
        await Parts.Engine.SyncAsync(withExtras: false);
        if (mayBeListed)
        {
            await AskAsync("This PC may still be in your device list", $"The server could not be told that this PC signed out. Its keys are gone from here. When you are online, remove this PC on the Account page: {Parts.Settings.Origin}/account", "Close");
        }
        signedOut();
    });

    protected override void Load()
    {
        var (own, me, config, entries) = Parts.Store.Read(w => (w.Profile(), w.Kept<Me>(Names.Me), w.Kept<Config>(Names.Config), w.Entries().Any(e => e.Ask == Asks.Ai)));
        Account = me is null ? Parts.Session.Data?.Email ?? "" : $"{me.Business}\n{me.Email}";
        AiIsOn = own is { AiOn: true, AiAgreed: true };
        AiState = (AiIsOn, entries, config?.Ai) switch
        {
            (_, true, _) => Words.SavedHere,
            (true, _, { WhyNot: "ai_off" or "ai_not_set_up" } ai) => Words.Ai(ai.WhyNot),
            (true, _, { } ai) => $"On. {ai.CallsToday} of {ai.CallsADay} drafts used today.",
            (true, _, _) => "On.",
            _ => "Off. Everything else works without it.",
        };
        AiCompanies = config is null ? "" :
            $"{config.Ai.WritingCompany} gets: the words of a note that you want a draft for, with the names, units and other names in your price list (no prices). For a message: "
            + "the customer's name, the number, the total, the date, what it is for, and your business name.\n"
            + $"{config.Ai.SpeechCompany} gets: voice notes that you record on the phone, with names from your price list.\n"
            + "Nothing is sent before you agree. You check every draft, and AI never sets a price, issues or sends anything.";
        if (me is not null)
        {
            var ok = me is { CodesLeft: > 0, HasSecondContact: true };
            Recovery = $"{Words.Count(me.CodesLeft, "recovery code", "recovery codes")} left. {(me.HasSecondContact ? "A second contact is set." : "No second contact is set.")}"
                + (ok ? "" : " Without both, a lost phone can lock you out. Set them on the account page.");
            RecoveryTone = ok ? Tone.Plain : Tone.Wait;
            Support = me.SupportEmail;
        }
        Approving = Parts.Approvals.CanApproveHere
            ? "This PC approves with Windows Hello."
            : "This PC has no approval key. You approve on the web page. To use Windows Hello, set it up in Windows, then sign out and in again.";
    }

    protected override void Opened()
    {
        _ = Parts.Engine.SyncAsync(withExtras: true);
        _ = TryAsync(LoadDevicesAsync);
    }

    private async Task LoadDevicesAsync()
    {
        var all = await Parts.Api.GetAsync<Wire.Devices>("/devices");
        Devices.Update([.. all.List.Select(d => new DeviceItem(
            d.Id, d.Name + (d.ThisOne ? " (this PC)" : ""),
            $"{Words.Platform(d.Platform)}, signed in {Words.Moment(d.CreatedAt)}" + (d.LastUsed is { } used ? $", last used {Words.Moment(used)}" : ""), !d.ThisOne))]);
    }

    private void SwitchAi(bool on)
    {
        Parts.Edits.SwitchAi(on);
        Parts.Engine.Nudge();
    }

    private Task OpenAsync(Func<Store.Work, string?> page, string usual) =>
        Parts.Platform.OpenAsync(Parts.Settings.OwnPage(Parts.Store.Read(page)) ?? new Uri(Parts.Settings.Origin + usual));
}

/// <summary>The licences of what this app is built with.</summary>
public sealed class LicencesScreen(Parts parts, string path) : Screen(parts)
{
    public string Text { get; private set; } = "";

    protected override void Load() => Text = File.Exists(path) ? File.ReadAllText(path) : "";
}
