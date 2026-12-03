using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using Newtonsoft.Json;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class TaskLoader
{
    private void UpdateExistingItem(DragItemViewModel oldItem, MaaInterface.MaaInterfaceTask newItem, bool updateName = false)
    {
        if (oldItem.InterfaceItem == null) return;
        if (updateName) oldItem.InterfaceItem.Name = newItem.Name;
        else if (oldItem.InterfaceItem.Name != newItem.Name) return;

        oldItem.InterfaceItem.Entry = newItem.Entry;
        oldItem.InterfaceItem.Label = newItem.Label;
        oldItem.InterfaceItem.PipelineOverride = newItem.PipelineOverride;
        oldItem.InterfaceItem.Description = newItem.Description;
        oldItem.InterfaceItem.Document = newItem.Document;
        oldItem.InterfaceItem.Repeatable = newItem.Repeatable;
        oldItem.InterfaceItem.Resource = newItem.Resource;
        oldItem.InterfaceItem.Controller = newItem.Controller;
        oldItem.InterfaceItem.Icon = newItem.Icon;

        // 更新图标
        oldItem.InterfaceItem.InitializeIcon();
        oldItem.ResolvedIcon = oldItem.InterfaceItem.ResolvedIcon;
        oldItem.HasIcon = oldItem.InterfaceItem.HasIcon;

        // 更新显示名称（保留自定义重命名/备注）
        oldItem.RefreshDisplayName();

        UpdateAdvancedOptions(oldItem, newItem);
        UpdateOptions(oldItem, newItem);

        // 更新 IsVisible 属性，确保设置图标的可见性正确
        oldItem.IsVisible = oldItem.InterfaceItem is { Advanced.Count: > 0 }
            || oldItem.InterfaceItem is { Option.Count: > 0 }
            || oldItem.InterfaceItem.Repeatable == true
            || !string.IsNullOrWhiteSpace(oldItem.InterfaceItem.Description)
            || oldItem.InterfaceItem.Document is { Count: > 0 };
    }


    private void UpdateAdvancedOptions(DragItemViewModel oldItem, MaaInterface.MaaInterfaceTask newItem)
    {
        if (newItem.Advanced != null)
        {
            var tempDict = oldItem.InterfaceItem?.Advanced?.ToDictionary(t => t.Name) ?? new Dictionary<string, MaaInterface.MaaInterfaceSelectAdvanced>();
            var advanceds = JsonConvert.DeserializeObject<List<MaaInterface.MaaInterfaceSelectAdvanced>>(JsonConvert.SerializeObject(newItem.Advanced));
            oldItem.InterfaceItem!.Advanced = advanceds?.Select(opt =>
            {
                if (tempDict.TryGetValue(opt.Name ?? string.Empty, out var existing)) opt.Data = existing.Data;
                return opt;
            }).ToList();
        }
        else oldItem.InterfaceItem!.Advanced = null;
    }

    private void UpdateOptions(DragItemViewModel oldItem, MaaInterface.MaaInterfaceTask newItem)
    {
        if (newItem.Option != null)
        {
            var existingDict = oldItem.InterfaceItem?.Option?.ToDictionary(t => t.Name ?? string.Empty)
                ?? new Dictionary<string, MaaInterface.MaaInterfaceSelectOption>();

            var newOptions = new List<MaaInterface.MaaInterfaceSelectOption>();

            foreach (var newOpt in newItem.Option)
            {
                var optName = newOpt.Name ?? string.Empty;

                if (existingDict.TryGetValue(optName, out var existing))
                {
                    // 保留原有对象，只更新必要的属性（如果interface 定义变了需要调整）
                    // 这样 UI 控件的事件处理器仍然引用同一个对象，用户的修改能正确反映
                    if ((maaInterface?.Option?.TryGetValue(optName, out var io) ?? false) && io.Cases is { Count: > 0 })
                    {
                        // 只有当 Index 超出范围时才调整
                        if (existing.Index.HasValue && existing.Index.Value >= io.Cases.Count)
                        {
                            existing.Index = io.Cases.Count - 1;
                        }
                    }
                    // 为旧配置补齐隐式默认值和默认子树，避免“界面默认显示第 0 项，
                    // 但模型里的 Index/SubOptions 实际还是空”的情况。
                    SetDefaultOptionValue(maaInterface, existing);
                    newOptions.Add(existing);
                }
                else
                {
                    // 新增的选项，创建新对象并设置默认值
                    var opt = new MaaInterface.MaaInterfaceSelectOption
                    {
                        Name = newOpt.Name,
                        Index = newOpt.Index,
                        Data = newOpt.Data != null ? new Dictionary<string, string?>(newOpt.Data) : null
                    };
                    SetDefaultOptionValue(maaInterface, opt);
                    newOptions.Add(opt);
                }
            }

            oldItem.InterfaceItem!.Option = newOptions;
        }
        else oldItem.InterfaceItem!.Option = null;
    }

    private List<MaaInterface.MaaInterfaceSelectOption> MergeSubOptions(List<MaaInterface.MaaInterfaceSelectOption> existingSubOptions)
    {
        return existingSubOptions.Select(subOpt =>
        {
            var newSubOpt = new MaaInterface.MaaInterfaceSelectOption
            {
                Name = subOpt.Name,
                Index = subOpt.Index,
                Data = subOpt.Data?.Count > 0 ? new Dictionary<string, string?>(subOpt.Data) : null
            };
            if ((maaInterface?.Option?.TryGetValue(subOpt.Name ?? string.Empty, out var sio) ?? false) && sio.Cases is { Count: > 0 })
                newSubOpt.Index = Math.Min(subOpt.Index ?? 0, sio.Cases.Count - 1);
            if (subOpt.SubOptions?.Count > 0) newSubOpt.SubOptions = MergeSubOptions(subOpt.SubOptions);
            return newSubOpt;
        }).ToList();
    }

    public static void SetDefaultOptionValue(MaaInterface? @interface, MaaInterface.MaaInterfaceSelectOption option)
    {
        SetDefaultOptionValue(@interface, option, new HashSet<string>(StringComparer.Ordinal));
    }

    private static void SetDefaultOptionValue(
        MaaInterface? @interface,
        MaaInterface.MaaInterfaceSelectOption option,
        HashSet<string> optionPath)
    {
        if (!(@interface?.Option?.TryGetValue(option.Name ?? string.Empty, out var io) ?? false)) return;
        var hasName = !string.IsNullOrEmpty(option.Name);
        if (hasName && !optionPath.Add(option.Name!))
        {
            LoggerHelper.Warning($"检测到循环嵌套的 option，已跳过默认子选项展开：{string.Join(" -> ", optionPath)} -> {option.Name}");
            return;
        }

        try
        {
            var defaultIndex = io.Cases?.FindIndex(c => c.Name == io.DefaultCase) ?? -1;
            if (defaultIndex != -1 && option.Index == null)
            {
                option.Index = defaultIndex;
            }
            else if (!io.IsInput && !io.IsHotkey && !io.IsCheckbox && io.Cases is { Count: > 0 } && option.Index == null)
            {
                // 若未显式声明 default_case，UI 会按第 0 个 case 展示，
                // 数据层也需要同步落成 0，执行合并时才能命中默认分支。
                option.Index = 0;
            }
            if (io.IsInput && io.Inputs != null)
            {
                option.Data ??= new Dictionary<string, string?>();
                foreach (var input in io.Inputs)
                    if (!string.IsNullOrEmpty(input.Name) && !option.Data.ContainsKey(input.Name))
                        option.Data[input.Name] = input.Default ?? string.Empty;
            }
            if (io.IsHotkey && io.Hotkeys != null)
            {
                option.Data ??= new Dictionary<string, string?>();
                foreach (var hotkey in io.Hotkeys)
                    if (!string.IsNullOrEmpty(hotkey.Name) && !option.Data.ContainsKey(hotkey.Name))
                        option.Data[hotkey.Name] = hotkey.Default ?? string.Empty;
            }
            // checkbox 类型：从 DefaultCases 初始化 SelectedCases
            if (io.IsCheckbox)
            {
                option.SelectedCases ??= new List<string>(io.DefaultCases ?? new List<string>());
            }

            EnsureDefaultSubOptions(@interface, option, io, optionPath);
        }
        finally
        {
            if (hasName)
            {
                optionPath.Remove(option.Name!);
            }
        }
    }

    private static void EnsureDefaultSubOptions(
        MaaInterface? @interface,
        MaaInterface.MaaInterfaceSelectOption option,
        MaaInterface.MaaInterfaceOption interfaceOption,
        HashSet<string> optionPath)
    {
        if (@interface?.Option == null || interfaceOption.Cases == null || interfaceOption.Cases.Count == 0)
            return;

        option.SubOptions ??= new List<MaaInterface.MaaInterfaceSelectOption>();

        IEnumerable<string> activeSubOptionNames = Array.Empty<string>();
        if (interfaceOption.IsCheckbox)
        {
            var selectedCases = option.SelectedCases ?? new List<string>();
            activeSubOptionNames = interfaceOption.Cases
                .Where(caseItem => !string.IsNullOrEmpty(caseItem.Name) && selectedCases.Contains(caseItem.Name!))
                .SelectMany(caseItem => caseItem.Option ?? Enumerable.Empty<string>());
        }
        else if (option.Index is int index && index >= 0 && index < interfaceOption.Cases.Count)
        {
            activeSubOptionNames = interfaceOption.Cases[index].Option ?? Enumerable.Empty<string>();
        }

        foreach (var subOptionName in activeSubOptionNames.Distinct())
        {
            if (string.IsNullOrEmpty(subOptionName))
            {
                continue;
            }

            if (optionPath.Contains(subOptionName))
            {
                LoggerHelper.Warning($"检测到循环嵌套的 option，已跳过默认子选项展开：{string.Join(" -> ", optionPath)} -> {subOptionName}");
                option.SubOptions.RemoveAll(o => o.Name == subOptionName);
                continue;
            }

            var subOption = option.SubOptions.FirstOrDefault(o => o.Name == subOptionName);
            if (subOption == null)
            {
                subOption = new MaaInterface.MaaInterfaceSelectOption
                {
                    Name = subOptionName
                };
                option.SubOptions.Add(subOption);
            }

            SetDefaultOptionValue(@interface, subOption, optionPath);
        }
    }
}
