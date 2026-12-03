using Avalonia;
using Avalonia.Controls;
using Avalonia.Data;
using Avalonia.Data.Converters;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Views.UserControls;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using Lang.Avalonia.MarkupExtensions;

namespace MFAAvalonia.Helper;

public partial class TaskOptionGenerator
{
    // Helper Creation Methods

    private Grid CreateBaseGrid()
    {
        var grid = new Grid
        {
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = new GridLength(5, GridUnitType.Star) },
                new ColumnDefinition { Width = new GridLength(6, GridUnitType.Star) }
            },
            Margin = OptionRowMargin
        };
        return grid;
    }

    private Grid CreateSpecialTaskGrid(bool isFirstRow = false) => CreateBaseGrid();

    private Border CreateNestedOptionsBorder(StackPanel content)
    {
        var border = new Border
        {
            BorderThickness = new Thickness(2, 0, 0, 0),
            CornerRadius = new CornerRadius(0, 4, 4, 0),
            Margin = NestedOptionMargin,
            Padding = NestedOptionPadding,
            Child = content
        };
        border.Bind(Border.BorderBrushProperty, new DynamicResourceExtension("SukiPrimaryColor"));
        border.Bind(Border.BackgroundProperty, new DynamicResourceExtension("SukiPrimaryColor5"));
        border.Bind(Visual.IsVisibleProperty, new Binding("Children.Count")
        {
            Source = content,
            Converter = new FuncValueConverter<int, bool>(count => count > 0)
        });
        return border;
    }

    private StackPanel CreateLabelPanel(string displayName, string? name, string? description, List<string>? document = null, bool isResourceBinding = false, bool useI18n = false)
    {
        var stackPanel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            MinWidth = 180,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Left
        };

        var textBlock = new TextBlock
        {
            FontSize = 14,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Left,
            TextWrapping = TextWrapping.NoWrap,
            TextTrimming = TextTrimming.CharacterEllipsis
        };

        if (useI18n)
            textBlock.Bind(TextBlock.TextProperty, new I18nBinding(displayName));
        else if (isResourceBinding)
            textBlock.Bind(TextBlock.TextProperty, new ResourceBinding(displayName));
        else
            textBlock.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(displayName, name));

        textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        stackPanel.Children.Add(textBlock);

        var tooltipText = GetTooltipText(description, document);
        if (!string.IsNullOrWhiteSpace(tooltipText))
        {
            var docBlock = new TooltipBlock();
            docBlock.Bind(TooltipBlock.TooltipTextProperty, new ResourceBinding(tooltipText));
            docBlock.Margin = new Thickness(4, 0, 0, 0); // Spacing
            stackPanel.Children.Add(docBlock);
        }

        return stackPanel;
    }

    private static TextBlock CreateLabelText(string key)
    {
        var textBlock = new TextBlock
        {
            FontSize = 14,
            MinWidth = 180,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Left
        };
        textBlock.Bind(TextBlock.TextProperty, new I18nBinding(key));
        textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        return textBlock;
    }

    private DisplayIcon CreateIcon(MaaInterface.MaaInterfaceOption interfaceOption)
    {
        var iconDisplay = new DisplayIcon
        {
            IconSize = 20,
            Margin = new Thickness(0, 0, 6, 0),
            VerticalAlignment = VerticalAlignment.Center
        };
        iconDisplay.Bind(DisplayIcon.IconSourceProperty, new Binding(nameof(MaaInterface.MaaInterfaceOption.ResolvedIcon)) { Source = interfaceOption });
        iconDisplay.Bind(Visual.IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOption.HasIcon)) { Source = interfaceOption });
        return iconDisplay;
    }

    private Control CreateOptionHeader(MaaInterface.MaaInterfaceOption interfaceOption)
    {
        var headerPanel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(0, 4, 0, 4)
        };

        var icon = CreateIcon(interfaceOption);
        icon.Margin = new Thickness(0, 0, 6, 0);
        headerPanel.Children.Add(icon);

        var headerText = new TextBlock
        {
            FontSize = 14,
        };
        headerText.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(interfaceOption.DisplayName, interfaceOption.Name));
        headerText.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        headerPanel.Children.Add(headerText);

        // 添加 TooltipBlock 显示 Option 级别的 Description
        var tooltipText = GetTooltipText(interfaceOption.Description, interfaceOption.Document);
        if (!string.IsNullOrWhiteSpace(tooltipText))
        {
            var docBlock = new TooltipBlock();
            docBlock.Bind(TooltipBlock.TooltipTextProperty, new ResourceBinding(tooltipText));
            docBlock.Margin = new Thickness(4, 0, 0, 0);
            headerPanel.Children.Add(docBlock);
        }

        return headerPanel;
    }

    private void BindIdleEnabled(Control control)
    {
        control.Bind(Control.IsEnabledProperty, new Binding("Idle") { Source = Instances.RootViewModel });
    }

    private void AddResponsiveBehavior(Grid grid, Control label, Control input)
    {
        grid.SizeChanged += (sender, e) =>
        {
            if (sender is not Grid currentGrid) return;
            double totalMinWidth = currentGrid.Children.Sum(c => c is Control ctrl ? ctrl.MinWidth : 0);
            double availableWidth = currentGrid.Bounds.Width - currentGrid.Margin.Left - currentGrid.Margin.Right;

             // Responsive Switch
            if (availableWidth < totalMinWidth * 0.8)
            {
                currentGrid.ColumnDefinitions.Clear();
                currentGrid.RowDefinitions.Clear();
                currentGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                currentGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });

                Grid.SetRow(label, 0);
                Grid.SetRow(input, 1);
                Grid.SetColumn(label, 0);
                Grid.SetColumn(input, 0);
            }
            else
            {
                currentGrid.RowDefinitions.Clear();
                currentGrid.ColumnDefinitions.Clear();
                currentGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(5, GridUnitType.Star) });
                currentGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(6, GridUnitType.Star) });

                Grid.SetRow(label, 0);
                Grid.SetRow(input, 0);
                Grid.SetColumn(label, 0);
                Grid.SetColumn(input, 1);
            }
        };
    }

    private static string? GetTooltipText(string? description, List<string>? document)
    {
         if (!string.IsNullOrWhiteSpace(description))
         {
             var result = description.ResolveContentAsync(transform: false).GetAwaiter().GetResult();
             // 如果结果与输入相同（未被解析），尝试通过 resx i18n 系统解析（支持特殊任务描述等）
             if (result == description)
             {
                 var localized = description.ToLocalization();
                 if (localized != description)
                     return localized;
             }
             return result;
         }

         if (document is { Count: > 0 })
         {
             try { return LanguageHelper.GetLocalizedString(Regex.Unescape(string.Join("\\n", document))); }
             catch { return string.Join("\n", document); }
         }
         return null;
    }
}
