using CommunityToolkit.Mvvm.Input;
using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.UsersControls.Settings;
using SukiUI.Dialogs;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Linq;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    partial void OnTaskItemViewModelsChanged(ObservableCollection<DragItemViewModel> value)
    {
        if (ConfigurationManager.IsSwitching) return;
        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.TaskItems, value.Where(model => !model.IsResourceOptionItem).Select(model => model.InterfaceItem).ToList());
    }

    [RelayCommand]
    private void Toggle()
    {
        if (IsRunning)
            StopTask();
        else
            StartTask();
    }

    public void StartTask()
    {
        StartTask(false);
    }

    public void StartTask(bool resumeCycle)
    {
        // A UI stop request may hide IsRunning before native release finishes.
        if (Processor.IsPublicStopInProgress)
        {
            ToastHelper.Warn("正在停止，请等停止完成后再开始或继续。");
            LogStartBlocked("仍在停止，未启动新任务。");
            return;
        }
        if (Processor.IsTaskRunActive || IsRunning)
        {
            ToastHelper.Warn("当前任务尚在启动或运行，请等待结束。");
            return;
        }
        // Clear only a stale intent after the owning instance is idle. Clearing
        // while its accepted start is queued could change that start's mode.
        UmaSeedCycle.SetRequestedMode(Processor.InstanceId, false);

        using var _ = BeginUiLogScope("StartTask");
        LoggerHelper.UserAction("启动任务", $"{DescribeCurrentSelection()}, {DescribeSelectedTasks()}",
            operation: "StartTask", instanceId: Processor.InstanceId, instanceName: InstanceName);

        if (IsRunning)
        {
            ToastHelper.Warn(LangKeys.ConfirmExitTitle.ToLocalization());
            LoggerHelper.Warning(LangKeys.ConfirmExitTitle.ToLocalization());
            return;
        }

        if (CurrentResources.Count == 0 || string.IsNullOrWhiteSpace(CurrentResource)
            || CurrentResources.All(r => !string.Equals(r.Name?.Trim(), CurrentResource.Trim(), StringComparison.OrdinalIgnoreCase)))
        {
            ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), LangKeys.ResourceNotSelected.ToLocalization());
            LogStartBlocked("启动任务被拒绝：未选择有效资源");
            return;
        }

        var beforeTask = Processor.InstanceConfiguration.GetValue(ConfigurationKeys.BeforeTask, "None");
        var skipDeviceCheck = beforeTask.Contains("StartupSoftware", StringComparison.OrdinalIgnoreCase)
            || Instances.ConnectSettingsUserControlModel.AutoDetectOnConnectionFailed
            || HasApplicablePreTask()
            || PlatformControllerFactory.CanInitializeWithoutDevice;

        if (!skipDeviceCheck)
        {
            if (CurrentController != MaaControllerTypes.PlayCover && CurrentDevice == null)
            {
                ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), LangKeys.DeviceNotSelected.ToLocalization());
                LogStartBlocked("启动任务被拒绝：未选择连接目标");
                return;
            }

            if (CurrentController == MaaControllerTypes.Adb
                && CurrentDevice is AdbDeviceInfo adbInfo
                && string.IsNullOrWhiteSpace(adbInfo.AdbSerial))
            {
                ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), LangKeys.AdbAddressEmpty.ToLocalization());
                LogStartBlocked("启动任务被拒绝：ADB 序列号为空");
                return;
            }
        }

        if (CurrentController == MaaControllerTypes.PlayCover
            && string.IsNullOrWhiteSpace(Processor.Config.PlayCover.PlayCoverAddress))
        {
            ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), LangKeys.PlayCoverAddressEmpty.ToLocalization());
            LogStartBlocked("启动任务被拒绝：PlayCover 地址为空");
            return;
        }

        // 验证所有已勾选任务的 input 选项
        var failedTasks = new List<string>();
        foreach (var task in TaskItemViewModels)
        {
            task.HasValidationError = false;
            // Continue uses the old Plant snapshot, not its current inputs.
            // Retain validation of current shared controller/resource options.
            if (resumeCycle && !task.IsResourceOptionItem) continue;
            if (!resumeCycle && !task.IsChecked) continue;

            var options = task.IsResourceOptionItem
                ? task.ResourceItem?.SelectOptions
                : task.InterfaceItem?.Option;
            if (options == null) continue;

            EnsureDefaultOptionValues(options);
            var error = ValidateOptionsRecursive(options);
            if (error != null)
            {
                task.HasValidationError = true;
                failedTasks.Add($"{task.Name}: {error}");
            }
        }

        if (failedTasks.Count > 0)
        {
            ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), string.Join("\n", failedTasks));
            return;
        }

        if (PlatformControllerFactory.CanInitializeWithoutDevice && Processor.MaaTasker?.Controller == null)
            LoggerHelper.Info("平台控制器尚未初始化，将在任务启动时自动创建。");

        if (resumeCycle)
        {
            var resumePlants = TaskItemViewModels.Where(task => !task.IsResourceOptionItem
                && task.InterfaceItem?.Entry is "UmaPlant" or "UmaSeedCycle").ToList();
            if (resumePlants.Count != 1)
            {
                ToastHelper.Warn("请保留一个开种任务以继续上次连续育成；未启动。");
                return;
            }
            UmaSeedCycle.SetRequestedMode(Processor.InstanceId, true);
            Processor.Start(resumePlants, ignoreCheckedState: true);
        }
        else
        {
            Processor.Start();
        }
    }

    private bool HasApplicablePreTask()
    {
        var controllerName = GetCurrentControllerName();
        var resourceName = CurrentResource;
        return MaaProcessor.Interface?.PreTask?.Any(preTask =>
            (preTask.Controller is not { Count: > 0 }
             || preTask.Controller.Any(name => string.Equals(name, controllerName, StringComparison.OrdinalIgnoreCase)))
            && (preTask.Resource is not { Count: > 0 }
                || preTask.Resource.Any(name => string.Equals(name, resourceName, StringComparison.OrdinalIgnoreCase)))) == true;
    }

    public void StopTask(Action? action = null)
    {
        // Reflect the user's stop request immediately.  The processor still owns the
        // actual cancellation/cleanup and prevents another run from starting until its
        // task chain has unwound.
        IsRunning = false;
        Processor.Stop(MFATask.MFATaskStatus.STOPPED, action: action);
    }

    private static string? ValidateOptionsRecursive(IEnumerable<MaaInterface.MaaInterfaceSelectOption> options)
    {
        foreach (var selectOption in options)
        {
            if (string.IsNullOrEmpty(selectOption.Name)) continue;
            if (MaaProcessor.Interface?.Option?.TryGetValue(selectOption.Name, out var optDef) != true) continue;

            if (optDef.IsInput)
            {
                var result = optDef.ValidateAllInputs(selectOption.Data);
                if (!result.IsValid) return result.ErrorMessage;
            }

            if (selectOption.SubOptions is { Count: > 0 } && optDef.Cases != null)
            {
                var index = selectOption.Index ?? 0;
                if (index >= 0 && index < optDef.Cases.Count)
                {
                    var selectedCase = optDef.Cases[index];
                    if (selectedCase.Option is { Count: > 0 })
                    {
                        var activeNames = new HashSet<string>(selectedCase.Option);
                        var subError = ValidateOptionsRecursive(
                            selectOption.SubOptions.Where(s => activeNames.Contains(s.Name ?? string.Empty)));
                        if (subError != null) return subError;
                    }
                }
            }
        }
        return null;
    }

    private static void EnsureDefaultOptionValues(IEnumerable<MaaInterface.MaaInterfaceSelectOption>? options)
    {
        if (options == null) return;

        foreach (var option in options)
        {
            TaskLoader.SetDefaultOptionValue(MaaProcessor.Interface, option);
        }
    }

    [RelayCommand]
    private void SelectAll()
    {
        using var _ = BeginUiLogScope("SelectAllTasks");
        foreach (var task in TaskItemViewModels)
            task.IsChecked = true;
        LoggerHelper.UserAction("全选任务", $"taskCount={TaskItemViewModels.Count}",
            operation: "SelectAllTasks", instanceId: Processor.InstanceId, instanceName: InstanceName);
    }

    [RelayCommand]
    private void SelectNone()
    {
        using var _ = BeginUiLogScope("SelectNoneTasks");
        foreach (var task in TaskItemViewModels)
            task.IsChecked = false;
        LoggerHelper.UserAction("取消全选任务", $"taskCount={TaskItemViewModels.Count}",
            operation: "SelectNoneTasks", instanceId: Processor.InstanceId, instanceName: InstanceName);
    }

    [RelayCommand]
    private void AddTask()
    {
        using var _ = BeginUiLogScope("OpenAddTaskDialog");
        LoggerHelper.UserAction("打开添加任务对话框", DescribeCurrentSelection(),
            operation: "OpenAddTaskDialog", instanceId: Processor.InstanceId, instanceName: InstanceName);
        Instances.DialogManager.CreateDialog().WithTitle(LangKeys.AdbEditor.ToLocalization()).WithViewModel(dialog => new AddTaskDialogViewModel(dialog, Processor.TasksSource, this)).TryShow();
    }

    [RelayCommand]
    private void ResetTasks()
    {
        using var _ = BeginUiLogScope("ResetTasks");
        // 保留特殊任务（倒计时、系统通知等用户手动添加的自定义 Action 任务）
        var specialTasks = TaskItemViewModels
            .Where(t => !string.IsNullOrWhiteSpace(t.InterfaceItem?.Entry)
                && ViewModels.UsersControls.Settings.AddTaskDialogViewModel.SpecialActionNames.Contains(t.InterfaceItem.Entry!))
            .ToList();

        // 清空当前任务列表
        TaskItemViewModels.Clear();

        // 从 TasksSource 重新填充任务（TasksSource 包含 interface 中定义的原始任务）
        foreach (var item in Processor.TasksSource)
        {
            // 克隆任务以避免引用问题
            var resetItem = item.Clone();
            resetItem.OwnerViewModel = this;
            EnsureDefaultOptionValues(resetItem.InterfaceItem?.Option);
            TaskItemViewModels.Add(resetItem);
        }

        // 恢复特殊任务到列表末尾
        foreach (var special in specialTasks)
        {
            special.OwnerViewModel = this;
            EnsureDefaultOptionValues(special.InterfaceItem?.Option);
            TaskItemViewModels.Add(special);
        }

        // 更新任务的资源支持状态
        UpdateTasksForResource(CurrentResource);

        // 保存配置
        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.TaskItems, TaskItemViewModels.ToList().Select(model => model.InterfaceItem));
        LoggerHelper.UserAction("重置任务列表", $"taskCount={TaskItemViewModels.Count}",
            operation: "ResetTasks", instanceId: Processor.InstanceId, instanceName: InstanceName);
    }
}
