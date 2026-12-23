using System.Text;
using System.Text.Json;
using BusinessConnector.Core.Screens;
using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

/// <summary>The cases that the server and both apps share (contract/rules).</summary>
[TestClass]
public sealed class RulesTests
{
    private static JsonElement Cases(string name) =>
        JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "contract", "rules", name + ".json"))).RootElement.GetProperty("cases");

    [TestMethod]
    public void EveryTotalIsTheSameAsOnTheServer()
    {
        var count = 0;
        foreach (var one in Cases("totals").EnumerateArray())
        {
            var name = one.GetProperty("name").GetString();
            var items = one.GetProperty("lines").EnumerateArray().Select(l => new Item(
                decimal.Parse(l.GetProperty("quantity").GetString()!, System.Globalization.CultureInfo.InvariantCulture),
                l.GetProperty("price").ValueKind == JsonValueKind.Null ? null : l.GetProperty("price").GetInt64(),
                l.GetProperty("tax_percent").GetString() is { } p ? decimal.Parse(p, System.Globalization.CultureInfo.InvariantCulture) : null));
            var found = Totals.WorkOut(items, one.GetProperty("prices_include_tax").GetBoolean());
            var wanted = one.GetProperty("result");
            CollectionAssert.AreEqual(Json.Read<List<long?>>(wanted.GetProperty("amounts")), found.Amounts.ToList(), name);
            CollectionAssert.AreEqual(Json.Read<List<long?>>(wanted.GetProperty("nets")), found.Nets.ToList(), name);
            CollectionAssert.AreEqual(Json.Read<List<TaxSum>>(wanted.GetProperty("taxes")), found.Taxes.ToList(), name);
            Assert.AreEqual(
                (wanted.GetProperty("net").GetInt64(), wanted.GetProperty("tax").GetInt64(), wanted.GetProperty("total").GetInt64(), wanted.GetProperty("complete").GetBoolean()),
                (found.Net, found.Tax, found.Total, found.Complete), name);
            count++;
        }
        Assert.IsGreaterThan(20, count);
    }

    [TestMethod]
    public void EveryAmountIsWrittenTheSame()
    {
        foreach (var one in Cases("money").EnumerateArray())
        {
            Assert.AreEqual(one.GetProperty("written").GetString(), Amounts.Write(one.GetProperty("amount").GetInt64(), one.GetProperty("currency").GetString()!));
        }
    }

    [TestMethod]
    public void EveryStateAllowsTheSame()
    {
        foreach (var one in Cases("states").EnumerateArray())
        {
            var (kind, state) = (one.GetProperty("kind").GetString()!, one.GetProperty("state").GetString()!);
            CollectionAssert.AreEquivalent(Json.Read<List<string>>(one.GetProperty("can")), Can.Do(kind, state).ToList(), $"{kind} {state}");
        }
        Assert.IsEmpty(Can.Do("quote", "something new"));
    }

    [TestMethod]
    public void EveryStateHasTheSameColor()
    {
        var names = new Dictionary<Tone, string> { [Tone.Good] = "good", [Tone.Wait] = "waiting", [Tone.Plain] = "plain", [Tone.Bad] = "bad" };
        foreach (var one in Cases("tones").EnumerateArray())
        {
            var document = Samples.Quote() with
            {
                Kind = one.GetProperty("kind").GetString()!, State = one.GetProperty("state").GetString()!, Expired = one.GetProperty("expired").GetBoolean(),
            };
            Assert.AreEqual(one.GetProperty("tone").GetString(), names[DocumentsScreen.ToneOf(document)], $"{document.Kind} {document.State} {document.Expired}");
        }
    }

    [TestMethod]
    public void TheApprovalTextIsExactlyTheSame()
    {
        foreach (var one in Cases("approval").EnumerateArray())
        {
            var text = Approving.Text(
                one.GetProperty("command").GetString()!, one.GetProperty("target").GetString()!, one.GetProperty("fingerprint").GetString()!, one.GetProperty("command_id").GetGuid());
            Assert.AreEqual(one.GetProperty("text").GetString(), Encoding.UTF8.GetString(text));
        }
    }

    [TestMethod]
    [DataRow("45", 4500L)]
    [DataRow("45.5", 4550L)]
    [DataRow(" £1,234.56 ", 123456L)]
    [DataRow("0", 0L)]
    [DataRow("0.29", 29L)]
    [DataRow("100000000", 10_000_000_000L)]
    public void APriceIsReadWithoutRounding(string typed, long pence) => Assert.AreEqual(pence, Amounts.ReadMoney(typed, "GBP"));

    [TestMethod]
    [DataRow("")]
    [DataRow("-1")]
    [DataRow("1.234")]
    [DataRow("1e3")]
    [DataRow("abc")]
    [DataRow("100000001")]
    [DataRow("٣")]
    [DataRow("$5")]
    [DataRow("1 234")]
    [DataRow("1.234.567")]
    [DataRow("1,234.567")]
    [DataRow("0,234.50")]
    public void WhatIsNoPriceIsNotRead(string typed) => Assert.IsNull(Amounts.ReadMoney(typed, "GBP"));

    [TestMethod]
    public void EveryTypedNumberIsReadAsTheSharedCasesSay()
    {
        var cases = Cases("typed").EnumerateArray().ToList();
        Assert.IsGreaterThan(40, cases.Count);
        foreach (var one in cases)
        {
            var (field, typed, read) = (one.GetProperty("field").GetString(), one.GetProperty("typed").GetString()!, one.GetProperty("read"));
            var wanted = read.ValueKind == JsonValueKind.Null ? null : read.ToString();
            var got = field switch
            {
                "money" => Amounts.ReadMoney(typed, one.GetProperty("currency").GetString()!)?.ToString(System.Globalization.CultureInfo.InvariantCulture),
                "quantity" => Amounts.ReadQuantity(typed),
                "percent" => Amounts.ReadPercent(typed),
                _ => throw new InvalidOperationException(field),
            };
            Assert.AreEqual(wanted, got, $"{field} {typed}");
        }
    }

    [TestMethod]
    [DataRow("1.5", true)]
    [DataRow("0", false)]
    [DataRow("0.001", true)]
    [DataRow("1.0001", false)]
    [DataRow("100000", true)]
    [DataRow("100000.1", false)]
    [DataRow("two", false)]
    public void AQuantityIsAboveZeroWithThreeDecimals(string typed, bool good) => Assert.AreEqual((good, good), (Amounts.IsQuantity(typed), Amounts.ReadQuantity(typed) is not null));

    [TestMethod]
    public void AmountsDoNotFollowTheLanguageOfWindows()
    {
        var before = System.Globalization.CultureInfo.CurrentCulture;
        try
        {
            System.Globalization.CultureInfo.CurrentCulture = System.Globalization.CultureInfo.GetCultureInfo("de-DE");
            Assert.AreEqual("£1,234.50", Amounts.Write(123450, "GBP"));
            Assert.AreEqual(150L, Amounts.ReadMoney("1.50", "GBP"));
            Assert.AreEqual("1.5", Totals.Text(1.5m));
        }
        finally
        {
            System.Globalization.CultureInfo.CurrentCulture = before;
        }
    }

    [TestMethod]
    public void EveryCodeOfTheServerHasWords()
    {
        foreach (var code in (string[])["no_lines", "line_without_price", "no_customer", "customer_without_address", "business_details_missing", "tax_number_missing", "numbers_not_confirmed", "restore_check_open"])
        {
            Assert.EndsWith(".", Words.Missing(code));
        }
        Assert.AreEqual("Decide on this document, or on its quote, under Needs you first.", Words.Missing("restore_check_open"));
        Assert.AreEqual("The server's own words.", Words.OfProblem("a_new_code", "The server's own words."));
        Assert.AreEqual(Words.Unknown, Words.OfProblem("a_new_code", ""));
    }

    [TestMethod]
    [DataRow("http://example.test")]
    [DataRow("https://example.test/path")]
    [DataRow("ftp://localhost")]
    [DataRow("https://user@example.test")]
    public void AnUnsafeServerAddressIsRefused(string address) => Assert.ThrowsExactly<InvalidOperationException>(() => AppSettings.CheckedServer(address));

    [TestMethod]
    public void OnlyPagesOfTheServerAreOpened()
    {
        var settings = new AppSettings { Server = AppSettings.CheckedServer("https://connect.example.test"), VersionNumber = 1 };
        Assert.IsNotNull(settings.OwnPage("https://connect.example.test/documents/1"));
        foreach (var other in (string?[])["https://connect.example.test.evil.test/x", "http://connect.example.test/x", "file:///c:/x.exe", "x", null])
        {
            Assert.IsNull(settings.OwnPage(other), other);
        }
    }

    [TestMethod]
    public void ALostDocumentCarriesItsOwnWordsAndSums()
    {
        var lost = Restoring.ToLost(Samples.Issued("invoice", "INV-0007"))!;
        Assert.AreEqual(("INV-0007", "Anna Cole", 4500L), (lost.Number, lost.Customer.Name, lost.Sums[2]));
        Assert.IsNull(Restoring.ToLost(Samples.Quote()));
    }
}
