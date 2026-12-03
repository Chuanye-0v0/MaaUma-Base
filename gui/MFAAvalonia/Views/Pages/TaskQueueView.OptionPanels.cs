using Avalonia.Controls;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Pages;
using System.Collections.Concurrent;
using System.Linq;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView
{
    private readonly ConcurrentDictionary<string, Control> CommonPanelCache = new();
    private readonly ConcurrentDictionary<string, Control> AdvancedPanelCache = new();
    private readonly ConcurrentDictionary<string, string> IntroductionsCache = new();
    private readonly ConcurrentDictionary<string, bool> ShowCache = new();

    public void ResetOptionPanels()
    {
        CommonPanelCache.Clear();
        AdvancedPanelCache.Clear();
        IntroductionsCache.Clear();
        ShowCache.Clear();
        CommonOptionSettings?.Children.Clear();
        AdvancedOptionSettings?.Children.Clear();
        Introduction.Markdown = "";
        SetHiddenMode();
    }

    private void SetMarkDown(string markDown)
    {
        Introduction.Markdown = markDown;
    }

    /// <summary>
    /// 设置仅显示 SettingCard 的模式（折叠 IntroductionCard）
    /// </summary>
    private void SetSettingOnlyMode()
    {
        IntroductionCard.IsVisible = true;
        if (TaskQueueDashboardGrid?.HasSavedLayout() == true)
        {
            return;
        }
        TaskListCard.GridRowSpan = 8;
        TaskListCard.ExpandedRowSpan = 8;
    }

    /// <summary>
    /// 设置正常模式（SettingCard 和 IntroductionCard 都显示）
    /// </summary>
    private void SetNormalMode()
    {
        IntroductionCard.IsVisible = true;
        if (TaskQueueDashboardGrid?.HasSavedLayout() == true)
        {
            return;
        }
        TaskListCard.GridRowSpan = 8;
        TaskListCard.ExpandedRowSpan = 8;
    }

    /// <summary>
    /// 设置隐藏模式（IntroductionCard 折叠）
    /// </summary>
    private void SetHiddenMode()
    {
        IntroductionCard.IsVisible = true;
    }


    public void SetOption(DragItemViewModel dragItem, bool value, bool init = false)
    {
        if (DataContext is not TaskQueueViewModel vm) return;

        if (!init)
            vm.IsCommon = true;

        // 竖屏模式下，打开 Popup 而不是在左侧面板显示
        if (vm.IsCompactMode && value && !init)
        {
            // 先生成设置面板内容到 Popup 中
            SetOptionToPopup(dragItem);
            vm.OpenSettingsPopup();
            return;
        }
        // 资源设置项使用特殊的缓存键
        var cacheKey = dragItem.IsResourceOptionItem
            ? $"ResourceOption_{dragItem.ResourceItem?.Name}_{dragItem.ResourceItem?.GetHashCode()}"
            : $"{dragItem.Name}_{dragItem.InterfaceItem?.Entry}_{dragItem.InterfaceItem?.GetHashCode()}";

        if (!value)
        {
            HideCurrentPanel(cacheKey);
            return;
        }

        HideAllPanels();
        InvalidatePanelCache(cacheKey);
        var juggle = dragItem.InterfaceItem is { Advanced: { Count: > 0 }, Option: { Count: > 0 } };
        vm.ShowSettings = juggle;
        // 处理资源设置项的选项
        if (dragItem.IsResourceOptionItem)
        {
            var hasOptions = dragItem.ResourceItem?.SelectOptions != null && dragItem.ResourceItem.SelectOptions.Count > 0;
            if (hasOptions)
            {
                var newPanel = CommonPanelCache.GetOrAdd(cacheKey, key =>
                {
                    var p = new StackPanel();
                    new TaskOptionGenerator(vm, SaveConfiguration).GenerateResourceOptionPanelContent(p, dragItem);
                    // GenerateResourceOptionPanelContent(p, dragItem);
                    CommonOptionSettings.Children.Add(p);
                    return p;
                });
                newPanel.IsVisible = true;
            }
        }
        else
        {

            if (juggle)
            {
                var newPanel = CommonPanelCache.GetOrAdd(cacheKey, key =>
                {
                    var p = new StackPanel();
                    new TaskOptionGenerator(vm, SaveConfiguration).GeneratePanelContent(p, dragItem);
                    // GeneratePanelContent(p, dragItem);
                    CommonOptionSettings.Children.Add(p);
                    return p;
                });
                newPanel.IsVisible = true;
            }
            else
            {
                if (!init)
                {
                    var commonPanel = CommonPanelCache.GetOrAdd(cacheKey, key =>
                    {
                        var p = new StackPanel();
                        new TaskOptionGenerator(vm, SaveConfiguration).GenerateCommonPanelContent(p, dragItem);
                        // GenerateCommonPanelContent(p, dragItem);
                        CommonOptionSettings.Children.Add(p);
                        return p;
                    });
                    commonPanel.IsVisible = true;
                }
                var advancedPanel = AdvancedPanelCache.GetOrAdd(cacheKey, key =>
                {
                    var p = new StackPanel();
                    new TaskOptionGenerator(vm, SaveConfiguration).GenerateAdvancedPanelContent(p, dragItem);
                    // GenerateAdvancedPanelContent(p, dragItem);
                    AdvancedOptionSettings.Children.Add(p);
                    return p;
                });
                if (!init)
                {
                    advancedPanel.IsVisible = true;
                }
            }
        }
        if (!init)
        {
            var newIntroduction = IntroductionsCache.GetOrAdd(cacheKey, key =>
            {
                // 资源设置项的描述
                if (dragItem.IsResourceOptionItem)
                {
                    return ConvertCustomMarkup(dragItem.ResourceItem?.Description ?? string.Empty);
                }
                // 优先使用 Description，没有则使用 Document
                var input = GetTooltipText(dragItem.InterfaceItem?.Description, dragItem.InterfaceItem?.Document);
                return ConvertCustomMarkup(input ?? string.Empty);
            });

            SetMarkDown(newIntroduction);

            // 检查是否有配置选项（面板是否有内容）
            var hasSettings = false;
            if (CommonPanelCache.TryGetValue(cacheKey, out var panel))
            {
                hasSettings = panel.IsVisible && ((Panel)panel).Children.Count > 0;
            }

            var hasIntroduction = !string.IsNullOrWhiteSpace(newIntroduction);
            // if (!Instances.TaskQueueViewModel.IsLeftPanelCollapsed && !hasSettings)
            //     Instances.TaskQueueViewModel.ToggleLeftPanel();
            // 根据介绍内容决定布局模式
            if (!hasIntroduction)
            {
                // 没有介绍但有任务
                SetSettingOnlyMode();
            }
            else
            {
                // 有介绍且有任务
                SetNormalMode();
            }
            // else
            // {
            //     // 两者都有或都没有：正常显示
            //     SetNormalMode(hasIntroduction);
            // }
        }
    }


    /// <summary>
    /// 将设置选项内容添加到 Popup 中（竖屏模式使用）
    /// </summary>
    private void SetOptionToPopup(DragItemViewModel dragItem)
    {
        // // 清空 Popup 中的内容
        // PopupCommonOptionSettings.Children.Clear();
        // PopupAdvancedOptionSettings.Children.Clear();
        //
        // var cacheKey = dragItem.IsResourceOptionItem
        //     ? $"ResourceOption_{dragItem.ResourceItem?.Name}_{dragItem.ResourceItem?.GetHashCode()}"
        //     : $"{dragItem.Name}_{dragItem.InterfaceItem?.Entry}_{dragItem.InterfaceItem?.GetHashCode()}";
        //
        // var juggle = dragItem.InterfaceItem is { Advanced: { Count: > 0 }, Option: { Count: > 0 } };
        // // Instances.TaskQueueViewModel.ShowSettings = juggle;
        //
        // // 处理资源设置项的选项
        // if (dragItem.IsResourceOptionItem)
        // {
        //     var hasOptions = dragItem.ResourceItem?.SelectOptions != null && dragItem.ResourceItem.SelectOptions.Count > 0;
        //     if (hasOptions)
        //     {
        //         GenerateResourceOptionPanelContent(PopupCommonOptionSettings, dragItem);
        //     }
        // }
        // else
        // {
        //     if (juggle)
        //     {
        //         GeneratePanelContent(PopupCommonOptionSettings, dragItem);
        //     }
        //     else
        //     {
        //         GenerateCommonPanelContent(PopupCommonOptionSettings, dragItem);
        //         GenerateAdvancedPanelContent(PopupAdvancedOptionSettings, dragItem);
        //     }
        // }
        //
        // var introduction = IntroductionsCache.GetOrAdd(cacheKey, key =>
        // {
        //     if (dragItem.IsResourceOptionItem)
        //     {
        //         return ConvertCustomMarkup(dragItem.ResourceItem?.Description ?? string.Empty);
        //     }
        //     var input = GetTooltipText(dragItem.InterfaceItem?.Description, dragItem.InterfaceItem?.Document);
        //     return ConvertCustomMarkup(input ?? string.Empty);
        // });

        // // Instances.TaskQueueViewModel.HasPopupIntroduction = !string.IsNullOrWhiteSpace(introduction);
        // // Instances.TaskQueueViewModel.PopupIntroductionContent = introduction;
        //
        // // 检查是否有设置选项
        // bool hasSettings = PopupCommonOptionSettings.Children.Count > 0
        //     || PopupAdvancedOptionSettings.Children.Count > 0;
        // // Instances.TaskQueueViewModel.HasPopupSettings = hasSettings;

    }


    private void GeneratePanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        if (DataContext is TaskQueueViewModel vm)
            new TaskOptionGenerator(vm, SaveConfiguration).GeneratePanelContent(panel, dragItem);
    }

    private void GenerateCommonPanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        if (DataContext is TaskQueueViewModel vm)
            new TaskOptionGenerator(vm, SaveConfiguration).GenerateCommonPanelContent(panel, dragItem);
    }

    private void GenerateAdvancedPanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        if (DataContext is TaskQueueViewModel vm)
            new TaskOptionGenerator(vm, SaveConfiguration).GenerateAdvancedPanelContent(panel, dragItem);
    }

    /// <summary>
    /// 为资源设置项生成选项面板内容
    /// </summary>
    private void GenerateResourceOptionPanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        if (DataContext is TaskQueueViewModel vm)
            new TaskOptionGenerator(vm, SaveConfiguration).GenerateResourceOptionPanelContent(panel, dragItem);
    }

    private void HideCurrentPanel(string key)
    {
        if (CommonPanelCache.TryGetValue(key, out var oldPanel))
        {
            oldPanel.IsVisible = false;
        }
        if (AdvancedPanelCache.TryGetValue(key, out var oldaPanel))
        {
            oldaPanel.IsVisible = false;
        }

        Introduction.Markdown = "";
        SetHiddenMode();
    }

    private void InvalidatePanelCache(string key)
    {
        if (CommonPanelCache.TryRemove(key, out var commonPanel))
        {
            CommonOptionSettings.Children.Remove(commonPanel);
        }

        if (AdvancedPanelCache.TryRemove(key, out var advancedPanel))
        {
            AdvancedOptionSettings.Children.Remove(advancedPanel);
        }

        IntroductionsCache.TryRemove(key, out _);
    }

    private void HideAllPanels()
    {
        foreach (var panel in CommonPanelCache.Values)
        {
            panel.IsVisible = false;
        }

        Introduction.Markdown = "";
        SetHiddenMode();
    }

    private void ClearOptionPanelCaches()
    {
        CommonPanelCache.Clear();
        AdvancedPanelCache.Clear();
        IntroductionsCache.Clear();
        CommonOptionSettings?.Children.Clear();
        AdvancedOptionSettings?.Children.Clear();
        Introduction.Markdown = "";
    }

    private void ReopenActiveTaskPanel()
    {
        if (DataContext is not TaskQueueViewModel vm)
        {
            return;
        }

        var currentItem = TaskListBox?.SelectedItem as DragItemViewModel
            ?? vm.TaskItemViewModels.FirstOrDefault(item => item.EnableSetting);
        if (currentItem == null)
        {
            return;
        }

        if (!currentItem.IsResourceOptionItem && !currentItem.IsTaskSupported)
        {
            return;
        }

        if (!currentItem.EnableSetting)
        {
            currentItem.EnableSetting = true;
            return;
        }

        SetOption(currentItem, true);
    }
}
