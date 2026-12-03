using Avalonia;
using Avalonia.Controls;
using Avalonia.Data;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Xaml.Interactivity;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Helper;

public partial class TaskOptionGenerator
{
    private Control CreateInputControl(MaaInterface.MaaInterfaceSelectOption option, MaaInterface.MaaInterfaceOption interfaceOption)
    {
        var hasOptionDescription = !string.IsNullOrWhiteSpace(GetTooltipText(interfaceOption.Description, interfaceOption.Document));
        var isSingleInput = interfaceOption.Inputs?.Count == 1;

        // 单输入且有 option description 时，需要显示 header，所以使用与多输入相同的 margin
        var needsHeader = !isSingleInput || hasOptionDescription;

        var container = new StackPanel
        {
            Margin = needsHeader ? new Thickness(10, 3, 10, 3) : new Thickness(0),
            Spacing = 4
        };

        option.Data ??= new Dictionary<string, string?>();
        if (interfaceOption.Inputs == null || interfaceOption.Inputs.Count == 0) return container;

        interfaceOption.InitializeIcon();

        // Header for multi-input options OR single input with option description
        if (needsHeader)
        {
            container.Children.Add(CreateOptionHeader(interfaceOption));
        }

        foreach (var input in interfaceOption.Inputs)
        {
            if (string.IsNullOrEmpty(input.Name)) continue;

            if (!option.Data.TryGetValue(input.Name, out var currentValue) || currentValue == null)
            {
                currentValue = input.Default ?? string.Empty;
                option.Data[input.Name] = currentValue;
            }

            var pipelineType = input.PipelineType?.ToLower() ?? "string";

            if (pipelineType == "bool")
            {
                container.Children.Add(CreateBoolInputControl(input, currentValue, option, interfaceOption));
            }
            else
            {
                container.Children.Add(CreateStringInputControl(input, currentValue, option, interfaceOption));
            }
        }

        return container;
    }

    private Control CreateHotkeyControl(MaaInterface.MaaInterfaceSelectOption option, MaaInterface.MaaInterfaceOption interfaceOption)
    {
        var inputDefinition = new MaaInterface.MaaInterfaceOption
        {
            Name = interfaceOption.Name,
            Type = "input",
            Label = interfaceOption.Label,
            Description = interfaceOption.Description,
            Icon = interfaceOption.Icon,
            Document = interfaceOption.Document,
            Inputs = interfaceOption.Hotkeys?.Select(h => new MaaInterface.MaaInterfaceOptionInput
            {
                Name = h.Name,
                Label = h.Label,
                Description = h.Description,
                Default = h.Default,
                PipelineType = "string"
            }).ToList()
        };
        return CreateInputControl(option, inputDefinition);
    }

    private Control CreateStringInputControl(
        MaaInterface.MaaInterfaceOptionInput input,
        string currentValue,
        MaaInterface.MaaInterfaceSelectOption option,
        MaaInterface.MaaInterfaceOption interfaceOption)
    {
        var grid = CreateBaseGrid();

        // Adjust margin based on whether header is shown
        var hasOptionDescription = !string.IsNullOrWhiteSpace(GetTooltipText(interfaceOption.Description, interfaceOption.Document));
        var needsHeader = interfaceOption.Inputs.Count > 1 || hasOptionDescription;

        if (needsHeader)
        {
            // When header is shown, container already has margin, so grid needs no extra left/right margin
            grid.Margin = new Thickness(0, 3, 0, 3);
        }
        else
        {
            // Single input without header needs its own margin
            grid.Margin = OptionRowMargin;
        }

        // TextBox
        var displayValue = currentValue == MaaInterface.MaaInterfaceOption.ExplicitNullMarker ? "null" : currentValue;
        var textBox = new TextBox
        {
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            BorderThickness = new Thickness(1),
            Text = displayValue,
            VerticalAlignment = VerticalAlignment.Center
        };
        textBox.Bind(TextBox.BorderBrushProperty, new DynamicResourceExtension("SukiControlBorderBrush"));

        if (!string.IsNullOrWhiteSpace(input.PatternMsg))
            textBox.Bind(TextBox.WatermarkProperty, new ResourceBinding(input.PatternMsg));

        BindIdleEnabled(textBox);

        // Events
        textBox.TextChanged += (_, _) => HandleStringInputChange(textBox, input, option, interfaceOption);

        // Initial setup
        HandleStringInputChange(textBox, input, option, interfaceOption, true);

        // Label Panel
        var labelPanel = CreateLabelPanel(input.DisplayName, input.Name, input.Description);

        // Icon (Show only if single input WITHOUT header, because header already has icon)
        if (!needsHeader)
        {
            var icon = CreateIcon(interfaceOption);
            icon.Margin = new Thickness(0, 0, 6, 0);
            labelPanel.Children.Insert(0, icon);
        }

        Grid.SetColumn(labelPanel, 0);
        Grid.SetColumn(textBox, 1);

        AddResponsiveBehavior(grid, labelPanel, textBox);

        grid.Children.Add(labelPanel);
        grid.Children.Add(textBox);

        return grid;
    }

    private Control CreateBoolInputControl(
        MaaInterface.MaaInterfaceOptionInput input,
        string currentValue,
        MaaInterface.MaaInterfaceSelectOption option,
        MaaInterface.MaaInterfaceOption interfaceOption)
    {
        // Adjust margin based on whether header is shown
        var hasOptionDescription = !string.IsNullOrWhiteSpace(GetTooltipText(interfaceOption.Description, interfaceOption.Document));
        var needsHeader = interfaceOption.Inputs.Count > 1 || hasOptionDescription;

        var grid = new Grid
        {
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) },
                new ColumnDefinition { Width = GridLength.Auto }
            },
            Margin = needsHeader ? new Thickness(0, 3, 0, 3) : new Thickness(10, 6, 10, 6)
        };

        bool isChecked = currentValue.Equals("true", StringComparison.OrdinalIgnoreCase) || currentValue == "1";

        var toggleSwitch = new ToggleSwitch
        {
            IsChecked = isChecked,
            Classes = { "Switch" },
            MaxHeight = 60,
            MaxWidth = 100,
            Margin = new Thickness(0, 2, 0, 2),
            HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Center
        };

        BindIdleEnabled(toggleSwitch);
        toggleSwitch.Bind(ToolTip.TipProperty, new ResourceBindingWithFallback(input.DisplayName, input.Name));

        var fieldName = input.Name;
        toggleSwitch.IsCheckedChanged += (_, _) =>
        {
            var boolValue = toggleSwitch.IsChecked == true;
            option.Data[fieldName] = boolValue.ToString().ToLower();
            UpdatePipeline(option, interfaceOption);
            saveConfigurationAction();
        };

        var labelPanel = CreateLabelPanel(input.DisplayName, input.Name, input.Description);
        labelPanel.Margin = new Thickness(0, 0, 5, 0);

        Grid.SetColumn(labelPanel, 0);
        Grid.SetColumn(toggleSwitch, 2);

        grid.Children.Add(labelPanel);
        grid.Children.Add(toggleSwitch);

        return grid;
    }

    // ... Methods for Advanced Options, Helper methods below ...

    private void AddAdvancedOption(Panel panel, MaaInterface.MaaInterfaceSelectAdvanced option)
    {
        if (MaaProcessor.Interface?.Advanced?.TryGetValue(option.Name, out var interfaceOption) != true) return;

        // Iterate fields
        for (int i = 0; interfaceOption.Field != null && i < interfaceOption.Field.Count; i++)
        {
            var field = interfaceOption.Field[i];
            var type = i < (interfaceOption.Type?.Count ?? 0) ? (interfaceOption.Type?[i] ?? "string") : (interfaceOption.Type?.Count > 0 ? interfaceOption.Type[0] : "string");

            // Resolve default value
            string defaultValue = string.Empty;
            if (option.Data.TryGetValue(field, out var value))
            {
                defaultValue = value;
            }
            else if (interfaceOption.Default != null && interfaceOption.Default.Count > i)
            {
                var defaultToken = interfaceOption.Default[i];
                defaultValue = defaultToken is JArray arr ? (arr.Count > 0 ? arr[0].ToString() : "") : defaultToken.ToString();
            }

            var grid = CreateBaseGrid();

            // AutoCompleteBox
            var autoCompleteBox = new AutoCompleteBox
            {
                MinWidth = 120,
                Margin = new Thickness(0, 2, 0, 2),
                Text = defaultValue,
                IsTextCompletionEnabled = true,
                FilterMode = AutoCompleteFilterMode.Custom,
                ItemFilter = (search, item) =>
                {
                    if (string.IsNullOrEmpty(search)) return true;
                    return item?.ToString()?.Contains(search, StringComparison.InvariantCultureIgnoreCase) ?? false;
                }
            };

            BindIdleEnabled(autoCompleteBox);

            // Completion Items
            if (interfaceOption.Default != null && interfaceOption.Default.Count > i)
            {
                var defaultToken = interfaceOption.Default[i];
                if (defaultToken is JArray arr)
                    autoCompleteBox.ItemsSource = arr.Select(item => item.ToString()).ToList();
                else
                    autoCompleteBox.ItemsSource = new List<string> { defaultToken.ToString(), string.Empty };

                if (autoCompleteBox.ItemsSource is System.Collections.IEnumerable items && items.Cast<object>().Any())
                      Interaction.GetBehaviors(autoCompleteBox).Add(new AutoCompleteBehavior());
            }

            // Events
            autoCompleteBox.TextChanged += (_, _) => HandleAdvancedInputChange(autoCompleteBox, option, field, type, interfaceOption);
            autoCompleteBox.SelectionChanged += (_, _) =>
            {
                if (autoCompleteBox.SelectedItem is string selectedText)
                {
                    autoCompleteBox.Text = selectedText;
                    // Change event will be fired by setting Text
                }
            };

            // Initial manual trigger if needed? No, Text is set.

            // Label
            var labelPanel = CreateLabelPanel(field, null, interfaceOption.Description, interfaceOption.Document, isResourceBinding: true);
            Grid.SetColumn(labelPanel, 0);
            Grid.SetColumn(autoCompleteBox, 1);

            AddResponsiveBehavior(grid, labelPanel, autoCompleteBox);

            grid.Children.Add(labelPanel);
            grid.Children.Add(autoCompleteBox);
            panel.Children.Add(grid);
        }
    }

    // Logic Helpers

    private void HandleStringInputChange(TextBox textBox, MaaInterface.MaaInterfaceOptionInput input, MaaInterface.MaaInterfaceSelectOption option, MaaInterface.MaaInterfaceOption interfaceOption, bool silent = false)
    {
        var text = textBox.Text ?? string.Empty;
        var pipelineType = input.PipelineType?.ToLower() ?? "string";

        if (pipelineType == "int" && !IsValidIntegerInput(text))
        {
            var oldIdx = textBox.CaretIndex;
            textBox.Text = FilterToInteger(text);
            if (oldIdx <= textBox.Text.Length) textBox.CaretIndex = oldIdx;
            return;
        }

        if (!string.IsNullOrEmpty(input.Verify))
        {
             // Regex validation... logic as before
        }

        // 验证输入并显示红框
        var validation = interfaceOption.ValidateInput(input.Name ?? string.Empty, text);
        if (validation.IsValid)
            textBox.Bind(TextBox.BorderBrushProperty, new DynamicResourceExtension("SukiControlBorderBrush"));
        else
            textBox.BorderBrush = Brushes.Red;

        if (!silent)
        {
            option.Data[input.Name] = text == "null" ? MaaInterface.MaaInterfaceOption.ExplicitNullMarker : text;
            UpdatePipeline(option, interfaceOption);
            saveConfigurationAction();
        }
    }

    private void HandleAdvancedInputChange(AutoCompleteBox box, MaaInterface.MaaInterfaceSelectAdvanced option, string field, string type, MaaInterfaceAdvancedOption interfaceOption)
    {
        if (type.ToLower() == "int" && !IsValidIntegerInput(box.Text))
                box.Text = FilterToInteger(box.Text);

        option.Data[field] = box.Text;
        option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(option.Data);
        saveConfigurationAction();
    }

    private void UpdatePipeline(MaaInterface.MaaInterfaceSelectOption option, MaaInterface.MaaInterfaceOption interfaceOption)
    {
        if (interfaceOption.PipelineOverride != null && option.Data != null)
        {
             option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(
                 option.Data.Where(kv => kv.Value != null).ToDictionary(kv => kv.Key, kv => kv.Value!));
        }
    }

    // Utils
    private bool IsValidIntegerInput(string text)
    {
        if (string.IsNullOrEmpty(text) || text == "-") return true;
        if (text.StartsWith("-") && (text.Length == 1 || (!char.IsDigit(text[1])))) return false;
        return text.All(c => c == '-' || char.IsDigit(c)) && text.Count(c => c == '-') <= 1 && text.LastIndexOf('-') <= 0;
    }
    private string FilterToInteger(string text)
    {
         var filtered = new string(text.Where(c => c == '-' || char.IsDigit(c)).ToArray());
         if (filtered.Contains('-') && (filtered[0] != '-' || filtered.Count(c => c == '-') > 1))
             filtered = filtered.Replace("-", "");
         if (string.IsNullOrEmpty(filtered) || filtered == "-") return filtered;
         return filtered.Length > 1 && filtered[0] == '0' ? filtered.TrimStart('0') : filtered;
    }
}
