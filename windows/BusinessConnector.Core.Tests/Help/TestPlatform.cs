namespace BusinessConnector.Core.Tests.Help;

/// <summary>A window that is not there: work runs at once, questions get prepared answers.</summary>
internal sealed class TestPlatform : IPlatform, INavigator
{
    public Queue<int> Answers { get; } = new();
    public List<Question> Asked { get; } = [];
    public List<Place> Places { get; } = [];
    public List<Uri> Pages { get; } = [];
    public List<string> Opened { get; } = [];
    public List<string> Notes { get; } = [];
    public List<Exception> Broken { get; } = [];
    public string? SavePlace { get; set; }
    public string Copied { get; private set; } = "";
    public int Backs { get; private set; }
    public Func<Uri, Task>? Browser { get; set; }

    public Task OpenAsync(Uri page)
    {
        Pages.Add(page);
        return Browser?.Invoke(page) ?? Task.CompletedTask;
    }

    public void Post(Action work) => work();

    public Task<int> AskAsync(Question question)
    {
        Asked.Add(question);
        return Task.FromResult(Answers.Count > 0 ? Answers.Dequeue() : question.Answers.Length - 1);
    }

    public Task OpenFileAsync(string path)
    {
        Opened.Add(path);
        return Task.CompletedTask;
    }

    public Task<string?> ChoosePlaceAsync(string name, string ending, string about) => Task.FromResult(SavePlace);

    public Task ShareAsync(string title, string text, string? file) => Task.CompletedTask;

    public void Copy(string text) => Copied = text;

    public void Front()
    {
    }

    public void Report(Exception problem) => Broken.Add(problem);

    public void Notify(string title, string text) => Notes.Add(text);

    public void Go(Place place) => Places.Add(place);

    public void Replace(Place place) => Places.Add(place);

    public void Back() => Backs++;
}

/// <summary>A clock that stands still until a test moves it.</summary>
internal sealed class TestTime : TimeProvider
{
    public DateTimeOffset Now { get; set; } = new(2026, 12, 23, 10, 0, 0, TimeSpan.Zero);

    public override DateTimeOffset GetUtcNow() => Now;

    public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period) => new Still();

    private sealed class Still : ITimer
    {
        public bool Change(TimeSpan dueTime, TimeSpan period) => true;

        public void Dispose()
        {
        }

        public ValueTask DisposeAsync() => ValueTask.CompletedTask;
    }
}
