using Avalonia.Controls;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Pages;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView
{
    private void AddOption(Panel panel, MaaInterface.MaaInterfaceSelectOption option, DragItemViewModel source)
    {
        if (MaaProcessor.Interface?.Option?.TryGetValue(option.Name ?? string.Empty, out var interfaceOption) != true) return;

        Control control;

        // 根据 option 类型创建不同的控件
        if (interfaceOption.IsInput)
        {
            control = CreateInputControl(option, interfaceOption, source);
        }
        else if (interfaceOption.IsCheckbox)
        {
            control = CreateCheckboxControl(option, interfaceOption);
        }
        else if (interfaceOption.IsSwitch && interfaceOption.Cases.ShouldSwitchButton(out var yes, out var no))
        {
            // type 为 "switch" 时，强制使用 ToggleSwitch
            control = CreateToggleControl(option, yes, no, interfaceOption, source);
        }
        else if (interfaceOption.Cases.ShouldSwitchButton(out var yes1, out var no1))
        {
            // 向后兼容：cases 名称为 yes/no 时也使用 ToggleSwitch
            control = CreateToggleControl(option, yes1, no1, interfaceOption, source);
        }
        else
        {
            control = CreateComboBoxControl(option, interfaceOption, source);
        }

        panel.Children.Add(control);
    }

    /// <summary>
    /// 根据 option 名称创建带默认值的 SelectOption
    /// </summary>
    private static MaaInterface.MaaInterfaceSelectOption CreateDefaultSelectOption(string optionName)
    {
        var selectOption = new MaaInterface.MaaInterfaceSelectOption
        {
            Name = optionName,
            Index = 0
        };

        // 获取对应的 interfaceOption 定义
        if (MaaProcessor.Interface?.Option?.TryGetValue(optionName, out var interfaceOption) == true)
        {
            if (interfaceOption.IsInput)
            {
                // input 类型：初始化 Data 字典
                selectOption.Data = new Dictionary<string, string?>();
                if (interfaceOption.Inputs != null)
                {
                    foreach (var input in interfaceOption.Inputs)
                    {
                        if (!string.IsNullOrEmpty(input.Name))
                        {
                            selectOption.Data[input.Name] = input.Default ?? string.Empty;
                        }
                    }
                }
            }
            else if (interfaceOption.IsCheckbox)
            {
                // checkbox 类型：初始化 SelectedCases
                selectOption.SelectedCases = new List<string>(interfaceOption.DefaultCases ?? new List<string>());
            }
            else
            {
                // select/switch 类型：设置默认索引
                if (!string.IsNullOrEmpty(interfaceOption.DefaultCase) && interfaceOption.Cases != null)
                {
                    var defaultCaseIndex = interfaceOption.Cases.FindIndex(c => c.Name == interfaceOption.DefaultCase);
                    if (defaultCaseIndex >= 0)
                    {
                        selectOption.Index = defaultCaseIndex;
                    }
                }
            }
        }

        return selectOption;
    }

    /// <summary>
    /// 添加子配置项 UI（递归支持嵌套）
    /// </summary>
    private void AddSubOption(Panel panel, MaaInterface.MaaInterfaceSelectOption subOption, DragItemViewModel source)
    {
        if (MaaProcessor.Interface?.Option?.TryGetValue(subOption.Name ?? string.Empty, out var subInterfaceOption) != true)
            return;

        Control control;

        // 根据 option 类型创建不同的控件
        if (subInterfaceOption.IsInput)
        {
            control = CreateInputControl(subOption, subInterfaceOption, source);
        }
        else if (subInterfaceOption.IsCheckbox)
        {
            control = CreateCheckboxControl(subOption, subInterfaceOption);
        }
        else if (subInterfaceOption.IsSwitch && subInterfaceOption.Cases.ShouldSwitchButton(out var yes1, out var no1))
        {
            // type 为 "switch" 时，强制使用 ToggleSwitch
            control = CreateToggleControl(subOption, yes1, no1, subInterfaceOption, source);
        }
        else if (subInterfaceOption.Cases.ShouldSwitchButton(out var yes, out var no))
        {
            // 向后兼容：cases 名称为 yes/no 时也使用 ToggleSwitch
            control = CreateToggleControl(subOption, yes, no, subInterfaceOption, source);
        }
        else
        {
            control = CreateComboBoxControl(subOption, subInterfaceOption, source);
        }

        panel.Children.Add(control);
    }

    private void SaveConfiguration()
    {
        if (DataContext is not TaskQueueViewModel vm) return;

        var instanceConfig = vm.Processor.InstanceConfiguration;

        // 保存普通任务项配置
        instanceConfig.SetValue(ConfigurationKeys.TaskItems,
            vm.TaskItemViewModels.Where(m => !m.IsResourceOptionItem).Select(m => m.InterfaceItem));

        // 保存资源选项配置
        SaveResourceOptionConfiguration(vm);
    }

    /// <summary>
    /// 保存资源选项配置到配置文件（全局/控制器/资源选项分别保存到各自的 key）
    /// </summary>
    private void SaveResourceOptionConfiguration(TaskQueueViewModel vm)
    {
        var allItems = vm.TaskItemViewModels
            .Where(m => m.IsResourceOptionItem && m.ResourceItem?.SelectOptions != null)
            .ToList();

        // 保存全局选项到 GlobalOptionItems
        var globalItem = allItems.FirstOrDefault(m => m.ResourceItem?.Name == "__GlobalOption__");
        if (globalItem?.ResourceItem?.SelectOptions != null)
        {
            vm.Processor.InstanceConfiguration.SetValue(
                ConfigurationKeys.GlobalOptionItems,
                globalItem.ResourceItem.SelectOptions);
        }

        // 保存控制器选项到 ControllerOptionItems（Name 以 "__ControllerOption__" 开头）
        const string controllerPrefix = "__ControllerOption__";
        var controllerOptionItems = allItems
            .Where(m => m.ResourceItem?.Name?.StartsWith(controllerPrefix) == true)
            .ToDictionary(
                m => m.ResourceItem!.Name![controllerPrefix.Length..],
                m => m.ResourceItem!.SelectOptions!);
        if (controllerOptionItems.Count > 0)
        {
            vm.Processor.InstanceConfiguration.SetValue(
                ConfigurationKeys.ControllerOptionItems,
                controllerOptionItems);
        }

        // 保存普通资源选项到 ResourceOptionItems（排除全局和控制器选项）
        var resourceOptionItems = allItems
            .Where(m => m.ResourceItem?.Name != "__GlobalOption__" &&
                        m.ResourceItem?.Name?.StartsWith(controllerPrefix) != true)
            .ToDictionary(
                m => m.ResourceItem!.Name ?? string.Empty,
                m => m.ResourceItem!.SelectOptions!);
        vm.Processor.InstanceConfiguration.SetValue(ConfigurationKeys.ResourceOptionItems, resourceOptionItems);
    }
}
