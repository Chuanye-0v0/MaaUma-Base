using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Linq;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class TaskLoader
{
    private void UpdateViewModels(IList<DragItemViewModel> drags, List<MaaInterface.MaaInterfaceTask> tasks, ObservableCollection<DragItemViewModel> tasksSource)
    {
        // 克隆任务对象，避免多实例共享同一个 MaaInterfaceTask 对象
        var newItems = tasks.Select(t => new DragItemViewModel(t.Clone()) { OwnerViewModel = taskQueueViewModel }).ToList();
        foreach (var item in newItems)
        {
            if (item.InterfaceItem?.Option != null && !drags.Any())
                item.InterfaceItem.Option.ForEach(option => SetDefaultOptionValue(maaInterface, option));
        }

        // 检查当前资源是否有全局选项配置
        var currentResourceName = taskQueueViewModel.CurrentResource;
        var currentResource = taskQueueViewModel.CurrentResources
            .FirstOrDefault(r => r.Name == currentResourceName);

        // 创建最终的任务列表
        var finalItems = new List<DragItemViewModel>();

        // PI v2.8.0 setting：复用现有 option 渲染器生成独立设置分区。
        foreach (var setting in maaInterface?.Setting ?? [])
        {
            var settingItem = CreateSettingItem(setting, drags);
            if (settingItem != null) finalItems.Add(settingItem);
        }

        // 如果有 global_option，置顶显示一个全局设置项（包含所有全局选项）
        if (maaInterface?.GlobalOption is { Count: > 0 } && maaInterface.GlobalSelectOptions is { Count: > 0 })
        {
            var globalOptionItem = CreateGlobalOptionItem(drags);
            if (globalOptionItem != null)
                finalItems.Add(globalOptionItem);
        }

        // 如果当前资源有 option 配置，在全局选项后添加资源设置项
        if (currentResource?.Option is {Count: > 0})
        {
            var resourceOptionItem = CreateResourceOptionItem(currentResource, drags);
            if (resourceOptionItem != null)
            {
                finalItems.Add(resourceOptionItem);
            }
        }

        // 如果当前控制器有 option 配置，在资源选项后添加控制器设置项
        var currentControllerObj = GetCurrentControllerObject();
        if (currentControllerObj?.Option is { Count: > 0 } && currentControllerObj.SelectOptions is { Count: > 0 })
        {
            var controllerOptionItem = CreateControllerOptionItem(currentControllerObj, drags);
            if (controllerOptionItem != null)
                finalItems.Add(controllerOptionItem);
        }

        // 添加普通任务项
        if (drags.Any())
        {
            // 过滤掉已存在的资源设置项，避免重复
            finalItems.AddRange(drags.Where(d => !d.IsResourceOptionItem));
        }
        else
        {
            finalItems.AddRange(newItems);
        }

        // UI 线程更新集合，确保 TaskList 刷新
        DispatcherHelper.RunOnMainThread(() =>
        {
            tasksSource.Clear();
            foreach (var item in newItems) tasksSource.Add(item);

            taskQueueViewModel.TaskItemViewModels.Clear();
            foreach (var item in finalItems)
            {
                taskQueueViewModel.TaskItemViewModels.Add(item);
            }

            // 根据当前资源更新任务的可见性
            taskQueueViewModel.UpdateTasksForResource(currentResourceName);
        });
    }

    private DragItemViewModel? CreateSettingItem(MaaInterface.MaaInterfaceSetting setting, IList<DragItemViewModel>? existingDrags)
    {
        if (setting.Option is not { Count: > 0 }) return null;
        var syntheticName = $"__Setting__{setting.Name}";
        var existing = existingDrags?.FirstOrDefault(d => d.IsResourceOptionItem && d.ResourceItem?.Name == syntheticName);
        if (existing != null) return existing;

        var saved = taskQueueViewModel.Processor.InstanceConfiguration.GetValue(
            ConfigurationKeys.ResourceOptionItems,
            new Dictionary<string, List<MaaInterface.MaaInterfaceSelectOption>>());
        var savedOptions = saved.GetValueOrDefault(syntheticName)?.ToDictionary(x => x.Name ?? string.Empty);
        var options = setting.Option.Select(name =>
        {
            var value = savedOptions?.GetValueOrDefault(name) ?? new MaaInterface.MaaInterfaceSelectOption { Name = name };
            SetDefaultOptionValue(maaInterface, value);
            return value;
        }).ToList();
        var synthetic = new MaaInterface.MaaInterfaceResource
        {
            Name = syntheticName,
            Label = setting.Label ?? setting.Name,
            Description = setting.Description,
            Icon = setting.Icon,
            SelectOptions = options
        };
        synthetic.InitializeDisplayName();
        return new DragItemViewModel(synthetic)
        {
            OwnerViewModel = taskQueueViewModel,
            IsVisible = true,
            EnableSetting = setting.DefaultExpand ?? true
        };
    }

    /// <summary>
    /// 创建 global_option 的置顶任务项（包含所有全局选项，与资源选项项行为一致）
    /// </summary>
    private DragItemViewModel? CreateGlobalOptionItem(IList<DragItemViewModel>? existingDrags)
    {
        if (maaInterface?.GlobalSelectOptions == null || maaInterface.GlobalSelectOptions.Count == 0)
            return null;

        // 检查是否已存在全局选项项
        var existing = existingDrags?.FirstOrDefault(d =>
            d.IsResourceOptionItem && d.ResourceItem?.Name == "__GlobalOption__");
        if (existing != null)
            return existing;

        // 创建合成资源，Name 固定为 "__GlobalOption__"，由 DragItemViewModel 按 Name 处理 i18n 显示
        var syntheticResource = new MaaInterface.MaaInterfaceResource
        {
            Name = "__GlobalOption__",
            SelectOptions = maaInterface.GlobalSelectOptions,
        };
        syntheticResource.InitializeDisplayName();

        var item = new DragItemViewModel(syntheticResource) { OwnerViewModel = taskQueueViewModel };
        item.IsVisible = true;
        return item;
    }

    /// <summary>
    /// 创建控制器级别选项的置顶任务项
    /// </summary>
    private DragItemViewModel? CreateControllerOptionItem(MaaInterface.MaaResourceController controller, IList<DragItemViewModel>? existingDrags)
    {
        if (controller.SelectOptions == null || controller.SelectOptions.Count == 0)
            return null;

        var syntheticName = $"__ControllerOption__{controller.Name}";
        var existing = existingDrags?.FirstOrDefault(d =>
            d.IsResourceOptionItem && d.ResourceItem?.Name == syntheticName);
        if (existing != null)
            return existing;

        // Name 固定为 "__ControllerOption__{controllerName}"，由 DragItemViewModel 按 Name 处理 i18n 显示
        var syntheticResource = new MaaInterface.MaaInterfaceResource
        {
            Name = syntheticName,
            SelectOptions = controller.SelectOptions,
        };
        syntheticResource.InitializeDisplayName();

        var item = new DragItemViewModel(syntheticResource) { OwnerViewModel = taskQueueViewModel };
        item.IsVisible = true;
        return item;
    }

    /// <summary>
    /// 创建资源全局选项的任务项
    /// </summary>
    private DragItemViewModel? CreateResourceOptionItem(MaaInterface.MaaInterfaceResource resource, IList<DragItemViewModel>? existingDrags)
    {
        if (resource.Option == null || resource.Option.Count == 0)
            return null;

        // 从配置中加载已保存的资源选项
        var savedResourceOptions = taskQueueViewModel.Processor.InstanceConfiguration.GetValue(
            ConfigurationKeys.ResourceOptionItems,
            new Dictionary<string, List<MaaInterface.MaaInterfaceSelectOption>>());

        // 检查是否已经存在对应的资源设置项
        var existingResourceItem = existingDrags?.FirstOrDefault(d =>
            d.IsResourceOptionItem && d.ResourceItem?.Name == resource.Name);

        if (existingResourceItem != null)
        {
            // 更新已存在的资源设置项的 SelectOptions
            if (resource.SelectOptions != null && existingResourceItem.ResourceItem != null)
            {
                // 合并已保存的选项值
                MergeResourceSelectOptions(existingResourceItem.ResourceItem, resource);
            }
            return existingResourceItem;
        }

        // 如果配置中有保存的选项值，恢复它们
        if (savedResourceOptions.TryGetValue(resource.Name ?? string.Empty, out var savedOptions) && savedOptions != null)
        {
            // 恢复配置中保存的选项值到 resource.SelectOptions
            if (resource.SelectOptions != null)
            {
                var savedDict = savedOptions.ToDictionary(o => o.Name ?? string.Empty);
                foreach (var opt in resource.SelectOptions)
                {
                    if (savedDict.TryGetValue(opt.Name ?? string.Empty, out var savedOpt))
                    {
                        opt.Index = savedOpt.Index;
                        opt.Data = savedOpt.Data;
                        opt.SubOptions = savedOpt.SubOptions;
                        opt.SelectedCases = savedOpt.SelectedCases != null ? new List<string>(savedOpt.SelectedCases) : null;
                    }
                }
            }
        }

        // 创建新的资源设置项
        var resourceItem = new DragItemViewModel(resource) { OwnerViewModel = taskQueueViewModel };

        // 设置 IsVisible 为 true，因为资源设置项有选项需要显示
        resourceItem.IsVisible = true;

        return resourceItem;
    }
}
