using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Sync;

/// <summary>A line keeps the price the owner saw. The server looks up today's list price for a line that is new to it, so
/// a line whose list price is another one now, or is gone from the list, is sent as a typed price.</summary>
public static class KeptPrices
{
    /// <param name="there">The server's copy of the draft. It keeps the price of a line that it already has.</param>
    /// <param name="listPrice">The price that the server would look up, or null when that is not certain.</param>
    public static DocumentOut Of(DocumentOut draft, DocumentOut? there, Func<Guid, long?> listPrice) => draft with
    {
        Lines = [.. draft.Lines.Select(line =>
        {
            if (line is not { PriceFrom: PriceFrom.List, Price: { } price })
            {
                return line;
            }
            var same = line.TakeListPrice ? null : there?.Lines.FirstOrDefault(l => l.Id == line.Id && l.ItemId == line.ItemId && l.PriceFrom == PriceFrom.List);
            var given = same is not null ? same.Price : line.ItemId is { } item ? listPrice(item) : null;
            return given == price ? line : line with { PriceFrom = PriceFrom.Typed, ItemId = null, NewerPrice = null, TakeListPrice = false };
        })],
    };
}
