using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Controls;

/// <summary>One line of a draft, with everything that can be changed about it.</summary>
public sealed partial class LineRow : UserControl
{
    public static readonly DependencyProperty LineProperty = DependencyProperty.Register(nameof(Line), typeof(LineEditor), typeof(LineRow), new PropertyMetadata(null));

    private const double SideBySide = 740;
    private const double SumWidth = 100;
    private const double QuantityWidth = 84, UnitWidth = 96, PriceWidth = 104, TaxWidth = 136;

    public LineRow() => InitializeComponent();

    public LineEditor Line
    {
        get => (LineEditor)GetValue(LineProperty);
        set => SetValue(LineProperty, value);
    }

    private void OnSize(object sender, SizeChangedEventArgs e)
    {
        var wide = Room.For(SideBySide, this);
        (Quantity.Width, Unit.Width) = (QuantityWidth * Room.TextSize, UnitWidth * Room.TextSize);
        (Price.Width, Tax.Width) = (PriceWidth * Room.TextSize, TaxWidth * Room.TextSize);
        Place(What, 0, 0, wide ? 1 : 4);
        Place(Fields, wide ? 0 : 1, wide ? 1 : 0, wide ? 1 : 4);
        Place(Sum, wide ? 0 : 2, wide ? 2 : 0, wide ? 1 : 3);
        Place(Bin, wide ? 0 : 2, 3, 1);
        Sum.MinWidth = wide ? SumWidth * Room.TextSize : 0; // a longer amount takes the room it needs
        Sum.HorizontalAlignment = wide ? HorizontalAlignment.Right : HorizontalAlignment.Left;
    }

    private static void Place(FrameworkElement part, int row, int column, int span)
    {
        Grid.SetRow(part, row);
        Grid.SetColumn(part, column);
        Grid.SetColumnSpan(part, span);
    }
}
