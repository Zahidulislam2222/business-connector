using BusinessConnector.Core.Data;
using BusinessConnector.Core.Keys;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Sync;

public enum Outcome
{
    Done,

    /// <summary>The answer was lost. Only the same request may be repeated.</summary>
    NoAnswer,

    /// <summary>This device has no approval key: the page was opened in the browser.</summary>
    WebPage,

    /// <summary>What was shown is not what the server has now.</summary>
    Changed,

    ConfirmDetails,
    NotUnlocked,
    Refused,
}

public sealed record Result(Outcome Outcome, string Words = "", IReadOnlyList<string>? Missing = null);

/// <summary>One tap of the owner: one key and one signature, used again for every repeat of this tap.</summary>
public sealed record Tap(string Command, string Target, Approval Approval, bool DetailsConfirmed = false);

/// <summary>The commands that need the owner's unlock. They are sent at once and never wait in the outbox.</summary>
public sealed class Approvals(Store store, Api api, Session session, IKeyring keys, IBrowser browser, Engine engine, AppSettings settings)
{
    public bool CanApproveHere => session.Data?.CanApprove == true;

    /// <summary>Asks for the unlock and signs exactly the fingerprint that was on the screen. Null: the owner said no.</summary>
    public async Task<Tap?> UnlockAsync(string command, string target, string fingerprint, bool detailsConfirmed = false)
    {
        var key = CanApproveHere ? await keys.FindApprovalKeyAsync(session.Data!.KeyName) : null;
        try
        {
            return new Tap(command, target, await Approving.SignAsync(key, command, target, fingerprint, Guid.NewGuid()), detailsConfirmed);
        }
        catch (NotUnlockedException)
        {
            return null;
        }
    }

    public async Task<Result> IssueAsync(Tap tap, CancellationToken stop = default)
    {
        var (id, keep) = (Guid.Parse(tap.Target), Keeper());
        return await SendAsync(
            async () =>
            {
                var answer = await api.SendAsync(
                    HttpMethod.Post, $"/documents/{id:D}/issue", Json.Write(new IssueIn(tap.Approval, tap.DetailsConfirmed)), stop);
                keep(w => w.Put(new Row(Kinds.Document, id, null, answer, null, false)));
            },
            stop);
    }

    public async Task<Result> SaveDetailsAsync(ProfileOut profile, Tap tap, CancellationToken stop = default)
    {
        var keep = Keeper();
        return await SendAsync(
            async () =>
            {
                var answer = await api.SendAsync(
                    HttpMethod.Put, "/profile", Json.Write(new ProfileSave(profile.Version, profile.ToIn(), tap.Approval)), stop);
                keep(w => w.Put(new Row(Kinds.Profile, profile.Id, null, answer, null, false)));
            },
            stop);
    }

    /// <summary>The fingerprint and the fields that need the unlock, or null when the server saved it without one.</summary>
    public async Task<Problem?> AskDetailsAsync(ProfileOut profile, CancellationToken stop = default)
    {
        var keep = Keeper();
        try
        {
            var answer = await api.SendAsync(
                HttpMethod.Put, "/profile", $$"""{"version":{{profile.Version}},"profile":{{Json.Write(profile.ToIn())}}}""", stop);
            keep(w => w.Put(new Row(Kinds.Profile, profile.Id, null, answer, null, false)));
            return null;
        }
        catch (RefusedException refused) when (refused.Problem.Code == "approval_needed")
        {
            return refused.Problem;
        }
    }

    public async Task<Result> ApproveRequestAsync(Tap tap, CancellationToken stop = default)
    {
        var keep = Keeper();
        return await SendAsync(
            async () => Replace(keep, await api.SendAsync<RequestOut>(
                HttpMethod.Post, $"/requests/{tap.Target}/approve", new Decision(tap.Approval), stop)),
            stop);
    }

    /// <summary>A document that the server lost is taken back. That is like issuing it, so it needs the unlock.</summary>
    public async Task<Result> TakeBackAsync(Tap tap, CancellationToken stop = default)
    {
        var keep = Keeper();
        return await SendAsync(
            async () =>
            {
                var answer = await api.SendAsync(
                    HttpMethod.Post, $"/restore/checks/{tap.Target}", Json.Write(new Choice(true, tap.Approval)), stop);
                keep(w => w.Keep(Names.Restore, answer));
            },
            stop);
    }

    public async Task<Result> RefuseRequestAsync(RequestOut request, CancellationToken stop = default)
    {
        var keep = Keeper();
        return await SendAsync(
            async () => Replace(keep, await api.SendAsync<RequestOut>(
                HttpMethod.Post, $"/requests/{request.Id:D}/refuse", new Refusal(request.Fingerprint), stop)),
            stop);
    }

    /// <summary>For the answer of this sign-in only: not after the owner signed out, and not for the next business.</summary>
    private Action<Action<Store.Work>> Keeper()
    {
        var asker = session.Data;
        return work => engine.KeepFor(asker, work);
    }

    private static void Replace(Action<Action<Store.Work>> keep, RequestOut answer) => keep(w =>
    {
        if (w.Kept<Requests>(Names.Requests) is { } all)
        {
            w.Keep(Names.Requests, Json.Write(all with { List = [.. all.List.Select(r => r.Id == answer.Id ? answer : r)] }));
        }
    });

    private async Task<Result> SendAsync(Func<Task> send, CancellationToken stop)
    {
        var keep = Keeper();
        for (var tries = 1; ; tries++)
        {
            try
            {
                await send();
                engine.Nudge();
                return new Result(Outcome.Done);
            }
            catch (NoSignalException)
            {
                if (tries >= settings.IssueTries)
                {
                    return new Result(Outcome.NoAnswer, "No answer came, so it is not known whether this was done. Send the same again: it is never done twice.");
                }
                await Task.Delay(TimeSpan.FromSeconds(tries), stop);
            }
            catch (SignedOutException)
            {
                return new Result(Outcome.Refused, Words.SignedOut);
            }
            catch (UpdateNeededException)
            {
                return new Result(Outcome.Refused, Words.UpdateNeeded);
            }
            catch (RenewalException refused)
            {
                return new Result(Outcome.Refused, Words.Of(refused.Problem));
            }
            catch (RefusedException refused)
            {
                return await ReadAsync(keep, refused.Problem);
            }
        }
    }

    private async Task<Result> ReadAsync(Action<Action<Store.Work>> keep, Problem problem)
    {
        if (problem.Current is { Body: { } theirs } current && store.Read(w => w.Entries(current.Kind, current.Id).Count == 0))
        {
            keep(w => w.Put(new Row(current.Kind, current.Id, current.ChangeNumber, theirs, null, false)));
        }
        switch (problem.Code)
        {
            case "use_web_page":
                if (settings.OwnPage(problem.Page) is not { } page)
                {
                    return new Result(Outcome.Refused, Words.Unknown);
                }
                await browser.OpenAsync(page);
                engine.Watch();
                return new Result(Outcome.WebPage, "The web page is open in your browser. Approve it there; this app shows the result.");
            case "changed_elsewhere" or "approval_needed": // the fingerprint that was signed is not the newest one
                return new Result(Outcome.Changed, "Something changed since you looked. This is how it is now. Look again.");
            case "confirm_details":
                return new Result(Outcome.ConfirmDetails, Words.Of(problem));
            case "not_ready":
                return new Result(Outcome.Refused, Words.Of(problem), problem.Missing);
            case var _ when problem.IsForLater && problem.Status != 429:
                return new Result(Outcome.NoAnswer, "The server had a problem. Send the same again: it is never done twice.");
            default:
                return new Result(Outcome.Refused, Words.Of(problem));
        }
    }
}
