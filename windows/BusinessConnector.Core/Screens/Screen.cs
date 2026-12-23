using System.Collections.ObjectModel;
using BusinessConnector.Core.Net;
using CommunityToolkit.Mvvm.ComponentModel;

namespace BusinessConnector.Core.Screens;

public enum Tone
{
    Plain,
    Good,
    Wait,
    Bad,
}

/// <summary>One page. It reads only from the local copy and reads again when the copy changes.</summary>
public abstract partial class Screen(Parts parts) : ObservableObject
{
    private int _waiting;

    protected Parts Parts { get; } = parts;

    protected bool IsOpen { get; private set; }

    /// <summary>A sentence about what just happened. Narrator reads it.</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasNotice))]
    public partial string Notice { get; set; } = "";

    [ObservableProperty]
    public partial Tone NoticeTone { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsFree))]
    public partial bool IsBusy { get; set; }

    public bool HasNotice => Notice.Length > 0;
    public bool IsFree => !IsBusy;

    public void Enter()
    {
        if (IsOpen)
        {
            return;
        }
        IsOpen = true;
        Parts.Store.Changed += OnChanged;
        Parts.Engine.StateChanged += OnChanged;
        Load();
        Opened();
    }

    /// <summary>Whether the window may close at once. When not, <see cref="LeaveAsync"/> asks first.</summary>
    public virtual bool ClosesQuietly() => true;

    /// <summary>Before another page opens. False keeps the owner here.</summary>
    public virtual Task<bool> LeaveAsync() => Task.FromResult(true);

    /// <summary>Saves what was typed, without a question. Also called when the window closes.</summary>
    public virtual void Flush()
    {
    }

    public void Left()
    {
        if (IsOpen)
        {
            IsOpen = false;
            Parts.Store.Changed -= OnChanged;
            Parts.Engine.StateChanged -= OnChanged;
            Flush();
        }
    }

    protected abstract void Load();

    /// <summary>For work that starts once when the page opens.</summary>
    protected virtual void Opened()
    {
    }

    protected void Say(string words, Tone tone = Tone.Plain) => (NoticeTone, Notice) = (tone, words);

    /// <summary>Runs something that needs the server and turns every problem into words.</summary>
    protected async Task TryAsync(Func<Task> work)
    {
        if (IsBusy)
        {
            return;
        }
        IsBusy = true;
        try
        {
            await work();
        }
        catch (NoSignalException)
        {
            Say(Words.NeedsSignal, Tone.Wait);
        }
        catch (SignedOutException)
        {
            Say(Words.SignedOut, Tone.Wait);
        }
        catch (UpdateNeededException)
        {
            Say(Words.UpdateNeeded, Tone.Wait);
        }
        catch (RenewalException refused)
        {
            Say(Words.Of(refused.Problem), Tone.Bad);
        }
        catch (RefusedException refused)
        {
            Say(Words.Of(refused.Problem), Tone.Bad);
        }
        catch (Exception problem) when (problem is IOException or UnauthorizedAccessException)
        {
            Say("The file could not be saved. Choose another place, or check the space on this PC.", Tone.Bad);
        }
        catch (Exception problem) when (Data.Store.IsStorageProblem(problem))
        {
            Parts.Platform.Report(problem);
            Say(Words.OfStorage(problem), Tone.Bad);
        }
        finally
        {
            IsBusy = false;
        }
    }

    /// <summary>Writes a small text to the copy on this PC. False when the disk is full or busy; the page says so and keeps it.</summary>
    protected bool KeepTyped(string name, string? text, bool isQuiet = false)
    {
        try
        {
            Parts.Store.Write(w => w.Keep(name, text));
        }
        catch (Exception problem) when (Data.Store.IsStorageProblem(problem))
        {
            Parts.Platform.Report(problem);
            if (!isQuiet)
            {
                Say(Words.NotSaved, Tone.Bad);
            }
            return false;
        }
        if (Notice == Words.NotSaved)
        {
            Say("");
        }
        return true;
    }

    protected async Task<bool> LeaveTypedAsync() =>
        ClosesQuietly() || await AskAsync("Leave without saving?", Words.NotSaved, "Leave and lose the last words", "Stay here") == 0;

    protected Task<int> AskAsync(string title, string text, params string[] answers) =>
        Parts.Platform.AskAsync(new Question(title, text, answers));

    // Many changes at once lead to one reading.
    private void OnChanged()
    {
        if (Interlocked.Exchange(ref _waiting, 1) == 0)
        {
            Parts.Platform.Post(() =>
            {
                Volatile.Write(ref _waiting, 0);
                if (IsOpen)
                {
                    Load();
                }
            });
        }
    }
}

/// <summary>Something in a list that can be recognised after a new reading.</summary>
public interface IItem
{
    Guid Id { get; }
}

public static class Lists
{
    /// <summary>Changes only what is different, so that focus, selection and scrolling stay where they are.</summary>
    public static void Update<T>(this ObservableCollection<T> shown, IReadOnlyList<T> wanted)
        where T : IItem
    {
        for (var place = 0; place < wanted.Count; place++)
        {
            var found = place;
            while (found < shown.Count && shown[found].Id != wanted[place].Id)
            {
                found++;
            }
            if (found == shown.Count)
            {
                shown.Insert(place, wanted[place]);
                continue;
            }
            if (found != place)
            {
                shown.Move(found, place);
            }
            if (!Equals(shown[place], wanted[place]))
            {
                shown[place] = wanted[place];
            }
        }
        while (shown.Count > wanted.Count)
        {
            shown.RemoveAt(shown.Count - 1);
        }
    }

    /// <summary>The item with this id, or the first one, which stands for "none".</summary>
    public static PickItem? Pick(this ObservableCollection<PickItem> items, Guid? id) =>
        items.FirstOrDefault(i => i.Id == (id ?? Guid.Empty)) ?? items.FirstOrDefault();

    public static bool Has(string text, string search) =>
        search.Length == 0 || System.Globalization.CultureInfo.InvariantCulture.CompareInfo.IndexOf(
            text, search, System.Globalization.CompareOptions.IgnoreCase | System.Globalization.CompareOptions.IgnoreNonSpace) >= 0;
}
