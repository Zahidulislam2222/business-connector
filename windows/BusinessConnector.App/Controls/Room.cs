using Microsoft.UI.Xaml;
using Windows.UI.ViewManagement;

namespace BusinessConnector.App.Controls;

/// <summary>Whether things fit side by side. Larger text needs more room, so the width counts in the person's text size.</summary>
internal static class Room
{
    private static readonly UISettings Settings = new();

#if DEBUG
    /// <summary>A text size that a test tries out.</summary>
    public static double? Tried { get; set; }

    public static double TextSize => Tried ?? Settings.TextScaleFactor;
#else
    public static double TextSize => Settings.TextScaleFactor;
#endif

    public static bool For(double width, FrameworkElement place) => place.ActualWidth >= width * TextSize;
}
