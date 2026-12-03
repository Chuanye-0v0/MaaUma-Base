using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Data;
using Avalonia.Data.Converters;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.Views.UserControls;
using System.Collections.Generic;
using System.Linq;
using HorizontalAlignment = Avalonia.Layout.HorizontalAlignment;
using VerticalAlignment = Avalonia.Layout.VerticalAlignment;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView
{
    /// <summary>
    /// 创建 checkbox 类型的多选 ToggleButton 控件
    /// </summary>
    private Control CreateCheckboxControl(
        MaaInterface.MaaInterfaceSelectOption option,
        MaaInterface.MaaInterfaceOption interfaceOption)
    {
        var container = new StackPanel { Margin = new Thickness(10, 6, 10, 6), Spacing = 4 };

        interfaceOption.InitializeIcon();

        // Header（显示 option 名称和图标）
        var headerPanel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(0)
        };
        var iconDisplay = new DisplayIcon
        {
            IconSize = 20,
            Margin = new Thickness(0, 0, 6, 0),
            VerticalAlignment = VerticalAlignment.Center
        };
        iconDisplay.Bind(DisplayIcon.IconSourceProperty, new Binding(nameof(MaaInterface.MaaInterfaceOption.ResolvedIcon)) { Source = interfaceOption });
        iconDisplay.Bind(IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOption.HasIcon)) { Source = interfaceOption });
        headerPanel.Children.Add(iconDisplay);

        var headerText = new TextBlock { FontSize = 14 };
        headerText.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(interfaceOption.DisplayName, interfaceOption.Name));
        headerText.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        headerPanel.Children.Add(headerText);

        var tooltipText = GetTooltipText(interfaceOption.Description, interfaceOption.Document);
        if (!string.IsNullOrWhiteSpace(tooltipText))
        {
            var docBlock = new TooltipBlock();
            docBlock.Bind(TooltipBlock.TooltipTextProperty, new ResourceBinding(tooltipText));
            headerPanel.Children.Add(docBlock);
        }
        container.Children.Add(headerPanel);

        // 初始化 SelectedCases
        option.SelectedCases ??= new List<string>(interfaceOption.DefaultCases ?? new List<string>());

        // WrapPanel of ToggleButtons
        var wrapPanel = new WrapPanel
        {
            Orientation = Orientation.Horizontal,
            Margin = new Thickness(0, 2, 0, 2)
        };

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
                    Margin = new Thickness(2),
                    Padding = new Thickness(8, 4, 8, 4),
                };

                var btnContent = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 4 };

                var btnIcon = new DisplayIcon
                {
                    IconSize = 16,
                    VerticalAlignment = VerticalAlignment.Center
                };
                btnIcon.Bind(DisplayIcon.IconSourceProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.ResolvedIcon)) { Source = caseOption });
                btnIcon.Bind(IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.HasIcon)) { Source = caseOption });

                var textBlock = new TextBlock
                {
                    VerticalAlignment = VerticalAlignment.Center,
                    TextTrimming = TextTrimming.CharacterEllipsis
                };
                textBlock.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(caseOption.DisplayName, caseOption.Name));

                btnContent.Children.Add(btnIcon);
                btnContent.Children.Add(textBlock);
                toggleBtn.Content = btnContent;

                toggleBtn.Bind(IsEnabledProperty, new Binding("Idle") { Source = Instances.RootViewModel });
                toggleBtn.Bind(ToolTip.TipProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayDescription)) { Source = caseOption });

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
                    SaveConfiguration();
                };

                wrapPanel.Children.Add(toggleBtn);
            }
        }

        container.Children.Add(wrapPanel);
        return container;
    }

    private Grid CreateToggleControl(
        MaaInterface.MaaInterfaceSelectOption option,
        int yesValue,
        int noValue,
        MaaInterface.MaaInterfaceOption interfaceOption,
        DragItemViewModel source
    )
    {
        // 外层容器，包含主选项和子配置项
        var outerContainer = new StackPanel();

        // 子配置项容器
        var subOptionsContainer = new StackPanel
        {
            Margin = new Thickness(0) // 由 Border 的 Padding 控制间距
        };

        var button = new ToggleSwitch
        {
            IsChecked = option.Index == yesValue,
            Classes =
            {
                "Switch"
            },
            MaxHeight = 60,
            MaxWidth = 100,
            Margin = new Thickness(0, 4, 0, 4),
            HorizontalAlignment = HorizontalAlignment.Right,
            Tag = option.Name,
            VerticalAlignment = VerticalAlignment.Center
        };

        button.Bind(IsEnabledProperty, new Binding("Idle")
        {
            Source = Instances.RootViewModel
        });

        // 更新子配置项显示的方法
        void UpdateSubOptions(int selectedIndex)
        {
            subOptionsContainer.Children.Clear();

            if (interfaceOption.Cases == null || selectedIndex < 0 || selectedIndex >= interfaceOption.Cases.Count)
                return;

            var selectedCase = interfaceOption.Cases[selectedIndex];
            if (selectedCase.Option == null || selectedCase.Option.Count == 0)
                return;

            // 确保 SubOptions 列表已初始化
            option.SubOptions ??= new List<MaaInterface.MaaInterfaceSelectOption>();

            // 查找或创建子配置项的 SelectOption
            foreach (var subOptionName in selectedCase.Option)
            {
                var existingSubOption = option.SubOptions.FirstOrDefault(o => o.Name == subOptionName);

                if (existingSubOption == null)
                {
                    existingSubOption = CreateDefaultSelectOption(subOptionName);
                    option.SubOptions.Add(existingSubOption);
                }

                if (existingSubOption != null)
                {
                    AddSubOption(subOptionsContainer, existingSubOption, source);
                }
            }
        }

        button.IsCheckedChanged += (_, _) =>
        {
            option.Index = button.IsChecked == true ? yesValue : noValue;
            UpdateSubOptions(option.Index ?? 0);
            SaveConfiguration();
        };

        // 初始化时显示子配置项
        UpdateSubOptions(option.Index ?? 0);

        // 初始化图标
        interfaceOption.InitializeIcon();

        // 使用 ResourceBinding 支持语言动态切换
        button.Bind(ToolTip.TipProperty, new ResourceBindingWithFallback(option.DisplayName, option.Name));
        var textBlock = new TextBlock
        {
            FontSize = 14,
            Margin = new Thickness(10, 0, 5, 0),
            TextTrimming = TextTrimming.CharacterEllipsis,
            VerticalAlignment = VerticalAlignment.Center
        };
        textBlock.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(option.DisplayName, option.Name));
        textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

        var grid = new Grid
        {
            ColumnDefinitions =
            {
                new ColumnDefinition
                {
                    Width = GridLength.Auto
                },
                new ColumnDefinition
                {
                    Width = new GridLength(1, GridUnitType.Star)
                },
                new ColumnDefinition
                {
                    Width = GridLength.Auto
                }
            },
            Margin = new Thickness(0, 6, 10, 6)
        };
        var stackPanel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Left,
        };

        // 添加图标（使用数据绑定支持动态更新）
        var iconDisplay = new DisplayIcon
        {
            IconSize = 20,
            Margin = new Thickness(10, 0, 0, 0),
            VerticalAlignment = VerticalAlignment.Center
        };
        iconDisplay.Bind(DisplayIcon.IconSourceProperty, new Binding(nameof(MaaInterface.MaaInterfaceOption.ResolvedIcon))
        {
            Source = interfaceOption
        });
        iconDisplay.Bind(IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOption.HasIcon))
        {
            Source = interfaceOption
        });
        stackPanel.Children.Add(iconDisplay);

        stackPanel.Children.Add(textBlock);

        // 优先使用 Description，没有则使用 Document
        var tooltipText = GetTooltipText(interfaceOption.Description, interfaceOption.Document);
        if (!string.IsNullOrWhiteSpace(tooltipText))
        {
            var docBlock = new TooltipBlock();
            docBlock.Bind(TooltipBlock.TooltipTextProperty, new ResourceBinding(tooltipText));
            stackPanel.Children.Add(docBlock);
        }

        Grid.SetColumn(stackPanel, 0);
        Grid.SetColumn(button, 2);
        grid.Children.Add(stackPanel);
        grid.Children.Add(button);

        // 将主 grid 和子配置项容器添加到外层容器
        outerContainer.Children.Add(grid);

        // 用 Border 包装子选项容器，添加左边框线以增强视觉层次
        var subOptionsBorder = new Border
        {
            BorderThickness = new Thickness(2, 0, 0, 0),
            Background = Brushes.Transparent,
            Margin = new Thickness(12, 2, 0, 2),
            Padding = new Thickness(4, -12, 0, 2),
            Child = subOptionsContainer
        };
        subOptionsBorder.Bind(Border.BorderBrushProperty, new DynamicResourceExtension("SukiPrimaryColor"));
        subOptionsBorder.Bind(IsVisibleProperty, new Binding("Children.Count")
        {
            Source = subOptionsContainer,
            Converter = new FuncValueConverter<int, bool>(count => count > 0)
        });
        outerContainer.Children.Add(subOptionsBorder);

        // 返回包装后的 Grid
        var wrapperGrid = new Grid();
        wrapperGrid.Children.Add(outerContainer);
        return wrapperGrid;
    }
}
