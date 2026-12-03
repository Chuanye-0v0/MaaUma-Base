using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    /// <summary>
    /// 更新控制器选项项：移除不匹配当前控制器的旧项，添加当前控制器的新项
    /// </summary>
    private void UpdateControllerOptionItemInList()
    {
        var currentControllerName = GetCurrentControllerName();
        var expectedSyntheticName = string.IsNullOrWhiteSpace(currentControllerName)
            ? null
            : $"__ControllerOption__{currentControllerName}";

        // 移除所有不匹配当前控制器的控制器选项项，记录是否有项正在显示设置面板
        var hadEnabledSetting = false;
        var staleItems = TaskItemViewModels
            .Where(t => t.IsResourceOptionItem &&
                        t.ResourceItem?.Name?.StartsWith("__ControllerOption__") == true &&
                        t.ResourceItem?.Name != expectedSyntheticName)
            .ToList();
        foreach (var item in staleItems)
        {
            if (item.EnableSetting)
            {
                hadEnabledSetting = true;
                item.EnableSetting = false;
            }
            TaskItemViewModels.Remove(item);
        }

        if (expectedSyntheticName == null) return;

        // 已存在则检查是否需要刷新（控制器未变但资源变化时可能需要重建面板）
        var existingControllerItem = TaskItemViewModels.FirstOrDefault(t =>
            t.IsResourceOptionItem && t.ResourceItem?.Name == expectedSyntheticName);
        if (existingControllerItem != null)
        {
            if (existingControllerItem.EnableSetting)
            {
                existingControllerItem.EnableSetting = false;
                existingControllerItem.EnableSetting = true;
            }
            return;
        }

        // 获取当前控制器对象
        var controllerObj = MaaProcessor.Interface?.Controller?.FirstOrDefault(c =>
            c.Name != null && c.Name.Equals(currentControllerName, StringComparison.OrdinalIgnoreCase));
        if (controllerObj == null) return;

        // 确保控制器的 SelectOptions 已初始化
        if ((controllerObj.SelectOptions == null || controllerObj.SelectOptions.Count == 0)
            && controllerObj.Option is { Count: > 0 })
        {
            InitializeControllerSelectOptionsForController(controllerObj);
        }

        if (controllerObj.SelectOptions == null || controllerObj.SelectOptions.Count == 0) return;

        // 创建控制器选项项并插入到资源选项项之后
        var syntheticResource = new MaaInterface.MaaInterfaceResource
        {
            Name = expectedSyntheticName,
            SelectOptions = controllerObj.SelectOptions,
        };
        syntheticResource.InitializeDisplayName();

        var newItem = new DragItemViewModel(syntheticResource) { OwnerViewModel = this };
        newItem.IsVisible = true;
        TaskItemViewModels.Insert(FindControllerOptionInsertIndex(), newItem);

        // 如果旧控制器选项项正在显示设置面板，新项也打开
        if (hadEnabledSetting)
            newItem.EnableSetting = true;
    }

    /// <summary>
    /// 计算控制器选项项的插入位置（在资源选项项之后，普通任务之前）
    /// </summary>
    private int FindControllerOptionInsertIndex()
    {
        // 找到最后一个资源选项项（真正的资源选项项）
        var resourceItem = TaskItemViewModels.LastOrDefault(IsRealResourceOptionItem);
        if (resourceItem != null)
            return TaskItemViewModels.IndexOf(resourceItem) + 1;

        // 没有资源选项项，插入到全局选项项之后
        var globalItem = TaskItemViewModels.FirstOrDefault(t =>
            t.IsResourceOptionItem && t.ResourceItem?.Name == "__GlobalOption__");
        return globalItem != null ? TaskItemViewModels.IndexOf(globalItem) + 1 : 0;
    }

    /// <summary>
    /// 初始化指定控制器的 SelectOptions（从配置中恢复已保存的值）
    /// </summary>
    private void InitializeControllerSelectOptionsForController(MaaInterface.MaaResourceController controller)
    {
        if (controller.Option == null || controller.Option.Count == 0)
        {
            controller.SelectOptions = null;
            return;
        }

        var savedOptions = Processor.InstanceConfiguration.GetValue(
            ConfigurationKeys.ControllerOptionItems,
            new Dictionary<string, List<MaaInterface.MaaInterfaceSelectOption>>());

        Dictionary<string, MaaInterface.MaaInterfaceSelectOption>? savedDict = null;
        if (savedOptions.TryGetValue(controller.Name ?? string.Empty, out var savedList) && savedList != null)
            savedDict = savedList.ToDictionary(o => o.Name ?? string.Empty);

        var existingDict = controller.SelectOptions?.ToDictionary(o => o.Name ?? string.Empty)
            ?? new Dictionary<string, MaaInterface.MaaInterfaceSelectOption>();

        controller.SelectOptions = controller.Option.Select(optionName =>
        {
            if (existingDict.TryGetValue(optionName, out var existing))
            {
                TaskLoader.SetDefaultOptionValue(MaaProcessor.Interface, existing);
                return existing;
            }
            if (savedDict?.TryGetValue(optionName, out var saved) == true)
            {
                var savedOption = new MaaInterface.MaaInterfaceSelectOption
                {
                    Name = saved.Name,
                    Index = saved.Index,
                    Data = saved.Data != null ? new Dictionary<string, string?>(saved.Data) : null,
                    SelectedCases = saved.SelectedCases != null ? new List<string>(saved.SelectedCases) : null,
                };
                TaskLoader.SetDefaultOptionValue(MaaProcessor.Interface, savedOption);
                return savedOption;
            }
            var opt = new MaaInterface.MaaInterfaceSelectOption { Name = optionName };
            TaskLoader.SetDefaultOptionValue(MaaProcessor.Interface, opt);
            return opt;
        }).ToList();
    }

    /// <summary>
    /// 初始化资源的 SelectOptions
    /// 只初始化顶级选项，子选项会在运行时由 UpdateSubOptions 动态创建
    /// 会保留已有的值并从配置中恢复保存的值
    /// </summary>
    private void InitializeResourceSelectOptions(MaaInterface.MaaInterfaceResource resource)
    {
        if (resource.Option == null || resource.Option.Count == 0)
        {
            resource.SelectOptions = null;
            return;
        }

        // 收集所有子选项名称（这些选项不应该在顶级初始化）
        var subOptionNames = new HashSet<string>();
        foreach (var optionName in resource.Option)
        {
            if (MaaProcessor.Interface?.Option?.TryGetValue(optionName, out var interfaceOption) == true)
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

        // 获取已保存的配置
        var savedResourceOptions = Processor.InstanceConfiguration.GetValue(
            ConfigurationKeys.ResourceOptionItems,
            new Dictionary<string, List<MaaInterface.MaaInterfaceSelectOption>>());

        Dictionary<string, MaaInterface.MaaInterfaceSelectOption>? savedDict = null;
        if (savedResourceOptions.TryGetValue(resource.Name ?? string.Empty, out var savedOptions) && savedOptions != null)
        {
            savedDict = savedOptions.ToDictionary(o => o.Name ?? string.Empty);
        }

        // 保留已有的 SelectOptions 值
        var existingDict = resource.SelectOptions?.ToDictionary(o => o.Name ?? string.Empty)
            ?? new Dictionary<string, MaaInterface.MaaInterfaceSelectOption>();

        // 只初始化顶级选项（不是子选项的选项）
        resource.SelectOptions = resource.Option
            .Where(optionName => !subOptionNames.Contains(optionName))
            .Select(optionName =>
            {
                // 优先使用已有的值（保留运行时的修改）
                if (existingDict.TryGetValue(optionName, out var existingOpt))
                {
                    return existingOpt;
                }

                // 其次使用配置中保存的值
                if (savedDict?.TryGetValue(optionName, out var savedOpt) == true)
                {
                    // 克隆保存的选项，避免引用问题
                    var clonedOpt = new MaaInterface.MaaInterfaceSelectOption
                    {
                        Name = savedOpt.Name,
                        Index = savedOpt.Index,
                        Data = savedOpt.Data != null ? new Dictionary<string, string?>(savedOpt.Data) : null,
                        SubOptions = savedOpt.SubOptions != null ? CloneSubOptions(savedOpt.SubOptions) : null,
                        SelectedCases = savedOpt.SelectedCases != null ? new List<string>(savedOpt.SelectedCases) : null,
                    };
                    return clonedOpt;
                }

                // 最后创建新的并设置默认值
                var selectOption = new MaaInterface.MaaInterfaceSelectOption
                {
                    Name = optionName
                };
                TaskLoader.SetDefaultOptionValue(MaaProcessor.Interface, selectOption);
                return selectOption;
            }).ToList();
    }

    /// <summary>
    /// 克隆子选项列表
    /// </summary>
    private List<MaaInterface.MaaInterfaceSelectOption> CloneSubOptions(List<MaaInterface.MaaInterfaceSelectOption> subOptions)
    {
        return subOptions.Select(opt => new MaaInterface.MaaInterfaceSelectOption
        {
            Name = opt.Name,
            Index = opt.Index,
            Data = opt.Data != null ? new Dictionary<string, string?>(opt.Data) : null,
            SubOptions = opt.SubOptions != null ? CloneSubOptions(opt.SubOptions) : null,
            SelectedCases = opt.SelectedCases != null ? new List<string>(opt.SelectedCases) : null
        }).ToList();
    }

    /// <summary>
    /// 从配置中恢复资源选项的已保存值（已整合到 InitializeResourceSelectOptions 中，保留此方法以兼容）
    /// </summary>
    private void RestoreResourceOptionValues(MaaInterface.MaaInterfaceResource resource)
    {
        // 配置恢复逻辑已整合到 InitializeResourceSelectOptions 中
        // 此方法保留以兼容现有调用，但不再需要执行任何操作
    }
}
