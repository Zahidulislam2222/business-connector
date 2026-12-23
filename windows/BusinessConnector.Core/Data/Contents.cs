using System.Text.Json;
using System.Text.Json.Nodes;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Data;

/// <summary>Reads what the sync needs from a record of any kind.</summary>
public static class Contents
{
    public static int VersionOf(string? body)
    {
        if (body is null)
        {
            return 0;
        }
        using var all = JsonDocument.Parse(body);
        return all.RootElement.TryGetProperty("version", out var version) ? version.GetInt32() : 0;
    }

    /// <summary>These fields of the business details change only with an approval, never through the outbox.</summary>
    public static readonly string[] Approved = ["legal_name", "tax_number", "payment_words"];

    /// <summary>The same text with the approved fields of the server's copy. For all other kinds nothing changes.</summary>
    public static string WithApproved(string kind, string mine, string? theirs)
    {
        if (kind != Kinds.Profile || theirs is null)
        {
            return mine;
        }
        var (made, other) = (JsonNode.Parse(mine)!.AsObject(), JsonNode.Parse(theirs)!.AsObject());
        foreach (var field in Approved)
        {
            made[field] = other[field]?.DeepClone();
        }
        return made.ToJsonString(Json.Options);
    }

    public static string? WithApprovedOrNull(string kind, string? mine, string? theirs) => mine is null ? null : WithApproved(kind, mine, theirs);

    /// <summary>Whether everything the server needs is there. A draft with a line that is not finished is not sent.</summary>
    public static bool IsFinished(string kind, string body) => kind != Kinds.Document
        || Json.Read<DocumentIn>(body).Lines.All(l => l.Name.Trim().Length > 0 && Rules.Amounts.IsQuantity(l.Quantity));

    public static string WithVersion(string body, int version)
    {
        var made = JsonNode.Parse(body)!.AsObject();
        made["version"] = version;
        return made.ToJsonString(Json.Options);
    }

    /// <summary>What is sent for an edit. A new invoice draft also names the quote it was made from.</summary>
    public static string BodyOf(string kind, string shown)
    {
        var body = EditableOf(kind, shown)!;
        if (kind != Kinds.Document || Json.Read<DocumentOut>(shown).ToIn().FromQuoteId is not { } quote)
        {
            return body;
        }
        var made = JsonNode.Parse(body)!.AsObject();
        made["from_quote_id"] = quote.ToString("D");
        return made.ToJsonString(Json.Options);
    }

    /// <summary>What the owner can edit in a record, without its version. Two copies with the same text say the same.</summary>
    public static string? EditableOf(string kind, string? body)
    {
        if (body is null)
        {
            return null;
        }
        JsonObject? made = kind switch
        {
            Kinds.Profile => Json.Object(Json.Read<ProfileOut>(body).ToIn()),
            Kinds.Customer => Json.Object(Json.Read<CustomerOut>(body).ToIn()),
            Kinds.TaxRate => Json.Object(Json.Read<TaxRateOut>(body).ToIn()),
            Kinds.Price => Json.Object(Json.Read<PriceOut>(body).ToIn()),
            Kinds.Document => Json.Object(Json.Read<DocumentOut>(body).ToIn()),
            _ => null,
        };
        made?.Remove("version");
        made?.Remove("from_quote_id"); // nobody edits it, and after a restore the server may fill it in later
        if (made?["messages"] is JsonObject messages)
        {
            // The server gives them back in another order; that is no change.
            made["messages"] = new JsonObject(messages.OrderBy(m => m.Key, StringComparer.Ordinal).Select(m => KeyValuePair.Create(m.Key, m.Value?.DeepClone())));
        }
        return made?.ToJsonString(Json.Options);
    }
}
