using BusinessConnector.Core.Data;
using BusinessConnector.Core.Net;
using BusinessConnector.Core.Rules;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

/// <summary>A document that was issued. Its words never change; only what happened with it does.</summary>
public sealed partial class DocumentScreen(Parts parts, Guid id) : Screen(parts)
{
    private DocumentOut? _document;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasPaper))]
    public partial PaperView? Paper { get; set; }

    [ObservableProperty]
    public partial string State { get; set; } = "";

    [ObservableProperty]
    public partial Tone StateTone { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasProblem))]
    public partial string Problem { get; set; } = "";

    [ObservableProperty]
    public partial bool IsPdfReady { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasPdfWords))]
    public partial string PdfWords { get; set; } = "";

    [ObservableProperty]
    public partial bool IsPdfMissing { get; set; }

    [ObservableProperty]
    public partial string Chased { get; set; } = "";

    [ObservableProperty]
    public partial bool CanAccept { get; set; }

    [ObservableProperty]
    public partial bool CanDecline { get; set; }

    [ObservableProperty]
    public partial bool CanPay { get; set; }

    [ObservableProperty]
    public partial bool CanUndo { get; set; }

    [ObservableProperty]
    public partial bool CanInvoice { get; set; }

    [ObservableProperty]
    public partial bool CanCredit { get; set; }

    [ObservableProperty]
    public partial bool CanMessage { get; set; }

    [ObservableProperty]
    public partial string OtherWords { get; set; } = "";

    [ObservableProperty]
    public partial bool HasOther { get; set; }

    [ObservableProperty]
    public partial bool AsksReason { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasReason))]
    public partial string Reason { get; set; } = "";

    private Guid? _other;

    public bool HasPaper => Paper is not null;
    public bool HasProblem => Problem.Length > 0;
    public bool HasPdfWords => PdfWords.Length > 0;
    public bool HasReason => Reason.Trim().Length > 0;

    [RelayCommand]
    private Task OpenPdfAsync() => WithPdfAsync(Parts.Platform.OpenFileAsync);

    [RelayCommand]
    private Task SavePdfAsync() => WithPdfAsync(async path =>
    {
        if (await Parts.Platform.ChoosePlaceAsync(Files.NameOf(_document!), ".pdf", "PDF") is { } place)
        {
            File.Copy(path, place, overwrite: true);
            Say("The PDF was saved.", Tone.Good);
        }
    });

    [RelayCommand]
    private Task SharePdfAsync() => WithPdfAsync(path => Parts.Platform.ShareAsync(Paper!.Title, "", path));

    [RelayCommand]
    private void MakePdfAgain()
    {
        Parts.Edits.AskPdfAgain(id);
        Parts.Engine.Watch();
        IsPdfMissing = false;
        Say("The PDF is being made again.", Tone.Wait);
    }

    [RelayCommand]
    private void Mark(string mark)
    {
        if (_document is { } document && Can.Do(document.Kind, document.State).Contains(mark))
        {
            Parts.Edits.Mark(id, mark);
            Parts.Engine.Nudge();
            Say(mark switch
            {
                Can.Accepted => "Marked as accepted.",
                Can.Declined => "Marked as declined.",
                Can.Paid => "Marked as paid.",
                _ => "The mark was taken back.",
            }, Tone.Good);
        }
    }

    [RelayCommand]
    private void MakeInvoice()
    {
        if (_document is { } quote && CanInvoice)
        {
            var made = Parts.Edits.MakeInvoice(quote);
            Parts.Engine.Nudge();
            Parts.Navigator.Go(new Place.Draft(made));
        }
    }

    [RelayCommand]
    private void AskReason() => AsksReason = true;

    [RelayCommand]
    private void MakeCreditNote()
    {
        if (_document is { } invoice && CanCredit && HasReason)
        {
            var made = Parts.Edits.MakeCreditNote(invoice, Reason.Trim());
            Parts.Engine.Nudge();
            (AsksReason, Reason) = (false, "");
            Parts.Navigator.Go(new Place.Draft(made));
        }
    }

    [RelayCommand]
    private void WriteMessage()
    {
        if (_document is { } document)
        {
            var isLate = document.Expired || (document.Kind == DocumentKinds.Invoice && document.DueOn < DateOnly.FromDateTime(Parts.Clock.Local.LocalDateTime));
            Parts.Navigator.Go(new Place.Message(id, (document.Kind, isLate) switch
            {
                (DocumentKinds.Quote, false) => "send_quote",
                (DocumentKinds.Quote, true) => "chase_quote",
                (_, false) => "send_invoice",
                _ => "chase_invoice",
            }));
        }
    }

    [RelayCommand]
    private void OpenOther()
    {
        if (_other is { } other)
        {
            Parts.Navigator.Go(DocumentsScreen.PlaceOf(Parts, other));
        }
    }

    protected override void Load()
    {
        var (document, entries, all) = Parts.Store.Read(w => (
            w.Shown<DocumentOut>(Kinds.Document, id), w.Entries(Kinds.Document, id), w.Shown<DocumentOut>(Kinds.Document)));
        _document = document;
        if (document is null)
        {
            Problem = "This document is not on this PC.";
            return;
        }
        Paper = PaperView.Of(document);
        State = DocumentsScreen.Item(document, entries).State;
        StateTone = DocumentsScreen.ToneOf(document);
        Problem = entries.FirstOrDefault(e => e.State == EntryStates.Parked)?.Words ?? "";
        IsPdfReady = document.PdfId is not null;
        PdfWords = IsPdfReady ? "" : "The PDF is being made.";
        Chased = document.ChasedOn is { } day ? $"You last wrote to the customer on {Words.Day(day)}." : "";
        var can = Can.Do(document.Kind, document.State);
        (CanAccept, CanDecline, CanPay) = (can.Contains(Can.Accepted), can.Contains(Can.Declined), can.Contains(Can.Paid));
        (CanUndo, CanMessage) = (can.Contains(Can.Undo), can.Contains(Can.Message));
        var made = all.FirstOrDefault(d => d.FromQuoteId == id || d.CorrectsId == id);
        CanInvoice = can.Contains(Can.Invoice) && made is null;
        CanCredit = can.Contains(Can.Credit) && made is null;
        _other = made?.Id ?? document.FromQuoteId ?? document.CorrectsId;
        var other = all.FirstOrDefault(d => d.Id == _other);
        HasOther = other is not null;
        OtherWords = other is null ? "" : $"Open {Words.Kind(other.Kind).ToLowerInvariant()} {other.Number ?? "draft"}";
    }

    private Task WithPdfAsync(Func<string, Task> work) => TryAsync(async () =>
    {
        if (_document is not { PdfId: not null } document)
        {
            return;
        }
        try
        {
            await work(await Parts.Files.PdfAsync(document));
        }
        catch (RefusedException refused) when (refused.Problem.Code is "file_missing" or "not_found")
        {
            IsPdfMissing = true;
            Say("The PDF is missing on the server. Let it be made again.", Tone.Bad);
        }
    });
}
