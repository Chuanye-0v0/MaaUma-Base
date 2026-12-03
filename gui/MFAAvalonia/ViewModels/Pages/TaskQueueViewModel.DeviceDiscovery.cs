using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    public void AutoDetectDevice(CancellationToken token = default, bool showToast = true, bool strictLaunchTarget = false)
    {
        if (CurrentController == MaaControllerTypes.PlayCover)
        {
            DispatcherHelper.RunOnMainThread(() =>
            {
                _suppressAutoConnect = true;
                try
                {
                    Devices = [];
                    CurrentDevice = null;
                }
                finally
                {
                    _suppressAutoConnect = false;
                }
            });
            SetConnected(false);
            return;
        }

        var controllerType = CurrentController;
        var isAdb = controllerType == MaaControllerTypes.Adb;

        if (showToast)
            ToastHelper.Info(GetDetectionMessage(controllerType));
        SetConnected(false);
        token.ThrowIfCancellationRequested();
        var (devices, index) = isAdb
            ? DetectAdbDevices(strictLaunchTarget)
            : controllerType == MaaControllerTypes.MacOS
                ? DetectMacOsWindows(controllerType)
                : controllerType == MaaControllerTypes.WlRoots
                    ? DetectWlRootsSockets()
                : DetectDesktopWindows(controllerType);
        token.ThrowIfCancellationRequested();
        UpdateDeviceList(devices, index);
        token.ThrowIfCancellationRequested();
        HandleControllerSettings(controllerType);
        token.ThrowIfCancellationRequested();
        UpdateConnectionStatus(devices.Count > 0, controllerType, showToast);
    }

    private string GetDetectionMessage(MaaControllerTypes controllerType) =>
        controllerType == MaaControllerTypes.Adb
            ? "EmulatorDetectionStarted".ToLocalization()
            : "WindowDetectionStarted".ToLocalization();

    private (ObservableCollection<object> devices, int index) DetectDesktopWindows(MaaControllerTypes controllerType)
    {
        Thread.Sleep(500);
        var windows = MaaProcessor.Toolkit.Desktop.Window.Find().Where(win => !string.IsNullOrWhiteSpace(win.Name)).ToList();
        var (index, filtered) = CalculateWindowIndex(windows, controllerType);
        return (new(filtered), index);
    }

    private (ObservableCollection<object> devices, int index) DetectMacOsWindows(MaaControllerTypes controllerType)
    {
        Thread.Sleep(500);
        // Binding currently exposes macOS window discovery through the cross-platform Desktop.Window API.
        var windows = MaaProcessor.Toolkit.Desktop.Window.Find()
            .Where(window => window.Handle != IntPtr.Zero && !string.IsNullOrWhiteSpace(window.Name))
            .ToList();
        var (index, filtered) = CalculateWindowIndex(windows, controllerType);
        var macOSWindows = filtered
            .Select(window => new MacOSWindowInfo(checked((uint)(nuint)window.Handle), window.Name))
            .Cast<object>();
        return (new ObservableCollection<object>(macOSWindows), index);
    }

    private (ObservableCollection<object> devices, int index) DetectWlRootsSockets()
    {
        Thread.Sleep(500);
        var sockets = MaaProcessor.Toolkit.Desktop.Window.Find()
            .Select(window => window.Name?.Trim())
            .Where(socket => !string.IsNullOrWhiteSpace(socket))
            .Distinct(StringComparer.Ordinal)
            .Select(socket => new WlRootsSocketInfo(socket!))
            .Cast<object>()
            .ToList();
        var savedSocket = Processor.InstanceConfiguration.GetValue(
            ConfigurationKeys.WlRootsSocketPath,
            Processor.Config.WlRoots.SocketPath);
        var index = sockets.FindIndex(socket => socket is WlRootsSocketInfo info
            && string.Equals(info.SocketPath, savedSocket, StringComparison.Ordinal));
        return (new ObservableCollection<object>(sockets), index >= 0 ? index : 0);
    }

    private (int index, List<DesktopWindowInfo> afterFiltered) CalculateWindowIndex(List<DesktopWindowInfo> windows, MaaControllerTypes controllerType)
    {
        var controller = MaaProcessor.Interface?.Controller?
            .FirstOrDefault(c => c.Type?.Equals(controllerType.ToJsonKey(), StringComparison.OrdinalIgnoreCase) == true);

        if (controllerType == MaaControllerTypes.MacOS && controller?.MacOS == null
            || controllerType == MaaControllerTypes.Gamepad && controller?.Gamepad == null
            || controllerType == MaaControllerTypes.Win32 && controller?.Win32 == null)
        {
            var idx = MatchPreviousWindow(windows, controllerType);
            return (idx >= 0 ? idx : Math.Max(0, windows.FindIndex(win => !string.IsNullOrWhiteSpace(win.Name))), windows);
        }

        var filtered = windows.Where(win =>
            !string.IsNullOrWhiteSpace(win.Name)).ToList();

        filtered = controllerType switch
        {
            MaaControllerTypes.MacOS => ApplyRegexFilters(filtered, controller!.MacOS!),
            MaaControllerTypes.Gamepad => ApplyRegexFilters(filtered, controller!.Gamepad!),
            _ => ApplyRegexFilters(filtered, controller!.Win32!)
        };

        var matchedIdx = MatchPreviousWindow(filtered, controllerType);
        return (matchedIdx >= 0 ? matchedIdx : (filtered.Count > 0 ? 0 : 0), filtered.ToList());
    }

    /// <summary>
    /// 在窗口列表中匹配上次选中的窗口（优先 ClassName+Name 完全匹配，其次 ClassName 匹配）。
    /// 当 CurrentDevice 为 null（启动初始化时）会从保存的配置中读取上次选中的窗口信息进行匹配，
    /// 后续刷新时 CurrentDevice 已有值，不会走配置回退逻辑。
    /// </summary>
    private int MatchPreviousWindow(List<DesktopWindowInfo> windows, MaaControllerTypes controllerType)
    {
        if (windows.Count == 0)
            return -1;

        if (controllerType == MaaControllerTypes.MacOS)
        {
            if (CurrentDevice is MacOSWindowInfo currentMacOSWindow)
            {
                var currentMatch = windows.FindIndex(window =>
                    checked((uint)(nuint)window.Handle) == currentMacOSWindow.WindowId);
                if (currentMatch >= 0)
                    return currentMatch;
            }

            var savedTitle = Processor.InstanceConfiguration.GetValue(ConfigurationKeys.DesktopWindowName, string.Empty);
            return string.IsNullOrWhiteSpace(savedTitle)
                ? -1
                : windows.FindIndex(window => string.Equals(window.Name, savedTitle, StringComparison.Ordinal));
        }

        // 优先从内存中的当前设备匹配（用于同一会话内的刷新）
        if (CurrentDevice is DesktopWindowInfo prev)
        {
            var exactMatch = windows.FindIndex(w =>
                string.Equals(w.ClassName, prev.ClassName, StringComparison.Ordinal)
                && string.Equals(w.Name, prev.Name, StringComparison.Ordinal));
            if (exactMatch >= 0) return exactMatch;

            var classMatch = windows.FindIndex(w =>
                string.Equals(w.ClassName, prev.ClassName, StringComparison.Ordinal));
            if (classMatch >= 0) return classMatch;

            return -1;
        }

        // 从保存的配置中匹配（用于启动后初始化，CurrentDevice 尚为 null）
        var savedClassName = Processor.InstanceConfiguration.GetValue(ConfigurationKeys.DesktopWindowClassName, string.Empty);
        var savedWindowName = Processor.InstanceConfiguration.GetValue(ConfigurationKeys.DesktopWindowName, string.Empty);

        if (!string.IsNullOrEmpty(savedClassName))
        {
            var exactMatch = windows.FindIndex(w =>
                string.Equals(w.ClassName, savedClassName, StringComparison.Ordinal)
                && string.Equals(w.Name, savedWindowName, StringComparison.Ordinal));
            if (exactMatch >= 0) return exactMatch;

            var classMatch = windows.FindIndex(w =>
                string.Equals(w.ClassName, savedClassName, StringComparison.Ordinal));
            if (classMatch >= 0) return classMatch;
        }

        return -1;
    }

    private List<DesktopWindowInfo> ApplyRegexFilters(List<DesktopWindowInfo> windows, MaaInterface.MaaResourceControllerWin32 win32)
        => ApplyRegexFilters(windows, win32.ClassRegex, win32.WindowRegex);

    private List<DesktopWindowInfo> ApplyRegexFilters(List<DesktopWindowInfo> windows, MaaInterface.MaaResourceControllerMacOS macOS)
    {
        if (string.IsNullOrWhiteSpace(macOS.TitleRegex))
            return windows;

        var titleRegex = new Regex(macOS.TitleRegex);
        return windows.Where(window => titleRegex.IsMatch(window.Name)).ToList();
    }

    private List<DesktopWindowInfo> ApplyRegexFilters(List<DesktopWindowInfo> windows, MaaInterface.MaaResourceControllerGamepad gamepad)
        => ApplyRegexFilters(windows, gamepad.ClassRegex, gamepad.WindowRegex);

    private List<DesktopWindowInfo> ApplyRegexFilters(List<DesktopWindowInfo> windows, string? classRegex, string? windowRegex)
    {
        var filtered = windows;
        if (!string.IsNullOrWhiteSpace(windowRegex))
        {
            var regex = new Regex(windowRegex);
            filtered = filtered.Where(w => regex.IsMatch(w.Name)).ToList();
        }

        if (!string.IsNullOrWhiteSpace(classRegex))
        {
            var regex = new Regex(classRegex);
            filtered = filtered.Where(w => regex.IsMatch(w.ClassName)).ToList();
        }
        return filtered;
    }

    private void UpdateConnectionStatus(bool hasDevices, MaaControllerTypes controllerType, bool showToast = true)
    {
        if (!hasDevices && showToast)
        {
            var isAdb = controllerType == MaaControllerTypes.Adb;
            ToastHelper.Info((
                isAdb ? LangKeys.NoEmulatorFound : LangKeys.NoWindowFound).ToLocalization(), (
                isAdb ? LangKeys.NoEmulatorFoundDetail : "").ToLocalization());
        }
    }

    private void HandleDetectionError(Exception ex, MaaControllerTypes controllerType)
    {
        var targetKey = controllerType switch
        {
            MaaControllerTypes.Adb => LangKeys.Emulator,
            MaaControllerTypes.Win32 => LangKeys.Window,
            MaaControllerTypes.MacOS => LangKeys.Window,
            MaaControllerTypes.PlayCover => LangKeys.TabPlayCover,
            _ => LangKeys.Window
        };
        ToastHelper.Warn(string.Format(
            LangKeys.TaskStackError.ToLocalization(),
            targetKey.ToLocalization(),
            ex.Message));

        LoggerHelper.Error($"读取{targetKey.ToLocalization()}配置失败：{ex.Message}", ex);
    }
}
