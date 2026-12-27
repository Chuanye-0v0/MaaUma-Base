using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Pages;
using MFAAvalonia.ViewModels.UsersControls.Settings;
using System;
using System.Collections.Generic;
using System.Linq;
using Action = System.Action;

namespace MFAAvalonia.Helper;

public partial class TaskOptionGenerator(TaskQueueViewModel viewModel, Action saveConfigurationAction)
{
    private static readonly Thickness OptionRowMargin = new(10, 3, 10, 3);
    private static readonly Thickness NestedOptionMargin = new(14, 2, 4, 4);
    private static readonly Thickness NestedOptionPadding = new(8, 4, 6, 4);

    private Control CreateSeedCycleControls() => UmaSeedCycle.CreateControls(
        () => viewModel.IsRunning || viewModel.Processor.IsTaskRunActive || viewModel.Processor.IsPublicStopInProgress,
        () => viewModel.StartTask(true),
        () => {
            // Bind the current UI selection of this instance, not the saved
            // public-connection of a different/previous task.
            if (viewModel.CurrentDevice is not MaaFramework.Binding.AdbDeviceInfo selected
                    || !string.Equals(selected.AdbPath,viewModel.Processor.Config.AdbDevice.AdbPath,StringComparison.OrdinalIgnoreCase)
                    || !string.Equals(selected.AdbSerial,viewModel.Processor.Config.AdbDevice.AdbSerial,StringComparison.Ordinal))
                throw new InvalidOperationException("请先明确选择本机模拟器连接。");
            return UmaSeedCycle.BuildAbandonConnection(selected.AdbPath,selected.AdbSerial);
        }, viewModel);

    public void GeneratePanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        // 检测是否为特殊任务，如果是则生成特殊任务选项面板
        var entry = dragItem.InterfaceItem?.Entry;
        if (!string.IsNullOrEmpty(entry) && AddTaskDialogViewModel.SpecialActionNames.Contains(entry))
        {
            GenerateSpecialTaskPanelContent(panel, dragItem);
            return;
        }

        var harvestSettings = AddHarvestSettings(panel, dragItem);
        if (entry == "UmaPlant") { panel.Children.Add(CreateSeedCycleControls()); panel.Children.Add(UmaPublicPlant.CreateControls(() => viewModel.IsRunning)); }
        if (entry != "UmaPlant" && entry != "UmaSeedCycle") AddRepeatOption(panel, dragItem);

        if (dragItem.InterfaceItem?.Option != null)
        {
            foreach (var option in dragItem.InterfaceItem.Option.ToList())
            {
                if (harvestSettings && HarvestLearning.Owns(option.Name)) continue;
                AddOption(panel, option, dragItem);
            }
        }

        if (dragItem.InterfaceItem?.Advanced != null)
        {
            foreach (var option in dragItem.InterfaceItem.Advanced.ToList())
            {
               AddAdvancedOption(panel, option);
            }
        }
    }

    public void GenerateCommonPanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        // 检测是否为特殊任务，如果是则生成特殊任务选项面板
        var entry = dragItem.InterfaceItem?.Entry;
        if (!string.IsNullOrEmpty(entry) && AddTaskDialogViewModel.SpecialActionNames.Contains(entry))
        {
            GenerateSpecialTaskPanelContent(panel, dragItem);
            return;
        }

        var harvestSettings = AddHarvestSettings(panel, dragItem);
        if (entry == "UmaPlant") { panel.Children.Add(CreateSeedCycleControls()); panel.Children.Add(UmaPublicPlant.CreateControls(() => viewModel.IsRunning)); }
        if (entry != "UmaPlant" && entry != "UmaSeedCycle") AddRepeatOption(panel, dragItem);

        if (dragItem.InterfaceItem?.Option != null)
        {
            foreach (var option in dragItem.InterfaceItem.Option.ToList())
            {
                if (harvestSettings && HarvestLearning.Owns(option.Name)) continue;
                AddOption(panel, option, dragItem);
            }
        }
    }

    public void GenerateAdvancedPanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        if (dragItem.InterfaceItem?.Advanced != null)
        {
            foreach (var option in dragItem.InterfaceItem.Advanced.ToList())
            {
                AddAdvancedOption(panel, option);
            }
        }
    }

    public void GenerateResourceOptionPanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        if (dragItem.ResourceItem?.SelectOptions == null)
            return;

        // 收集所有子选项名称（这些选项不应该在顶级显示）
        var subOptionNames = new HashSet<string>();
        foreach (var selectOption in dragItem.ResourceItem.SelectOptions)
        {
            if (MaaProcessor.Interface?.Option?.TryGetValue(selectOption.Name ?? string.Empty, out var interfaceOption) == true)
            {
                if (interfaceOption.Cases != null)
                {
                    foreach (var caseOption in interfaceOption.Cases)
                    {
                        if (caseOption.Option != null)
                        {
                            foreach (var subOptionName in caseOption.Option)
                            {
                                subOptionNames.Add(subOptionName);
                            }
                        }
                    }
                }
            }
        }

        foreach (var selectOption in dragItem.ResourceItem.SelectOptions)
        {
            if (subOptionNames.Contains(selectOption.Name ?? string.Empty))
                continue;

            AddOption(panel, selectOption, dragItem);
        }
    }

    private void AddRepeatOption(Panel panel, DragItemViewModel source)
    {
        if (source.InterfaceItem is not { Repeatable: true }) return;

        var grid = CreateBaseGrid();

        var textBlock = CreateLabelText("RepeatOption");
        Grid.SetColumn(textBlock, 0);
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

        BindIdleEnabled(numericUpDown);

        numericUpDown.ValueChanged += (_, _) =>
        {
            source.InterfaceItem.RepeatCount = Convert.ToInt32(numericUpDown.Value);
            saveConfigurationAction();
        };

        Grid.SetColumn(numericUpDown, 1);
        AddResponsiveBehavior(grid, textBlock, numericUpDown);

        grid.Children.Add(numericUpDown);
        panel.Children.Add(grid);
    }

    private void AddOption(Panel panel, MaaInterface.MaaInterfaceSelectOption option, DragItemViewModel source)
    {
        if (MaaProcessor.Interface?.Option?.TryGetValue(option.Name ?? string.Empty, out var interfaceOption) != true) return;

        // 过滤：根据 option.controller / option.resource 隐藏不适用项（任务 11）
        if (!IsOptionApplicable(interfaceOption)) return;

        Control control;

        if (interfaceOption.IsHotkey)
        {
            control = CreateHotkeyControl(option, interfaceOption);
        }
        else if (interfaceOption.IsInput)
        {
            control = CreateInputControl(option, interfaceOption);
        }
        else if (interfaceOption.IsCheckbox)
        {
            // checkbox 类型：多选 ToggleButton 列表（任务 8）
            control = CreateCheckboxControl(option, interfaceOption, source);
        }
        else if ((interfaceOption.IsSwitch && interfaceOption.Cases.ShouldSwitchButton(out var yes, out var no)) ||
                 interfaceOption.Cases.ShouldSwitchButton(out yes, out no)) // Try both conditions with/without type checking logic
        {
            control = CreateToggleControl(option, yes, no, interfaceOption, source);
        }
        else
        {
            control = CreateComboBoxControl(option, interfaceOption, source);
        }

        panel.Children.Add(control);
    }

    /// <summary>
    /// 检查 option 是否适用于当前控制器和资源（任务 11）
    /// </summary>
    private bool IsOptionApplicable(MaaInterface.MaaInterfaceOption interfaceOption)
    {
        var currentControllerName = MaaInterfaceActivationHelper.ResolveControllerName(
            MaaProcessor.Interface,
            viewModel.CurrentController) ?? viewModel.CurrentController.ToJsonKey();

        return MaaInterfaceActivationHelper.IsOptionApplicable(
            MaaProcessor.Interface,
            interfaceOption,
            currentControllerName,
            viewModel.CurrentResource);
    }

    private void AddSubOption(StackPanel container, MaaInterface.MaaInterfaceSelectOption subOption, DragItemViewModel source)
    {
         if (MaaProcessor.Interface?.Option?.TryGetValue(subOption.Name ?? string.Empty, out var subInterfaceOption) != true) return;

         Control control;
         if (subInterfaceOption.IsHotkey)
            control = CreateHotkeyControl(subOption, subInterfaceOption);
         else if (subInterfaceOption.IsInput)
            control = CreateInputControl(subOption, subInterfaceOption);
         else if (subInterfaceOption.IsCheckbox)
            control = CreateCheckboxControl(subOption, subInterfaceOption, source);
         else if ((subInterfaceOption.IsSwitch && subInterfaceOption.Cases.ShouldSwitchButton(out var yes, out var no)) ||
                  subInterfaceOption.Cases.ShouldSwitchButton(out yes, out no))
            control = CreateToggleControl(subOption, yes, no, subInterfaceOption, source);
         else
            control = CreateComboBoxControl(subOption, subInterfaceOption, source);

         container.Children.Add(control);
    }

    private static MaaInterface.MaaInterfaceSelectOption CreateDefaultSelectOption(string optionName)
    {
        var selectOption = new MaaInterface.MaaInterfaceSelectOption { Name = optionName, Index = 0 };
        if (MaaProcessor.Interface?.Option?.TryGetValue(optionName, out var interfaceOption) == true)
        {
            if (interfaceOption.IsHotkey && interfaceOption.Hotkeys != null)
            {
                selectOption.Data = interfaceOption.Hotkeys
                    .Where(h => !string.IsNullOrEmpty(h.Name))
                    .ToDictionary(h => h.Name!, h => (string?)(h.Default ?? string.Empty));
            }
            else if (interfaceOption.IsInput && interfaceOption.Inputs != null)
            {
                selectOption.Data = new Dictionary<string, string?>();
                foreach(var input in interfaceOption.Inputs)
                    if (!string.IsNullOrEmpty(input.Name))
                        selectOption.Data[input.Name] = input.Default ?? string.Empty;
            }
            else if (interfaceOption.IsCheckbox)
            {
                // 任务 9：checkbox 类型初始化 SelectedCases from DefaultCases
                selectOption.SelectedCases = new List<string>(interfaceOption.DefaultCases ?? new List<string>());
            }
            else if (!string.IsNullOrEmpty(interfaceOption.DefaultCase) && interfaceOption.Cases != null)
            {
                var idx = interfaceOption.Cases.FindIndex(c => c.Name == interfaceOption.DefaultCase);
                if (idx >= 0) selectOption.Index = idx;
            }
        }
        return selectOption;
    }
}
