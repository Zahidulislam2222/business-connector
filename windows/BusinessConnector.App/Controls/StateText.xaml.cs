using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Controls;

/// <summary>A state in words. The color only repeats what the words say.</summary>
public sealed partial class StateText : UserControl
{
    public static readonly DependencyProperty TextProperty = DependencyProperty.Register(nameof(Text), typeof(string), typeof(StateText), new PropertyMetadata(""));
    public static readonly DependencyProperty ToneProperty = DependencyProperty.Register(
        nameof(Tone), typeof(Tone), typeof(StateText), new PropertyMetadata(Tone.Plain, (s, e) => VisualStateManager.GoToState((StateText)s, e.NewValue.ToString(), false)));

    public StateText()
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
}
