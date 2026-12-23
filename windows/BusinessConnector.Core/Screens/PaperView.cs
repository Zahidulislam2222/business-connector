using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Screens;

public sealed record PaperLine(string Name, string Quantity, string Price, string Tax, string Amount)
{
    public string Spoken => string.Join(", ", new[] { Name, Quantity, Price, Tax, Amount }.Where(t => t.Length > 0));
    public string How => string.Join("  ·  ", new[] { $"{Quantity} × {Price}", Tax }.Where(t => t.Length > 0));
}

/// <summary>The whole paper in words, from the server's copy only.</summary>
public sealed record PaperView(
    string Title, string From, string To, string Dates, string About, IReadOnlyList<PaperLine> Lines, IReadOnlyList<SumRow> Sums,
    string Total, string Payment, string Notes, string Terms, string Reason, string Basis)
{
    public bool HasPayment => Payment.Length > 0;
    public bool HasNotes => Notes.Length > 0;
    public bool HasTerms => Terms.Length > 0;
    public bool HasReason => Reason.Length > 0;
    public bool HasAbout => About.Length > 0;
    public bool HasBasis => Basis.Length > 0;

    /// <summary>A lost document as this or another device still holds it. The sums are the ones that will be signed.</summary>
    /// <param name="quote">The number of the quote that this invoice was made from, when it is known here.</param>
    public static PaperView Of(LostDocument d, string? quote = null)
    {
        var lines = d.Lines.Select(l => new LineOut(Guid.NewGuid(), l.Name, l.Unit, l.Quantity, PriceFrom.Typed, l.Price, null, null, l.TaxName, l.TaxPercent, null, null, null));
        var whole = Totals.Recount(new DocumentOut(
            d.Id, 1, d.Kind, States.Issued, false, "owner", d.Number, null, d.Customer, d.Business, d.About, d.Notes, d.Days, d.SupplyOn, d.Reason, d.Currency,
            d.PricesIncludeTax, [.. lines], [], 0, 0, 0, true, d.IssuedOn, d.DueOn, null, null, d.Corrects, null, null, null, "", [], [], false, null, null, true));
        var paper = Of(whole with { Net = d.Sums[0], Tax = d.Sums[1], Total = d.Sums[2] });
        return d.FromQuoteId is null ? paper : paper with { Dates = Join("\n", paper.Dates, quote is null ? "Made from a quote" : $"From quote {quote}") };
    }

    public static PaperView Of(DocumentOut d)
    {
        var b = d.Business;
        string Money(long? amount) => amount is { } value ? Amounts.Write(value, d.Currency) : "no price";
        var from = Join("\n", b.LegalName, b.TradingName.Length > 0 && b.TradingName != b.LegalName ? $"Trading as {b.TradingName}" : "", b.Address,
            b.LegalAddress.Length > 0 && b.LegalAddress != b.Address ? $"Registered address: {b.LegalAddress}" : "", b.Email, b.Phone,
            b.TaxNumber.Length > 0 ? $"{b.TaxLabel} {b.TaxNumber}" : "");
        var to = d.Customer is { } c ? Join("\n", c.Name, c.Company, c.Address, c.Email, c.Phone) : "No customer yet";
        var due = (d.Kind, d.State) switch
        {
            (DocumentKinds.CreditNote, _) => "",
            (DocumentKinds.Quote, States.Draft) => $"Valid for {Words.Count(d.Days, "day", "days")} from today",
            (_, States.Draft) when d.Days == 0 => "To be paid today",
            (_, States.Draft) => $"To be paid within {Words.Count(d.Days, "day", "days")} from today",
            (DocumentKinds.Quote, _) => $"Valid until {Words.Day(d.DueOn)}",
            _ => $"Due {Words.Day(d.DueOn)}",
        };
        var dates = Join("\n", d.IssuedOn is null ? "" : $"Date: {Words.Day(d.IssuedOn)}", due,
            d.SupplyOn is null ? "" : $"Day of the work: {Words.Day(d.SupplyOn)}", d.CorrectsNumber is null ? "" : $"Corrects invoice {d.CorrectsNumber}");
        List<SumRow> sums = d.Taxes.Count == 0 ? [] : [new("Without tax", Money(d.Net))];
        sums.AddRange(d.Taxes.Select(t => new SumRow($"{(b.TaxLabel.Length > 0 ? b.TaxLabel : "Tax")} {t.Percent}% on {Money(t.Net)}", Money(t.Tax))));
        return new PaperView(
            d.Number is null ? Words.Kind(d.Kind) : $"{Words.Kind(d.Kind)} {d.Number}", from, to, dates, d.About,
            [.. d.Lines.Select(l => new PaperLine(
                l.Name, Words.Quantity(l.Quantity, l.Unit), Money(l.Price), l.TaxPercent is null ? "" : $"{l.TaxName} {l.TaxPercent}%", Money(l.Amount)))],
            sums, Money(d.Total), b.PaymentWords, d.Notes, b.Terms, d.Reason,
            d.Taxes.Count == 0 ? "" : d.PricesIncludeTax ? "The prices include tax." : "The prices are without tax.");
    }

    private static string Join(string between, params string[] parts) => string.Join(between, parts.Where(p => p.Length > 0));
}
