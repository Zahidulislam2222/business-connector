using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Foundation;

namespace BusinessConnector.App.Controls;

/// <summary>Side by side while there is room, otherwise on the next line. For buttons and short fields, so that a
/// window 360 pixels wide and text at 200% still show everything.</summary>
public sealed partial class WrapPanel : Panel
{
    public static readonly DependencyProperty SpacingProperty = DependencyProperty.Register(
        nameof(Spacing), typeof(double), typeof(WrapPanel), new PropertyMetadata(8d, (s, _) => ((WrapPanel)s).InvalidateMeasure()));

    public double Spacing
    {
        get => (double)GetValue(SpacingProperty);
        set => SetValue(SpacingProperty, value);
    }

    protected override Size MeasureOverride(Size availableSize)
    {
        foreach (var child in Children)
        {
            child.Measure(new Size(availableSize.Width, double.PositiveInfinity));
        }
        double widest = 0, height = 0;
        foreach (var row in Rows(availableSize.Width))
        {
            widest = Math.Max(widest, row.Sum(c => c.DesiredSize.Width) + (Spacing * (row.Count - 1)));
            height += row.Max(c => c.DesiredSize.Height) + (height > 0 ? Spacing : 0);
        }
        return new Size(widest, height);
    }

    protected override Size ArrangeOverride(Size finalSize)
    {
        double y = 0;
        foreach (var row in Rows(finalSize.Width))
        {
            // Each child gets the whole height of its row and places itself there with its own VerticalAlignment.
            double x = 0, high = row.Max(c => c.DesiredSize.Height);
            foreach (var child in row)
            {
                child.Arrange(new Rect(x, y, child.DesiredSize.Width, high));
                x += child.DesiredSize.Width + Spacing;
            }
            y += high + Spacing;
        }
        return finalSize;
    }

    private List<List<UIElement>> Rows(double width)
    {
        List<List<UIElement>> rows = [];
        double x = 0;
        foreach (var child in Children.Where(c => c.DesiredSize is not { Width: 0, Height: 0 })) // the others are hidden
        {
            if (rows.Count == 0 || x + child.DesiredSize.Width > width)
            {
                rows.Add([]);
                x = 0;
            }
            rows[^1].Add(child);
            x += child.DesiredSize.Width + Spacing;
        }
        return rows;
    }
}
