using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace BusinessConnector.App.Controls;

/// <summary>One document in a list, like a slip of a job book with a stub to tear off.</summary>
public sealed partial class Docket : UserControl
{
    private const double SideBySide = 600;
    private const double StubWidth = 250;
    private const double Notch = 9;

    public static readonly DependencyProperty TitleProperty = DependencyProperty.Register(nameof(Title), typeof(string), typeof(Docket), new PropertyMetadata(""));
    public static readonly DependencyProperty AboutProperty = DependencyProperty.Register(nameof(About), typeof(string), typeof(Docket), new PropertyMetadata("", OnWords));
    public static readonly DependencyProperty AmountProperty = DependencyProperty.Register(nameof(Amount), typeof(string), typeof(Docket), new PropertyMetadata(""));
    public static readonly DependencyProperty KindProperty = DependencyProperty.Register(nameof(Kind), typeof(string), typeof(Docket), new PropertyMetadata(""));
    public static readonly DependencyProperty StateProperty = DependencyProperty.Register(nameof(State), typeof(string), typeof(Docket), new PropertyMetadata(""));
    public static readonly DependencyProperty DayProperty = DependencyProperty.Register(nameof(Day), typeof(string), typeof(Docket), new PropertyMetadata("", OnWords));
    public static readonly DependencyProperty ToneProperty = DependencyProperty.Register(
        nameof(Tone), typeof(Tone), typeof(Docket), new PropertyMetadata(Tone.Plain, (s, e) => VisualStateManager.GoToState((Docket)s, e.NewValue.ToString(), false)));

    public static readonly DependencyProperty GroundProperty = DependencyProperty.Register(nameof(Ground), typeof(Brush), typeof(Docket), new PropertyMetadata(null));

    public Docket()
    {
        InitializeComponent();
        ShowWords();
        Loaded += (_, _) => VisualStateManager.GoToState(this, Tone.ToString(), false);
    }

    public string Title
    {
        get => (string)GetValue(TitleProperty);
        set => SetValue(TitleProperty, value);
    }

    public string About
    {
        get => (string)GetValue(AboutProperty);
        set => SetValue(AboutProperty, value);
    }

    public string Amount
    {
        get => (string)GetValue(AmountProperty);
        set => SetValue(AmountProperty, value);
    }

    public string Kind
    {
        get => (string)GetValue(KindProperty);
        set => SetValue(KindProperty, value);
    }

    public string State
    {
        get => (string)GetValue(StateProperty);
        set => SetValue(StateProperty, value);
    }

    public string Day
    {
        get => (string)GetValue(DayProperty);
        set => SetValue(DayProperty, value);
    }

    /// <summary>What the slip lies on. It shows through the holes.</summary>
    public Brush? Ground
    {
        get => (Brush?)GetValue(GroundProperty);
        set => SetValue(GroundProperty, value);
    }

    public Tone Tone
    {
        get => (Tone)GetValue(ToneProperty);
        set => SetValue(ToneProperty, value);
    }

    /// <summary>A list uses the same slip again for another document, so an empty line is hidden and shown here.</summary>
    private static void OnWords(DependencyObject s, DependencyPropertyChangedEventArgs e) => ((Docket)s).ShowWords();

    private void ShowWords()
    {
        AboutLine.Visibility = About.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        DayLine.Visibility = Day.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void OnSize(object sender, SizeChangedEventArgs e)
    {
        var wide = Room.For(SideBySide, this);
        var round = ((CornerRadius)Application.Current.Resources["BcRadiusDocket"]).TopLeft;
        Side.Width = new GridLength(wide ? StubWidth : 0);
        foreach (var part in new FrameworkElement[] { Stub, Holes, First, Last })
        {
            Grid.SetColumn(part, wide ? 1 : 0);
            Grid.SetRow(part, wide ? 0 : 1);
        }
        Job.CornerRadius = wide ? new CornerRadius(round, 0, 0, round) : new CornerRadius(round, round, 0, 0);
        Stub.CornerRadius = wide ? new CornerRadius(0, round, round, 0) : new CornerRadius(0, 0, round, round);
        (Last.HorizontalAlignment, Last.VerticalAlignment) =
            wide ? (HorizontalAlignment.Left, VerticalAlignment.Bottom) : (HorizontalAlignment.Right, VerticalAlignment.Top);
        // The holes run from one notch to the other.
        (Holes.X1, Holes.X2) = wide ? (0, 0) : (Notch * 2, Math.Max(Notch * 2, ActualWidth - (Notch * 2)));
        (Holes.Y1, Holes.Y2) = wide ? (Notch * 2, Math.Max(Notch * 2, ActualHeight - (Notch * 1.5))) : (0, 0);
    }
}
