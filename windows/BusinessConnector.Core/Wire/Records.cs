using System.Text.Json;
using System.Text.Json.Serialization;

namespace BusinessConnector.Core.Wire;

// The shapes of contract/openapi.json. A test compares every one of them with that file.
// Money is whole pence. Quantities and percentages are decimal text.

public static class Kinds
{
    public const string Profile = "profile", Customer = "customer", TaxRate = "tax_rate", Price = "price";
    public const string Document = "document", Capture = "capture", Message = "message";
}

public static class DocumentKinds
{
    public const string Quote = "quote", Invoice = "invoice", CreditNote = "credit_note";
}

public static class States
{
    public const string Draft = "draft", Issued = "issued", Accepted = "accepted", Declined = "declined";
    public const string Invoiced = "invoiced", Paid = "paid", Credited = "credited";
}

public static class PriceFrom
{
    public const string List = "list", Typed = "typed", None = "none";
}

// Who and what

public sealed record DeviceOut(
    Guid Id, string Name, string Platform, DateTimeOffset CreatedAt, DateTimeOffset? LastUsed, bool ThisOne, bool CanApprove);

public sealed record Me(
    string Email, string Business, string Timezone, DeviceOut Device, int CodesLeft, bool HasSecondContact,
    string AccountPage, string SupportEmail);

public sealed record Devices([property: JsonPropertyName("devices")] IReadOnlyList<DeviceOut> List);

public sealed record AiState(
    bool Ready, string WhyNot, string SpeechCompany, string WritingCompany, int CallsToday, int CallsADay);

public sealed record Config(
    DateTimeOffset ServerTime, long VoiceMaxBytes, int VoiceMaxSeconds, long PhotoMaxBytes, int PhotosPerNote,
    int LinesMax, IReadOnlyList<string> Currencies, bool UploadsOpen, AiState Ai, string PrivacyPage, string HelpPage,
    string RemovalPage);

// Records

public sealed record ProfileIn(
    string LegalName, string TradingName, string Address, string LegalAddress, string Email, string Phone,
    string TaxLabel, string TaxNumber, string Currency, bool PricesIncludeTax, string PaymentWords, string Terms,
    string SignOff, int QuoteValidDays, int InvoiceDueDays, int RemindQuoteDays, int RemindInvoiceDays,
    IReadOnlyDictionary<string, string> Messages, string CustomerSource);

public sealed record Approval(string Fingerprint, Guid Key, string Signature);

public sealed record ProfileSave(int Version, ProfileIn Profile, Approval? Approval);

public sealed record ProfileOut(
    Guid Id, int Version, string LegalName, string TradingName, string Address, string LegalAddress, string Email,
    string Phone, string TaxLabel, string TaxNumber, string Currency, bool PricesIncludeTax, string PaymentWords,
    string Terms, string SignOff, int QuoteValidDays, int InvoiceDueDays, int RemindQuoteDays, int RemindInvoiceDays,
    IReadOnlyDictionary<string, string> Messages, string CustomerSource, bool AiOn, bool AiAgreed, bool DetailsChanged)
{
    public ProfileIn ToIn() => new(
        LegalName, TradingName, Address, LegalAddress, Email, Phone, TaxLabel, TaxNumber, Currency, PricesIncludeTax,
        PaymentWords, Terms, SignOff, QuoteValidDays, InvoiceDueDays, RemindQuoteDays, RemindInvoiceDays, Messages,
        CustomerSource);

    public ProfileOut With(ProfileIn p) => this with
    {
        LegalName = p.LegalName, TradingName = p.TradingName, Address = p.Address, LegalAddress = p.LegalAddress,
        Email = p.Email, Phone = p.Phone, TaxLabel = p.TaxLabel, TaxNumber = p.TaxNumber, Currency = p.Currency,
        PricesIncludeTax = p.PricesIncludeTax, PaymentWords = p.PaymentWords, Terms = p.Terms, SignOff = p.SignOff,
        QuoteValidDays = p.QuoteValidDays, InvoiceDueDays = p.InvoiceDueDays, RemindQuoteDays = p.RemindQuoteDays,
        RemindInvoiceDays = p.RemindInvoiceDays, Messages = p.Messages, CustomerSource = p.CustomerSource,
    };
}

public sealed record Switch(bool On);

public sealed record CustomerIn(
    int Version, string Name, string Company, string Email, string Phone, string Address, string Notes);

public sealed record CustomerOut(
    Guid Id, int Version, string Name, string Company, string Email, string Phone, string Address, string Notes)
{
    public CustomerIn ToIn() => new(Version, Name, Company, Email, Phone, Address, Notes);
}

public sealed record TaxRateIn(int Version, string Name, string Percent);

public sealed record TaxRateOut(Guid Id, int Version, string Name, string Percent)
{
    public TaxRateIn ToIn() => new(Version, Name, Percent);
}

public sealed record PriceIn(int Version, string Name, string Unit, long Price, Guid? TaxRateId, string AlsoCalled);

public sealed record PriceOut(
    Guid Id, int Version, string Name, string Unit, long Price, Guid? TaxRateId, string AlsoCalled)
{
    public PriceIn ToIn() => new(Version, Name, Unit, Price, TaxRateId, AlsoCalled);
}

// Notes

public sealed record CaptureIn(
    string Text, DateTimeOffset RecordedAt, Guid? VoiceId, IReadOnlyList<Guid> PhotoIds, Guid? CustomerId, bool WantsDraft);

public sealed record CaptureOut(
    Guid Id, int Version, string State, string Text, DateTimeOffset RecordedAt, Guid? VoiceId,
    IReadOnlyList<Guid> PhotoIds, IReadOnlyList<Guid> MissingFiles, Guid? CustomerId, string Heard, string Problem,
    Guid? DocumentId);

// Documents

public sealed record LineIn(
    Guid Id, string Name, string Unit, string Quantity, string PriceFrom, long? Price, Guid? ItemId, Guid? TaxRateId,
    bool TakeListPrice);

public sealed record DocumentIn(
    int Version, string Kind, Guid? CustomerId, string About, string Notes, int Days, DateOnly? SupplyOn,
    IReadOnlyList<LineIn> Lines, Guid? CaptureId,
    Guid? FromQuoteId = null);

public sealed record LineOut(
    Guid Id, string Name, string Unit, string Quantity, string PriceFrom, long? Price, Guid? ItemId, Guid? TaxRateId,
    string TaxName, string? TaxPercent, long? Amount, long? Net, long? NewerPrice)
{
    /// <summary>Only in the local copy: the owner chose the newer list price and the server has not answered yet.</summary>
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool TakeListPrice { get; init; }
}

public sealed record TaxSum(string Percent, long Net, long Tax);

public sealed record HeardLine(
    Guid Line, string Said, bool Matched, bool Unsure, string? Name, string? Unit, string? Quantity, Guid? ItemId,
    Guid? TaxRateId);

public sealed record Heard(
    string Text, string Customer, string? About, IReadOnlyList<HeardLine> Lines, IReadOnlyList<string> Doubts);

public sealed record CustomerWords(string Name, string Company, string Address, string Email, string Phone);

public sealed record BusinessWords(
    string LegalName, string TradingName, string Address, string LegalAddress, string Email, string Phone,
    string TaxLabel, string TaxNumber, string PaymentWords, string Terms);

public sealed record DocumentOut(
    Guid Id, int Version, string Kind, string State, bool Expired, string MadeBy, string? Number, Guid? CustomerId,
    CustomerWords? Customer, BusinessWords Business, string About, string Notes, int Days, DateOnly? SupplyOn,
    string Reason, string Currency, bool PricesIncludeTax, IReadOnlyList<LineOut> Lines, IReadOnlyList<TaxSum> Taxes,
    long Net, long Tax, long Total, bool Complete, DateOnly? IssuedOn, DateOnly? DueOn, Guid? FromQuoteId,
    Guid? CorrectsId, string? CorrectsNumber, Guid? CaptureId, Heard? Heard, Heard? Suggestion, string Fingerprint,
    IReadOnlyList<string> Missing, IReadOnlyList<string>? CannotPrint, bool DetailsChanged, Guid? PdfId, DateOnly? ChasedOn, bool Recovered)
{
    public DocumentIn ToIn() => new(
        Version, Kind, CustomerId, About, Notes, Days, SupplyOn,
        [.. Lines.Select(l => new LineIn(
            l.Id, l.Name, l.Unit, l.Quantity, l.PriceFrom, l.PriceFrom == Wire.PriceFrom.Typed ? l.Price : null,
            l.ItemId, l.TaxRateId, l.TakeListPrice))],
        CaptureId, Kind == DocumentKinds.Invoice ? FromQuoteId : null);
}

public sealed record IssueIn(Approval Approval, bool DetailsConfirmed);

public sealed record NewId(Guid Id);

public sealed record CreditIn(Guid Id, string Reason);

public sealed record MarkIn(Guid Key, string Mark);

public sealed record MessageIn(Guid Id, string Purpose, bool ByAi, string Tone);

public sealed record MessageOut(
    Guid Id, int Version, Guid DocumentId, string Purpose, string State, string Text, string MadeBy);

public sealed record ReminderOut(
    Guid DocumentId, string Kind, string Number, string Customer, long Total, string Currency, int Days);

public sealed record Reminders([property: JsonPropertyName("reminders")] IReadOnlyList<ReminderOut> List, bool MarksMayBeMissing);

// Sync

public sealed record Change(
    long ChangeNumber, string Kind, Guid Id, bool Removed, JsonElement? Profile, JsonElement? Customer,
    JsonElement? TaxRate, JsonElement? Price, JsonElement? Document, JsonElement? Capture, JsonElement? Message)
{
    [JsonPropertyName("change")]
    public long ChangeNumber { get; init; } = ChangeNumber;

    /// <summary>The record as the server wrote it, with fields this version may not know yet.</summary>
    [JsonIgnore]
    public string? Body => (Kind switch
    {
        Kinds.Profile => Profile,
        Kinds.Customer => Customer,
        Kinds.TaxRate => TaxRate,
        Kinds.Price => Price,
        Kinds.Document => Document,
        Kinds.Capture => Capture,
        Kinds.Message => Message,
        _ => null,
    })?.GetRawText();
}

public sealed record Changes(
    int Generation, bool Reload, long Cursor, bool More, [property: JsonPropertyName("changes")] IReadOnlyList<Change> List,
    long? RestoredCounter);

// Requests from Claude

public sealed record RequestOut(
    Guid Id, string What, IReadOnlyList<IReadOnlyList<string>> Details, string State, bool Waiting, string Message,
    DateTimeOffset ExpiresAt, string Fingerprint);

public sealed record Requests([property: JsonPropertyName("requests")] IReadOnlyList<RequestOut> List);

public sealed record Decision(Approval Approval);

public sealed record Refusal(string Fingerprint);

public sealed record ActivityLine(long Id, DateTimeOffset At, string Who, string What, string Outcome);

public sealed record ActivityPage(IReadOnlyList<ActivityLine> Lines, long? Older);

// After a restore

public sealed record NumberState(string Kind, string Prefix, long Next, bool Confirmed, IReadOnlyList<string> Missing);

public sealed record CheckOut(
    Guid Id, string Kind, Guid? DocumentId, string Number, string Says, string? Fingerprint, LostDocument? Document,
    IReadOnlyList<string>? CannotPrint, string? Mark = null);

public sealed record RestoreState(
    long? RestoredCounter, bool ChecksOpen, IReadOnlyList<NumberState> Numbers, IReadOnlyList<CheckOut> Checks);

public sealed record LastNumbers(long Quote, long Invoice, long CreditNote);

public sealed record LostMark(Guid DocumentId, string Mark);

public sealed record LostLine(string Name, string Unit, string Quantity, long Price, string TaxName, string? TaxPercent);

public sealed record LostDocument(
    Guid Id, string Kind, string Number, DateOnly IssuedOn, DateOnly? DueOn, DateOnly? SupplyOn, string About,
    string Notes, int Days, string Reason, string? Corrects, string Currency, bool PricesIncludeTax,
    CustomerWords Customer, BusinessWords Business, IReadOnlyList<LostLine> Lines, IReadOnlyList<long> Sums, Guid? FromQuoteId = null);

public sealed record Choice(bool Apply, Approval? Approval = null);

public sealed record Done([property: JsonPropertyName("done")] bool IsDone);

public sealed record TokenAnswer(string AccessToken, string RefreshToken, int ExpiresIn, Guid DeviceId);
