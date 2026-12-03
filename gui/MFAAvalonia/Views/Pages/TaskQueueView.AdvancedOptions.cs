using Avalonia;
using Avalonia.Controls;
using Avalonia.Data;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.Views.UserControls;
using System;
using System.Collections.Generic;
using System.Linq;
using HorizontalAlignment = Avalonia.Layout.HorizontalAlignment;
using VerticalAlignment = Avalonia.Layout.VerticalAlignment;
using Avalonia.Xaml.Interactivity;
using Lang.Avalonia.MarkupExtensions;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView
{
    private void AddRepeatOption(Panel panel, DragItemViewModel source)
    {
        if (source.InterfaceItem is not { Repeatable: true }) return;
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

        var textBlock = new TextBlock
        {
            FontSize = 14,
            MinWidth = 180,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Left
        };

        Grid.SetColumn(textBlock, 0);
        textBlock.Bind(TextBlock.TextProperty, new I18nBinding("RepeatOption"));
        textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        grid.Children.Add(textBlock);
        var numericUpDown = new NumericUpDown
        {
            Value = source.InterfaceItem.RepeatCount ?? 1,
            VerticalAlignment = VerticalAlignment.Center,
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            Increment = 1,
            Minimum = -1,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Classes = { "TaskOptionLikeCombo" },
        };
        numericUpDown.Bind(IsEnabledProperty, new Binding("Idle")
        {
            Source = Instances.RootViewModel
        });
        numericUpDown.ValueChanged += (_, _) =>
        {
            source.InterfaceItem.RepeatCount = Convert.ToInt32(numericUpDown.Value);
            SaveConfiguration();
        };
        Grid.SetColumn(numericUpDown, 1);
        grid.SizeChanged += (sender, e) =>
        {
            var currentGrid = sender as Grid;
            if (currentGrid == null) return;
            // 计算所有列的 MinWidth 总和
            double totalMinWidth = currentGrid.Children.Sum(c => c.MinWidth);
            double availableWidth = currentGrid.Bounds.Width - currentGrid.Margin.Left - currentGrid.Margin.Right;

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

                Grid.SetRow(textBlock, 0);
                Grid.SetRow(numericUpDown, 1);
                Grid.SetColumn(textBlock, 0);
                Grid.SetColumn(numericUpDown, 0);
            }
            else
            {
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

                Grid.SetRow(textBlock, 0);
                Grid.SetRow(numericUpDown, 0);
                Grid.SetColumn(textBlock, 0);
                Grid.SetColumn(numericUpDown, 1);
            }
        };

        grid.Children.Add(numericUpDown);
        panel.Children.Add(grid);
    }

    private void AddAdvancedOption(Panel panel, MaaInterface.MaaInterfaceSelectAdvanced option)
    {
        if (MaaProcessor.Interface?.Advanced?.TryGetValue(option.Name, out var interfaceOption) != true) return;

        for (int i = 0; interfaceOption.Field != null && i < interfaceOption.Field.Count; i++)
        {
            var field = interfaceOption.Field[i];
            var type = i < (interfaceOption.Type?.Count ?? 0) ? (interfaceOption.Type?[i] ?? "string") : (interfaceOption.Type?.Count > 0 ? interfaceOption.Type[0] : "string");

            // 获取默认值（支持单值或列表）
            string defaultValue = string.Empty;
            if (option.Data.TryGetValue(field, out var value))
            {
                defaultValue = value;
            }
            else if (interfaceOption.Default != null && interfaceOption.Default.Count > i)
            {
                // 处理Default为单值或列表的情况
                var defaultToken = interfaceOption.Default[i];
                if (defaultToken is JArray arr)
                {
                    defaultValue = arr.Count > 0 ? arr[0].ToString() : string.Empty;
                }
                else
                {
                    defaultValue = defaultToken.ToString();
                }
            }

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

            // 创建AutoCompleteBox
            var autoCompleteBox = new AutoCompleteBox
            {
                MinWidth = 120,
                Margin = new Thickness(0, 2, 0, 2),
                Text = defaultValue,
                IsTextCompletionEnabled = true,
                FilterMode = AutoCompleteFilterMode.Custom,
                ItemFilter = (search, item) =>
                {
                    // 处理搜索文本为空的情况
                    if (string.IsNullOrEmpty(search))
                        return true;

                    // 处理项为空的情况
                    if (item == null)
                        return false;

                    // 确保项可以转换为字符串
                    var itemText = item.ToString();
                    if (string.IsNullOrEmpty(itemText))
                        return false;

                    // 执行包含匹配（不区分大小写）
                    return itemText.IndexOf(search, StringComparison.InvariantCultureIgnoreCase) >= 0;
                },
            };


            // 绑定启用状态
            autoCompleteBox.Bind(IsEnabledProperty, new Binding("Idle")
            {
                Source = Instances.RootViewModel
            });
            var completionItems = new List<string>();
            // 生成补全列表（从Default获取）
            if (interfaceOption.Default != null && interfaceOption.Default.Count > i)
            {
                var defaultToken = interfaceOption.Default[i];


                if (defaultToken is JArray arr)
                {
                    completionItems = arr.Select(item => item.ToString()).ToList();
                }
                else
                {
                    completionItems.Add(defaultToken.ToString());
                    completionItems.Add(string.Empty);
                }

                autoCompleteBox.ItemsSource = completionItems;
            }
            if (completionItems.Count > 0 && !string.IsNullOrEmpty(completionItems[0]))
            {
                var behavior = new AutoCompleteBehavior();
                Interaction.GetBehaviors(autoCompleteBox).Add(behavior);
            }
            // 文本变化事件 - 修改此处以确保文本清空时下拉框保持打开
            autoCompleteBox.TextChanged += (_, _) =>
            {
                if (type.ToLower() == "int")
                {
                    if (!IsValidIntegerInput(autoCompleteBox.Text))
                    {
                        autoCompleteBox.Text = FilterToInteger(autoCompleteBox.Text);
                        // 保持光标位置
                        if (autoCompleteBox.CaretIndex > autoCompleteBox.Text.Length)
                        {
                            autoCompleteBox.CaretIndex = autoCompleteBox.Text.Length;
                        }
                    }
                }

                option.Data[field] = autoCompleteBox.Text;
                option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(option.Data);
                SaveConfiguration();
            };
            option.Data[field] = autoCompleteBox.Text;
            option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(option.Data);
            SaveConfiguration();
            // 选择项变化事件
            autoCompleteBox.SelectionChanged += (_, _) =>
            {
                if (autoCompleteBox.SelectedItem is string selectedText)
                {
                    autoCompleteBox.Text = selectedText;
                    option.Data[field] = selectedText;
                    option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(option.Data);
                    SaveConfiguration();
                }
            };

            Grid.SetColumn(autoCompleteBox, 1);

            // 标签部分（使用 ResourceBinding 支持语言动态切换）
            var textBlock = new TextBlock
            {
                FontSize = 14,
                VerticalAlignment = VerticalAlignment.Center,
                HorizontalAlignment = HorizontalAlignment.Left,
            };
            textBlock.Bind(TextBlock.TextProperty, new ResourceBinding(field));
            textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

            var stackPanel = new StackPanel
            {
                MinWidth = 180,
                Orientation = Orientation.Horizontal,
                VerticalAlignment = VerticalAlignment.Center,
                HorizontalAlignment = HorizontalAlignment.Left,
            };
            Grid.SetColumn(stackPanel, 0);
            stackPanel.Children.Add(textBlock);

            // 优先使用 Description，没有则使用 Document[i]
            var tooltipText = GetTooltipText(interfaceOption.Description, interfaceOption.Document);
            if (!string.IsNullOrWhiteSpace(tooltipText))
            {
                var docBlock = new TooltipBlock();
                docBlock.Bind(TooltipBlock.TooltipTextProperty, new ResourceBinding(tooltipText));
                stackPanel.Children.Add(docBlock);
            }

            // 布局逻辑（保持不变）
            grid.Children.Add(autoCompleteBox);
            grid.Children.Add(stackPanel);
            grid.SizeChanged += (sender, e) =>
            {
                var currentGrid = sender as Grid;
                if (currentGrid == null) return;

                var totalMinWidth = currentGrid.Children.Sum(c => c.MinWidth);
                var availableWidth = currentGrid.Bounds.Width;
                if (availableWidth < totalMinWidth * 0.8)
                {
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
                    Grid.SetRow(autoCompleteBox, 1);
                    Grid.SetColumn(stackPanel, 0);
                    Grid.SetColumn(autoCompleteBox, 0);
                }
                else
                {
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
                    Grid.SetRow(autoCompleteBox, 0);
                    Grid.SetColumn(stackPanel, 0);
                    Grid.SetColumn(autoCompleteBox, 1);
                }
            };

            panel.Children.Add(grid);
        }
    }
}
