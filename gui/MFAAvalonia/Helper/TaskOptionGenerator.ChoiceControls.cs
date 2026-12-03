using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Data;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.Views.UserControls;
using System;
using System.Collections.Generic;
using System.Linq;
using Lang.Avalonia.MarkupExtensions;
using SukiUI.Extensions;

namespace MFAAvalonia.Helper;

public partial class TaskOptionGenerator
{
    /// <summary>
    /// 创建 checkbox 类型的多选 ToggleButton 控件（任务 8）
    /// </summary>
    private Control CreateCheckboxControl(MaaInterface.MaaInterfaceSelectOption option, MaaInterface.MaaInterfaceOption interfaceOption, DragItemViewModel source)
    {
        var container = new StackPanel { Margin = new Thickness(10, 10, 10, 6), Spacing = 4 };

        interfaceOption.InitializeIcon();

        // Header（显示 option 名称和图标）
        var header = CreateOptionHeader(interfaceOption);
        header.Margin = new Thickness(0); // 外层 container 已提供垂直间距，去掉 header 内部多余的上下 margin
        container.Children.Add(header);

        // 初始化 SelectedCases（任务 9）
        option.SelectedCases ??= new List<string>(interfaceOption.DefaultCases ?? new List<string>());

        // WrapPanel of ToggleButtons（等宽按钮，自然换行）
        var wrapPanel = new WrapPanel
        {
            Margin = new Thickness(0, 2, 0, 2),
            HorizontalAlignment = HorizontalAlignment.Left
        };

        // Sub-options container（显示所有被勾选 case 的子选项）
        var subOptionsContainer = new StackPanel();

        // Sub-option update logic for checkbox（与 select/switch 不同，需要显示所有已勾选 case 的子选项）
        void UpdateSubOptions()
        {
            subOptionsContainer.Children.Clear();
            if (interfaceOption.Cases == null) return;

            option.SubOptions ??= new List<MaaInterface.MaaInterfaceSelectOption>();
            var selectedCases = option.SelectedCases ?? new List<string>();

            foreach (var caseItem in interfaceOption.Cases)
            {
                if (caseItem.Name == null || !selectedCases.Contains(caseItem.Name)) continue;
                if (caseItem.Option == null || caseItem.Option.Count == 0) continue;

                foreach (var subOptionName in caseItem.Option)
                {
                    var existing = option.SubOptions.FirstOrDefault(o => o.Name == subOptionName);
                    if (existing == null)
                    {
                        existing = CreateDefaultSelectOption(subOptionName);
                        option.SubOptions.Add(existing);
                    }
                    AddSubOption(subOptionsContainer, existing, source);
                }
            }
        }

        if (interfaceOption.Cases != null)
        {
            foreach (var caseOption in interfaceOption.Cases)
            {
                caseOption.InitializeDisplayName();
                var caseName = caseOption.Name ?? string.Empty;
                var isChecked = option.SelectedCases.Contains(caseName);

                var toggleBtn = new ToggleButton
                {
                    IsChecked = isChecked,
                    Margin = new Thickness(2,2,6,6),
                    Padding = new Thickness(6, 4, 6, 4),
                    HorizontalAlignment = HorizontalAlignment.Stretch,
                    HorizontalContentAlignment = HorizontalAlignment.Center,
                };

                // 按钮内容：图标 + 滚动文字（用 Grid 让 MarqueeTextBlock 自适应剩余宽度）
                var btnContent = new Grid
                {
                    ColumnDefinitions =
                    {
                        new ColumnDefinition { Width = GridLength.Auto },
                        new ColumnDefinition { Width = GridLength.Star },
                        new ColumnDefinition { Width = GridLength.Auto },
                    }
                };

                var iconDisplay = new DisplayIcon
                {
                    IconSize = 16,
                    Margin = new Thickness(0, 0, 4, 0),
                    VerticalAlignment = VerticalAlignment.Center
                };
                iconDisplay.Bind(DisplayIcon.IconSourceProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.ResolvedIcon)) { Source = caseOption });
                iconDisplay.Bind(Visual.IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.HasIcon)) { Source = caseOption });
                Grid.SetColumn(iconDisplay, 0);

                var marqueeText = new MarqueeTextBlock
                {
                    VerticalContentAlignment = VerticalAlignment.Center,
                    HorizontalAlignment = HorizontalAlignment.Stretch,
                };
                marqueeText.Bind(MarqueeTextBlock.TextProperty, new ResourceBindingWithFallback(caseOption.DisplayName, caseOption.Name));
                Grid.SetColumn(marqueeText, 1);

                btnContent.Children.Add(iconDisplay);
                btnContent.Children.Add(marqueeText);
                toggleBtn.Content = btnContent;

                BindIdleEnabled(toggleBtn);

                var capturedCaseName = caseName;
                toggleBtn.IsCheckedChanged += (_, _) =>
                {
                    if (toggleBtn.IsChecked == true)
                    {
                        if (!option.SelectedCases.Contains(capturedCaseName))
                            option.SelectedCases.Add(capturedCaseName);
                    }
                    else
                    {
                        option.SelectedCases.Remove(capturedCaseName);
                    }
                    UpdateSubOptions();
                    saveConfigurationAction();
                };

                // TooltipBlock 放在 ToggleButton 内部（btnContent 末尾），
                // TooltipBlock 会自动检测父级 Button 并通过 PointerMoved 坐标追踪来显示 Flyout，
                // 绕过 SukiUI 按钮模板 ContentPresenter 的 IsHitTestVisible="False" 限制。
                if (caseOption.HasDescription)
                {
                    var tooltipBlock = new TooltipBlock
                    {
                        Margin = new Thickness(2, 0, 0, 0),
                        VerticalAlignment = VerticalAlignment.Center
                    };
                    tooltipBlock.Bind(TooltipBlock.TooltipTextProperty,
                        new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayDescription)) { Source = caseOption });
                    Grid.SetColumn(tooltipBlock, 2);
                    btnContent.Children.Add(tooltipBlock);
                }

                wrapPanel.Children.Add(toggleBtn);
            }
        }

        // 首次布局后测量所有按钮自然宽度，取最大值统一设置 MinWidth（等宽效果）
        if (wrapPanel.Children.Count > 0)
        {
            wrapPanel.LayoutUpdated += EqualizeOnce;
            void EqualizeOnce(object? s, EventArgs ev)
            {
                wrapPanel.LayoutUpdated -= EqualizeOnce;
                double maxWidth = 0;
                foreach (var child in wrapPanel.Children)
                {
                    if (child is ToggleButton btn)
                    {
                        btn.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
                        if (btn.DesiredSize.Width > maxWidth)
                            maxWidth = btn.DesiredSize.Width;
                    }
                }
                if (maxWidth > 0)
                {
                    // 限制最大宽度不超过容器宽度减去按钮 Margin
                    var containerWidth = container.Bounds.Width;
                    if (containerWidth > 0)
                    {
                        var btnMarginH = 2 + 6; // Margin Left + Right
                        maxWidth = Math.Min(maxWidth, containerWidth - btnMarginH);
                    }
                    foreach (var child in wrapPanel.Children)
                    {
                        if (child is ToggleButton btn)
                            btn.MinWidth = maxWidth;
                    }
                }
            }
        }

        container.Children.Add(wrapPanel);

        // Initialize sub-options for default checked cases
        UpdateSubOptions();

        // Enhanced Sub-option visualization
        container.Children.Add(CreateNestedOptionsBorder(subOptionsContainer));
        return container;
    }

    private Control CreateToggleControl(
        MaaInterface.MaaInterfaceSelectOption option,
        int yesValue,
        int noValue,
        MaaInterface.MaaInterfaceOption interfaceOption,
        DragItemViewModel source)
    {
        var wrapper = new StackPanel();

        var grid = new Grid
        {
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) },
                new ColumnDefinition { Width = GridLength.Auto }
            },
            Margin = OptionRowMargin
        };

        interfaceOption.InitializeIcon();

        var toggleSwitch = new ToggleSwitch
        {
            IsChecked = option.Index == yesValue,
            Classes = { "Switch" },
            MaxHeight = 60,
            MaxWidth = 100,
            Margin = new Thickness(0, 4, 0, 4),
            HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Center,
            Tag = option.Name
        };

        BindIdleEnabled(toggleSwitch);
        toggleSwitch.Bind(ToolTip.TipProperty, new ResourceBindingWithFallback(option.DisplayName, option.Name));

        // Sub-options container
        var subOptionsContainer = new StackPanel();

        // Sub-option update logic
        void UpdateSubOptions(int index)
        {
            subOptionsContainer.Children.Clear();
            if (interfaceOption.Cases == null || index < 0 || index >= interfaceOption.Cases.Count) return;

            var selectedCase = interfaceOption.Cases[index];
            if (selectedCase.Option == null || selectedCase.Option.Count == 0) return;

            option.SubOptions ??= new List<MaaInterface.MaaInterfaceSelectOption>();

            foreach (var subOptionName in selectedCase.Option)
            {
                var existing = option.SubOptions.FirstOrDefault(o => o.Name == subOptionName);
                if (existing == null)
                {
                    existing = CreateDefaultSelectOption(subOptionName);
                    option.SubOptions.Add(existing);
                }
                AddSubOption(subOptionsContainer, existing, source);
            }
        }

        toggleSwitch.IsCheckedChanged += (_, _) =>
        {
            option.Index = toggleSwitch.IsChecked == true ? yesValue : noValue;
            UpdateSubOptions(option.Index ?? 0);
            saveConfigurationAction();
        };

        // Initialize sub-options
        UpdateSubOptions(option.Index ?? 0);

        // Label with Icon
        var labelPanel = CreateLabelPanel(option.DisplayName, option.Name, interfaceOption.Description, interfaceOption.Document);
        var icon = CreateIcon(interfaceOption);
        icon.Margin = new Thickness(0, 0, 6, 0);
        labelPanel.Children.Insert(0, icon);

        Grid.SetColumn(labelPanel, 0);
        Grid.SetColumn(toggleSwitch, 2);

        grid.Children.Add(labelPanel);
        grid.Children.Add(toggleSwitch);
        wrapper.Children.Add(grid);

        // Enhanced Sub-option visualization
        wrapper.Children.Add(CreateNestedOptionsBorder(subOptionsContainer));

        return wrapper;
    }

    private Control CreateComboBoxControl(
        MaaInterface.MaaInterfaceSelectOption option,
        MaaInterface.MaaInterfaceOption interfaceOption,
        DragItemViewModel source)
    {
        var wrapper = new StackPanel();
        var grid = CreateBaseGrid();

        interfaceOption.Cases?.ForEach(c => c.InitializeDisplayName());
        interfaceOption.InitializeIcon();

        var comboBox = new ComboBox
        {
            MinWidth = 120,
            Classes = { "LimitWidth" },
            Margin = new Thickness(0, 2, 0, 2),
            ItemsSource = interfaceOption.Cases,
            SelectedIndex = option.Index ?? 0,
            HorizontalAlignment = HorizontalAlignment.Stretch
        };

        BindIdleEnabled(comboBox);
        SetupComboBoxTemplate(comboBox);

        // Sub-options container
        var subOptionsContainer = new StackPanel();

        void UpdateSubOptions(int index)
        {
            subOptionsContainer.Children.Clear();
            if (interfaceOption.Cases == null || index < 0 || index >= interfaceOption.Cases.Count) return;

            var selectedCase = interfaceOption.Cases[index];
            if (selectedCase.Option == null || selectedCase.Option.Count == 0) return;

            option.SubOptions ??= new List<MaaInterface.MaaInterfaceSelectOption>();

            foreach (var subOptionName in selectedCase.Option)
            {
                var existing = option.SubOptions.FirstOrDefault(o => o.Name == subOptionName);
                if (existing == null)
                {
                    existing = CreateDefaultSelectOption(subOptionName);
                    option.SubOptions.Add(existing);
                }
                AddSubOption(subOptionsContainer, existing, source);
            }
        }

        comboBox.SelectionChanged += (_, _) =>
        {
            var selectedCase = comboBox.SelectedItem as MaaInterface.MaaInterfaceOptionCase;
            var resolvedIndex = selectedCase != null && interfaceOption.Cases != null
                ? interfaceOption.Cases.FindIndex(c => c.Name == selectedCase.Name)
                : comboBox.SelectedIndex;

            option.Index = resolvedIndex;
            UpdateSubOptions(resolvedIndex);
            saveConfigurationAction();
        };

        UpdateSubOptions(option.Index ?? 0);
        ComboBoxExtensions.SetDisableNavigationOnLostFocus(comboBox, true);
        ComboBoxExtensions.SetCanSearch(comboBox, true);
        ComboBoxExtensions.SetSearchMemberPath(comboBox, "DisplayName");
        comboBox.Bind(ComboBoxExtensions.SearchWatermarkProperty, new I18nBinding(LangKeys.Search));
        // Header
        var labelPanel = CreateLabelPanel(option.DisplayName, option.Name, interfaceOption.Description, interfaceOption.Document);
        var icon = CreateIcon(interfaceOption);
        icon.Margin = new Thickness(0, 0, 6, 0);
        labelPanel.Children.Insert(0, icon);

        Grid.SetColumn(labelPanel, 0);
        Grid.SetColumn(comboBox, 1);

        AddResponsiveBehavior(grid, labelPanel, comboBox);

        grid.Children.Add(labelPanel);
        grid.Children.Add(comboBox);

        wrapper.Children.Add(grid);

        // Sub-options border
        wrapper.Children.Add(CreateNestedOptionsBorder(subOptionsContainer));

        return wrapper;
    }

    private void SetupComboBoxTemplate(ComboBox comboBox)
    {
        // ... Copy ItemTemplate and SelectionBoxItemTemplate from original ...
        // Simplification for brevity in this step, but fully implemented in real code

        // IMPORTANT: Copying the complex DataTemplates for ComboBox items (Icons + MarqueeText/TextBlock + Tooltip)
        // I will implement a helper to create the DataTemplate to avoid duplicating code between ItemTemplate and SelectionBoxItemTemplate
        comboBox.ItemTemplate = new FuncDataTemplate<MaaInterface.MaaInterfaceOptionCase>((caseOption, _) => CreateComboBoxItemContent(caseOption, true));
        comboBox.SelectionBoxItemTemplate = new FuncDataTemplate<MaaInterface.MaaInterfaceOptionCase>((caseOption, _) => CreateComboBoxItemContent(caseOption, false));
    }

    private Control CreateComboBoxItemContent(MaaInterface.MaaInterfaceOptionCase? caseOption, bool isMarquee)
    {
         var grid = new Grid
         {
             ColumnDefinitions =
             {
                 new ColumnDefinition { Width = GridLength.Auto },
                 new ColumnDefinition { Width = GridLength.Star },
                 new ColumnDefinition { Width = GridLength.Auto }
             },
             HorizontalAlignment = HorizontalAlignment.Stretch
         };

         var iconDisplay = new DisplayIcon { IconSize = 20, Margin = new Thickness(0,0,6,0), VerticalAlignment = VerticalAlignment.Center };
         iconDisplay.Bind(DisplayIcon.IconSourceProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.ResolvedIcon)) { Source = caseOption });
         iconDisplay.Bind(Visual.IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.HasIcon)) { Source = caseOption });
         Grid.SetColumn(iconDisplay, 0);

         Control textControl;
         if (isMarquee)
         {
             var marquee = new MarqueeTextBlock { VerticalContentAlignment = VerticalAlignment.Center };
             marquee.Bind(MarqueeTextBlock.ForegroundProperty, new DynamicResourceExtension("SukiText"));
             marquee.Bind(MarqueeTextBlock.TextProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayName)) { Source = caseOption });
             marquee.Bind(ToolTip.TipProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayName)) { Source = caseOption });
             ToolTip.SetShowDelay(marquee, 100);
             textControl = marquee;
         }
         else
         {
             var tb = new TextBlock { TextTrimming = TextTrimming.WordEllipsis, TextWrapping = TextWrapping.NoWrap, VerticalAlignment = VerticalAlignment.Center };
             tb.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiText"));
             tb.Bind(TextBlock.TextProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayName)) { Source = caseOption });
             tb.Bind(ToolTip.TipProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayName)) { Source = caseOption });
             textControl = tb;
         }
         Grid.SetColumn(textControl, 1);

         // 始终创建 TooltipBlock，由绑定控制可见性，避免模板回收阶段 caseOption 为空时空引用
         var tooltipBlock = new TooltipBlock { Margin = new Thickness(4, 0, 0, 0) };
         tooltipBlock.Bind(TooltipBlock.TooltipTextProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayDescription)) { Source = caseOption });
         tooltipBlock.Bind(Visual.IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.HasDescription)) { Source = caseOption });
         Grid.SetColumn(tooltipBlock, 2);
         grid.Children.Add(tooltipBlock);

         grid.Children.Add(iconDisplay);
         grid.Children.Add(textControl);

         return grid;
    }
}
