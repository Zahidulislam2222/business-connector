using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Controls;

/// <summary>A line of text that Narrator reads when its words change or when it appears.</summary>
public static class Live
{
    public static readonly DependencyProperty SpeaksProperty =
        DependencyProperty.RegisterAttached("Speaks", typeof(bool), typeof(Live), new PropertyMetadata(false, OnSpeaks));

    public static bool GetSpeaks(TextBlock text) => (bool)text.GetValue(SpeaksProperty);

    public static void SetSpeaks(TextBlock text, bool value) => text.SetValue(SpeaksProperty, value);

    private static void Speak(TextBlock text)
    {
        if (text.Visibility == Visibility.Visible)
        {
            FrameworkElementAutomationPeer.FromElement(text)?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
        }
    }

    private static void OnSpeaks(DependencyObject sender, DependencyPropertyChangedEventArgs e)
    {
        if (sender is TextBlock text && e.NewValue is true)
        {
            AutomationProperties.SetLiveSetting(text, AutomationLiveSetting.Polite);
            text.RegisterPropertyChangedCallback(TextBlock.TextProperty, (_, _) => Speak(text));
            text.RegisterPropertyChangedCallback(UIElement.VisibilityProperty, (_, _) => Speak(text));
        }
    }
}
