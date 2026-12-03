using CommunityToolkit.Mvvm.Input;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    /// <summary>
    /// 刷新预设列表（在 MaaProcessor.Interface 变更后调用）
    /// </summary>
    public void RefreshPresets()
    {
        var presets = MaaProcessor.Interface?.Preset;
        presets?.ForEach(p => p.InitializeDisplayName());
        Presets = presets;
        HasPresets = presets is { Count: > 0 };
    }

    [RelayCommand]
    private void ApplyPreset(MaaInterface.MaaInterfacePreset preset)
    {
        if (preset?.Task == null) return;
        using var _ = BeginUiLogScope("ApplyPreset");
        LoggerHelper.UserAction("应用预设",
            $"preset={preset.DisplayName ?? preset.Name}, taskCount={preset.Task.Count}",
            operation: "ApplyPreset",
            instanceId: Processor.InstanceId,
            instanceName: InstanceName);

        // 1. 根据预设中的任务列表重建任务顺序与数量：
        //    - 只保留预设中出现的任务（例如：默认 ABCD，预设只有 AB，则应用后只显示 AB 两个任务）
        //    - 保留全局资源设置项（IsResourceOptionItem）
        //    - 保留特殊任务（例如倒计时、自定义系统通知等）
        var resourceOptionItems = TaskItemViewModels
            .Where(t => t.IsResourceOptionItem)
            .ToList();

        var specialTasks = TaskItemViewModels
            .Where(t => !string.IsNullOrWhiteSpace(t.InterfaceItem?.Entry)
                && ViewModels.UsersControls.Settings.AddTaskDialogViewModel.SpecialActionNames.Contains(t.InterfaceItem.Entry!))
            .ToList();

        // 使用 TasksSource 作为模板，保证从 interface 原始定义克隆任务。
        // 这里按名称保留模板源，但应用时必须按预设项出现顺序逐个克隆，
        // 不能再按名称回查，否则同名任务（例如多个“自动出征”）会全部落到第一项上。
        var templateDict = Processor.TasksSource
            .Where(t => !string.IsNullOrEmpty(t.InterfaceItem?.Name))
            .GroupBy(t => t.InterfaceItem!.Name!)
            .ToDictionary(g => g.Key, g => g.First());

        var presetTaskBindings = new List<(MaaInterface.MaaInterfacePresetTask PresetTask, DragItemViewModel DragItem)>();

        // 重新构建 TaskItemViewModels
        TaskItemViewModels.Clear();

        // 先恢复资源选项项（保持原有顺序）
        foreach (var item in resourceOptionItems)
            TaskItemViewModels.Add(item);

        // 再按预设顺序添加任务项，并记录“预设项 -> 新克隆任务项”的一一映射
        foreach (var presetTask in preset.Task.Where(t => !string.IsNullOrEmpty(t.Name)))
        {
            if (!templateDict.TryGetValue(presetTask.Name!, out var templateVm)) continue;

            var cloned = templateVm.Clone();
            cloned.OwnerViewModel = this;
            TaskItemViewModels.Add(cloned);
            presetTaskBindings.Add((presetTask, cloned));
        }

        // 最后把特殊任务放到列表末尾
        foreach (var special in specialTasks)
            TaskItemViewModels.Add(special);

        foreach (var (presetTask, dragItem) in presetTaskBindings)
        {
            if (!string.IsNullOrWhiteSpace(presetTask.Label) && dragItem.InterfaceItem != null)
            {
                dragItem.InterfaceItem.Remark = presetTask.Label;
                dragItem.RefreshDisplayName();
            }

            // 设置勾选状态
            // PI v2.3.0: preset.task.enabled 可选且默认 true；应用 preset 时它覆盖 task.default_check。
            dragItem.IsCheckedWithNull = presetTask.Enabled ?? true;

            // 设置选项值
            if (presetTask.Option != null && dragItem.InterfaceItem?.Option != null)
            {
                foreach (var (optionName, optionValue) in presetTask.Option)
                {
                    // 先在顶级 Option 中按名称查找
                    var selectOption = dragItem.InterfaceItem.Option.FirstOrDefault(o => o.Name == optionName);

                    // 如果不是顶级选项，尝试作为子选项处理：
                    // 递归在 option 树里查找/创建目标子选项，支持多级嵌套子选项。
                    if (selectOption == null)
                    {
                        selectOption = FindOrCreateNestedPresetOption(dragItem.InterfaceItem.Option, optionName, presetTask.Name);
                    }

                    if (selectOption == null) continue;

                    if (MaaProcessor.Interface?.Option?.TryGetValue(optionName, out var interfaceOption) != true) continue;

                    if (interfaceOption.IsCheckbox)
                    {
                        // checkbox: string[] → SelectedCases
                        if (optionValue.Type == Newtonsoft.Json.Linq.JTokenType.Array)
                        {
                            selectOption.SelectedCases = optionValue.ToObject<List<string>>() ?? new List<string>();
                        }
                        else if (optionValue.Type == Newtonsoft.Json.Linq.JTokenType.String)
                        {
                            selectOption.SelectedCases = new List<string> { optionValue.Value<string>() ?? string.Empty };
                        }
                    }
                    else if (interfaceOption.IsInput)
                    {
                        // input: Dictionary<string, string> → Data
                        // 单输入项同时支持字符串简写："选项名": "值"
                        if (optionValue is Newtonsoft.Json.Linq.JObject jObj)
                        {
                            selectOption.Data ??= new Dictionary<string, string?>();
                            foreach (var prop in jObj.Properties())
                                selectOption.Data[prop.Name] = prop.Value.Value<string>();

                            RefreshPresetOptionRuntimeState(selectOption);
                        }
                        else if (interfaceOption.Inputs is { Count: 1 } singleInputs)
                        {
                            var inputName = singleInputs[0].Name;
                            if (!string.IsNullOrWhiteSpace(inputName))
                            {
                                selectOption.Data ??= new Dictionary<string, string?>();
                                var inputValue = optionValue.Type == JTokenType.String
                                    ? optionValue.Value<string>()
                                    : optionValue.ToString(Formatting.None);
                                selectOption.Data[inputName] = inputValue;
                                RefreshPresetOptionRuntimeState(selectOption);
                            }
                        }
                    }
                    else if (optionValue.Type == Newtonsoft.Json.Linq.JTokenType.Object)
                    {
                        // 支持完整的选项对象结构（含子选项），例如：
                        // { "index": 1, "selected_cases": [...], "data": {...}, "sub_options": [...] }
                        var fullOption = optionValue.ToObject<MaaInterface.MaaInterfaceSelectOption>();
                        if (fullOption != null)
                        {
                            selectOption.Index = fullOption.Index;
                            selectOption.SelectedCases = fullOption.SelectedCases;
                            selectOption.Data = fullOption.Data;
                            selectOption.SubOptions = fullOption.SubOptions;
                            RefreshPresetOptionRuntimeState(selectOption);
                        }
                    }
                    else
                    {
                        // select/switch: string (case.name) → Index
                        var caseName = optionValue.Value<string>();
                        if (caseName != null && interfaceOption.Cases != null)
                        {
                            var idx = interfaceOption.Cases.FindIndex(c => c.Name == caseName);
                            if (idx >= 0) selectOption.Index = idx;
                        }
                    }
                }

                // 切换 EnableSetting 强制重建选项控件（TaskOptionGenerator 是命令式创建，非数据绑定）
                if (dragItem.EnableSetting)
                {
                    dragItem.EnableSetting = false;
                    dragItem.EnableSetting = true;
                }
            }
        }

        var savedTaskItems = TaskItemViewModels
            .Where(model => !model.IsResourceOptionItem)
            .Select(model => model.InterfaceItem)
            .ToList();
        var currentTaskKeys = savedTaskItems
            .Where(task => !string.IsNullOrWhiteSpace(task?.Name) && !string.IsNullOrWhiteSpace(task.Entry))
            .Select(task => $"{task!.Name}{TaskLoader.NEW_SEPARATOR}{task.Entry}")
            .Distinct()
            .ToList();

        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.TaskItems, savedTaskItems);
        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.CurrentTasks, currentTaskKeys);

        if (!string.IsNullOrWhiteSpace(preset.Name))
            Processor.InstanceConfiguration.SetValue(ConfigurationKeys.InstancePresetKey, preset.Name);
        else
            Processor.InstanceConfiguration.RemoveValue(ConfigurationKeys.InstancePresetKey);
    }

    private void RefreshPresetOptionRuntimeState(MaaInterface.MaaInterfaceSelectOption option)
    {
        if (string.IsNullOrWhiteSpace(option.Name)) return;
        if (MaaProcessor.Interface?.Option?.TryGetValue(option.Name, out var interfaceOption) != true) return;

        if (interfaceOption.IsInput && interfaceOption.Inputs != null)
        {
            option.Data ??= new Dictionary<string, string?>();
            foreach (var input in interfaceOption.Inputs)
            {
                if (!string.IsNullOrWhiteSpace(input.Name) && !option.Data.ContainsKey(input.Name))
                    option.Data[input.Name] = input.Default ?? string.Empty;
            }

            if (interfaceOption.PipelineOverride != null)
            {
                option.PipelineOverride = interfaceOption.GenerateProcessedPipeline(
                    option.Data
                        .Where(kv => kv.Value != null)
                        .ToDictionary(kv => kv.Key, kv => kv.Value!));
            }
        }

        if (interfaceOption.IsCheckbox)
            option.SelectedCases ??= new List<string>(interfaceOption.DefaultCases ?? new List<string>());

        if (option.SubOptions == null) return;

        foreach (var subOption in option.SubOptions)
            RefreshPresetOptionRuntimeState(subOption);
    }

    private MaaInterface.MaaInterfaceSelectOption? FindOrCreateNestedPresetOption(
        List<MaaInterface.MaaInterfaceSelectOption>? rootOptions,
        string targetOptionName,
        string? taskName)
    {
        if (rootOptions == null || string.IsNullOrWhiteSpace(targetOptionName)) return null;

        foreach (var rootOption in rootOptions)
        {
            var found = FindOrCreateNestedPresetOptionRecursive(
                rootOption,
                targetOptionName,
                taskName,
                new HashSet<string>(StringComparer.Ordinal));
            if (found != null) return found;
        }

        return null;
    }

    private MaaInterface.MaaInterfaceSelectOption? FindOrCreateNestedPresetOptionRecursive(
        MaaInterface.MaaInterfaceSelectOption currentOption,
        string targetOptionName,
        string? taskName,
        HashSet<string> visited)
    {
        if (string.IsNullOrWhiteSpace(currentOption.Name)) return null;
        if (!visited.Add(currentOption.Name)) return null;

        if (string.Equals(currentOption.Name, targetOptionName, StringComparison.Ordinal))
            return currentOption;

        if (MaaProcessor.Interface?.Option?.TryGetValue(currentOption.Name, out var currentOptionDef) != true ||
            currentOptionDef.Cases == null)
            return null;

        foreach (var optionCase in currentOptionDef.Cases)
        {
            if (optionCase.Option == null) continue;

            foreach (var childOptionName in optionCase.Option)
            {
                if (string.IsNullOrWhiteSpace(childOptionName)) continue;

                if (!string.Equals(childOptionName, targetOptionName, StringComparison.Ordinal) &&
                    !InterfaceOptionContainsTarget(childOptionName, targetOptionName, new HashSet<string>(StringComparer.Ordinal)))
                    continue;

                currentOption.SubOptions ??= new List<MaaInterface.MaaInterfaceSelectOption>();
                var childOption = currentOption.SubOptions.FirstOrDefault(o => o.Name == childOptionName);
                if (childOption == null)
                {
                    childOption = new MaaInterface.MaaInterfaceSelectOption { Name = childOptionName };
                    TaskLoader.SetDefaultOptionValue(MaaProcessor.Interface, childOption);
                    currentOption.SubOptions.Add(childOption);
                }

                if (string.Equals(childOptionName, targetOptionName, StringComparison.Ordinal))
                    return childOption;

                var found = FindOrCreateNestedPresetOptionRecursive(childOption, targetOptionName, taskName, visited);
                if (found != null) return found;
            }
        }

        return null;
    }

    private bool InterfaceOptionContainsTarget(string currentOptionName, string targetOptionName, HashSet<string> visited)
    {
        if (string.IsNullOrWhiteSpace(currentOptionName)) return false;
        if (string.Equals(currentOptionName, targetOptionName, StringComparison.Ordinal)) return true;
        if (!visited.Add(currentOptionName)) return false;

        if (MaaProcessor.Interface?.Option?.TryGetValue(currentOptionName, out var currentOptionDef) != true ||
            currentOptionDef.Cases == null)
            return false;

        foreach (var optionCase in currentOptionDef.Cases)
        {
            if (optionCase.Option == null) continue;

            foreach (var childOptionName in optionCase.Option)
            {
                if (InterfaceOptionContainsTarget(childOptionName, targetOptionName, visited))
                    return true;
            }
        }

        return false;
    }
}
