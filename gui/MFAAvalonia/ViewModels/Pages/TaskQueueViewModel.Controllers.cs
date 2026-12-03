using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.UsersControls.Settings;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Linq;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    private string? _savedControllerName;

    private bool _isSyncing = false;

    partial void OnSelectedControllerChanged(MaaInterface.MaaResourceController? value)
    {
        if (value == null) return;

        _savedControllerName = value.Name;
        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.CurrentControllerName, value.Name ?? string.Empty);

        if (value.ControllerType != CurrentController)
        {
            CurrentController = value.ControllerType;
        }
    }

    /// <summary>
    /// 获取当前控制器的名称
    /// </summary>
    public string? GetCurrentControllerName()
    {
        return SelectedController?.Name ?? _savedControllerName ?? TaskLoader.GetControllerName(CurrentController, MaaProcessor.Interface);
    }

    /// <summary>
    /// 初始化控制器列表
    /// 从MaaInterface.Controller加载，如果为空则使用默认的Adb和Win32
    /// </summary>
    public void InitializeControllerOptions()
    {
        try
        {
            ObservableCollection<MaaInterface.MaaResourceController> nextControllerOptions;
            var controllers = MaaProcessor.Interface?.Controller;
            if (controllers is { Count: > 0 })
            {
                var filteredControllers = controllers
                    .Where(IsControllerSupportedOnCurrentSystem)
                    .ToList();

                if (filteredControllers.Count > 0)
                {
                    // 从interface配置中加载控制器列表
                    foreach (var controller in filteredControllers)
                    {
                        controller.InitializeDisplayName();
                    }
                    nextControllerOptions = new ObservableCollection<MaaInterface.MaaResourceController>(filteredControllers);
                }
                else
                {
                    // 过滤后为空则使用默认控制器
                    var defaultControllers = CreateDefaultControllers();
                    nextControllerOptions = new ObservableCollection<MaaInterface.MaaResourceController>(defaultControllers);
                }
            }
            else
            {
                // 使用默认的Adb和Win32控制器
                var defaultControllers = CreateDefaultControllers();
                nextControllerOptions = new ObservableCollection<MaaInterface.MaaResourceController>(defaultControllers);
            }

            DispatcherHelper.RunOnMainThread(() =>
            {
                ControllerOptions = nextControllerOptions;

                var targetController = ResolveTargetController(CurrentController);
                SelectedController = targetController;
                _isSyncing = false;
            });
        }
        catch (Exception e)
        {
            LoggerHelper.Error($"初始化控制器选项失败：控制器={CurrentController}，原因={e.Message}", e);
            // 出错时使用默认控制器
            var defaultControllers = CreateDefaultControllers();
            DispatcherHelper.RunOnMainThread(() =>
            {
                ControllerOptions = new ObservableCollection<MaaInterface.MaaResourceController>(defaultControllers);
                SelectedController = ControllerOptions.FirstOrDefault();
                _isSyncing = false;
            });
        }
    }

    /// <summary>
    /// 判断控制器是否支持当前系统
    /// </summary>
    private static bool IsControllerSupportedOnCurrentSystem(MaaInterface.MaaResourceController controller)
    {
        var type = controller.Type ?? string.Empty;

        if (type.Contains("win32", StringComparison.OrdinalIgnoreCase))
            return OperatingSystem.IsWindows();

        if (type.Contains("gamepad", StringComparison.OrdinalIgnoreCase))
            return OperatingSystem.IsWindows();

        if (type.Contains("playcover", StringComparison.OrdinalIgnoreCase))
            return OperatingSystem.IsMacOS();

        if (type.Contains("macos", StringComparison.OrdinalIgnoreCase))
            return OperatingSystem.IsMacOS();

        if (type.Contains("wlroots", StringComparison.OrdinalIgnoreCase))
            return OperatingSystem.IsLinux();

        return true;
    }

    /// <summary>
    /// 创建默认的Adb和Win32控制器
    /// </summary>
    private List<MaaInterface.MaaResourceController> CreateDefaultControllers()
    {
        var adbController = new MaaInterface.MaaResourceController
        {
            Name = "Adb",
            Type = MaaControllerTypes.Adb.ToJsonKey()
        };
        adbController.InitializeDisplayName();
        List<MaaInterface.MaaResourceController> controllers = [adbController];
        if (OperatingSystem.IsWindows())
        {
            var win32Controller = new MaaInterface.MaaResourceController
            {
                Name = "Win32",
                Type = MaaControllerTypes.Win32.ToJsonKey()
            };
            win32Controller.InitializeDisplayName();
            controllers.Add(win32Controller);

            var gamePadController = new MaaInterface.MaaResourceController
            {
                Name = "Gamepad",
                Type = MaaControllerTypes.Gamepad.ToJsonKey()
            };
            gamePadController.InitializeDisplayName();
            controllers.Add(gamePadController);
        }
        if (OperatingSystem.IsMacOS())
        {
            var playCoverController = new MaaInterface.MaaResourceController
            {
                Name = "PlayCover",
                Type = MaaControllerTypes.PlayCover.ToJsonKey()
            };
            playCoverController.InitializeDisplayName();
            controllers.Add(playCoverController);

            var macOSController = new MaaInterface.MaaResourceController
            {
                Name = "MacOS",
                Type = MaaControllerTypes.MacOS.ToJsonKey()
            };
            macOSController.InitializeDisplayName();
            controllers.Add(macOSController);
        }
        if (OperatingSystem.IsLinux())
        {
            var wlRootsController = new MaaInterface.MaaResourceController
            {
                Name = "WlRoots",
                Type = MaaControllerTypes.WlRoots.ToJsonKey()
            };
            wlRootsController.InitializeDisplayName();
            controllers.Add(wlRootsController);
        }
        return controllers;
    }

    public string CurrentDevicePlaceholderText => CurrentController == MaaControllerTypes.Adb
        ? LangKeys.PleaseSelectEmulator.ToLocalization()
        : LangKeys.PleaseSelectWindow.ToLocalization();

    public string CurrentDeviceTooltipText
    {
        get
        {
            if (CurrentDevice != null)
            {
                return new DeviceDisplayConverter().Convert(CurrentDevice, typeof(string), null!, System.Globalization.CultureInfo.CurrentCulture)?.ToString() ?? string.Empty;
            }

            return CurrentController == MaaControllerTypes.Adb
                ? LangKeys.NoEmulatorFoundPlaceholder.ToLocalization()
                : LangKeys.NoWindowFoundPlaceholder.ToLocalization();
        }
    }

    private void OnLanguageChanged(object? sender, EventArgs e)
    {
        DispatcherHelper.RunOnMainThread(() =>
        {
            OnPropertyChanged(nameof(CurrentDevicePlaceholderText));
            OnPropertyChanged(nameof(CurrentDeviceTooltipText));

            if (Devices.Count == 1 && Devices[0] is EmptyDevicePlaceholder)
            {
                SetEmptyDeviceState(CurrentController);
            }
        });
    }

    partial void OnCurrentControllerChanged(MaaControllerTypes value)
    {
        if (_isSyncing) return;
        SyncSelectedControllerToCurrentController(value);
        _savedControllerName = SelectedController?.Name ?? _savedControllerName;
        using var _ = BeginUiLogScope("ChangeController");
        LoggerHelper.UserAction("切换控制器",
            $"controller={value}, resource={CurrentResource}",
            operation: "ChangeController",
            instanceId: Processor.InstanceId,
            instanceName: InstanceName);
        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.CurrentController, value.ToString());
        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.CurrentControllerName, _savedControllerName ?? string.Empty);
        if (Instances.IsResolved<ConnectSettingsUserControlModel>())
            Instances.ConnectSettingsUserControlModel.CurrentControllerType = value;
        UpdateResourcesForController(CurrentResource);
        if (value == MaaControllerTypes.PlayCover)
        {
            TryReadPlayCoverConfig();
        }

        // 切换控制器类型时，先取消正在进行的搜索并清空设备列表，
        // 防止旧控制器类型的设备在搜索期间仍然显示
        _refreshCancellationTokenSource?.Cancel();
        _suppressAutoConnect = true;
        try
        {
            SetEmptyDeviceState(value);
        }
        finally
        {
            _suppressAutoConnect = false;
        }
        SetConnected(false);

        if (!ConfigurationManager.IsSwitching)
        {
            Refresh();
        }
    }

    private void SyncSelectedControllerToCurrentController(MaaControllerTypes controllerType)
    {
        if (ControllerOptions.Count == 0) return;

        var targetController = ResolveTargetController(controllerType);
        if (ReferenceEquals(SelectedController, targetController)) return;

        _isSyncing = true;
        try
        {
            DispatcherHelper.RunOnMainThread(() => SelectedController = targetController);
        }
        finally
        {
            _isSyncing = false;
        }
    }

    private MaaInterface.MaaResourceController? ResolveTargetController(MaaControllerTypes controllerType)
    {
        if (!string.IsNullOrWhiteSpace(_savedControllerName))
        {
            var exactMatch = ControllerOptions.FirstOrDefault(c =>
                !string.IsNullOrWhiteSpace(c.Name)
                && c.Name.Equals(_savedControllerName, StringComparison.OrdinalIgnoreCase));
            if (exactMatch != null)
            {
                return exactMatch;
            }
        }

        return ControllerOptions.FirstOrDefault(c => c.ControllerType == controllerType)
            ?? ControllerOptions.FirstOrDefault();
    }
}
