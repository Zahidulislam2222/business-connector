using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Controls;

/// <summary>Title, "working" and the sentence about what just happened.</summary>
public sealed partial class PageHead : UserControl
{
    public static readonly DependencyProperty TitleProperty = DependencyProperty.Register(nameof(Title), typeof(string), typeof(PageHead), new PropertyMetadata(""));
    public static readonly DependencyProperty NoticeProperty = DependencyProperty.Register(nameof(Notice), typeof(string), typeof(PageHead), new PropertyMetadata(""));
    public static readonly DependencyProperty NoticeToneProperty = DependencyProperty.Register(nameof(NoticeTone), typeof(Tone), typeof(PageHead), new PropertyMetadata(Tone.Plain));
    public static readonly DependencyProperty IsBusyProperty = DependencyProperty.Register(nameof(IsBusy), typeof(bool), typeof(PageHead), new PropertyMetadata(false));

    public static readonly DependencyProperty ActionsProperty = DependencyProperty.Register(nameof(Actions), typeof(object), typeof(PageHead), new PropertyMetadata(null));

    private const double SideBySide = 620;
    private const double Gap = 12;

    public PageHead() => InitializeComponent();

    /// <summary>What can be done on this page: beside the title, and below it in a narrow window.</summary>
    public object? Actions
    {
        get => GetValue(ActionsProperty);
        set => SetValue(ActionsProperty, value);
    }

    public string Title
    {
        get => (string)GetValue(TitleProperty);
        set => SetValue(TitleProperty, value);
    }

    public string Notice
    {
        get => (string)GetValue(NoticeProperty);
        set => SetValue(NoticeProperty, value);
    }

    public Tone NoticeTone
    {
        get => (Tone)GetValue(NoticeToneProperty);
        set => SetValue(NoticeToneProperty, value);
    }

    public bool IsBusy
    {
        get => (bool)GetValue(IsBusyProperty);
        set => SetValue(IsBusyProperty, value);
    }

    private void OnSize(object sender, SizeChangedEventArgs e)
    {
        var wide = Actions is not null && Room.For(SideBySide, this);
        Row.RowSpacing = wide || Actions is null ? 0 : Gap;
        Grid.SetColumnSpan(Words, wide ? 1 : 2);
        Grid.SetRow(Place, wide ? 0 : 1);
        Grid.SetColumn(Place, wide ? 1 : 0);
        Grid.SetColumnSpan(Place, wide ? 1 : 2);
    }
}
