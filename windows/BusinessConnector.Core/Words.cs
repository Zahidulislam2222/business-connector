using System.Globalization;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core;

/// <summary>The words that the code chooses by a code or a state. Fixed labels are in the views.</summary>
public static class Words
{
    public const string AppName = "Business Connector";
    public const string BrowserDone = "You are signed in. Close this page and go back to the app.";
    public const string BrowserRefused = "The sign-in was refused. Close this page and go back to the app.";
    public const string BrowserUnknown = "This page belongs to no sign-in. Go back to the app and start again.";

    public const string NoSignal = "No connection. Your work is saved on this PC and is sent later.";
    public const string NeedsSignal = "This needs a connection. Try again when you are online.";
    public const string SignedOut = "You are signed out. Everything stays on this PC. Sign in again to send it.";
    public const string UpdateNeeded = "Please update the app. Until then nothing is sent, and everything stays on this PC.";
    public const string NotFinal = "Not final yet";
    public const string SavedHere = "Saved on this PC";
    public const string NotUnlocked = "Nothing was approved, because the unlock was not finished.";
    public const string Unknown = "Something did not work.";
    public const string StorageLow = "This PC has almost no free space. Free some space, or new work cannot be saved.";
    public const string NotSaved = "This could not be saved on this PC. Check the free space on the disk, and keep this window open until it works.";

    private static readonly CultureInfo British = CultureInfo.GetCultureInfo("en-GB");

    private static readonly Dictionary<string, string> Problems = new()
    {
        ["changed_elsewhere"] = "This was changed on another device. Choose which version to keep.",
        ["removed_elsewhere"] = "This was removed on another device.",
        ["check_fields"] = "Some fields are not right. Open it and correct them.",
        ["unfinished"] = "This is not finished, so it is not sent yet.",
        ["approval_needed"] = "Payment words, tax number or legal name changed. Open Business details and approve the change.",
        ["approval_not_valid"] = "This approval was not accepted. Sign out and in again, then try once more.",
        ["use_web_page"] = "This PC has no approval key. Approve it on the web page that opens.",
        ["already_issued"] = "This was already issued and cannot change any more.",
        ["not_ready"] = "Something is still missing before this can be issued.",
        ["confirm_details"] = "Payment or tax details changed lately. Check them first.",
        ["unknown_item"] = "A price on this draft is no longer in the price list. Open the draft and choose another one.",
        ["price_missing"] = "A line still needs a price. Open the draft and type it.",
        ["unknown_tax_rate"] = "This tax rate no longer exists. Open it and choose another one.",
        ["unknown_customer"] = "This customer no longer exists. Open it and choose another one.",
        ["in_use"] = "Prices still use this tax rate. Change those prices first.",
        ["currency_in_use"] = "The currency cannot change while there are documents.",
        ["has_an_invoice"] = "This quote already has an invoice.",
        ["has_a_credit_note"] = "This invoice already has a credit note.",
        ["quote_not_accepted"] = "Mark the quote as accepted first.",
        ["note_has_a_draft"] = "There is already a draft for this note.",
        ["file_missing"] = "The file is missing on the server.",
        ["too_many_requests"] = "Too many requests in a short time. Wait a minute.",
        ["too_slow"] = "The server was too slow. The app tries again later.",
        ["our_side"] = "Something went wrong on the server. The app tries again.",
        ["numbers_not_confirmed"] = "Confirm your last numbers first, under Needs you.",
        ["quote_missing"] = "The quote of this invoice waits for your decision too. Decide on the quote first, then on this invoice.",
        ["other_draft"] = "A newer draft for the same invoice or quote is in the way. Discard that draft first, then take this back.",
        ["unsupported_currency"] = "The server cannot write papers in this currency. Keep the paper you sent, and ask for help if you need it here.",
        ["details_lost"] = "The server was restored from a backup and has older payment words, tax number or legal name. Yours count again only after you approve them.",
        ["not_found"] = "The server does not know this any more.",
    };

    private static readonly Dictionary<string, string> MissingWords = new()
    {
        ["no_lines"] = "Add at least one line.",
        ["line_without_price"] = "A line still needs a price.",
        ["no_customer"] = "Choose the customer.",
        ["customer_without_address"] = "The customer needs an address.",
        ["business_details_missing"] = "Add your legal name and address under Business details.",
        ["tax_number_missing"] = "Add your tax number under Business details, or take the tax off the lines.",
        ["numbers_not_confirmed"] = "Confirm your last numbers under Needs you.",
        ["restore_check_open"] = "Decide on this document, or on its quote, under Needs you first.",
        ["letters_not_printable"] = "The PDF cannot print some letters. Take them out.",
    };

    private static readonly Dictionary<string, string> AiReasons = new()
    {
        ["ai_not_agreed"] = "AI is off until you read what is sent and agree, under Settings.",
        ["ai_switched_off"] = "You switched AI off. You can switch it on under Settings.",
        ["ai_off"] = "AI is paused by the service. Everything else works.",
        ["ai_not_set_up"] = "AI is not set up on this server. Everything else works.",
        ["daily_limit"] = "Today's limit for AI is reached. Write it by hand, or try again tomorrow.",
        ["monthly_limit"] = "This month's limit for AI is reached. Write it by hand.",
        ["budget"] = "AI is paused by the service until next month. Write it by hand.",
        ["provider_paused"] = "The AI company does not answer now. Try again later, or write it by hand.",
        ["nothing_heard"] = "Nothing could be heard in the recording. Write it by hand.",
        ["file_missing"] = "The recording is missing on the server. Write it by hand.",
    };

    public static string Of(Problem problem) => OfProblem(problem.Code, problem.Message);

    /// <summary>Known codes have their own words; an unknown one is shown with the server's words.</summary>
    public static string OfProblem(string code, string serverWords) =>
        Problems.GetValueOrDefault(code) ?? (serverWords.Length > 0 ? serverWords : Unknown);

    public static string OfStorage(Exception problem) =>
        Data.Store.IsFull(problem) ? StorageLow : Data.Store.IsStorageProblem(problem) ? NotSaved : Unknown;

    /// <param name="letters">What the PDF cannot print. The words name them, so that the owner finds them.</param>
    public static string Missing(string code, IReadOnlyList<string>? letters = null) =>
        code == "letters_not_printable" && letters is { Count: > 0 } ? $"The PDF cannot print {Letters(letters)}. Take {(letters.Count == 1 ? "it" : "them")} out."
            : MissingWords.GetValueOrDefault(code, code.Replace('_', ' '));

    /// <summary>Whether something is missing that the owner does under Needs you.</summary>
    public static bool IsDecidedElsewhere(IReadOnlyList<string> missing) => missing.Any(m => m is "numbers_not_confirmed" or "restore_check_open");

    public static string Letters(IReadOnlyList<string> letters) =>
        (letters.Count == 1 ? "this letter: " : "these letters: ") + string.Join(" ", letters);

    public static string Ai(string code) => AiReasons.GetValueOrDefault(code, "The draft did not work. Try again, or write it by hand.");

    public static string Kind(string kind) => kind switch
    {
        DocumentKinds.Quote => "Quote",
        DocumentKinds.Invoice => "Invoice",
        DocumentKinds.CreditNote => "Credit note",
        Kinds.Profile => "Business details",
        Kinds.Customer => "Customer",
        Kinds.TaxRate => "Tax rate",
        Kinds.Price => "Price",
        Kinds.Document => "Document",
        Kinds.Capture => "Note",
        Kinds.Message => "Message",
        _ => kind,
    };

    public static string State(DocumentOut document) => document.State switch
    {
        States.Draft when document.MadeBy == "ai" => "Draft, made by AI",
        States.Draft when document.MadeBy == "claude" => "Draft, asked for by Claude",
        States.Draft => "Draft",
        States.Issued when document.Expired => "No answer, date passed",
        States.Issued when document.Kind == DocumentKinds.Quote => "Waiting for an answer",
        States.Issued when document.Kind == DocumentKinds.Invoice => "Not paid yet",
        States.Issued => "Issued",
        States.Accepted => "Accepted",
        States.Declined => "Declined",
        States.Invoiced => "Invoiced",
        States.Paid => "Paid",
        States.Credited => "Credited",
        _ => document.State,
    };

    public static string Note(CaptureOut note) => note.State switch
    {
        "uploading" when note.MissingFiles.Count > 0 => "A file of this note is still on its way",
        "uploading" => "Being sent",
        "working" => "The draft is being made",
        "drafted" => "Draft made",
        "kept" => "Kept",
        "paused" or "failed" => Ai(note.Problem),
        _ => note.State,
    };

    public static string Purpose(string purpose) => purpose switch
    {
        "send_quote" => "Send the quote",
        "send_invoice" => "Send the invoice",
        "chase_quote" => "Ask about the quote",
        "chase_invoice" => "Remind of the invoice",
        _ => purpose,
    };

    public static string Platform(string platform) => platform switch
    {
        "android" => "Android",
        "windows" => "Windows",
        _ => platform,
    };

    public static string Day(DateOnly? day) => day?.ToString("d MMMM yyyy", British) ?? "";

    public static string Moment(DateTimeOffset at) => at.ToLocalTime().ToString("d MMM yyyy, HH:mm", British);

    public static string Count(int number, string one, string many) =>
        number == 1 ? $"1 {one}" : $"{number.ToString("N0", British)} {many}";

    public static string Quantity(string quantity, string unit) => unit.Length == 0 ? quantity : $"{quantity} {unit}";
}
