namespace BusinessConnector.Core.Rules;

/// <summary>The longest texts of contract/openapi.json, so that a field stops before the server refuses it.
/// A test compares them with the contract.</summary>
public static class Limits
{
    public const int Name = 120, Company = 120, Email = 254, Phone = 40, Address = 500, CustomerNotes = 4000;
    public const int Unit = 20, AlsoCalled = 300, TaxName = 40;
    public const int LineName = 300, LineUnit = 20, About = 300, DocumentNotes = 2000, Reason = 300, Days = 365;
    public const int NoteText = 8000;
    public const int LegalName = 120, TaxLabel = 20, TaxNumber = 40, PaymentWords = 1000, Terms = 4000, SignOff = 200;
    public const int MessageWords = 1000, RemindDays = 90;
}
