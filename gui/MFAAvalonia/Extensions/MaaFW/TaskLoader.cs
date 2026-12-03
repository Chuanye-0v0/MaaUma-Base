using MFAAvalonia.Configuration;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Pages;
using MFAAvalonia.ViewModels.UsersControls.Settings;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Linq;

namespace MFAAvalonia.Extensions.MaaFW;

/// <summary>
/// 任务加载器
/// </summary>
public partial class TaskLoader(MaaInterface? maaInterface, TaskQueueViewModel taskQueueViewModel)
{
    public const string NEW_SEPARATOR = "<|||>";
    public const string OLD_SEPARATOR = ":";


    /// <summary>
    /// 加载任务列表
    /// </summary>
    public void LoadTasks(
        List<MaaInterface.MaaInterfaceTask> tasks,
        ObservableCollection<DragItemViewModel> tasksSource,
        ref bool firstTask,
        IList<DragItemViewModel>? oldDrags = null)
    {
        var instanceConfig = taskQueueViewModel.Processor.InstanceConfiguration;

        var currentTasks = instanceConfig.GetValue(ConfigurationKeys.CurrentTasks, new List<string>());

        if (currentTasks.Any(t => t.Contains(OLD_SEPARATOR) && !t.Contains(NEW_SEPARATOR)))
        {
            currentTasks = currentTasks
                .Select(item =>
                {
                    var parts = item.Split(OLD_SEPARATOR, 2);
                    return parts.Length == 2 ? $"{parts[0]}{NEW_SEPARATOR}{parts[1]}" : item;
                })
                .Distinct()
                .ToList();
        }
        // 如果传入了 oldDrags（用户当前的任务列表），优先使用它来保留用户的顺序和 check 状态
        // 只有当 oldDrags 为空时，才从配置中读取
        List<DragItemViewModel> drags;
        if (oldDrags != null && oldDrags.Count > 0)
        {
            drags = oldDrags.ToList();
        }
        else
        {
            var items = instanceConfig.GetValue(ConfigurationKeys.TaskItems, new List<MaaInterface.MaaInterfaceTask>()) ?? new List<MaaInterface.MaaInterfaceTask>();
            drags = items.Select(interfaceItem => new DragItemViewModel(interfaceItem) { OwnerViewModel = taskQueueViewModel }).ToList();
        }

        if (firstTask)
        {
            InitializeResources();
            firstTask = false;
        }

        var (updateList, removeList) = SynchronizeTaskItems(ref currentTasks, drags, tasks);

        instanceConfig.SetValue(ConfigurationKeys.CurrentTasks, currentTasks);

        updateList.RemoveAll(d => removeList.Contains(d));

        // 同步保存 TaskItems，确保多实例 fallback 时 CurrentTasks 和 TaskItems 一致
        // 避免非默认实例通过 fallback 读到已更新的 CurrentTasks 但旧的 TaskItems，
        // 导致新任务被误判为"已删除"
        // interface 加载失败时 maaInterface?.Task 为 null，此时不保存以免清空配置
        // 注意：必须用 .ToList() 物化 LINQ 查询，否则存入 Config 字典的是懒惰 IEnumerable，
        // 后续 GetValue<List<T>> 无法通过类型转换读取，会返回空列表
        if (maaInterface?.Task != null)
        {
            instanceConfig.SetValue(ConfigurationKeys.TaskItems,
                updateList.Where(m => !m.IsResourceOptionItem).Select(m => m.InterfaceItem).ToList());
        }

        UpdateViewModels(updateList, tasks, tasksSource);

        // preset 是用户显式应用的快照，不是初始化默认值。全新实例继续使用 task.default_check；
        // 基于 preset 创建的实例由 MaaProcessorManager 在实例创建流程中显式应用对应 preset。
    }

    private (List<DragItemViewModel> updateList, List<DragItemViewModel> removeList) SynchronizeTaskItems(
        ref List<string> currentTasks,
        IList<DragItemViewModel> drags,
        List<MaaInterface.MaaInterfaceTask> tasks)
    {
        var instanceConfig = taskQueueViewModel.Processor.InstanceConfiguration;
        var presetKey = instanceConfig.GetValue(ConfigurationKeys.InstancePresetKey, string.Empty);
        var presetTaskNames = ResolvePresetTaskNames(presetKey);

        // 使用 HashSet 去重，解决 currentTasks 可能存在重复项的问题
        var currentTaskSet = new HashSet<string>(currentTasks);

        var removeList = new List<DragItemViewModel>();
        var updateList = new List<DragItemViewModel>();

        var taskDict = tasks
            .GroupBy(t => (t.Name, t.Entry))
            .ToDictionary(group => group.Key, group => group.Last());

        var taskByEntry = tasks
            .Where(t => !string.IsNullOrWhiteSpace(t.Entry))
            .GroupBy(t => t.Entry!)
            .ToDictionary(group => group.Key, group => group.Last());

        foreach (var oldItem in drags)
        {
            var key = (oldItem.InterfaceItem?.Name, oldItem.InterfaceItem?.Entry);

            if (taskDict.TryGetValue(key, out var exact))
            {
                UpdateExistingItem(oldItem, exact);
                updateList.Add(oldItem);
                continue;
            }

            if (!string.IsNullOrWhiteSpace(oldItem.InterfaceItem?.Entry)
                && taskByEntry.TryGetValue(oldItem.InterfaceItem.Entry!, out var byEntry))
            {
                UpdateExistingItem(oldItem, byEntry, true);
                updateList.Add(oldItem);
                continue;
            }

            // 特殊任务（如倒计时、系统通知等）不在 interface 定义中，但需要保留
            if (!string.IsNullOrWhiteSpace(oldItem.InterfaceItem?.Entry)
                && AddTaskDialogViewModel.SpecialActionNames.Contains(oldItem.InterfaceItem.Entry!))
            {
                // 强制更新 Description 为当前的 i18n key，兼容旧版保存的文本格式
                oldItem.InterfaceItem.Description = AddTaskDialogViewModel.GetSpecialTaskDescription(oldItem.InterfaceItem.Entry!);
                updateList.Add(oldItem);
                continue;
            }

            removeList.Add(oldItem);
        }

        var existingKeys = new HashSet<string>(
            updateList.Select(item => $"{item.InterfaceItem?.Name}{NEW_SEPARATOR}{item.InterfaceItem?.Entry}"));

        // 计算用户手动删除的任务集合：
        // 在 currentTaskSet 中存在（用户见过）但不在 existingKeys 中（不在当前任务列表）的任务
        var deletedTaskKeys = new HashSet<string>(
            currentTaskSet.Where(key => !existingKeys.Contains(key)));

        // 用新的 HashSet 重建 currentTasks，确保无重复
        var newCurrentTasks = new HashSet<string>(existingKeys);
        // 保留已删除任务的记录，防止重启后被重新添加
        newCurrentTasks.UnionWith(deletedTaskKeys);

        foreach (var task in tasks)
        {
            var historyKey = $"{task.Name}{NEW_SEPARATOR}{task.Entry}";

            if (existingKeys.Contains(historyKey))
            {
                newCurrentTasks.Add(historyKey);
                continue;
            }

            // 用户之前见过并手动删除的任务，不再自动添回
            if (deletedTaskKeys.Contains(historyKey))
            {
                continue;
            }

            if (presetTaskNames != null
                && (string.IsNullOrWhiteSpace(task.Name) || !presetTaskNames.Contains(task.Name)))
            {
                continue;
            }

            // 真正的新任务：不在 existingKeys 中，也不在 deletedTaskKeys 中
            var clonedTask = task.Clone();
            var newItem = new DragItemViewModel(clonedTask) { OwnerViewModel = taskQueueViewModel };
            if (clonedTask.Option != null)
            {
                clonedTask.Option.ForEach(option => SetDefaultOptionValue(maaInterface, option));
            }
            updateList.Add(newItem);
            existingKeys.Add(historyKey);
            newCurrentTasks.Add(historyKey);
        }

        currentTasks = newCurrentTasks.ToList();
        return (updateList, removeList);
    }

    private HashSet<string>? ResolvePresetTaskNames(string? presetKey)
    {
        if (string.IsNullOrWhiteSpace(presetKey))
            return null;

        var preset = maaInterface?.Preset?.FirstOrDefault(p => string.Equals(p.Name, presetKey, StringComparison.Ordinal));
        if (preset?.Task == null)
            return new HashSet<string>(StringComparer.Ordinal);

        return preset.Task
            .Where(t => !string.IsNullOrWhiteSpace(t.Name))
            .Select(t => t.Name!)
            .ToHashSet(StringComparer.Ordinal);
    }
}
