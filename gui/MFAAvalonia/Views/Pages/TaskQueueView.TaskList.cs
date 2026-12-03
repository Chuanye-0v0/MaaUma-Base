using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Interactivity;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Pages;
using MFAAvalonia.ViewModels.UsersControls;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Linq;
using Avalonia.Threading;
using Avalonia.VisualTree;
using SukiUI.Dialogs;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView
{
    private DragItemViewModel? _lastTaskMenuItem;

    private void SelectingItemsControl_OnSelectionChanged(object? sender, SelectionChangedEventArgs e)
    {
        if (sender is ListBox { SelectedItem: DragItemViewModel itemViewModel })
        {
            if (!itemViewModel.IsTaskSupported)
            {
                itemViewModel.EnableSetting = false;
                Dispatcher.UIThread.Post(ClearUnsupportedSelection, DispatcherPriority.Background);
                return;
            }

            itemViewModel.EnableSetting = true;
        }
    }

    private void ClearUnsupportedSelection()
    {
        UpdateTaskItemContainerVisibility();

        if (DataContext is not TaskQueueViewModel vm || TaskListBox == null)
        {
            return;
        }

        if (TaskListBox.SelectedItem is not DragItemViewModel selectedItem)
        {
            var initialItem = vm.TaskItemViewModels.FirstOrDefault(item => item.EnableSetting && (item.IsResourceOptionItem || item.IsTaskSupported))
                ?? vm.TaskItemViewModels.FirstOrDefault(item => item.IsTaskSupported);
            if (initialItem != null)
            {
                TaskListBox.SelectedItem = initialItem;
                initialItem.EnableSetting = true;
            }
            return;
        }

        if (selectedItem.IsTaskSupported)
        {
            return;
        }

        selectedItem.EnableSetting = false;

        var fallbackItem = vm.TaskItemViewModels
            .FirstOrDefault(item => item.IsTaskSupported);

        TaskListBox.SelectedItem = fallbackItem;

        if (fallbackItem != null)
        {
            fallbackItem.EnableSetting = true;
        }
    }

    private void UpdateTaskItemContainerVisibility()
    {
        if (TaskListBox == null)
        {
            return;
        }

        foreach (var container in TaskListBox.GetVisualDescendants().OfType<ListBoxItem>())
        {
            container.IsVisible = container.DataContext is not DragItemViewModel item || item.IsTaskSupported;
        }
    }

    private void TaskListBox_OnKeyDown(object? sender, KeyEventArgs e)
    {
        if (sender is not ListBox listBox)
        {
            return;
        }

        var selectedItem = listBox.SelectedItem as DragItemViewModel;

        if (e.Key == Key.Delete)
        {
            if (selectedItem != null)
            {
                DeleteTaskItem(selectedItem);
                e.Handled = true;
            }

            return;
        }

        if (!e.KeyModifiers.HasFlag(KeyModifiers.Control))
        {
            return;
        }

        if (e.Key == Key.C)
        {
            CopyTaskToClipboard(selectedItem);
            e.Handled = true;
            return;
        }

        if (e.Key == Key.V)
        {
            _ = PasteTaskFromClipboardAsync(listBox, selectedItem);
            e.Handled = true;
        }
    }

    private void CopyTaskToClipboard(DragItemViewModel? taskItemViewModel)
    {
        if (taskItemViewModel?.InterfaceItem == null || taskItemViewModel.IsResourceOptionItem)
        {
            return;
        }

        var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
        if (clipboard == null)
        {
            return;
        }

        var name = taskItemViewModel.InterfaceItem.Name ?? string.Empty;
        var entry = taskItemViewModel.InterfaceItem.Entry ?? string.Empty;
        var text = $"{name}{TaskLoader.NEW_SEPARATOR}{entry}";
        _ = clipboard.SetTextAsync(text);
    }

    private async System.Threading.Tasks.Task PasteTaskFromClipboardAsync(ListBox listBox, DragItemViewModel? selectedItem)
    {
        var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
        if (clipboard == null)
        {
            return;
        }

        var text = await clipboard.TryGetTextAsync();
        if (string.IsNullOrWhiteSpace(text))
        {
            return;
        }

        var parts = text.Split(TaskLoader.NEW_SEPARATOR, StringSplitOptions.None);
        if (parts.Length != 2)
        {
            return;
        }

        var name = parts[0];
        var entry = parts[1];

        var source = MaaProcessorManager.Instance.Current.TasksSource
            .FirstOrDefault(item => item.InterfaceItem?.Name == name && item.InterfaceItem?.Entry == entry);

        if (source?.InterfaceItem == null)
        {
            return;
        }

        AddTaskItem(source, listBox, selectedItem);
    }

    private void AddTaskItem(DragItemViewModel source, ListBox listBox, DragItemViewModel? selectedItem = null)
    {
        if (DataContext is not TaskQueueViewModel vm)
        {
            return;
        }

        var output = source.Clone();
        if (output.InterfaceItem?.Option != null)
        {
            output.InterfaceItem.Option.ForEach(option => TaskLoader.SetDefaultOptionValue(MaaProcessor.Interface, option));
        }
        output.OwnerViewModel = vm;
        vm.RefreshTaskSupportForCurrentContext(output);

        var insertIndex = vm.TaskItemViewModels.Count;
        if (selectedItem != null)
        {
            var selectedIndex = vm.TaskItemViewModels.IndexOf(selectedItem);
            if (selectedIndex >= 0 && selectedIndex < vm.TaskItemViewModels.Count - 1)
            {
                insertIndex = selectedIndex + 1;
            }
        }

        vm.TaskItemViewModels.Insert(insertIndex, output);
        vm.Processor.InstanceConfiguration.SetValue(ConfigurationKeys.TaskItems,
            vm.TaskItemViewModels.Where(m => !m.IsResourceOptionItem).Select(model => model.InterfaceItem).ToList());
        listBox.SelectedItem = output;
        ToastHelper.Info(LangKeys.Tip.ToLocalization(), LangKeys.TaskAddedToast.ToLocalizationFormatted(false, output.Name));
    }

    private void CopyTask(object? sender, RoutedEventArgs e)
    {
        var menuItem = sender as MenuItem;
        if (menuItem?.DataContext is DragItemViewModel taskItemViewModel)
        {
            CopyTaskToClipboard(taskItemViewModel);
        }
    }

    private void PasteTask(object? sender, RoutedEventArgs e)
    {
        var menuItem = sender as MenuItem;
        if (menuItem?.DataContext is DragItemViewModel taskItemViewModel)
        {
            _ = PasteTaskFromClipboardAsync(TaskListBox, taskItemViewModel);
        }
    }

    private void Delete(object? sender, RoutedEventArgs e)
    {
        var menuItem = sender as MenuItem;
        if (menuItem?.DataContext is DragItemViewModel taskItemViewModel)
        {
            DeleteTaskItem(taskItemViewModel);
        }
    }

    private void EditTaskRemark(object? sender, RoutedEventArgs e)
    {
        var menuItem = sender as MenuItem;
        if (menuItem?.DataContext is not DragItemViewModel taskItemViewModel || DataContext is not TaskQueueViewModel vm)
        {
            return;
        }

        if (taskItemViewModel.IsResourceOptionItem || taskItemViewModel.InterfaceItem == null)
        {
            return;
        }

        var interfaceItem = taskItemViewModel.InterfaceItem;

        Instances.DialogManager.CreateDialog()
            .WithTitle(LangKeys.TaskRemarkTitle.ToLocalization())
            .WithViewModel(dialog => new TaskRemarkDialogViewModel(
                dialog,
                interfaceItem.DisplayNameOverride,
                interfaceItem.Remark,
                (displayNameOverride, remark) =>
                {
                    interfaceItem.DisplayNameOverride = string.IsNullOrWhiteSpace(displayNameOverride) ? null : displayNameOverride;
                    interfaceItem.Remark = string.IsNullOrWhiteSpace(remark) ? null : remark;
                    taskItemViewModel.RefreshDisplayName();

                    vm.Processor.InstanceConfiguration.SetValue(ConfigurationKeys.TaskItems,
                        vm.TaskItemViewModels.Where(m => !m.IsResourceOptionItem)
                            .Select(model => model.InterfaceItem));
                }))
            .TryShow();
    }

    private void DeleteTaskItem(DragItemViewModel taskItemViewModel)
    {
        if (DataContext is not TaskQueueViewModel vm)
        {
            return;
        }

        // 资源设置项不能被删除
        if (taskItemViewModel.IsResourceOptionItem)
        {
            return;
        }

        int index = vm.TaskItemViewModels.IndexOf(taskItemViewModel);
        if (index < 0)
        {
            return;
        }

        var deletedName = taskItemViewModel.Name;
        vm.TaskItemViewModels.RemoveAt(index);
        this.SetOption(taskItemViewModel, false);

        var instanceConfig = vm.Processor.InstanceConfiguration;

        // 保存 TaskItems 时过滤掉 resource option items（与 SaveConfiguration 保持一致）
        instanceConfig.SetValue(ConfigurationKeys.TaskItems,
            vm.TaskItemViewModels.Where(m => !m.IsResourceOptionItem).Select(m => m.InterfaceItem));

        // 同步更新 CurrentTasks：确保被删除任务的 key 保留在 CurrentTasks 中，
        // 这样 SynchronizeTaskItems 的 deletedTaskKeys 计算（currentTaskSet - existingKeys）
        // 才能正确识别该任务是"用户已见过但手动删除"的，而非"从未见过的新任务"
        var deletedKey = $"{taskItemViewModel.InterfaceItem?.Name}{TaskLoader.NEW_SEPARATOR}{taskItemViewModel.InterfaceItem?.Entry}";
        var currentTasks = instanceConfig.GetValue(ConfigurationKeys.CurrentTasks, new List<string>()) ?? new List<string>();
        if (!currentTasks.Contains(deletedKey))
        {
            currentTasks.Add(deletedKey);
            instanceConfig.SetValue(ConfigurationKeys.CurrentTasks, currentTasks);
        }

        vm.ShowSettings = false;
        ToastHelper.Info(LangKeys.Tip.ToLocalization(), LangKeys.TaskDeletedToast.ToLocalizationFormatted(false, deletedName));
    }

    private void RunSingleTask(object? sender, RoutedEventArgs e)
    {
        var menuItem = sender as MenuItem;
        if (menuItem?.DataContext is DragItemViewModel taskItemViewModel && DataContext is TaskQueueViewModel vm)
        {
            if (taskItemViewModel.IsResourceOptionItem)
                return;
            vm.Processor.Start([taskItemViewModel], ignoreCheckedState: true);
        }
    }

    private void RunCheckedFromCurrent(object? sender, RoutedEventArgs e)
    {
        var menuItem = sender as MenuItem;
        // 空值保护 + 类型校验
        if (menuItem?.DataContext is DragItemViewModel currentTaskViewModel && DataContext is TaskQueueViewModel vm)
        {
            if (currentTaskViewModel.IsResourceOptionItem)
                return;
            // 避免任务列表为 null 的异常
            if (vm.TaskItemViewModels.Count == 0)
                return;

            // 找到当前任务在列表中的位置
            int currentTaskIndex = vm.TaskItemViewModels.IndexOf(currentTaskViewModel);
            // 若当前任务不在列表中，直接退出
            if (currentTaskIndex < 0)
                return;

            var currentTask = vm.TaskItemViewModels[currentTaskIndex];

            // 当前任务始终执行；后续任务仍然要求已勾选且支持当前资源包/控制器。
            var tasksToRun = vm.TaskItemViewModels
                .Skip(currentTaskIndex)
                .Where(task => (ReferenceEquals(task, currentTask) || task.IsChecked) && task.IsTaskSupported)
                .ToList(); // 转为列表（避免枚举多次）

            // 有需要运行的任务才调用 Start（避免空集合无效调用）
            if (tasksToRun.Any())
            {
                vm.Processor.Start(tasksToRun, ignoreCheckedState: true);
            }
        }
    }

    private void TaskMenu_OnOpening(object? sender, CancelEventArgs e)
    {
        if (sender is not ContextMenu menu)
            return;

        // ContextMenu 作为 StaticResource 会复用，DataContext 可能滞后。
        // 从 PlacementTarget 向上找真实的 DragItemViewModel。
        var currentItem = _lastTaskMenuItem
                          ?? ResolveTaskItemFromPlacementTarget(menu.PlacementTarget)
                          ?? menu.DataContext as DragItemViewModel;
        menu.DataContext = currentItem;
        ApplyTaskMenuEnabledStates(menu, currentItem);
    }

    private static DragItemViewModel? ResolveTaskItemFromPlacementTarget(Control? placementTarget)
    {
        if (placementTarget?.DataContext is DragItemViewModel vm)
            return vm;

        var current = placementTarget as Visual;
        while (current != null)
        {
            if (current is StyledElement { DataContext: DragItemViewModel itemVm })
                return itemVm;

            current = current.GetVisualParent();
        }

        return null;
    }

    private void TaskItem_OnContextRequested(object? sender, ContextRequestedEventArgs e)
    {
        if (sender is not Control control)
            return;

        if (control.ContextMenu is not ContextMenu menu)
            return;

        var currentItem = control.DataContext as DragItemViewModel;
        _lastTaskMenuItem = currentItem;
        menu.DataContext = currentItem;
        ApplyTaskMenuEnabledStates(menu, currentItem);
    }

    private void TaskItem_OnPointerPressed(object? sender, PointerPressedEventArgs e)
    {
        if (sender is not Control control)
            return;

        var point = e.GetCurrentPoint(control);
        if (!point.Properties.IsRightButtonPressed)
            return;

        _lastTaskMenuItem = control.DataContext as DragItemViewModel;
    }

    private static void ApplyTaskMenuEnabledStates(ContextMenu menu, DragItemViewModel? currentItem)
    {
        var isResourceOptionItem = currentItem?.IsResourceOptionItem == true;
        var canRunNow = !isResourceOptionItem && Instances.RootViewModel.Idle;
        var canEdit = !isResourceOptionItem;

        // 仅统计 MenuItem（不包含 Separator），顺序固定：
        // 0 单独运行, 1 运行当前及后续勾选, 2 复制, 3 粘贴, 4 备注, 5 删除
        var items = menu.Items?.OfType<MenuItem>().ToList();
        if (items is not { Count: >= 6 })
            return;

        items[0].IsEnabled = canRunNow;
        items[1].IsEnabled = canRunNow;
        items[2].IsEnabled = canEdit;
        items[3].IsEnabled = canEdit;
        items[4].IsEnabled = canEdit;
        items[5].IsEnabled = canEdit;
    }
}
