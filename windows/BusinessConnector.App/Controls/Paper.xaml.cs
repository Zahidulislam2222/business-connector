using BusinessConnector.Core.Screens;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace BusinessConnector.App.Controls;

/// <summary>A document as it will be, or is, on paper. Everything is plain text.</summary>
public sealed partial class Paper : UserControl
{
    public static readonly DependencyProperty ViewProperty = DependencyProperty.Register(nameof(View), typeof(PaperView), typeof(Paper), new PropertyMetadata(null));

    public Paper() => InitializeComponent();

    public PaperView? View
    {
        get => (PaperView?)GetValue(ViewProperty);
        set => SetValue(ViewProperty, value);
    }
}
