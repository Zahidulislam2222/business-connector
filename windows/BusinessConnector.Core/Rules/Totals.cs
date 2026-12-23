using System.Globalization;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Rules;

public sealed record Item(decimal Quantity, long? Price, decimal? Percent);

public sealed record TotalsResult(
    IReadOnlyList<long?> Amounts, IReadOnlyList<long?> Nets, IReadOnlyList<TaxSum> Taxes, long Net, long Tax, long Total,
    bool Complete);

/// <summary>The server's rule for sums (paperwork/totals.py), repeated for a preview. What counts is always the
/// server's result, so a sum made here is shown as "not final".</summary>
public static class Totals
{
    public static TotalsResult WorkOut(IEnumerable<Item> items, bool pricesIncludeTax)
    {
        List<long?> amounts = [], lineNets = [];
        var complete = true;
        long noTax = 0;
        var sums = new SortedDictionary<decimal, (long Sum, long Net)>();
        foreach (var item in items)
        {
            if (item.Price is not { } price)
            {
                amounts.Add(null);
                lineNets.Add(null);
                complete = false;
                continue;
            }
            var amount = Whole(item.Quantity * price);
            amounts.Add(amount);
            if (item.Percent is not { } rate)
            {
                noTax += amount;
                lineNets.Add(amount);
                continue;
            }
            var (sum, before) = sums.GetValueOrDefault(rate);
            sum += amount;
            var net = pricesIncludeTax ? Whole(sum * 100m / (100m + rate)) : sum;
            sums[rate] = (sum, net);
            lineNets.Add(net - before);
        }
        var taxes = sums.Select(s => new TaxSum(
            Text(s.Key), s.Value.Net, pricesIncludeTax ? s.Value.Sum - s.Value.Net : Whole(s.Value.Net * s.Key / 100m))).ToList();
        var allNet = noTax + sums.Values.Sum(s => s.Net);
        var allTax = taxes.Sum(t => t.Tax);
        return new TotalsResult(amounts, lineNets, taxes, allNet, allTax, allNet + allTax, complete);
    }

    /// <summary>The draft with new sums, as the server would work them out.</summary>
    public static DocumentOut Recount(DocumentOut document)
    {
        var result = WorkOut(
            document.Lines.Select(l => new Item(
                Amounts.ReadDecimal(l.Quantity) ?? 0m, l.Price, l.TaxPercent is null ? null : Amounts.ReadDecimal(l.TaxPercent))),
            document.PricesIncludeTax);
        return document with
        {
            Lines = [.. document.Lines.Select((l, i) => l with { Amount = result.Amounts[i], Net = result.Nets[i] })],
            Taxes = result.Taxes, Net = result.Net, Tax = result.Tax, Total = result.Total, Complete = result.Complete,
        };
    }

    private static long Whole(decimal value) => (long)Math.Round(value, 0, MidpointRounding.AwayFromZero);

    internal static string Text(decimal value) => value.ToString("0.######", CultureInfo.InvariantCulture);
}
