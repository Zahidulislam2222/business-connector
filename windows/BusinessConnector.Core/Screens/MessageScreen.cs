using BusinessConnector.Core.Data;
using BusinessConnector.Core.Sync;
using BusinessConnector.Core.Wire;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace BusinessConnector.Core.Screens;

/// <summary>Words for the customer. The app never sends them: the owner shares them and says so.</summary>
public sealed partial class MessageScreen(Parts parts, Guid documentId, string purpose) : Screen(parts)
{
    public static IReadOnlyList<PickItem> Tones { get; } =
    [
        new(new Guid(1, 0, 0, new byte[8]), "Friendly"), new(new Guid(2, 0, 0, new byte[8]), "Formal"), new(new Guid(3, 0, 0, new byte[8]), "Firm"),
    ];

    private Guid? _message;
    private DocumentOut? _document;
    private bool _loading;
    private bool _isUnsaved;

    [ObservableProperty]
    public partial string Title { get; set; } = Words.Purpose(purpose);

    [ObservableProperty]
    public partial string About { get; set; } = "";

    [ObservableProperty]
    public partial string Text { get; set; } = "";

    [ObservableProperty]
    public partial bool HasText { get; set; }

    [ObservableProperty]
    public partial bool IsWriting { get; set; }

    [ObservableProperty]
    public partial bool IsByAi { get; set; }

    [ObservableProperty]
    public partial bool CanAskAi { get; set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasAiWords))]
    public partial string AiWords { get; set; } = "";

    [ObservableProperty]
    public partial PickItem Mood { get; set; } = Tones[0];

    [ObservableProperty]
    public partial bool CanStart { get; set; }

    [ObservableProperty]
    public partial bool HasPdf { get; set; }

    public bool HasAiWords => AiWords.Length > 0;

    [RelayCommand]
    private void UseOwnWords() => Write(byAi: false);

    [RelayCommand]
    private void AskAi() => Write(byAi: true);

    [RelayCommand]
    private Task ShareAsync() => TryAsync(async () =>
    {
        var file = _document?.PdfId is not null ? await Parts.Files.PdfAsync(_document) : null;
        await Parts.Platform.ShareAsync(About, Text, file);
    });

    [RelayCommand]
    private void Copy()
    {
        Parts.Platform.Copy(Text);
        Say("The text was copied.", Tone.Good);
    }

    [RelayCommand]
    private void SentIt()
    {
        if (_message is { } id)
        {
            Parts.Edits.SayShared(id);
            Parts.Store.Write(w => w.Keep(Names.MessageText(id), null));
            Parts.Engine.Nudge();
            Parts.Navigator.Back();
        }
    }

    protected override void Load()
    {
        var seen = Parts.Store.Read(w =>
        {
            var last = w.Shown<MessageOut>(Kinds.Message).Where(m => m.DocumentId == documentId && m.Purpose == purpose && m.State != "shared")
                .OrderByDescending(m => m.Version == 0).FirstOrDefault(m => _message is null || m.Id == _message);
            return (
                Document: w.Shown<DocumentOut>(Kinds.Document, documentId), Message: last,
                Typed: last is null ? null : w.Kept(Names.MessageText(last.Id)),
                Parked: last is null ? null : w.Entries(Kinds.Message, last.Id).FirstOrDefault(e => e.State == EntryStates.Parked),
                Config: w.Kept<Config>(Names.Config));
        });
        _document = seen.Document;
        About = seen.Document is { } d ? $"{Words.Kind(d.Kind)} {d.Number} for {d.Customer?.Name}" : "";
        HasPdf = seen.Document?.PdfId is not null;
        CanAskAi = seen.Config?.Ai.Ready == true;
        AiWords = CanAskAi ? "" : Words.Ai(seen.Config?.Ai.WhyNot ?? "ai_not_agreed");
        _message = seen.Message?.Id;
        IsWriting = seen.Message is { State: "writing" } && seen.Parked is null;
        CanStart = seen.Message is null && seen.Document is not null;
        HasText = seen.Message is { State: "ready" };
        IsByAi = seen.Message is { MadeBy: "ai", State: "ready" };
        if (seen.Parked is { } parked)
        {
            Say(parked.Words, Tone.Bad);
        }
        else if (IsWriting)
        {
            Say(Parts.Engine.State.Phase == Phase.NoSignal ? "Saved on this PC. The text comes when there is a connection." : "The text is being written.", Tone.Wait);
        }
        else if (HasText && NoticeTone == Tone.Wait)
        {
            Say("The text is ready.", Tone.Good);
        }
        if (HasText && !_isUnsaved)
        {
            _loading = true;
            Text = seen.Typed ?? seen.Message!.Text;
            _loading = false;
        }
    }

    private void Write(bool byAi)
    {
        var tone = Tones.ToList().IndexOf(Mood) switch { 1 => "formal", 2 => "firm", _ => "friendly" };
        _message = Parts.Edits.WriteMessage(documentId, purpose, byAi, tone);
        Parts.Engine.Nudge();
    }

    partial void OnTextChanged(string value)
    {
        if (!_loading && _message is { } id)
        {
            _isUnsaved = !KeepTyped(Names.MessageText(id), value);
        }
    }

    public override bool ClosesQuietly() => !_isUnsaved || _message is not { } id || !(_isUnsaved = !KeepTyped(Names.MessageText(id), Text));

    public override Task<bool> LeaveAsync() => LeaveTypedAsync();
}
