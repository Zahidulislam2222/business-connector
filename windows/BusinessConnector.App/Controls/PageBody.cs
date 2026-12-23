using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Controls;

/// <summary>The frame of a scrolling page. Its look is in Themes/Styles.xaml.</summary>
public sealed partial class PageBody : ContentControl
{
    public static readonly DependencyProperty TitleProperty = DependencyProperty.Register(nameof(Title), typeof(string), typeof(PageBody), new PropertyMetadata(""));
    public static readonly DependencyProperty NoticeProperty = DependencyProperty.Register(nameof(Notice), typeof(string), typeof(PageBody), new PropertyMetadata(""));
    public static readonly DependencyProperty NoticeToneProperty = DependencyProperty.Register(nameof(NoticeTone), typeof(Tone), typeof(PageBody), new PropertyMetadata(Tone.Plain));
    public static readonly DependencyProperty IsBusyProperty = DependencyProperty.Register(nameof(IsBusy), typeof(bool), typeof(PageBody), new PropertyMetadata(false));

    public PageBody() => DefaultStyleKey = typeof(PageBody);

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
