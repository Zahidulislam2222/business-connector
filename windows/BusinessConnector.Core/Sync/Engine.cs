using System.Globalization;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Sync;

public enum Phase
{
    Idle,
    Working,
    NoSignal,
    SignedOut,
    UpdateNeeded,
    Trouble,
}

public sealed record SyncState(Phase Phase, DateTimeOffset? LastGood = null, string Words = "");

/// <summary>Decides when to sync: at the start, after each saved entry, when the signal comes back, when the owner asks,
/// and every few seconds while something is being made on the server.</summary>
public sealed class Engine(Store store, Api api, Session session, Puller puller, Outbox outbox, ServerClock clock, AppSettings settings) : IDisposable
{
    private readonly SemaphoreSlim _one = new(1, 1);
    private readonly SemaphoreSlim _wake = new(0, 1);
    private readonly CancellationTokenSource _end = new();
    private CancellationTokenSource _round = new();
    private DateTimeOffset _watchUntil;
    private DateTimeOffset _extrasAt;
    private int _quietRounds;
    private int _ownAnswers;
    private Task? _loop;
    private bool _ended;

    public event Action? StateChanged;

    /// <summary>Something that nobody expected. It is written down, and the next round tries again.</summary>
    public event Action<Exception>? Broke;

    public SyncState State { get; private set; } = new(session.SignedIn ? Phase.Idle : Phase.SignedOut);

    public void Start() => _loop ??= Task.Run(LoopAsync);

    /// <summary>Something changed or the signal may be back: go now.</summary>
    public void Nudge()
    {
        _quietRounds = 0;
        try
        {
            if (_wake.CurrentCount == 0)
            {
                _wake.Release();
            }
        }
        catch (SemaphoreFullException)
        {
            // Somebody else woke it at the same moment.
        }
    }

    /// <summary>A page was opened in the browser: look often until its result arrives.</summary>
    public void Watch()
    {
        _watchUntil = clock.Local + settings.WatchPage;
        Nudge();
    }

    /// <summary>One whole round now. Also used before a screen that needs the newest state.</summary>
    public async Task<SyncState> SyncAsync(bool withExtras, CancellationToken asked = default)
    {
        await _one.WaitAsync(asked).ConfigureAwait(false);
        try
        {
            using var either = CancellationTokenSource.CreateLinkedTokenSource(asked, _round.Token);
            var stop = either.Token;
            try
            {
                if (!session.SignedIn || !store.Read(w => w.IsClaimedBy(session.Data)))
                {
                    return Set(new SyncState(Phase.SignedOut, State.LastGood));
                }
                Set(State with { Phase = Phase.Working });
                await puller.PullAsync(stop).ConfigureAwait(false);
                if (await outbox.SendAsync(stop).ConfigureAwait(false) > 0)
                {
                    await puller.PullAsync(stop).ConfigureAwait(false);
                    _extrasAt = default;
                }
                await ExtrasAsync(withExtras, stop).ConfigureAwait(false);
                store.Write(w => w.Keep(Names.SyncedAt, clock.Local.ToString("O", CultureInfo.InvariantCulture)));
                return Set(new SyncState(Phase.Idle, clock.Local));
            }
            catch (NoSignalException)
            {
                return Set(State with { Phase = Phase.NoSignal, Words = Words.NoSignal });
            }
            catch (SignedOutException)
            {
                return Set(State with { Phase = Phase.SignedOut, Words = Words.SignedOut });
            }
            catch (UpdateNeededException)
            {
                return Set(State with { Phase = Phase.UpdateNeeded, Words = Words.UpdateNeeded });
            }
            catch (RefusedException refused)
            {
                return Set(State with { Phase = Phase.Trouble, Words = Words.Of(refused.Problem) });
            }
            catch (RenewalException refused)
            {
                return Set(State with { Phase = Phase.Trouble, Words = Words.Of(refused.Problem) });
            }
            catch (OperationCanceledException) when (!asked.IsCancellationRequested)
            {
                return Set(State with { Phase = Phase.Idle }); // the owner signs out or changes the business
            }
            catch (Exception problem) when (problem is not OperationCanceledException)
            {
                Broke?.Invoke(problem);
                return Set(State with { Phase = Phase.Trouble, Words = Words.OfStorage(problem) });
            }
        }
        finally
        {
            _one.Release();
        }
    }

    /// <summary>Ends the round that runs and does something while no other can start. Used before the copy is emptied, so
    /// that no late answer is written into it. The work must not sync itself.</summary>
    public async Task AloneAsync(Func<Task> work)
    {
        await _round.CancelAsync();
        await _one.WaitAsync();
        try
        {
            _round = new CancellationTokenSource();
            await work();
        }
        finally
        {
            _one.Release();
        }
    }

    public void Dispose()
    {
        if (_ended)
        {
            return;
        }
        _ended = true;
        _end.Cancel();
        try
        {
            _loop?.Wait(TimeSpan.FromSeconds(2));
        }
        catch (AggregateException)
        {
            // It was stopped in the middle; what it was doing is in the outbox.
        }
        _end.Dispose();
    }

    internal static bool IsSomethingBeingMade(Store.Work w) =>
        w.All(Kinds.Capture).Any(r => r is { Body: not null, Shown: { } text } && Json.Read<CaptureOut>(text).State is "working" or "uploading")
        || w.All(Kinds.Message).Any(r => r.Body is { } text && Json.Read<MessageOut>(text).State == "writing")
        || w.All(Kinds.Document).Any(r => r.Body is { } text && Json.Read<DocumentOut>(text) is { PdfId: null, State: not States.Draft });

    /// <summary>How long to wait before the next round, or null to wait until something happens.</summary>
    internal TimeSpan? NextPause()
    {
        if (State.Phase is Phase.SignedOut or Phase.UpdateNeeded)
        {
            return null;
        }
        if (State.Phase is Phase.NoSignal or Phase.Trouble || clock.Local < _watchUntil || store.Read(IsSomethingBeingMade))
        {
            return Pace.After(_quietRounds, settings);
        }
        var later = store.Read(w => w.Entries().Where(e => e.State == EntryStates.Waiting && !e.IsDue(clock.Local, settings.LongestPause)).Select(e => (DateTimeOffset?)e.NotBefore).Min());
        return later is { } at ? at - clock.Local + TimeSpan.FromMilliseconds(100) : null;
    }

    /// <summary>Never longer than the longest pause, whatever the clock of this PC says, and never the end of the loop.</summary>
    internal TimeSpan? PauseOrLongest()
    {
        try
        {
            return NextPause() is { } pause ? TimeSpan.FromTicks(Math.Clamp(pause.Ticks, 0, settings.LongestPause.Ticks)) : null;
        }
        catch (Exception problem)
        {
            Broke?.Invoke(problem);
            return settings.LongestPause;
        }
    }

    private async Task LoopAsync()
    {
        try
        {
            while (true)
            {
                await SyncAsync(withExtras: false, _end.Token).ConfigureAwait(false);
                var pause = PauseOrLongest();
                if (!await _wake.WaitAsync(pause ?? Timeout.InfiniteTimeSpan, _end.Token).ConfigureAwait(false))
                {
                    _quietRounds++;
                }
            }
        }
        catch (OperationCanceledException)
        {
            // The app closes.
        }
    }

    /// <summary>Keeps the answer to something the owner did just now. A look that began before it can come back later with
    /// the older state, and must not overwrite this.</summary>
    public void KeepAnswer(Action<Store.Work> work) => store.Write(w =>
    {
        _ownAnswers++; // only inside a transaction, so one at a time
        work(w);
    });

    /// <summary>Asks and keeps the answer, unless the owner signed out or another business signed in meanwhile.</summary>
    public async Task<T> LookAsync<T>(string path, string name)
        where T : class
    {
        var asker = session.Data;
        var answer = await api.GetAsync<T>(path);
        KeepFor(asker, w => w.Keep(name, Json.Write(answer)));
        return answer;
    }

    /// <summary>Like <see cref="KeepAnswer"/>, for the sign-in that asked.</summary>
    public void KeepFor(SessionData? asker, Action<Store.Work> work) => KeepAnswer(w =>
    {
        if (w.IsClaimedBy(asker))
        {
            work(w);
        }
    });

    /// <summary>What is not part of the changes: who I am, limits, reminders, requests, the check after a restore.</summary>
    private async Task ExtrasAsync(bool force, CancellationToken stop)
    {
        var past = clock.Local - _extrasAt; // below zero after the clock was set back
        if (!force && past >= TimeSpan.Zero && past < settings.LongestPause)
        {
            return;
        }
        var isOld = false;
        async Task Take<T>(string path, string name)
        {
            var before = store.Read(_ => _ownAnswers);
            var answer = await api.GetAsync<T>(path, stop).ConfigureAwait(false);
            store.Write(w =>
            {
                if (_ownAnswers == before)
                {
                    w.Keep(name, Json.Write(answer));
                }
                else
                {
                    isOld = true;
                }
            });
        }
        await Take<Me>("/me", Names.Me).ConfigureAwait(false);
        await Take<Config>("/config", Names.Config).ConfigureAwait(false);
        await Take<Reminders>("/reminders", Names.Reminders).ConfigureAwait(false);
        await Take<Requests>("/requests", Names.Requests).ConfigureAwait(false);
        await Take<RestoreState>("/restore", Names.Restore).ConfigureAwait(false);
        var restore = store.Read(w => w.Kept<RestoreState>(Names.Restore));
        if (restore is { ChecksOpen: false })
        {
            store.Write(DropClosedMarks);
        }
        _extrasAt = isOld ? default : clock.Local; // look again in the next round
    }

    /// <summary>The owner closed the check: marks of documents that were not taken back are of no use any more.</summary>
    private static void DropClosedMarks(Store.Work w)
    {
        foreach (var entry in w.Entries().Where(e => e.Ask == Asks.LostMark && !Outbox.IsIssuedThere(w, e.Id)))
        {
            w.Done(entry.Number);
        }
        foreach (var row in w.All(Kinds.Document).Where(r => r is { Body: null, Mine: not null } && w.Entries(r.Kind, r.Id).Count == 0))
        {
            w.Drop(row.Kind, row.Id); // the owner decided against it, and the server never had it
        }
        foreach (var row in w.All(Kinds.Document).Where(r => r is { Body: not null, Mine: not null } && w.Entries(r.Kind, r.Id).Count == 0))
        {
            w.Put(row with { Mine = null }); // the server still has it as a draft
        }
    }

    private SyncState Set(SyncState state)
    {
        State = state;
        StateChanged?.Invoke();
        return state;
    }
}
