using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Controls;

/// <summary>The sums of a document with the total at the end.</summary>
public sealed partial class SumList : UserControl
{
    public static readonly DependencyProperty RowsProperty = DependencyProperty.Register(nameof(Rows), typeof(object), typeof(SumList), new PropertyMetadata(null));
    public static readonly DependencyProperty TotalProperty = DependencyProperty.Register(nameof(Total), typeof(string), typeof(SumList), new PropertyMetadata(""));

    public SumList() => InitializeComponent();

    public object? Rows
    {
        get => GetValue(RowsProperty);
        set => SetValue(RowsProperty, value);
    }

    public string Total
    {
        get => (string)GetValue(TotalProperty);
        set => SetValue(TotalProperty, value);
    }
}
