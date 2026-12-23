using System.Globalization;
using System.Text.RegularExpressions;

namespace BusinessConnector.Core.Rules;

/// <summary>Reading and writing of money, quantities and percentages. Never floating point.</summary>
public static partial class Amounts
{
    private static readonly Dictionary<string, string> Signs = new() { ["GBP"] = "£", ["EUR"] = "€", ["USD"] = "$", ["BDT"] = "৳" };

    public const decimal QuantityMax = 100_000m;
    public const long PriceMax = 10_000_000_000;

    /// <summary>As the server writes it: a point, no grouping.</summary>
    [GeneratedRegex(@"^[0-9]{1,9}(\.[0-9]{1,3})?$")]
    private static partial Regex DecimalText();

    [GeneratedRegex(@"^[1-9][0-9]{0,2}(,[0-9]{3})+$")]
    private static partial Regex GroupedByCommas();

    [GeneratedRegex(@"^[1-9][0-9]{0,2}(,[0-9]{3})+\.[0-9]{1,3}$")]
    private static partial Regex CommasThenPoint();

    [GeneratedRegex(@"^[1-9][0-9]{0,2}(\.[0-9]{3})+,[0-9]{1,3}$")]
    private static partial Regex PointsThenComma();

    [GeneratedRegex(@"^[0-9]{0,9},[0-9]{1,2}$")]
    private static partial Regex CommaBeforeTheEnd();

    public static string Sign(string currency) => Signs.GetValueOrDefault(currency, currency + " ");

    public static string Write(long amount, string currency)
    {
        var size = Math.Abs((decimal)amount) / 100m;
        return (amount < 0 ? "-" : "") + Sign(currency) + size.ToString("#,##0.00", CultureInfo.InvariantCulture);
    }

    /// <summary>For a field that can be edited: without the sign and without commas.</summary>
    public static string WritePlain(long? amount) =>
        amount is { } value ? (value / 100m).ToString("0.00", CultureInfo.InvariantCulture) : "";

    /// <summary>What the owner typed as a price, in pence. Null when it cannot be read for certain; it is never guessed.
    /// The cases are in <c>contract/rules/typed.json</c>.</summary>
    public static long? ReadMoney(string typed, string currency)
    {
        var text = typed.Trim();
        var sign = Sign(currency).Trim();
        if (text.StartsWith(sign, StringComparison.Ordinal))
        {
            text = text[sign.Length..].TrimStart();
        }
        // In an amount of money a comma before three digits groups. A point there could be meant either way.
        var plain = GroupedByCommas().IsMatch(text) ? text.Replace(",", "", StringComparison.Ordinal) : Plain(text);
        if (plain is null || ReadDecimal(plain) is not { } value || (plain.Contains('.') && plain.Length - plain.IndexOf('.') > 3))
        {
            return null;
        }
        return value * 100m <= PriceMax ? (long)(value * 100m) : null;
    }

    /// <summary>A typed quantity as plain decimal text, or null.</summary>
    public static string? ReadQuantity(string typed) => ReadTyped(typed) is { } value && value is > 0m and <= QuantityMax ? Totals.Text(value) : null;

    /// <summary>A typed percentage as plain decimal text, or null.</summary>
    public static string? ReadPercent(string typed)
    {
        var text = typed.Trim();
        return ReadTyped(text.EndsWith('%') ? text[..^1] : text) is { } value && value is >= 0m and <= 100m ? Totals.Text(value) : null;
    }

    // A single comma before three digits could mean 1.125 or 1125, so it is refused, except after a 0: "0,125" is no thousand.
    private static decimal? ReadTyped(string typed)
    {
        var text = typed.Trim();
        var plain = text is ['0', ',', _, _, _] ? "0." + text[2..] : Plain(text);
        return plain is null ? null : ReadDecimal(plain);
    }

    /// <summary>The same number with a point and no grouping, or null when the signs do not say which is which.</summary>
    private static string? Plain(string text)
    {
        var plain = CommasThenPoint().IsMatch(text) ? text.Replace(",", "", StringComparison.Ordinal)
            : PointsThenComma().IsMatch(text) ? text.Replace(".", "", StringComparison.Ordinal).Replace(',', '.')
            : CommaBeforeTheEnd().IsMatch(text) ? text.Replace(',', '.')
            : text.Contains(',') ? null : text;
        return plain is ['.', ..] ? "0" + plain : plain;
    }

    /// <summary>A quantity or percentage from a record, always with a point.</summary>
    public static decimal? ReadDecimal(string typed)
    {
        var text = typed.Trim();
        return DecimalText().IsMatch(text)
            ? decimal.Parse(text, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture)
            : null;
    }

    /// <summary>Whether a record holds a quantity that the server takes.</summary>
    public static bool IsQuantity(string text) => ReadDecimal(text) is > 0m and <= QuantityMax;
}
