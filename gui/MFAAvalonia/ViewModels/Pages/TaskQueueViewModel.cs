using Avalonia.Collections;
using Avalonia.Media.Imaging;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using MFAAvalonia.Helper.ValueType;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Linq;
using System.Threading;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel : ViewModelBase, IDisposable
{
    private readonly MaaProcessor _processorField;
    private int _isDisposed;

    [ObservableProperty] [NotifyPropertyChangedFor(nameof(Idle))]
    private bool _isRunning;

    [ObservableProperty] private bool _isCompactMode = false;

    // 竖屏模式下的设置弹窗状态
    [ObservableProperty] private bool _isSettingsPopupOpen = false;

    /// <summary>
    /// 控制器选项列表
    /// </summary>
    [ObservableProperty] private ObservableCollection<MaaInterface.MaaResourceController> _controllerOptions = [];

    /// <summary>
    /// 当前选中的控制器
    /// </summary>
    [ObservableProperty] private MaaInterface.MaaResourceController? _selectedController;

    [ObservableProperty] private string _introduction = string.Empty;

    [ObservableProperty] private bool _isCommon = true;
    [ObservableProperty] private bool _showSettings;
    [ObservableProperty] private bool _toggleEnable = true;

    [ObservableProperty] private ObservableCollection<DragItemViewModel> _taskItemViewModels = [];

    /// <summary>
    /// 当前 interface 中定义的预设列表（可观察，Interface 变更时通过 RefreshPresets 刷新）
    /// </summary>
    [ObservableProperty] private List<MaaInterface.MaaInterfacePreset>? _presets;

    /// <summary>
    /// 是否有可用的预设（可观察，Interface 变更时通过 RefreshPresets 刷新）
    /// </summary>
    [ObservableProperty] private bool _hasPresets;

    [ObservableProperty] private int _shouldShow = 0;
    [ObservableProperty] private ObservableCollection<object> _devices = [];
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CurrentDeviceTooltipText))]
    private object? _currentDevice;

    [ObservableProperty] private bool _isConnected;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(CurrentDevicePlaceholderText))]
    private MaaControllerTypes _currentController = MaaControllerTypes.Adb;

    [ObservableProperty] private ObservableCollection<MaaInterface.MaaInterfaceResource> _currentResources = [];

    /// <summary>
    /// Live View 是否启用
    /// </summary>
    [ObservableProperty] private bool _enableLiveView = true;

    /// <summary>
    /// Live View 刷新率（FPS），范围 1-60，默认 10
    /// </summary>
    [ObservableProperty] private double _liveViewRefreshRate = 30.0;

    [ObservableProperty] private Bitmap? _liveViewImage;
    [ObservableProperty] private bool _isLiveViewExpanded = true;

    [ObservableProperty] private double _liveViewFps;

    [ObservableProperty] private string _currentTaskName = "";

    [ObservableProperty] private string? _currentConfiguration = ConfigurationManager.GetCurrentConfiguration();

    public MaaProcessor Processor => _processorField;

    public TaskQueueViewModel() : this(MaaProcessorManager.Instance.Current.InstanceId)
    {
    }

    public TaskQueueViewModel(string instanceId)
    {
        _processorField = new MaaProcessor(instanceId);
        _currentController = _processorField.InstanceConfiguration.GetValue(ConfigurationKeys.CurrentController, MaaControllerTypes.Adb, MaaControllerTypes.None, new UniversalEnumConverter<MaaControllerTypes>());
        _savedControllerName = _processorField.InstanceConfiguration.GetValue(ConfigurationKeys.CurrentControllerName, string.Empty);
        // 初始化为当前控制器类型，避免首次 AutoDetectDevice 时用 interface.json 覆盖用户已保存的配置
        var hasSavedControllerSettings = new[]
        {
            ConfigurationKeys.AdbControlInputType,
            ConfigurationKeys.AdbControlScreenCapType,
            ConfigurationKeys.Win32ControlMouseType,
            ConfigurationKeys.Win32ControlKeyboardType,
            ConfigurationKeys.Win32ControlScreenCapType,
            ConfigurationKeys.MacOSControlInputType,
            ConfigurationKeys.MacOSControlScreenCapType,
            ConfigurationKeys.GamepadControlScreenCapType,
            ConfigurationKeys.GamepadType
        }.Any(_processorField.InstanceConfiguration.ContainsKey);
        // 已有用户配置时，启动阶段不使用 interface.json 覆盖；无配置时允许首次初始化。
        _lastAppliedControllerSettingsKey = hasSavedControllerSettings
            ? (_currentController, NormalizeControllerName(_savedControllerName))
            : null;
        // 提前从配置读取资源，避免 Initialize() 中 UpdateResourcesForController 以空字符串调用时
        // 走 else 分支将第一个资源写入配置，覆盖用户已保存的资源选择
        _currentResource = _processorField.InstanceConfiguration.GetValue(ConfigurationKeys.Resource, string.Empty);
        _enableLiveView = _processorField.InstanceConfiguration.GetValue(ConfigurationKeys.EnableLiveView, true);
        _liveViewRefreshRate = _processorField.InstanceConfiguration.GetValue(ConfigurationKeys.LiveViewRefreshRate, 30.0);

        // Initialize LiveView Timer
        _liveViewTimer = new System.Timers.Timer();
        _liveViewTimer.Elapsed += OnLiveViewTimerElapsed;
        UpdateLiveViewTimerInterval();
        _liveViewTimer.Start();

        _taskRunElapsedTimer = new DispatcherTimer
        {
            Interval = TimeSpan.FromMilliseconds(250)
        };
        _taskRunElapsedTimer.Tick += OnTaskRunElapsedTimerTick;

        IsRunning = _processorField.TaskQueue.Count > 0;
        _processorField.TaskQueue.CountChanged += OnTaskQueueCountChanged;
        LanguageHelper.LanguageChanged += OnLanguageChanged;

        // Re-initialize with the correct processor since base constructor might have used Current
        Initialize();
    }

    protected override void Initialize()
    {
        if (_processorField == null) return;
        try
        {
            _isSyncing = true;
            InitializeControllerOptions();
            UpdateResourcesForController(CurrentResource);
        }
        catch (Exception e)
        {
            LoggerHelper.Error($"同步控制器与资源状态失败：控制器={CurrentController}，资源={CurrentResource}，原因={e.Message}", e);
            _isSyncing = false;
        }
    }

    partial void OnIsCompactModeChanged(bool value)
    {
        if (!value && IsSettingsPopupOpen)
            IsSettingsPopupOpen = false;
    }

    [RelayCommand]
    private void CloseSettingsPopup()
    {
        IsSettingsPopupOpen = false;
    }
    /// <summary>
    /// 在竖屏模式下打开设置弹窗
    /// </summary>
    public void OpenSettingsPopup()
    {
        if (IsCompactMode)
        {
            IsSettingsPopupOpen = true;
        }
    }

    [RelayCommand]
    private void CloseE()
    {
        MaaProcessor.CloseSoftware();
    }

    /// <summary>
    /// 配置列表（直接引用 ConfigurationManager.Configs，与设置页面共享同一数据源）
    /// </summary>
    public IAvaloniaReadOnlyList<MFAConfiguration> ConfigurationList => ConfigurationManager.Configs;

    public event Action<DragItemViewModel, bool>? SetOptionRequested;

    public void RequestSetOption(DragItemViewModel item, bool value)
    {
        SetOptionRequested?.Invoke(item, value);
    }

    partial void OnCurrentConfigurationChanged(string? value)
    {
        if (!string.IsNullOrWhiteSpace(value)
            && !value.Equals(ConfigurationManager.GetCurrentConfiguration(), StringComparison.OrdinalIgnoreCase))
        {
            LoggerHelper.UserAction("切换配置", $"from={ConfigurationManager.GetCurrentConfiguration()} -> to={value}",
                operation: "SwitchConfiguration", instanceId: Processor.InstanceId, instanceName: InstanceName);
            ConfigurationManager.SwitchConfiguration(value);
        }

    }

    public void Dispose()
    {
        if (Interlocked.Exchange(ref _isDisposed, 1) != 0)
            return;

        _liveViewTimer.Stop();
        _liveViewTimer.Elapsed -= OnLiveViewTimerElapsed;
        _liveViewTimer.Dispose();

        _taskRunElapsedTimer.Stop();
        _taskRunElapsedTimer.Tick -= OnTaskRunElapsedTimerTick;

        _processorField.TaskQueue.CountChanged -= OnTaskQueueCountChanged;
        LanguageHelper.LanguageChanged -= OnLanguageChanged;

        _refreshCancellationTokenSource?.Cancel();
        _refreshCancellationTokenSource?.Dispose();
        _refreshCancellationTokenSource = null;

        LiveViewImage = null;
        DisposeLiveViewBitmaps();
        LiveViewRefreshRateChanged = null;
        SetOptionRequested = null;

        GC.SuppressFinalize(this);
    }
}
