using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using System;
using System.Collections.ObjectModel;
using System.Linq;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    private string _currentResource = string.Empty;
    private bool _isRefreshingResourceSelection;
    private string? _pendingResourceSelection;

    public string CurrentResource
    {
        get => _currentResource;
        set
        {
            // 重建资源列表时，ComboBox 可能先把 SelectedValue 瞬时回写为空，
            // 若直接响应会误触发 SetTasker 并释放现有连接。
            if (_isRefreshingResourceSelection)
            {
                if (string.IsNullOrWhiteSpace(value)
                    && !string.IsNullOrWhiteSpace(_currentResource))
                {
                    return;
                }

                if (!string.IsNullOrWhiteSpace(_pendingResourceSelection)
                    && !string.Equals(value, _pendingResourceSelection, StringComparison.Ordinal))
                {
                    return;
                }
            }

            if (string.Equals(_currentResource, value, StringComparison.Ordinal))
            {
                return;
            }

            if (!string.IsNullOrWhiteSpace(value))
            {
                // SetTasker 内部会同步等待旧 Tasker 停止，移到后台线程避免阻塞 UI
                ResetTaskerInBackground();
            }

            SetNewProperty(ref _currentResource, value);
            Processor.InstanceConfiguration.SetValue(ConfigurationKeys.Resource, value);
            LogUiStateChange("ChangeResource", $"当前资源变更：resource={value}, controller={CurrentController}");

            if (!string.IsNullOrWhiteSpace(value))
            {
                UpdateTasksForResource(value);
            }
            else
            {
                UpdateTasksForResource(null);
            }
        }
    }

    public void PersistConfigurationState()
    {
        var instanceConfig = Processor.InstanceConfiguration;

        instanceConfig.SetValue(ConfigurationKeys.CurrentController, CurrentController);
        instanceConfig.SetValue(ConfigurationKeys.CurrentControllerName, GetCurrentControllerName() ?? string.Empty);

        if (!string.IsNullOrWhiteSpace(CurrentResource))
        {
            instanceConfig.SetValue(ConfigurationKeys.Resource, CurrentResource);
        }

        instanceConfig.SetValue(
            ConfigurationKeys.TaskItems,
            TaskItemViewModels
                .Where(m => !m.IsResourceOptionItem)
                .Select(m => m.InterfaceItem)
                .ToList());

        PersistResourceOptionConfiguration(instanceConfig);
    }

    private void PersistResourceOptionConfiguration(InstanceConfiguration instanceConfig)
    {
        var allItems = TaskItemViewModels
            .Where(m => m.IsResourceOptionItem && m.ResourceItem?.SelectOptions != null)
            .ToList();

        var globalItem = allItems.FirstOrDefault(m => m.ResourceItem?.Name == "__GlobalOption__");
        if (globalItem?.ResourceItem?.SelectOptions != null)
        {
            instanceConfig.SetValue(
                ConfigurationKeys.GlobalOptionItems,
                globalItem.ResourceItem.SelectOptions);
        }

        const string controllerPrefix = "__ControllerOption__";
        var controllerOptionItems = allItems
            .Where(m => m.ResourceItem?.Name?.StartsWith(controllerPrefix) == true)
            .ToDictionary(
                m => m.ResourceItem!.Name![controllerPrefix.Length..],
                m => m.ResourceItem!.SelectOptions!);
        if (controllerOptionItems.Count > 0)
        {
            instanceConfig.SetValue(
                ConfigurationKeys.ControllerOptionItems,
                controllerOptionItems);
        }

        var resourceOptionItems = allItems
            .Where(m => m.ResourceItem?.Name != "__GlobalOption__" &&
                        m.ResourceItem?.Name?.StartsWith(controllerPrefix) != true)
            .ToDictionary(
                m => m.ResourceItem!.Name ?? string.Empty,
                m => m.ResourceItem!.SelectOptions!);
        instanceConfig.SetValue(ConfigurationKeys.ResourceOptionItems, resourceOptionItems);
    }

    /// <summary>
    /// 判断是否为真正的资源选项项（排除全局选项项和控制器选项项）
    /// </summary>
    private static bool IsRealResourceOptionItem(DragItemViewModel item) =>
        item.IsResourceOptionItem &&
        item.ResourceItem?.Name != "__GlobalOption__" &&
        item.ResourceItem?.Name?.StartsWith("__ControllerOption__") != true &&
        item.ResourceItem?.Name?.StartsWith("__Setting__") != true;

    /// <summary>
    /// 根据当前资源更新任务列表的可见性和资源选项项
    /// </summary>
    /// <param name="resourceName">资源包名称</param>
    public void UpdateTasksForResource(string? resourceName)
    {
        // 查找当前资源
        var currentResource = CurrentResources.FirstOrDefault(r => r.Name == resourceName);
        var hasResourceOption = currentResource?.Option != null && currentResource.Option.Count > 0;

        // 只查找真正的资源选项项（排除全局选项项和控制器选项项）
        var existingResourceOptionItem = TaskItemViewModels.FirstOrDefault(IsRealResourceOptionItem);

        if (hasResourceOption)
        {
            // 初始化资源的 SelectOptions
            InitializeResourceSelectOptions(currentResource!);

            if (existingResourceOptionItem == null)
            {
                // 需要添加资源选项项，插入到全局选项项之后
                var resourceOptionItem = new DragItemViewModel(currentResource!) { OwnerViewModel = this };
                resourceOptionItem.IsVisible = true;

                // 从配置中恢复已保存的选项值
                RestoreResourceOptionValues(currentResource!);

                TaskItemViewModels.Insert(FindResourceOptionInsertIndex(), resourceOptionItem);
            }
            else if (existingResourceOptionItem.ResourceItem?.Name != currentResource!.Name)
            {
                // 资源选项项属于不同的资源，需要替换
                var index = TaskItemViewModels.IndexOf(existingResourceOptionItem);
                var wasShowingSettings = existingResourceOptionItem.EnableSetting;
                if (wasShowingSettings)
                    existingResourceOptionItem.EnableSetting = false;
                TaskItemViewModels.Remove(existingResourceOptionItem);

                var resourceOptionItem = new DragItemViewModel(currentResource) { OwnerViewModel = this };
                resourceOptionItem.IsVisible = true;

                // 从配置中恢复已保存的选项值
                RestoreResourceOptionValues(currentResource);

                TaskItemViewModels.Insert(index >= 0 ? index : FindResourceOptionInsertIndex(), resourceOptionItem);

                // 如果旧项正在显示设置面板，新项也打开
                if (wasShowingSettings)
                    resourceOptionItem.EnableSetting = true;
            }
            else
            {
                // 同一资源，更新 SelectOptions（控制器切换后 option 过滤条件可能变化，强制重建面板）
                existingResourceOptionItem.ResourceItem = currentResource;
                if (existingResourceOptionItem.EnableSetting)
                {
                    existingResourceOptionItem.EnableSetting = false;
                    existingResourceOptionItem.EnableSetting = true;
                }
            }
        }
        else
        {
            // 当前资源没有 option，移除资源选项项
            if (existingResourceOptionItem != null)
            {
                if (existingResourceOptionItem.EnableSetting)
                {
                    existingResourceOptionItem.EnableSetting = false;
                }
                TaskItemViewModels.Remove(existingResourceOptionItem);
            }
        }

        // 更新控制器选项项（切换控制器时移除旧的、添加新的）
        UpdateControllerOptionItemInList();

        // 更新每个任务的资源/控制器支持状态，并刷新已打开的设置面板
        var currentControllerName = GetCurrentControllerName();
        foreach (var task in TaskItemViewModels)
        {
            if (!task.IsResourceOptionItem)
            {
                task.UpdateResourceSupport(resourceName);
                task.UpdateControllerSupport(currentControllerName);

                // 如果设置面板已打开，强制重建以反映新的资源/控制器过滤
                if (task.EnableSetting)
                {
                    task.EnableSetting = false;
                    task.EnableSetting = true;
                }
            }
        }
    }

    public void RefreshTaskSupportForCurrentContext(DragItemViewModel task)
    {
        if (task.IsResourceOptionItem)
        {
            return;
        }

        task.UpdateResourceSupport(CurrentResource);
        task.UpdateControllerSupport(GetCurrentControllerName());
    }

    /// <summary>
    /// 计算资源选项项的插入位置（在全局选项项之后）
    /// </summary>
    private int FindResourceOptionInsertIndex()
    {
        var globalItem = TaskItemViewModels.FirstOrDefault(t =>
            t.IsResourceOptionItem && t.ResourceItem?.Name == "__GlobalOption__");
        return globalItem != null ? TaskItemViewModels.IndexOf(globalItem) + 1 : 0;
    }

    public void UpdateResourcesForController(string? targetResource = null)
    {
        try
        {
            if (MaaProcessor.Interface == null)
            {
                LoggerHelper.Warning("界面资源接口尚未初始化完成。");
                // Android 上 Interface 可能在页面初始化后短暂尚未就绪。
                // 保留已有列表，避免下拉框仍显示旧值但启动校验认为没有选择资源。
                return;
            }

            var allResources = MaaProcessor.Interface.Resources.Values.ToList();
            if (allResources.Count == 0)
            {
                allResources =
                [
                    new()
                    {
                        Name = "Default",
                        Path = [MaaProcessor.ResourceBase]
                    }
                ];
            }

            var currentControllerName = GetCurrentControllerName();
            var filteredResources = TaskLoader.FilterResourcesByController(allResources, currentControllerName);

            foreach (var resource in filteredResources)
            {
                resource.InitializeDisplayName();
                TaskLoader.InitializeResourceSelectOptions(resource, MaaProcessor.Interface, Processor.InstanceConfiguration);
            }

            var resourceToSelect = targetResource ?? CurrentResource;
            var nextResources = new ObservableCollection<MaaInterface.MaaInterfaceResource>(filteredResources);
            var matchedResource = nextResources.FirstOrDefault(r =>
                string.Equals(r.Name?.Trim(), resourceToSelect?.Trim(), StringComparison.OrdinalIgnoreCase));
            var resolvedResource = matchedResource?.Name ?? nextResources.FirstOrDefault()?.Name ?? "Default";

            DispatcherHelper.RunOnMainThread(() =>
            {
                _isRefreshingResourceSelection = true;
                _pendingResourceSelection = resolvedResource;
                try
                {
                    CurrentResources = nextResources;
                    CurrentResource = resolvedResource;
                }
                finally
                {
                    _isRefreshingResourceSelection = false;
                    _pendingResourceSelection = null;
                }

                if (!string.Equals(CurrentResource, resolvedResource, StringComparison.Ordinal))
                {
                    CurrentResource = resolvedResource;
                }
            });
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"按控制器刷新资源列表失败：原因={ex.Message}", ex);
        }
    }
}
