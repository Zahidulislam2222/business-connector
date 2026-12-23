using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Rules;

/// <summary>What the owner can do with a document in each state (contract/rules/states.json).</summary>
public static class Can
{
    public const string Edit = "edit", Discard = "discard", Issue = "issue", Accepted = "accepted", Declined = "declined";
    public const string Paid = "paid", Undo = "undo", Invoice = "invoice", Credit = "credit", Message = "message";

    public static IReadOnlySet<string> Do(string kind, string state) => (kind, state) switch
    {
        (DocumentKinds.CreditNote, States.Draft) => Set(Discard, Issue),
        (_, States.Draft) => Set(Edit, Discard, Issue),
        (DocumentKinds.Quote, States.Issued) => Set(Accepted, Declined, Message),
        (DocumentKinds.Quote, States.Accepted) => Set(Undo, Invoice, Message),
        (DocumentKinds.Quote, States.Declined) => Set(Undo, Message),
        (DocumentKinds.Quote, States.Invoiced) => Set(Message),
        (DocumentKinds.Invoice, States.Issued) => Set(Paid, Credit, Message),
        (DocumentKinds.Invoice, States.Paid) => Set(Undo, Credit, Message),
        (DocumentKinds.Invoice, States.Credited) => Set(Message),
        _ => Set(),
    };

    /// <summary>The state after a mark, as the server will set it.</summary>
    public static string After(string mark) => mark == Undo ? States.Issued : mark;

    private static HashSet<string> Set(params string[] words) => [.. words];
}
