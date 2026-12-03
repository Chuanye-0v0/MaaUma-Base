using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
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
using SukiUI.Extensions;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView
{
    private Grid CreateComboBoxControl(
        MaaInterface.MaaInterfaceSelectOption option,
        MaaInterface.MaaInterfaceOption interfaceOption,
        DragItemViewModel source)
    {
        // 外层容器，包含主选项和子配置项
        var outerContainer = new StackPanel();

        var grid = new Grid
        {
            ColumnDefinitions =
            {
                new ColumnDefinition
                {
                    Width = new GridLength(5, GridUnitType.Star)
                },
                new ColumnDefinition
                {
                    Width = new GridLength(6, GridUnitType.Star)
                }
            },
            Margin = new Thickness(10, 3, 10, 3)
        };

        // 子配置项容器
        var subOptionsContainer = new StackPanel
        {
            Margin = new Thickness(0) // 由 Border 的 Padding 控制间距
        };

        // 初始化所有 Case 的显示名称
        if (interfaceOption.Cases != null)
        {
            foreach (var caseOption in interfaceOption.Cases)
            {
                caseOption.InitializeDisplayName();
            }
        }

        var combo = new ComboBox
        {
            MinWidth = 120,
            Classes =
            {
                "LimitWidth"
            },
            Margin = new Thickness(0, 2, 0, 2),
            ItemsSource = interfaceOption.Cases,
            ItemTemplate = new FuncDataTemplate<MaaInterface.MaaInterfaceOptionCase>((caseOption, b) =>
            {
                var itemGrid = new Grid
                {
                    ColumnDefinitions =
                    {
                        new ColumnDefinition
                        {
                            Width = GridLength.Auto
                        },
                        new ColumnDefinition
                        {
                            Width = GridLength.Star
                        },
                        new ColumnDefinition
                        {
                            Width = GridLength.Auto
                        }
                    }
                };

                // 图标显示控件
                var iconDisplay = new DisplayIcon
                {
                    IconSize = 20,
                    Margin = new Thickness(0, 0, 6, 0),
                    VerticalAlignment = VerticalAlignment.Center
                };
                iconDisplay.Bind(DisplayIcon.IconSourceProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.ResolvedIcon)));
                iconDisplay.Bind(IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.HasIcon)));
                Grid.SetColumn(iconDisplay, 0);

                var marqueeText = new MarqueeTextBlock
                {
                    VerticalContentAlignment = VerticalAlignment.Center
                };
                marqueeText.Bind(MarqueeTextBlock.ForegroundProperty, new DynamicResourceExtension("SukiText"));
                marqueeText.Bind(MarqueeTextBlock.TextProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayName)));
                marqueeText.Bind(ToolTip.TipProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayName)));
                ToolTip.SetShowDelay(marqueeText, 100);
                Grid.SetColumn(marqueeText, 1);

                var tooltipBlock = new TooltipBlock();
                tooltipBlock.Bind(TooltipBlock.TooltipTextProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayDescription)));
                tooltipBlock.Bind(IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.HasDescription)));
                Grid.SetColumn(tooltipBlock, 2);

                itemGrid.Children.Add(iconDisplay);
                itemGrid.Children.Add(marqueeText);
                itemGrid.Children.Add(tooltipBlock);
                return itemGrid;
            }),
            SelectionBoxItemTemplate = new FuncDataTemplate<MaaInterface.MaaInterfaceOptionCase>((caseOption, b) =>
            {
                var itemGrid = new Grid
                {
                    ColumnDefinitions =
                    {
                        new ColumnDefinition
                        {
                            Width = GridLength.Auto
                        },
                        new ColumnDefinition
                        {
                            Width = GridLength.Star
                        },
                        new ColumnDefinition
                        {
                            Width = GridLength.Auto
                        }
                    }
                };

                // 图标显示控件
                var iconDisplay = new DisplayIcon()
                {
                    IconSize = 20,
                    Margin = new Thickness(0, 0, 6, 0),
                    VerticalAlignment = VerticalAlignment.Center
                };
                iconDisplay.Bind(DisplayIcon.IconSourceProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.ResolvedIcon)));
                iconDisplay.Bind(IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.HasIcon)));
                Grid.SetColumn(iconDisplay, 0);

                var textBlock = new TextBlock
                {
                    TextTrimming = TextTrimming.WordEllipsis,
                    TextWrapping = TextWrapping.NoWrap,
                    VerticalAlignment = VerticalAlignment.Center
                };
                textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiText"));
                textBlock.Bind(TextBlock.TextProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayName)));
                textBlock.Bind(ToolTip.TipProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayName)));
                ToolTip.SetShowDelay(textBlock, 100);
                Grid.SetColumn(textBlock, 1);

                var tooltipBlock = new TooltipBlock();
                tooltipBlock.Bind(TooltipBlock.TooltipTextProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.DisplayDescription)));
                tooltipBlock.Bind(IsVisibleProperty, new Binding(nameof(MaaInterface.MaaInterfaceOptionCase.HasDescription)));
                Grid.SetColumn(tooltipBlock, 2);

                itemGrid.Children.Add(iconDisplay);
                itemGrid.Children.Add(textBlock);
                itemGrid.Children.Add(tooltipBlock);
                return itemGrid;
            }),

            SelectedIndex = option.Index ?? 0,
        };


        combo.Bind(IsEnabledProperty, new Binding("Idle")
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
                // 在 option.SubOptions 中查找是否已存在
                var existingSubOption = option.SubOptions.FirstOrDefault(o => o.Name == subOptionName);

                if (existingSubOption == null)
                {
                    existingSubOption = CreateDefaultSelectOption(subOptionName);
                    option.SubOptions.Add(existingSubOption);
                }

                if (existingSubOption != null)
                {
                    // 添加子配置项 UI
                    AddSubOption(subOptionsContainer, existingSubOption, source);
                }
            }
        }

        combo.SelectionChanged += (_, _) =>
        {
            var selectedCase = combo.SelectedItem as MaaInterface.MaaInterfaceOptionCase;
            var resolvedIndex = selectedCase != null && interfaceOption.Cases != null
                ? interfaceOption.Cases.FindIndex(c => c.Name == selectedCase.Name)
                : combo.SelectedIndex;

            option.Index = resolvedIndex;
            UpdateSubOptions(resolvedIndex);
            SaveConfiguration();
        };

// 初始化时显示子配置项
        UpdateSubOptions(option.Index ?? 0);

        ComboBoxExtensions.SetDisableNavigationOnLostFocus(combo, true);
        Grid.SetColumn(combo, 1);

        // 初始化图标
        interfaceOption.InitializeIcon();

        // 使用 ResourceBinding 支持语言动态切换
        var textBlock = new TextBlock
        {
            FontSize = 14,
            HorizontalAlignment = HorizontalAlignment.Left,
            VerticalAlignment = VerticalAlignment.Center,
        };
        textBlock.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(option.DisplayName, option.Name));
        textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

        var stackPanel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            MinWidth = 180,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Left,
        };
        Grid.SetColumn(stackPanel, 0);

        // 添加图标（使用数据绑定支持动态更新）
        var iconDisplay = new DisplayIcon
        {
            IconSize = 20,
            Margin = new Thickness(0, 0, 6, 0),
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
        grid.Children.Add(combo);
        grid.Children.Add(stackPanel);
        grid.SizeChanged += (sender, e) =>
        {
            var currentGrid = sender as Grid;

            if (currentGrid == null) return;

            // 计算所有列的 MinWidth 总和
            var totalMinWidth = currentGrid.Children.Sum(c => c.MinWidth);
            var availableWidth = currentGrid.Bounds.Width;
            if (availableWidth < totalMinWidth * 0.8)
            {
                // 切换为上下结构（两行）
                currentGrid.ColumnDefinitions.Clear();
                currentGrid.RowDefinitions.Clear();
                currentGrid.RowDefinitions.Add(new RowDefinition
                {
                    Height = GridLength.Auto
                });
                currentGrid.RowDefinitions.Add(new RowDefinition
                {
                    Height = GridLength.Auto
                });

                Grid.SetRow(stackPanel, 0);
                Grid.SetRow(combo, 1);
                Grid.SetColumn(stackPanel, 0);
                Grid.SetColumn(combo, 0);
            }
            else
            {
                // 恢复左右结构（两列）
                // 恢复左右结构（两列）
                currentGrid.RowDefinitions.Clear();
                currentGrid.ColumnDefinitions.Clear();
                currentGrid.ColumnDefinitions.Add(new ColumnDefinition
                {
                    Width = new GridLength(5, GridUnitType.Star)
                });
                currentGrid.ColumnDefinitions.Add(new ColumnDefinition
                {
                    Width = new GridLength(6, GridUnitType.Star)
                });
                Grid.SetRow(stackPanel, 0);
                Grid.SetRow(combo, 0);
                Grid.SetColumn(stackPanel, 0);
                Grid.SetColumn(combo, 1);
            }
        };

// 将主 grid 和子配置项容器添加到外层容器
        outerContainer.Children.Add(grid);

// 用 Border 包装子选项容器，添加左边框线以增强视觉层次
        var subOptionsBorder = new Border
        {
            BorderThickness = new Thickness(2, 0, 0, 0),
            Margin = new Thickness(12, 2, 0, 2),
            Padding = new Thickness(4, -10, 0, 2),
            Child = subOptionsContainer,
            Background = Brushes.Transparent,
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
