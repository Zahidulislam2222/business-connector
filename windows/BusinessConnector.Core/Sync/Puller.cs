using System.Globalization;
using BusinessConnector.Core.Data;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Sync;

/// <summary>Asks for everything that changed. When the server says "load again", a new copy is filled beside the old
/// one and takes its place only when it is complete.</summary>
public sealed class Puller(Store store, Api api, ServerClock clock, AppSettings settings)
{
    public async Task PullAsync(CancellationToken stop)
    {
        while (true)
        {
            if (store.Read(IsTooOld))
            {
                store.Write(w => StartFresh(w, w.KeptNumber(Names.FreshGeneration) ?? w.KeptNumber(Names.Generation) ?? 0));
            }
            // The cursor belongs to the server: it goes back exactly as it came, and nothing is concluded from it.
            var (after, generation, isFresh) = store.Read(w => w.KeptNumber(Names.FreshGeneration) is { } fresh
                ? (w.KeptNumber(Names.FreshCursor) ?? 0, fresh, true)
                : (w.KeptNumber(Names.Cursor) ?? 0, w.KeptNumber(Names.Generation), false));
            var known = generation is null ? "" : string.Create(CultureInfo.InvariantCulture, $"&generation={generation}");
            var page = await api.GetAsync<Changes>(string.Create(CultureInfo.InvariantCulture, $"/changes?after={after}{known}"), stop).ConfigureAwait(false);
            if (page.Reload)
            {
                store.Write(w => StartFresh(w, page.Generation));
                continue;
            }
            store.Write(w =>
            {
                foreach (var change in page.List)
                {
                    if (isFresh)
                    {
                        ApplyFresh(w, change);
                    }
                    else
                    {
                        Apply(w, change);
                    }
                }
                if (!page.More)
                {
                    w.Keep(Names.LoadBegan, null);
                }
                else if (after == 0)
                {
                    w.Keep(Names.LoadBegan, clock.Local.ToUnixTimeSeconds());
                }
                w.Keep(isFresh ? Names.FreshCursor : Names.Cursor, page.Cursor);
                if (!isFresh)
                {
                    w.Keep(Names.Generation, page.Generation);
                }
                else if (!page.More)
                {
                    Restoring.TakeOver(w, page.Generation, page.RestoredCounter);
                }
            });
            if (!page.More)
            {
                return;
            }
        }
    }

    internal static void StartFresh(Store.Work w, long generation)
    {
        w.DropAllFresh();
        w.Keep(Names.FreshGeneration, generation);
        w.Keep(Names.FreshCursor, 0);
        w.Keep(Names.LoadBegan, null);
    }

    /// <summary>The server forgets old removals. A first load that took too long could have missed one.</summary>
    private bool IsTooOld(Store.Work w) =>
        w.KeptNumber(Names.LoadBegan) is { } began && clock.Local.ToUnixTimeSeconds() - began > settings.FirstLoadTime.TotalSeconds;

    /// <summary>A record with a waiting edit is not overwritten: the server's copy is kept beside it.</summary>
    internal static void Apply(Store.Work w, Change change)
    {
        var row = w.Find(change.Kind, change.Id);
        var waits = w.Entries(change.Kind, change.Id).Count > 0;
        if (change.Removed || change.Body is not { } body)
        {
            if (row is not null && waits)
            {
                w.Put(row with { Body = null, Change = change.ChangeNumber });
            }
            else
            {
                w.Drop(change.Kind, change.Id);
            }
            return;
        }
        if (row?.Body is { } now && Contents.VersionOf(now) > Contents.VersionOf(body))
        {
            return; // an answer that came while this page was on its way is newer
        }
        w.Put(new Row(change.Kind, change.Id, change.ChangeNumber, body, waits ? row?.Mine : null, waits && row?.Hidden == true));
        if (change.Kind == Kinds.Profile && w.Kept(Names.LostDetails) is not null && Names.DetailsLost(w) is null)
        {
            w.Keep(Names.LostDetails, null); // the server has them again, so a later change is not a loss
        }
    }

    private static void ApplyFresh(Store.Work w, Change change)
    {
        if (change.Removed || change.Body is not { } body)
        {
            w.DropFresh(change.Kind, change.Id);
        }
        else
        {
            w.PutFresh(change.Kind, change.Id, change.ChangeNumber, body);
        }
    }
}
