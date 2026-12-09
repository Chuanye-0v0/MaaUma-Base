using System;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using SukiUI.Controls;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Styling;

namespace UmaCutPanel;

/// <summary>Presentation-only palette shared by the Pacer center and its dialogs.</summary>
public static class PacerPolishTheme
{
    public const double TitleSize = 26, SectionSize = 18, BodySize = 15, HintSize = 13;
    public const string Bg = "PacerPolish.Bg", Panel = "PacerPolish.Panel", Panel2 = "PacerPolish.Panel2",
        Line = "PacerPolish.Line", Side = "PacerPolish.Side", Text = "PacerPolish.Text",
        Sub = "PacerPolish.Sub", Mute = "PacerPolish.Mute", Accent = "PacerPolish.Accent",
        AccentSoft = "PacerPolish.AccentSoft", Warn = "PacerPolish.Warn", WarnSoft = "PacerPolish.WarnSoft",
        Ok = "PacerPolish.Ok", OkSoft = "PacerPolish.OkSoft", Bad = "PacerPolish.Bad",
        Gauge = "PacerPolish.Gauge", GaugeMarker = "PacerPolish.GaugeMarker";

    public const string BadSoft = "PacerPolish.BadSoft";

    private const string CheckOutline = "PacerPolish.CheckOutline";
    private static readonly AttachedProperty<bool> StylesInstalledProperty =
        AvaloniaProperty.RegisterAttached<Control, bool>("StylesInstalled", typeof(PacerPolishTheme));

    // The theme dictionaries follow the inherited Avalonia ThemeVariant used by
    // SukiUI. Do not subscribe to or mutate the application's global theme.
    public static void Install(Control root)
    {
        if (root.GetValue(StylesInstalledProperty)) return;
        root.Resources.ThemeDictionaries[ThemeVariant.Dark] = Palette(false);
        root.Resources.ThemeDictionaries[ThemeVariant.Light] = Palette(true);
        // Fallback before the host attaches the view to a theme-aware window.
        root.Resources.ThemeDictionaries[ThemeVariant.Default] = Palette(false);

        // Suki's CheckBox does not template-bind its own BorderBrush to the
        // GlassCard named border. Set the outline on that card only.
        root.Styles.Add(new Style(x => x.OfType<CheckBox>().Class(":unchecked").Not(x => x.Class(":pointerover")).Template().OfType<GlassCard>().Name("border"))
        {
            Setters = {
                new Setter(TemplatedControl.BorderBrushProperty, new DynamicResourceExtension(CheckOutline)),
                new Setter(GlassCard.BorderThicknessProperty, new Thickness(1))
            }
        });
        root.Styles.Add(new Style(x => x.Is<TemplatedControl>().Class("pacer-setting-row"))
        {
            Setters = { new Setter(TemplatedControl.BorderBrushProperty, new DynamicResourceExtension(Line)) }
        });
        root.Styles.Add(new Style(x => x.Is<TemplatedControl>().Class("pacer-modified"))
        {
            Setters = { new Setter(TemplatedControl.BorderBrushProperty, new DynamicResourceExtension(Warn)) }
        });
        root.SetValue(StylesInstalledProperty, true);
    }

    private static ResourceDictionary Palette(bool light)
    {
        var resources = new ResourceDictionary();
        void Put(string key, string color) => resources[key] = new SolidColorBrush(Color.Parse(color));
        Put(Bg, light ? "#f3f4f7" : "#232427");
        Put(Panel, light ? "#ffffff" : "#2c2d31");
        Put(Panel2, light ? "#f0f1f5" : "#323338");
        Put(Line, light ? "#e0e2e8" : "#3d3e44");
        Put(CheckOutline, light ? "#7d8390" : "#82858e");
        Put(Side, light ? "#fafbfc" : "#1e1f22");
        Put(Text, light ? "#1f2329" : "#e8e8ea");
        Put(Sub, light ? "#555a64" : "#a4a6ad");
        Put(Mute, light ? "#5f6673" : "#90949e");
        Put(Accent, light ? "#2563eb" : "#4c8dff");
        Put(AccentSoft, light ? "#1a2563eb" : "#244c8dff");
        Put(Warn, light ? "#a85a0b" : "#f0a040");
        Put(WarnSoft, light ? "#24a85a0b" : "#24f0a040");
        Put(Ok, light ? "#1e7a4f" : "#4cc38a");
        Put(OkSoft, light ? "#241e7a4f" : "#244cc38a");
        Put(Bad, light ? "#b92c2c" : "#ef5d5d");
        Put(BadSoft, light ? "#24b92c2c" : "#24ef5d5d");
        Put(GaugeMarker, light ? "#1f2329" : "#e8e8ea");
        // Continuous hue is reserved for the luck measurement, not a status.
        resources[Gauge] = new LinearGradientBrush
        {
            StartPoint = new RelativePoint(0, 0.5, RelativeUnit.Relative),
            EndPoint = new RelativePoint(1, 0.5, RelativeUnit.Relative),
            GradientStops = new GradientStops
            {
                new(Color.Parse(light ? "#6c9be0" : "#3a6ea8"), 0),
                new(Color.Parse(light ? "#e6e8ee" : "#3b3d44"), 0.5),
                new(Color.Parse(light ? "#e0a865" : "#a8783a"), 1),
            }
        };
        return resources;
    }

    public static void Bind<T>(AvaloniaObject target, StyledProperty<T> property, string key) =>
        target.Bind(property, new DynamicResourceExtension(key));

    public static TextBlock TextBlock(string text, double size = BodySize, string key = Text)
    {
        var block = new TextBlock { Text = text, FontSize = size, TextWrapping = TextWrapping.Wrap,
            VerticalAlignment = VerticalAlignment.Center };
        Bind(block, Avalonia.Controls.TextBlock.ForegroundProperty, key);
        return block;
    }

    public static Border Card(Control child, double padding = 16)
    {
        var card = new Border { Child = child, Padding = new Thickness(padding),
            CornerRadius = new CornerRadius(12), BorderThickness = new Thickness(1),
            HorizontalAlignment = HorizontalAlignment.Stretch };
        Bind(card, Border.BackgroundProperty, Panel);
        Bind(card, Border.BorderBrushProperty, Line);
        return card;
    }

    public static void Primary(Button button)
    {
        button.FontSize = BodySize;
        button.FontWeight = FontWeight.SemiBold;
        button.Padding = new Thickness(16, 7);
        if (!double.IsNaN(button.Height) && button.Height < 36) button.Height = double.NaN;
        button.MinHeight = System.Math.Max(button.MinHeight, 36);
        button.VerticalContentAlignment = VerticalAlignment.Center;
        button.BorderThickness = new Thickness(1);
        Bind(button, Button.BackgroundProperty, Accent);
        Bind(button, Button.BorderBrushProperty, Accent);
        button.Foreground = Brushes.White;
    }

    public static void Secondary(Button button)
    {
        button.FontSize = BodySize;
        button.Padding = new Thickness(12, 6);
        if (!double.IsNaN(button.Height) && button.Height < 34) button.Height = double.NaN;
        button.MinHeight = System.Math.Max(button.MinHeight, 34);
        button.VerticalContentAlignment = VerticalAlignment.Center;
        button.BorderThickness = new Thickness(1);
        Bind(button, Button.BackgroundProperty, Panel2);
        Bind(button, Button.BorderBrushProperty, Line);
        Bind(button, Button.ForegroundProperty, Text);
    }

    public static void StyleContentExpander(Expander expander, string title)
    {
        var label = TextBlock("▸ " + title, HintSize, Sub);
        void SyncLabel() => label.Text = (expander.IsExpanded ? "▾ " : "▸ ") + title;
        SyncLabel();
        expander.Header = label;
        expander.Background = Brushes.Transparent;
        expander.BorderThickness = new Thickness(0);
        expander.Padding = new Thickness(0);
        expander.HorizontalAlignment = HorizontalAlignment.Stretch;
        expander.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        expander.PropertyChanged += (_, change) =>
        {
            if (change.Property == Expander.IsExpandedProperty)
                SyncLabel();
        };
        expander.TemplateApplied += (_, args) =>
        {
            if (args.NameScope.Find<Control>("PART_Icon") is { } icon)
                icon.IsVisible = false;
            if (args.NameScope.Find<ToggleButton>("PART_ToggleButton") is { } toggle)
            {
                toggle.Background = Brushes.Transparent;
                toggle.BorderThickness = new Thickness(0);
                toggle.Padding = new Thickness(0, 2);
                toggle.HorizontalAlignment = HorizontalAlignment.Left;
                toggle.HorizontalContentAlignment = HorizontalAlignment.Left;
                toggle.Cursor = new Cursor(StandardCursorType.Hand);
            }
            if (args.NameScope.Find<Control>("PART_ToggleTransform") is { } frame &&
                args.NameScope.Find<Control>("PART_ContentExpand") is { } presenter)
            {
                double lastH = -1;
                void Reflow()
                {
                    if (frame.Bounds.Height <= 0) return;
                    var targetTop = Math.Ceiling(frame.Bounds.Height) + 6;
                    if (Math.Abs(targetTop - lastH) > 1.5)
                    {
                        lastH = targetTop;
                        presenter.Margin = new Thickness(0, targetTop, 0, 0);
                    }
                }
                frame.SizeChanged += (_, _) => Reflow();
                Reflow();
            }
        };
    }
}
