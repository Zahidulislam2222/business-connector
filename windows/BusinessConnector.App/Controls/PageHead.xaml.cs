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

    public PageHead() => InitializeComponent();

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
}
