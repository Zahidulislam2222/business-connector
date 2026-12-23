using BusinessConnector.Core.Net;

namespace BusinessConnector.Core.Screens;

/// <summary>A question with named answers. The last one is always the safe one, also for Escape.</summary>
public sealed record Question(string Title, string Text, params string[] Answers);

/// <summary>What only the window can do. View models use this and never a UI type.</summary>
public interface IPlatform : IBrowser
{
    /// <summary>Runs on the window's thread.</summary>
    void Post(Action work);

    /// <summary>The number of the chosen answer.</summary>
    Task<int> AskAsync(Question question);

    Task OpenFileAsync(string path);

    /// <summary>Where the owner wants to save, or null.</summary>
    Task<string?> ChoosePlaceAsync(string name, string ending, string about);

    /// <summary>The system's own share window.</summary>
    Task ShareAsync(string title, string text, string? file);

    void Copy(string text);

    /// <summary>Brings the window to the front after the browser was used.</summary>
    void Front();

    /// <summary>Writes down what broke, without any business text.</summary>
    void Report(Exception problem);

    /// <summary>A notification without names or amounts, because others may see the screen.</summary>
    void Notify(string title, string text);
}

/// <summary>A place in the app. The window turns it into a page.</summary>
public abstract record Place
{
    public sealed record Documents(string Filter = "open") : Place;
    public sealed record Draft(Guid Id) : Place;
    public sealed record Issue(Guid Id) : Place;
    public sealed record Document(Guid Id) : Place;
    public sealed record Message(Guid DocumentId, string Purpose) : Place;
    public sealed record Notes : Place;
    public sealed record Customers : Place;
    public sealed record Customer(Guid? Id, Guid? ForDraft = null) : Place;
    public sealed record Prices : Place;
    public sealed record Price(Guid? Id) : Place;
    public sealed record TaxRate(Guid? Id) : Place;
    public sealed record Reminders : Place;
    public sealed record Requests : Place;
    public sealed record Activity : Place;
    public sealed record NeedsYou : Place;
    public sealed record TakeBack(Guid CheckId) : Place;
    /// <param name="BringsBack">Types the details in that the server lost, for the owner to approve.</param>
    public sealed record Business(bool BringsBack = false) : Place;
    public sealed record Settings : Place;
    public sealed record Licences : Place;
}

public interface INavigator
{
    void Go(Place place);

    /// <summary>Goes to a place that takes the present one's position, so that "back" does not return here.</summary>
    void Replace(Place place);

    void Back();
}
