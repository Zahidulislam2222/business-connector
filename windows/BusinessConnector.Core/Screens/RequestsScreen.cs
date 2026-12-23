using System.Collections.ObjectModel;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

public sealed record RequestItem(RequestOut Request) : IItem
{
    public Guid Id => Request.Id;
    public string What => Request.What;
    public string State => Request.State + (Request.Message.Length > 0 && Request.Message.TrimEnd('.') != Request.State ? $". {Request.Message}" : "");
    public bool Waiting => Request.Waiting;
    public string Ends => Request.Waiting ? $"Ends {Words.Moment(Request.ExpiresAt)}" : "";
    public IReadOnlyList<SumRow> Details => [.. Request.Details.Where(d => d.Count == 2).Select(d => new SumRow(d[0], d[1]))];
    public string Spoken => $"{What}. {string.Join(". ", Details.Select(d => $"{d.Name}: {d.Amount}"))}. {State}";

    // Records compare lists by reference; the text of the whole request is what counts.
    public bool Equals(RequestItem? other) => other is not null && Json.Write(Request) == Json.Write(other.Request);

    public override int GetHashCode() => Id.GetHashCode();
}

/// <summary>What Claude asks for. Nothing happens before the owner approved exactly what is shown.</summary>
public sealed partial class RequestsScreen(Parts parts) : Screen(parts)
{
    public ObservableCollection<RequestItem> Items { get; } = [];

    [ObservableProperty]
    public partial bool IsEmpty { get; set; }

    [RelayCommand]
    private Task ApproveAsync(RequestItem item) => TryAsync(async () =>
    {
        Say("");
        if (await Parts.Approvals.UnlockAsync(Approving.Request, item.Id.ToString("D"), item.Request.Fingerprint) is not { } tap)
        {
            Say(Words.NotUnlocked, Tone.Wait);
            return;
        }
        var result = await Parts.Approvals.ApproveRequestAsync(tap);
        while (result.Outcome == Outcome.NoAnswer
            && await AskAsync("No answer came", result.Words, "Send the same again", "Look later") == 0)
        {
            result = await Parts.Approvals.ApproveRequestAsync(tap);
        }
        await AfterAsync(result, "Approved.");
    });

    [RelayCommand]
    private Task RefuseAsync(RequestItem item) => TryAsync(async () => await AfterAsync(await Parts.Approvals.RefuseRequestAsync(item.Request), "Refused. Nothing was done."));

    protected override void Load()
    {
        Items.Update([.. (Parts.Store.Read(w => w.Kept<Requests>(Names.Requests))?.List ?? []).Select(r => new RequestItem(r))]);
        IsEmpty = Items.Count == 0;
    }

    protected override void Opened() => _ = Parts.Engine.SyncAsync(withExtras: true);

    private async Task AfterAsync(Result result, string done)
    {
        Say(result.Outcome == Outcome.Done ? done : result.Words, result.Outcome == Outcome.Done ? Tone.Good : Tone.Wait);
        await Parts.Engine.SyncAsync(withExtras: true);
    }
}
