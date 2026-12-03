using Avalonia.Controls;
using Avalonia.Interactivity;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Pages;
using System;
using System.ComponentModel;
using Avalonia.Threading;
using System.Collections.Specialized;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView : UserControl
{
    // 动画持续时间
    private static readonly TimeSpan AnimationDuration = TimeSpan.FromMilliseconds(250);

    private const double TopToolbarCompactWidthThreshold = 980;
    private bool _isTopToolbarCompact;

    public TaskQueueView()
    {
        InitializeComponent();
        Loaded += OnLoaded;
        Unloaded += OnUnloaded;
        DataContextChanged += OnDataContextChanged;
    }

    private void ConnectionStatusButton_OnClick(object? sender, RoutedEventArgs e)
    {
        NavigateToConnectSettings();
    }

    private void NavigateToConnectSettings()
    {
        MaaUmaSettingsNavigation.Open(this);
    }

    private void OnDataContextChanged(object? sender, EventArgs e)
    {
        UpdateViewModelSubscription(DataContext as TaskQueueViewModel);
        ApplyLiveViewCardState();
    }

    private TaskQueueViewModel? _subscribedViewModel;

    private void UpdateViewModelSubscription(TaskQueueViewModel? newVm)
    {
        if (_subscribedViewModel != null)
        {
            _subscribedViewModel.PropertyChanged -= OnTaskQueueViewModelPropertyChanged;
            _subscribedViewModel.SetOptionRequested -= OnSetOptionRequested;
            _subscribedViewModel.TaskItemViewModels.CollectionChanged -= OnTaskItemsCollectionChanged;
        }

        _subscribedViewModel = newVm;

        if (_subscribedViewModel != null)
        {
            _subscribedViewModel.PropertyChanged += OnTaskQueueViewModelPropertyChanged;
            _subscribedViewModel.SetOptionRequested += OnSetOptionRequested;
            _subscribedViewModel.TaskItemViewModels.CollectionChanged += OnTaskItemsCollectionChanged;
            Dispatcher.UIThread.Post(ClearUnsupportedSelection, DispatcherPriority.Background);
            Dispatcher.UIThread.Post(ApplyLiveViewCardState, DispatcherPriority.Background);
        }
    }

    private void OnTaskItemsCollectionChanged(object? sender, NotifyCollectionChangedEventArgs e)
    {
        Dispatcher.UIThread.Post(ClearUnsupportedSelection, DispatcherPriority.Background);
    }

// private void UpdateDeviceSelectorLayout()
// {
//     // 只有在三行布局模式（_currentLayoutMode == 2）时才使用垂直布局
//     // 其他情况都使用水平布局
//     int newMode = _currentLayoutMode == 2 ? 1 : 0;
//
//     if (newMode == _currentSelectorMode) return;
//     _currentSelectorMode = newMode;
//
//     DeviceSelectorPanel.ColumnDefinitions.Clear();
//     DeviceSelectorPanel.RowDefinitions.Clear();
//
//     switch (newMode)
//     {
//         case 0: // 水平布局：[Label][ComboBox────────]
//             DeviceSelectorPanel.ColumnDefinitions.Add(new ColumnDefinition(GridLength.Auto));
//             DeviceSelectorPanel.ColumnDefinitions.Add(new ColumnDefinition(1, GridUnitType.Star));
//
//             Grid.SetColumn(DeviceSelectorLabel, 0);
//             Grid.SetRow(DeviceSelectorLabel, 0);
//             Grid.SetColumn(DeviceComboBox, 1);
//             Grid.SetRow(DeviceComboBox, 0);
//
//             // 水平布局：恢复原始 margin（左侧无边距，右侧8px）
//             DeviceSelectorLabel.Margin = new Thickness(0, 2, 8, 0);
//             DeviceComboBox.HorizontalAlignment = HorizontalAlignment.Stretch;
//             break;
//
//         case 1: // 垂直布局：Label在上，ComboBox在下（仅在三行模式）
//             DeviceSelectorPanel.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
//             DeviceSelectorPanel.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
//             DeviceSelectorPanel.ColumnDefinitions.Add(new ColumnDefinition(1, GridUnitType.Star));
//
//             Grid.SetColumn(DeviceSelectorLabel, 0);
//             Grid.SetRow(DeviceSelectorLabel, 0);
//             Grid.SetColumn(DeviceComboBox, 0);
//             Grid.SetRow(DeviceComboBox, 1);
//
//             // 垂直布局：Label 左侧边距增加，与 ComboBox 对齐
//             DeviceSelectorLabel.Margin = new Thickness(5, 0, 0, 5);
//             DeviceComboBox.HorizontalAlignment = HorizontalAlignment.Stretch;
//             break;
//     }
// }

    private void OnTaskQueueViewModelPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(TaskQueueViewModel.EnableLiveView))
        {
            ApplyLiveViewCardState();
            return;
        }

        if (e.PropertyName == nameof(TaskQueueViewModel.CurrentController))
        {
            UpdateDeviceColumns();
            // 控制器类型变化时，清空选项面板缓存，确保重新生成时应用新的过滤条件
            ClearOptionPanelCaches();
            Dispatcher.UIThread.Post(ClearUnsupportedSelection, DispatcherPriority.Background);
            Dispatcher.UIThread.Post(ReopenActiveTaskPanel, DispatcherPriority.Background);
        }

        if (e.PropertyName == nameof(TaskQueueViewModel.CurrentResource))
        {
            // 资源变化时，清空选项面板缓存，确保重新生成时应用新的过滤条件
            ClearOptionPanelCaches();
            Dispatcher.UIThread.Post(ClearUnsupportedSelection, DispatcherPriority.Background);
            Dispatcher.UIThread.Post(ReopenActiveTaskPanel, DispatcherPriority.Background);
        }
    }

    /// <summary>
    /// 清空选项面板缓存，强制下次显示时重新生成（用于控制器/资源切换后刷新 option 列表和 introduction）
    /// </summary>

    private void OnLoaded(object? sender, RoutedEventArgs e)
    {
        TopToolbar.SizeChanged += OnTopToolbarSizeChanged;
        Dispatcher.UIThread.Post(() => UpdateTopToolbarLayout(true), DispatcherPriority.Render);
        Dispatcher.UIThread.Post(ClearUnsupportedSelection, DispatcherPriority.Background);

        LanguageHelper.LanguageChanged -= OnLanguageChanged;
        LanguageHelper.LanguageChanged += OnLanguageChanged;

        UpdateViewModelSubscription(DataContext as TaskQueueViewModel);
        ApplyLiveViewCardState();
    }

    private void ApplyLiveViewCardState()
    {
        if (DataContext is not TaskQueueViewModel vm || LiveViewCard == null)
        {
            return;
        }

        LiveViewCard.IsVisible = vm.EnableLiveView;
    }

    private void OnSetOptionRequested(DragItemViewModel item, bool value)
    {
        SetOption(item, value);
    }

// 在 UserControl 卸载时停止定时器
    private void OnUnloaded(object? sender, RoutedEventArgs e)
    {
        TopToolbar.SizeChanged -= OnTopToolbarSizeChanged;

        UpdateViewModelSubscription(null);
    }


    private void OnTopToolbarSizeChanged(object? sender, SizeChangedEventArgs e)
    {
        UpdateTopToolbarLayout();
    }

    private void UpdateTopToolbarLayout(bool force = false)
    {
        if (TopToolbarWide == null || TopToolbarCompact == null)
        {
            return;
        }

        var width = TopToolbar.Bounds.Width;
        if (width <= 0)
        {
            return;
        }

        var shouldCompact = width < TopToolbarCompactWidthThreshold;
        if (!force && shouldCompact == _isTopToolbarCompact)
        {
            return;
        }

        _isTopToolbarCompact = shouldCompact;
        TopToolbarWide.IsVisible = !shouldCompact;
        TopToolbarWide.IsHitTestVisible = !shouldCompact;
        TopToolbarCompact.IsVisible = shouldCompact;
        TopToolbarCompact.IsHitTestVisible = shouldCompact;

        UpdateDeviceColumns();
    }

    private void UpdateDeviceColumns()
    {
        var deviceVisible = DeviceSelectorPanel?.IsVisible == true || DeviceSelectorPanelCompact?.IsVisible == true;

        if (TopToolbarWide?.ColumnDefinitions.Count >= 6)
        {
            TopToolbarWide.ColumnDefinitions[3].Width = deviceVisible ? GridLength.Auto : new GridLength(0);
            TopToolbarWide.ColumnDefinitions[5].Width = deviceVisible ? new GridLength(1, GridUnitType.Star) : new GridLength(0);
            TopToolbarWide.ColumnDefinitions[4].Width = deviceVisible ? GridLength.Auto : new GridLength(1, GridUnitType.Star);
        }

        if (Spliter2 != null)
        {
            Spliter2.IsVisible = deviceVisible;
        }

        if (TopToolbarCompactRow2?.ColumnDefinitions.Count >= 3)
        {
            TopToolbarCompactRow2.ColumnDefinitions[1].Width = deviceVisible ? GridLength.Auto : new GridLength(0);
            TopToolbarCompactRow2.ColumnDefinitions[2].Width = deviceVisible ? new GridLength(1, GridUnitType.Star) : new GridLength(0);
            TopToolbarCompactRow2.ColumnDefinitions[0].Width = deviceVisible ? GridLength.Auto : new GridLength(1, GridUnitType.Star);
        }

        if (Spliter2Compact != null)
        {
            Spliter2Compact.IsVisible = deviceVisible;
        }
    }
    ~TaskQueueView()
    {
        LanguageHelper.LanguageChanged -= OnLanguageChanged;
    }
}
