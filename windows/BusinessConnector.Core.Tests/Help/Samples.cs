namespace BusinessConnector.Core.Tests.Help;

internal static class Samples
{
    public static readonly Guid ProfileId = new("11111111-1111-4111-8111-111111111111");

    public static ProfileOut Profile() => new(
        ProfileId, 1, "Hill Plumbing Ltd", "", "2 Mill Lane\nLeeds", "", "", "", "VAT number", "GB1", "GBP", false, "Bank transfer", "", "", 30, 14, 7, 1,
        new Dictionary<string, string>(), "own", true, true, false);

    public static CustomerOut Customer(string name = "Anna Cole", Guid? id = null, int version = 1) => new(id ?? Guid.NewGuid(), version, name, "", "", "", "9 High Street", "");

    public static PriceOut Price(string name = "Kitchen tap", long price = 8950, Guid? rate = null) => new(Guid.NewGuid(), 1, name, "each", price, rate, "");

    public static DocumentOut Quote(Guid? id = null) => new(
        id ?? Guid.NewGuid(), 1, "quote", "draft", false, "owner", null, null, null, Drafts.WordsOf(Profile()), "New tap", "", 30, null, "", "GBP", false, [], [],
        0, 0, 0, true, null, null, null, null, null, null, null, null, "", [], [], false, null, null, false);

    public static LineOut Line(string name = "Labour", string quantity = "1", long? price = 4500) => new(
        Guid.NewGuid(), name, "hour", quantity, price is null ? "none" : "typed", price, null, null, "", null, null, null, null);

    public static DocumentOut Issued(string kind, string number, string state = "issued") => Totals.Recount(Quote() with
    {
        Kind = kind, State = state, Number = number, IssuedOn = new DateOnly(2026, 12, 20), DueOn = new DateOnly(2027, 1, 3), Fingerprint = new string('a', 64),
        Customer = new CustomerWords("Anna Cole", "", "9 High Street", "", ""), Lines = [Line()], PdfId = Guid.NewGuid(),
    });
}
