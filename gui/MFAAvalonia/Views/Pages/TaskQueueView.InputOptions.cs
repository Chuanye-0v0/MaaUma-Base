using Avalonia;
using Avalonia.Controls;
using Avalonia.Data;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.Views.UserControls;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using FontWeight = Avalonia.Media.FontWeight;
using HorizontalAlignment = Avalonia.Layout.HorizontalAlignment;
using VerticalAlignment = Avalonia.Layout.VerticalAlignment;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView
{
    private bool IsValidIntegerInput(string text)
    {
        // 空字符串或仅包含负号是允许的
        if (string.IsNullOrEmpty(text) || text == "-")
            return true;

        // 检查是否以负号开头，且负号只出现一次
        if (text.StartsWith("-") && (text.Length == 1 || (!char.IsDigit(text[1]) || text.LastIndexOf("-") != 0)))
            return false;

        // 检查是否只包含数字和可能的负号
        for (int i = 0; i < text.Length; i++)
        {
            if (i == 0 && text[i] == '-')
                continue; // 允许第一个字符是负号

            if (!char.IsDigit(text[i]))
                return false; // 其他字符必须是数字
        }

        return true;
    }

    private string FilterToInteger(string text)
    {
        // 1. 去除所有非数字和非负号字符
        string filtered = new string(text.Where(c => c == '-' || char.IsDigit(c)).ToArray());

        // 2. 处理负号位置和数量
        if (filtered.Contains('-'))
        {
            // 确保负号只出现在开头且只有一个
            if (filtered[0] != '-' || filtered.Count(c => c == '-') > 1)
            {
                filtered = filtered.Replace("-", "");
            }
        }

        // 3. 处理空字符串或仅负号的情况
        if (string.IsNullOrEmpty(filtered) || filtered == "-")
        {
            return filtered;
        }

        // 4. 去除前导零
        if (filtered.Length > 1 && filtered[0] == '0')
        {
            filtered = filtered.TrimStart('0');
        }

        return filtered;
    }

    /// <summary>
    /// 创建 input 类型的控件
    /// </summary>
    private Control CreateInputControl(
        MaaInterface.MaaInterfaceSelectOption option,
        MaaInterface.MaaInterfaceOption interfaceOption,
        DragItemViewModel source)
    {
        var container = new StackPanel()
        {
            Margin = interfaceOption.Inputs.Count == 1 ? new Thickness(0, 0, 0, 0) : new Thickness(10, 3, 10, 3)
        };

        // 确保 Data 字典已初始化
        option.Data ??= new Dictionary<string, string?>();

        if (interfaceOption.Inputs == null || interfaceOption.Inputs.Count == 0)
            return container;

        // 初始化图标
        interfaceOption.InitializeIcon();

        foreach (var input in interfaceOption.Inputs)
        {
            if (string.IsNullOrEmpty(input.Name)) continue;

            // 获取当前值或默认值
            if (!option.Data.TryGetValue(input.Name, out var currentValue) || currentValue == null)
            {
                currentValue = input.Default ?? string.Empty;
                option.Data[input.Name] = currentValue;
            }

            // 如果存储的是特殊标记，在 UI 中显示为 "null"
            var displayValue = currentValue == MaaInterface.MaaInterfaceOption.ExplicitNullMarker ? "null" : currentValue;

            var pipelineType = input.PipelineType?.ToLower() ?? "string";

            // 对于 bool 类型，使用 ToggleSwitch
            if (pipelineType == "bool")
            {
                var toggleGrid = CreateBoolInputControl(input, currentValue, option, interfaceOption);
                container.Children.Add(toggleGrid);
            }
            else
            {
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
                    Margin = interfaceOption.Inputs.Count == 1 ? new Thickness(10, 6, 10, 6) : new Thickness(0, 3, 0, 3)
                };

                // 创建输入框
                var textBox = new TextBox
                {
                    MinWidth = 120,
                    Margin = new Thickness(0, 2, 0, 2),
                    Text = displayValue
                };
                Grid.SetColumn(textBox, 1);

                if (!string.IsNullOrWhiteSpace(input.PatternMsg))
                    textBox.Bind(TextBox.WatermarkProperty, new ResourceBinding(input.PatternMsg));

                // 绑定启用状态
                textBox.Bind(IsEnabledProperty, new Binding("Idle")
                {
                    Source = Instances.RootViewModel
                });
// 验证和保存
                var fieldName = input.Name;
                var verifyPattern = input.Verify;

                textBox.TextChanged += (_, _) =>
                {
                    var text = textBox.Text ?? string.Empty;

                    // 类型验证
                    if (pipelineType == "int" && !IsValidIntegerInput(text))
                    {
                        textBox.Text = FilterToInteger(text);
                        if (textBox.CaretIndex > textBox.Text.Length)
                        {
                            textBox.CaretIndex = textBox.Text.Length;
                        }
                        return;
                    }

                    // 正则验证 - 使用DataValidationErrors
                    if (!string.IsNullOrEmpty(verifyPattern))
                    {
                        try
                        {
                            var regex = new Regex(verifyPattern);
                            if (!regex.IsMatch(text))
                            {
                                // 设置验证错误
                                var errorMessage = !string.IsNullOrWhiteSpace(input.PatternMsg)
                                    ? LanguageHelper.GetLocalizedString(input.PatternMsg)
                                    : "Invalid input";

                                DataValidationErrors.SetErrors(textBox, new[]
                                {
                                    errorMessage
                                });
                            }
                            else
                            {
                                // 清除验证错误
                                DataValidationErrors.ClearErrors(textBox);
                            }
                        }
                        catch (Exception ex)
                        {
                            // 校验失败时仍保存用户的输入。
                            LoggerHelper.Debug($"选项 {fieldName} 的输入校验失败：{ex.Message}");
                        }
                    }

                    // 如果输入 "null" 字符串，则存储特殊标记以便在 config 中区分
                    // 运行时会将特殊标记解析为实际的 null 值
                    option.Data[fieldName] = text == "null" ? MaaInterface.MaaInterfaceOption.ExplicitNullMarker : text;

                    // 生成 pipeline override
                    if (interfaceOption.PipelineOverride != null)
                    {
                        option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(
                            option.Data.Where(kv => kv.Value != null)
                                .ToDictionary(kv => kv.Key, kv => kv.Value!));
                    }

                    SaveConfiguration();
                };

                SaveConfiguration();


                // 初始化 pipeline override
                if (interfaceOption.PipelineOverride != null)
                {
                    option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(
                        option.Data.Where(kv => kv.Value != null)
                            .ToDictionary(kv => kv.Key, kv => kv.Value!));
                }
                Grid.SetColumn(textBox, 1);

                // 标签 - 使用 ResourceBindingWithFallback 支持语言动态切换
                var textBlock = new TextBlock
                {
                    FontSize = 14,
                    VerticalAlignment = VerticalAlignment.Center,
                    HorizontalAlignment = HorizontalAlignment.Left,
                };
                textBlock.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(input.DisplayName, input.Name));
                textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

                var stackPanel = new StackPanel
                {
                    MinWidth = 180,
                    Orientation = Orientation.Horizontal,
                    VerticalAlignment = VerticalAlignment.Center,
                    HorizontalAlignment = HorizontalAlignment.Left,
                };

                Grid.SetColumn(stackPanel, 0);

                // 添加图标（仅当只有一个输入字段时显示，多个输入字段时图标在 header 中显示）
                if (interfaceOption.Inputs.Count == 1)
                {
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
                }

                stackPanel.Children.Add(textBlock);
                var tooltipText = GetTooltipText(input.Description, null);
                if (!string.IsNullOrWhiteSpace(tooltipText))
                {
                    var docBlock = new TooltipBlock();
                    docBlock.Bind(TooltipBlock.TooltipTextProperty, new ResourceBinding(tooltipText));
                    stackPanel.Children.Add(docBlock);
                }
                // 布局自适应
                grid.Children.Add(textBox);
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
                        Grid.SetRow(textBox, 1);
                        Grid.SetColumn(stackPanel, 0);
                        Grid.SetColumn(textBox, 0);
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
                        Grid.SetRow(textBox, 0);
                        Grid.SetColumn(stackPanel, 0);
                        Grid.SetColumn(textBox, 1);
                    }
                };

                container.Children.Add(grid);
            }
        }

        // 添加主标签（option 名称）- 只有在多个输入字段时才显示
        if (interfaceOption.Inputs.Count > 1)
        {
            var headerPanel = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                VerticalAlignment = VerticalAlignment.Center,
                Margin = new Thickness(-2, 4, 5, 4)
            };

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
            headerPanel.Children.Add(iconDisplay);

            var headerText = new TextBlock
            {
                FontSize = 14,
                FontWeight = FontWeight.SemiBold,
            };
            headerText.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(interfaceOption.DisplayName, interfaceOption.Name));
            headerText.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiText"));
            headerPanel.Children.Add(headerText);

            container.Children.Insert(0, headerPanel);
        }

        return container;
    }

    /// <summary>
    /// 创建 bool 类型的 input 控件（使用 ToggleSwitch）
    /// </summary>
    private Grid CreateBoolInputControl(
        MaaInterface.MaaInterfaceOptionInput input,
        string currentValue,
        MaaInterface.MaaInterfaceSelectOption option,
        MaaInterface.MaaInterfaceOption interfaceOption)
    {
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

        // 解析当前值为 bool
        bool isChecked = currentValue.Equals("true", StringComparison.OrdinalIgnoreCase) || currentValue == "1";

        var toggleSwitch = new ToggleSwitch
        {
            IsChecked = isChecked,
            Classes =
            {
                "Switch"
            },
            MaxHeight = 60,
            MaxWidth = 100,
            Margin = new Thickness(0, 2, 0, 2),
            HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Center
        };

        toggleSwitch.Bind(IsEnabledProperty, new Binding("Idle")
        {
            Source = Instances.RootViewModel
        });

        toggleSwitch.Bind(ToolTip.TipProperty, new ResourceBindingWithFallback(input.DisplayName, input.Name));

        var fieldName = input.Name;
        toggleSwitch.IsCheckedChanged += (_, _) =>
        {
            var boolValue = toggleSwitch.IsChecked == true;
            option.Data[fieldName] = boolValue.ToString().ToLower();

            // 生成 pipeline override
            if (interfaceOption.PipelineOverride != null)
            {
                option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(
                    option.Data.Where(kv => kv.Value != null)
                        .ToDictionary(kv => kv.Key, kv => kv.Value!));
            }

            SaveConfiguration();
        };

        // 标签
        var textBlock = new TextBlock
        {
            FontSize = 14,
            Margin = new Thickness(10, 0, 5, 0),
            TextTrimming = TextTrimming.CharacterEllipsis,
            VerticalAlignment = VerticalAlignment.Center
        };
        textBlock.Bind(TextBlock.TextProperty, new ResourceBindingWithFallback(input.DisplayName, input.Name));
        textBlock.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

        var stackPanel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Left,
        };
        stackPanel.Children.Add(textBlock);

        // 添加 tooltip
        var tooltipText = GetTooltipText(input.Description, null);
        if (!string.IsNullOrWhiteSpace(tooltipText))
        {
            var docBlock = new TooltipBlock();
            docBlock.Bind(TooltipBlock.TooltipTextProperty, new ResourceBinding(tooltipText));
            stackPanel.Children.Add(docBlock);
        }

        Grid.SetColumn(stackPanel, 0);
        Grid.SetColumn(toggleSwitch, 2);
        grid.Children.Add(stackPanel);
        grid.Children.Add(toggleSwitch);

        return grid;
    }
}
