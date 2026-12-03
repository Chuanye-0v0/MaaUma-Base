using Avalonia.Threading;
using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.UsersControls.Settings;
using System;
using System.Collections.ObjectModel;
using System.Linq;
using System.Threading.Tasks;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    /// <summary>
    /// 标记当前 CurrentDevice 变更是否为程序内部触发（刷新/配置加载等），
    /// 为 false 时表示用户通过 ComboBox 手动选择设备
    /// </summary>
    private bool _suppressAutoConnect = false;
    private bool _lockCurrentAdbSelectionDuringRecovery = false;
    private bool _suppressDeviceSelectionToast = false;

    partial void OnDevicesChanged(ObservableCollection<object> value)
    {
        if (CurrentController != MaaControllerTypes.Adb)
            return;

        if (string.IsNullOrWhiteSpace(Processor.Config.AdbDevice.AdbSerial))
            return;

        Dispatcher.UIThread.Post(() =>
        {
            SyncCurrentAdbSelectionToActiveConfig();
        }, DispatcherPriority.Background);
    }

    private static bool IsSelectableDevice(object? value) =>
        value is AdbDeviceInfo or DesktopWindowInfo or MacOSWindowInfo or WlRootsSocketInfo;

    private static EmptyDevicePlaceholder CreateEmptyDevicePlaceholder(MaaControllerTypes controllerType) =>
        controllerType == MaaControllerTypes.Adb
            ? new EmptyDevicePlaceholder(LangKeys.PleaseSelectEmulator.ToLocalization(), LangKeys.NoEmulatorFoundPlaceholder.ToLocalization())
            : new EmptyDevicePlaceholder(LangKeys.PleaseSelectWindow.ToLocalization(), LangKeys.NoWindowFoundPlaceholder.ToLocalization());

    private void ClearActiveAdbDeviceConfig()
    {
        Processor.Config.AdbDevice.Name = string.Empty;
        Processor.Config.AdbDevice.AdbPath = "adb";
        Processor.Config.AdbDevice.AdbSerial = string.Empty;
        Processor.Config.AdbDevice.Config = "{}";
        Processor.Config.AdbDevice.Info = null;
    }

    public void SetAdbRecoverySelectionLock(bool enabled)
    {
        _lockCurrentAdbSelectionDuringRecovery = enabled;
    }

    public void SyncCurrentAdbSelectionToActiveConfig()
    {
        if (CurrentController != MaaControllerTypes.Adb || string.IsNullOrWhiteSpace(Processor.Config.AdbDevice.AdbSerial))
            return;

        var matchedDevice = Devices.OfType<AdbDeviceInfo>().FirstOrDefault(device =>
            string.Equals(device.AdbPath, Processor.Config.AdbDevice.AdbPath, StringComparison.OrdinalIgnoreCase)
            && string.Equals(device.AdbSerial, Processor.Config.AdbDevice.AdbSerial, StringComparison.OrdinalIgnoreCase));

        if (matchedDevice == null)
        {
            var currentDevices = MaaProcessor.Toolkit.AdbDevice.Find();
            matchedDevice = currentDevices.FirstOrDefault(device =>
                string.Equals(device.AdbPath, Processor.Config.AdbDevice.AdbPath, StringComparison.OrdinalIgnoreCase)
                && string.Equals(device.AdbSerial, Processor.Config.AdbDevice.AdbSerial, StringComparison.OrdinalIgnoreCase));

            if (matchedDevice != null)
            {
                DispatcherHelper.RunOnMainThread(() =>
                {
                    _suppressAutoConnect = true;
                    try
                    {
                        Devices = new ObservableCollection<object>(currentDevices);
                    }
                    finally
                    {
                        _suppressAutoConnect = false;
                    }
                });
            }
        }

        if (matchedDevice == null)
            return;

        ApplyCurrentDeviceSelection(matchedDevice);
    }

    private void ApplyCurrentDeviceSelection(object matchedDevice)
    {
        DispatcherHelper.RunOnMainThread(() =>
        {
            _suppressAutoConnect = true;
            _suppressDeviceSelectionToast = true;
            try
            {
                Dispatcher.UIThread.Post(() =>
                {
                    _suppressAutoConnect = true;
                    _suppressDeviceSelectionToast = true;
                    try
                    {
                        CurrentDevice = matchedDevice;
                        OnPropertyChanged(nameof(CurrentDevice));
                        OnPropertyChanged(nameof(CurrentDeviceTooltipText));
                    }
                    finally
                    {
                        _suppressDeviceSelectionToast = false;
                        _suppressAutoConnect = false;
                    }
                }, DispatcherPriority.Background);
            }
            finally
            {
                _suppressDeviceSelectionToast = false;
                _suppressAutoConnect = false;
            }
        });
    }

    private void SetEmptyDeviceState(MaaControllerTypes? controllerType = null)
    {
        var resolvedControllerType = controllerType ?? CurrentController;
        if (resolvedControllerType == MaaControllerTypes.Adb)
        {
            ClearActiveAdbDeviceConfig();
        }

        var placeholder = CreateEmptyDevicePlaceholder(resolvedControllerType);
        Devices = [placeholder];
        CurrentDevice = null;
    }

    public void SetConnected(bool connected)
    {
        IsConnected = connected;
    }

    private DateTime? _lastExecutionTime;

    partial void OnShouldShowChanged(int value)
    {
        // DispatcherHelper.PostOnMainThread(() => Instances.TaskQueueView.UpdateConnectionLayout(true));
    }

    partial void OnCurrentDeviceChanged(object? value)
    {
        if (value is EmptyDevicePlaceholder)
        {
            _suppressAutoConnect = true;
            try
            {
                CurrentDevice = null;
            }
            finally
            {
                _suppressAutoConnect = false;
            }

            SetConnected(false);
            return;
        }

        LogUiStateChange("ChangeDevice", $"当前连接目标变更：{DescribeCurrentSelection()}");

        ChangedDevice(value);

        // 仅 ComboBox 手动选中设备时，根据"刷新后尝试连接"设置自动连接
        if (!_suppressAutoConnect
            && !_isSyncing
            && IsSelectableDevice(value)
            && Instances.IsResolved<ConnectSettingsUserControlModel>()
            && Instances.ConnectSettingsUserControlModel.AutoConnectAfterRefresh)
        {
            _ = TaskManager.RunTaskAsync(() =>
            {
                try
                {
                    Processor.TestConnecting().GetAwaiter().GetResult();
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"选中设备后自动连接失败：原因={ex.Message}");
                }
            }, name: "选中设备后自动连接", catchException: true, shouldLog: true);
        }
    }

    public void ChangedDevice(object? value)
    {
        if (_isSyncing) return;
        var igoreToast = _suppressDeviceSelectionToast;
        if (value != null)
        {
            var now = DateTime.Now;
            if (_lastExecutionTime == null)
            {
                _lastExecutionTime = now;
            }
            else
            {
                if (now - _lastExecutionTime < TimeSpan.FromSeconds(2))
                    igoreToast = true;
                else
                    _lastExecutionTime = now;
            }
        }
        if (value is EmptyDevicePlaceholder)
        {
            SetConnected(false);
        }
        else if (value is MacOSWindowInfo macOSWindow)
        {
            if (!igoreToast)
                ToastHelper.Info(LangKeys.WindowSelectionMessage.ToLocalizationFormatted(false, ""), macOSWindow.Name);
            var isSameWindow = Processor.Config.MacOSWindow.WindowId == macOSWindow.WindowId
                && macOSWindow.WindowId != 0;
            Processor.Config.MacOSWindow.Name = macOSWindow.Name;
            Processor.Config.MacOSWindow.WindowId = macOSWindow.WindowId;
            Processor.InstanceConfiguration.SetValue(ConfigurationKeys.DesktopWindowName, macOSWindow.Name);
            if (!Processor.IsConnecting && !isSameWindow)
                ResetTaskerInBackground();
        }
        else if (value is DesktopWindowInfo window)
        {
            if (!igoreToast) ToastHelper.Info(LangKeys.WindowSelectionMessage.ToLocalizationFormatted(false, ""), window.Name);
            var isSameWindow = Processor.Config.DesktopWindow.HWnd == window.Handle && window.Handle != IntPtr.Zero;
            Processor.Config.DesktopWindow.Name = window.Name;
            Processor.Config.DesktopWindow.HWnd = window.Handle;
            // 记录 ClassName 和 WindowName，下次启动时优先匹配
            Processor.InstanceConfiguration.SetValue(ConfigurationKeys.DesktopWindowClassName, window.ClassName);
            Processor.InstanceConfiguration.SetValue(ConfigurationKeys.DesktopWindowName, window.Name);
            // 正在连接或设备未变更时跳过 SetTasker，避免打断进行中的连接
            if (!Processor.IsConnecting && !isSameWindow)
                ResetTaskerInBackground();
        }
        else if (value is AdbDeviceInfo device)
        {
            if (!igoreToast) ToastHelper.Info(LangKeys.EmulatorSelectionMessage.ToLocalizationFormatted(false, ""), device.Name);
            // 不依赖 IsConnected（AutoDetectDevice 会提前调用 SetConnected(false)），直接比较设备信息
            var isSameDevice = !string.IsNullOrEmpty(Processor.Config.AdbDevice.AdbSerial)
                && Processor.Config.AdbDevice.AdbSerial == device.AdbSerial
                && Processor.Config.AdbDevice.AdbPath == device.AdbPath;
            Processor.Config.AdbDevice.Name = device.Name;
            Processor.Config.AdbDevice.AdbPath = device.AdbPath;
            Processor.Config.AdbDevice.AdbSerial = device.AdbSerial;
            Processor.Config.AdbDevice.Config = device.Config;
            Processor.Config.AdbDevice.Info = device;
            // 正在连接或设备未变更时跳过 SetTasker，避免打断进行中的连接
            if (!Processor.IsConnecting && !isSameDevice)
                ResetTaskerInBackground();
            Processor.InstanceConfiguration.SetValue(ConfigurationKeys.AdbDevice, device);
        }
        else if (value is WlRootsSocketInfo socket && CurrentController == MaaControllerTypes.WlRoots)
        {
            var isSameSocket = string.Equals(
                Processor.Config.WlRoots.SocketPath,
                socket.SocketPath,
                StringComparison.Ordinal);
            Processor.Config.WlRoots.SocketPath = socket.SocketPath;
            Processor.InstanceConfiguration.SetValue(ConfigurationKeys.WlRootsSocketPath, socket.SocketPath);
            if (!Processor.IsConnecting && !isSameSocket)
                ResetTaskerInBackground();
        }
    }

    private void ResetTaskerInBackground()
    {
        _ = Task.Run(() =>
        {
            try
            {
                Processor.SetTasker();
            }
            catch (Exception ex)
            {
                LoggerHelper.Error($"后台重建任务执行器失败：实例={Processor.InstanceId}，原因={ex.Message}", ex);
            }
        });
    }

    private void UpdateDeviceList(ObservableCollection<object> devices, int index)
    {
        // 使用同步方式更新设备列表，确保在 AutoDetectDevice 返回前设备已更新
        // 这对于 Win32 连接失败后重试时正确检测窗口至关重要
        //DispatcherHelper.RunOnMainThread 已经是同步的（使用 Dispatcher.UIThread.Invoke）
        DispatcherHelper.RunOnMainThread(() =>
        {
            _suppressAutoConnect = true;
            try
            {
                if (devices.Count == 0)
                {
                    SetEmptyDeviceState();
                }
                else
                {
                    Devices = devices;
                    if (CurrentController == MaaControllerTypes.Adb && _lockCurrentAdbSelectionDuringRecovery)
                    {
                        LoggerHelper.Info("恢复已保存模拟器期间仅刷新设备列表，保留当前选中目标不变。");
                    }
                    else
                    {
                        CurrentDevice = index >= 0 && index < devices.Count ? devices[index] : null;
                    }
                }
            }
            finally
            {
                _suppressAutoConnect = false;
            }
        });
    }
}
