using System.Reflection;
using System.Text.Json;
using System.Text.Json.Serialization;
using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

/// <summary>The app's shapes, limits and addresses against contract/openapi.json.</summary>
[TestClass]
public sealed class ContractTests
{
    private static readonly JsonElement Contract =
        JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "contract", "openapi.json"))).RootElement;

    private static readonly Dictionary<Type, string> OtherNames = new() { [typeof(CustomerWords)] = "CustomerWords", [typeof(BusinessWords)] = "BusinessWords" };

    private static readonly Type[] NotInTheContract = [typeof(TokenAnswer)];

    private static JsonElement Schema(string name) => Contract.GetProperty("components").GetProperty("schemas").GetProperty(name);

    private static IEnumerable<Type> Shapes => typeof(Me).Assembly.GetTypes()
        .Where(t => t is { Namespace: "BusinessConnector.Core.Wire", IsClass: true, IsAbstract: false } && t.GetMethod("<Clone>$") is not null && !NotInTheContract.Contains(t));

    [TestMethod]
    public void EveryShapeHasExactlyTheFieldsOfTheContract()
    {
        var count = 0;
        foreach (var shape in Shapes)
        {
            var wanted = Schema(OtherNames.GetValueOrDefault(shape, shape.Name)).GetProperty("properties").EnumerateObject().Select(p => p.Name).ToHashSet();
            var found = shape.GetProperties(BindingFlags.Public | BindingFlags.Instance)
                .Where(p => p.GetCustomAttribute<JsonIgnoreAttribute>() is null)
                .Select(p => p.GetCustomAttribute<JsonPropertyNameAttribute>()?.Name ?? JsonNamingPolicy.SnakeCaseLower.ConvertName(p.Name)).ToHashSet();
            Assert.IsTrue(wanted.SetEquals(found), $"{shape.Name}: missing {string.Join(",", wanted.Except(found))}; too many {string.Join(",", found.Except(wanted))}");
            count++;
        }
        Assert.IsGreaterThan(40, count);
    }

    [TestMethod]
    [DataRow("CustomerIn", "name", Limits.Name)]
    [DataRow("CustomerIn", "company", Limits.Company)]
    [DataRow("CustomerIn", "email", Limits.Email)]
    [DataRow("CustomerIn", "phone", Limits.Phone)]
    [DataRow("CustomerIn", "address", Limits.Address)]
    [DataRow("CustomerIn", "notes", Limits.CustomerNotes)]
    [DataRow("PriceIn", "unit", Limits.Unit)]
    [DataRow("PriceIn", "also_called", Limits.AlsoCalled)]
    [DataRow("TaxRateIn", "name", Limits.TaxName)]
    [DataRow("LineIn", "name", Limits.LineName)]
    [DataRow("LineIn", "unit", Limits.LineUnit)]
    [DataRow("DocumentIn", "about", Limits.About)]
    [DataRow("DocumentIn", "notes", Limits.DocumentNotes)]
    [DataRow("CreditIn", "reason", Limits.Reason)]
    [DataRow("CaptureIn", "text", Limits.NoteText)]
    [DataRow("ProfileIn", "legal_name", Limits.LegalName)]
    [DataRow("ProfileIn", "tax_label", Limits.TaxLabel)]
    [DataRow("ProfileIn", "tax_number", Limits.TaxNumber)]
    [DataRow("ProfileIn", "payment_words", Limits.PaymentWords)]
    [DataRow("ProfileIn", "terms", Limits.Terms)]
    [DataRow("ProfileIn", "sign_off", Limits.SignOff)]
    public void TextsStopWhereTheServerStops(string shape, string field, int limit) =>
        Assert.AreEqual(Schema(shape).GetProperty("properties").GetProperty(field).GetProperty("maxLength").GetInt32(), limit);

    [TestMethod]
    public void EveryOutboxRequestHasAnAddressInTheContract()
    {
        (string Kind, string Ask)[] all =
        [
            (Kinds.Customer, Asks.Put), (Kinds.Customer, Asks.Remove), (Kinds.Price, Asks.Put), (Kinds.Price, Asks.Remove), (Kinds.TaxRate, Asks.Put),
            (Kinds.TaxRate, Asks.Remove), (Kinds.Profile, Asks.Put), (Kinds.Profile, Asks.Ai), (Kinds.Capture, Asks.Put), (Kinds.Capture, Asks.Again),
            (Kinds.Capture, Asks.Stop), (Kinds.Capture, Asks.Remove), (Kinds.Document, Asks.Put), (Kinds.Document, Asks.Remove), (Kinds.Document, Asks.Mark),
            (Kinds.Document, Asks.Invoice), (Kinds.Document, Asks.Credit), (Kinds.Document, Asks.Wrong), (Kinds.Document, Asks.Pdf), (Kinds.Document, Asks.LostDocument),
            (Kinds.Document, Asks.LostMark), (Kinds.Message, Asks.Write), (Kinds.Message, Asks.Shared),
        ];
        var known = Contract.GetProperty("paths").EnumerateObject()
            .SelectMany(p => p.Value.EnumerateObject().Select(m => $"{m.Name.ToUpperInvariant()} {System.Text.RegularExpressions.Regex.Replace(p.Name, @"\{\w+\}", "{}")}")).ToHashSet();
        foreach (var (kind, ask) in all)
        {
            var (method, path, _) = Outbox.Request(new Entry { Kind = kind, Id = Guid.NewGuid(), Ask = ask, Target = Guid.NewGuid() });
            var shape = $"{method} {System.Text.RegularExpressions.Regex.Replace(path, "[0-9a-f]{8}-[0-9a-f-]{27}", "{}")}";
            Assert.Contains(shape, known, shape);
        }
    }

    [TestMethod]
    public void WhatIsSentForADraftHasNoFieldThatTheServerRefuses()
    {
        var draft = Samples.Quote() with { Lines = [Samples.Line() with { TakeListPrice = true }] };
        var body = Json.Object(draft.ToIn());
        var allowed = Schema("DocumentIn").GetProperty("properties").EnumerateObject().Select(p => p.Name).ToHashSet();
        Assert.IsTrue(body.All(f => allowed.Contains(f.Key)));
        var line = body["lines"]![0]!.AsObject();
        Assert.IsTrue(line.All(f => Schema("LineIn").GetProperty("properties").TryGetProperty(f.Key, out _)));
        Assert.IsTrue(line["take_list_price"]!.GetValue<bool>());
    }

    [TestMethod]
    public void NewFieldsAndStatesOfALaterServerAreNoProblem()
    {
        var body = Json.Object(Samples.Issued("quote", "Q-0001", "archived"));
        body["something_new"] = 1;
        var read = Json.Read<DocumentOut>(body.ToJsonString());
        Assert.AreEqual("archived", Words.State(read));
    }
}
