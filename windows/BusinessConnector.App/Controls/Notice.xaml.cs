using System.Windows.Input;
using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Controls;

/// <summary>A sentence on the color of its kind, read aloud when it appears. Without text it takes no room.</summary>
public sealed partial class Notice : UserControl
{
    public static readonly DependencyProperty TextProperty = DependencyProperty.Register(nameof(Text), typeof(string), typeof(Notice), new PropertyMetadata("", OnText));
    public static readonly DependencyProperty ToneProperty = DependencyProperty.Register(nameof(Tone), typeof(Tone), typeof(Notice), new PropertyMetadata(Tone.Plain, OnTone));
    public static readonly DependencyProperty ButtonProperty = DependencyProperty.Register(nameof(Button), typeof(string), typeof(Notice), new PropertyMetadata("", OnButton));
    public static readonly DependencyProperty CommandProperty = DependencyProperty.Register(nameof(Command), typeof(ICommand), typeof(Notice), new PropertyMetadata(null, OnButton));

    private const double SideBySide = 560;
    private const double Gap = 8;

    public Notice()
    {
        InitializeComponent();
        Loaded += (_, _) => VisualStateManager.GoToState(this, Tone.ToString(), false);
    }

    public string Text
    {
        get => (string)GetValue(TextProperty);
        set => SetValue(TextProperty, value);
    }

    public Tone Tone
    {
        get => (Tone)GetValue(ToneProperty);
        set => SetValue(ToneProperty, value);
    }

    public string Button
    {
        get => (string)GetValue(ButtonProperty);
        set => SetValue(ButtonProperty, value);
    }

    public ICommand? Command
    {
        get => (ICommand?)GetValue(CommandProperty);
        set => SetValue(CommandProperty, value);
    }

    private void OnSize(object sender, SizeChangedEventArgs e)
    {
        var wide = Room.For(SideBySide, this);
        Row.RowSpacing = wide || Act.Visibility == Visibility.Collapsed ? 0 : Gap;
        Grid.SetRow(Act, wide ? 0 : 1);
        Grid.SetColumn(Act, wide ? 1 : 0);
    }

    private static void OnText(DependencyObject sender, DependencyPropertyChangedEventArgs e)
    {
        var notice = (Notice)sender;
        notice.Visibility = notice.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (notice.Text.Length > 0)
        {
            if (notice.IsLoaded)
            {
                // The button that led to it may be far below on a long page.
                notice.StartBringIntoView(new BringIntoViewOptions { AnimationDesired = false });
            }
            FrameworkElementAutomationPeer.FromElement(notice.Words)?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
        }
    }

    private static void OnTone(DependencyObject sender, DependencyPropertyChangedEventArgs e) =>
        VisualStateManager.GoToState((Notice)sender, e.NewValue.ToString(), false);

    private static void OnButton(DependencyObject sender, DependencyPropertyChangedEventArgs e)
    {
        var notice = (Notice)sender;
        (notice.Act.Content, notice.Act.Command) = (notice.Button, notice.Command);
        notice.Act.Visibility = notice.Button.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
    }
}
