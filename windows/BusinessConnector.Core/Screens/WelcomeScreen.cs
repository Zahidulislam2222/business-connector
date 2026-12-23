using BusinessConnector.Core.Net;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

/// <summary>What the app does, and the sign-in in the system's browser.</summary>
public sealed partial class WelcomeScreen(Parts parts, Action signedIn) : Screen(parts)
{
    private CancellationTokenSource? _stop;

    [ObservableProperty]
    public partial bool CanUseHello { get; set; }

    [ObservableProperty]
    public partial bool UseHello { get; set; }

    [ObservableProperty]
    public partial bool IsWaiting { get; set; }

    [ObservableProperty]
    public partial string Unsent { get; set; } = "";

    [ObservableProperty]
    public partial bool CanGoBack { get; set; }

    [RelayCommand]
    private Task SignInAsync() => TryAsync(async () =>
    {
        Say("");
        if (Parts.Session.SignedIn)
        {
            // The sign-in itself is done; only the first answers were missing, or they came at this very moment.
            if (IsClaimed)
            {
                signedIn();
            }
            else
            {
                await FinishAsync();
            }
            return;
        }
        using var stop = _stop = new CancellationTokenSource();
        IsWaiting = true;
        try
        {
            var result = await Parts.SignIn.RunAsync(Environment.MachineName, CanUseHello && UseHello, stop.Token);
            Parts.Platform.Front();
            if (result == SignInResult.Done)
            {
                await FinishAsync();
                return;
            }
            Say(result == SignInResult.Refused ? "The sign-in was refused in the browser. Nothing was changed." : "The sign-in took too long or was already used. Start again.", Tone.Wait);
        }
        catch (OperationCanceledException)
        {
            Say("The sign-in was stopped. Nothing was changed.");
        }
        finally
        {
            (_stop, IsWaiting) = (null, false);
        }
    });

    [RelayCommand]
    private void Stop() => _stop?.Cancel();

    /// <summary>Look at the copy on this PC without signing in.</summary>
    [RelayCommand]
    private void GoBack() => signedIn();

    protected override void Load()
    {
        var waiting = Parts.Store.Read(w => w.Entries().Count);
        Unsent = waiting == 0 ? "" : $"{Words.Count(waiting, "change", "changes")} on this PC will be sent after the sign-in.";
        CanGoBack = Parts.Store.Read(w => w.Profile()) is not null;
        // Tokens came, but the app ended before it knew whose they were.
        if (Parts.Session.SignedIn && !IsBusy && !IsClaimed)
        {
            _ = TryAsync(FinishAsync);
        }
    }

    protected override async void Opened()
    {
        CanUseHello = await Parts.Keys.CanApproveAsync();
        UseHello = CanUseHello;
    }

    private bool IsClaimed => Parts.Store.Read(w => w.IsClaimedBy(Parts.Session.Data));

    /// <summary>Nothing is sent before it is clear that the copy on this PC belongs to the business that signed in.</summary>
    private async Task FinishAsync()
    {
        var me = Json.Read<Me>(await Parts.Api.BeforeClaimAsync(HttpMethod.Get, "/me"));
        var profile = Json.Read<ProfileOut>(await Parts.Api.BeforeClaimAsync(HttpMethod.Get, "/profile"));
        var (known, waiting) = Parts.Store.Read(w => (w.Kept(Names.Business), Names.OnlyHere(w)));
        // What nobody owns is treated as somebody else's.
        var isOther = known != profile.Id.ToString("D");
        if (isOther && waiting > 0)
        {
            var answer = await AskAsync(
                "Another business",
                $"This PC still holds {Words.Count(waiting, "change", "changes")} of the earlier business that were never sent. If you go on as {me.Business}, they are removed for good.",
                "Remove them and go on", "Stop the sign-in");
            if (answer != 0)
            {
                await Parts.Api.BeforeClaimAsync(HttpMethod.Post, $"/devices/{Parts.Session.Data!.DeviceId:D}/remove");
                await Parts.Session.ForgetAsync();
                Say("The sign-in was stopped. The earlier business and its unsent changes are still here.");
                return;
            }
        }
        await Parts.Engine.AloneAsync(() =>
        {
            if (isOther)
            {
                Parts.Store.RemoveEverything();
                Parts.Files.RemoveAll();
            }
            Parts.Session.Name(me.Email, me.Business);
            Parts.Store.Write(w =>
            {
                w.Keep(Names.Business, profile.Id.ToString("D"));
                w.Keep(Names.ClaimedBy, Parts.Session.Data!.KeyName);
                w.Keep(Names.Me, Json.Write(me));
            });
            return Task.CompletedTask;
        });
        signedIn();
    }
}
