using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using MFAAvalonia.ViewModels.UsersControls;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    internal static bool IsAdbExecutableAvailable(string? configuredAdbPath = null, string? pathEnvOverride = null, bool checkCommonDirs = true)
    {
        if (!string.IsNullOrWhiteSpace(configuredAdbPath)
            && !string.Equals(configuredAdbPath.Trim(), "adb", StringComparison.OrdinalIgnoreCase)
            && !string.Equals(configuredAdbPath.Trim(), "adb.exe", StringComparison.OrdinalIgnoreCase))
        {
            if (File.Exists(configuredAdbPath.Trim()))
                return true;
        }
        if (checkCommonDirs)
        {
            var baseDir = AppContext.BaseDirectory;
            string[] candidates =
            {
                Path.Combine(baseDir, "adb.exe"),
                Path.Combine(baseDir, "platform-tools", "adb.exe"),
                @"C:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
                @"C:\Program Files\Netease\MuMu Player 12\shell\adb.exe",
                @"D:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
                @"D:\Program Files\Netease\MuMu Player 12\shell\adb.exe",
                @"C:\Program Files\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe",
            };
            // File.Exists 对无效或不可访问的候选路径返回 false。
            foreach (var candidate in candidates)
            {
                if (File.Exists(candidate))
                    return true;
            }
        }
        var pathEnv = pathEnvOverride ?? Environment.GetEnvironmentVariable("PATH");
        if (!string.IsNullOrWhiteSpace(pathEnv))
        {
            var exeName = OperatingSystem.IsWindows() ? "adb.exe" : "adb";
            foreach (var segment in pathEnv.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
            {
                if (File.Exists(Path.Combine(segment, exeName)))
                    return true;
            }
        }
        return false;
    }

    private (ObservableCollection<object> devices, int index) DetectAdbDevices(bool strictLaunchTarget = false)
    {
        var sw = Stopwatch.StartNew();
        var devices = MaaProcessor.Toolkit.AdbDevice.Find();
        sw.Stop();
        LoggerHelper.Info($"ADB 设备枚举完成：数量={devices.Count}，耗时={sw.ElapsedMilliseconds}ms");
        if (devices.Count == 0 && !IsAdbExecutableAvailable(Processor.Config.AdbDevice.AdbPath))
        {
            LoggerHelper.Warning($"未找到可用的 ADB 程序（耗时={sw.ElapsedMilliseconds}ms，配置路径={Processor.Config.AdbDevice.AdbPath}）。");
            ShowMissingAdbWarning();
        }
        var index = CalculateAdbDeviceIndex(devices, strictLaunchTarget);
        return (new(devices), index);
    }

    private static void ShowMissingAdbWarning()
    {
        try
        {
            ToastHelper.Warn("未找到 ADB 程序", "未检测到 adb.exe，请确认已安装/启动模拟器或在设置中指定 ADB 路径。");
        }
        catch (Exception ex)
        {
            // 通知失败时仍需完成设备枚举。
            LoggerHelper.Warning($"无法显示 ADB 缺失提示：{ex.Message}");
        }
    }

    private int CalculateAdbDeviceIndex(IList<AdbDeviceInfo> devices, bool strictLaunchTarget = false)
    {
        var preferredDeviceIndex = FindPreferredAdbDeviceIndexByLaunchConfig(devices);
        if (preferredDeviceIndex >= 0)
        {
            return preferredDeviceIndex;
        }

        if (strictLaunchTarget && GetPreferredEmulatorIndexFromLaunchConfig() >= 0)
        {
            LoggerHelper.Info("启动阶段启用了严格多开匹配：当前未找到目标多开号设备，保持未选择状态。");
            return -1;
        }

        if (CurrentDevice is AdbDeviceInfo info)
        {
            LogUiStateChange("MatchAdbDevice", $"当前设备指纹：{DescribeAdbDeviceInfo(info)}");
            var matchedDevice = FindBestFingerprintMatchedAdbDevice(devices, info);
            if (matchedDevice != null)
            {
                return devices.IndexOf(matchedDevice);
            }
        }

        return devices.Count > 0 ? 0 : -1;
    }

    private int FindPreferredAdbDeviceIndexByLaunchConfig(IList<AdbDeviceInfo> devices)
    {
        var targetIndex = GetPreferredEmulatorIndexFromLaunchConfig();
        if (targetIndex < 0)
        {
            return -1;
        }

        for (var i = 0; i < devices.Count; i++)
        {
            if (TryGetIndexFromConfig(devices[i].Config, out var index) && index == targetIndex)
            {
                LoggerHelper.Info($"按启动参数优先匹配 ADB 设备成功：多开号={targetIndex}，设备={DescribeAdbDeviceInfo(devices[i])}");
                return i;
            }
        }

        LoggerHelper.Info($"启动参数已指定多开号={targetIndex}，但当前未找到相同多开号的 ADB 设备，将回退到上次连接设备匹配。");
        return -1;
    }

    private AdbDeviceInfo? FindBestFingerprintMatchedAdbDevice(IEnumerable<AdbDeviceInfo> devices, AdbDeviceInfo savedDevice)
    {
        var matchedDevices = devices
            .Where(device => device.MatchesFingerprint(savedDevice))
            .ToList();

        LoggerHelper.Info($"按指纹匹配到的设备数量：{matchedDevices.Count}");

        if (matchedDevices.Count == 0)
        {
            return null;
        }

        matchedDevices.Sort((a, b) =>
        {
            var aPrefix = a.AdbSerial.Split(':', 2)[0];
            var bPrefix = b.AdbSerial.Split(':', 2)[0];
            var prefixCompare = string.Compare(aPrefix, bPrefix, StringComparison.Ordinal);
            return prefixCompare != 0 ? prefixCompare : string.Compare(a.Name, b.Name, StringComparison.Ordinal);
        });

        return matchedDevices[0];
    }

    private int GetPreferredEmulatorIndexFromLaunchConfig()
    {
        var config = Processor.InstanceConfiguration.GetValue(ConfigurationKeys.EmulatorConfig, string.Empty);
        return ExtractNumberFromEmulatorConfig(config);
    }

    public static int ExtractNumberFromEmulatorConfig(string emulatorConfig)
    {
        return MultiInstanceEditorDialogViewModel.TryExtractIndexFromEmulatorConfig(emulatorConfig);
    }

    private bool TryGetIndexFromConfig(string configJson, out int index)
    {
        index = DeviceDisplayConverter.GetFirstEmulatorIndex(configJson);
        return index != -1;
    }

    private static bool TryExtractPortFromAdbSerial(string adbSerial, out int port)
    {
        port = -1;
        var parts = adbSerial.Split(':', 2); // 分割为IP和端口（最多分割1次）
        LoggerHelper.Info($"解析 ADB 序列号：raw={adbSerial}, segmentCount={parts.Length}");
        return parts.Length == 2 && int.TryParse(parts[1], out port);
    }

    public void TryReadAdbDeviceFromConfig(bool inTask = true, bool refresh = false, bool allowAutoDetect = true, bool showToast = true, bool strictLaunchTarget = false)
    {
        if (CurrentController == MaaControllerTypes.PlayCover)
        {
            SetConnected(false);
            return;
        }

        var rememberAdb = Processor.InstanceConfiguration.GetValue(ConfigurationKeys.RememberAdb, true);
        var hasSavedDevice = Processor.InstanceConfiguration.TryGetValue(ConfigurationKeys.AdbDevice, out AdbDeviceInfo savedDevice1,
            new UniversalEnumConverter<AdbInputMethods>(), new UniversalEnumConverter<AdbScreencapMethods>());
        var shouldKeepMatchingSavedDeviceStrictly = strictLaunchTarget
            && CurrentController == MaaControllerTypes.Adb
            && rememberAdb
            && Processor.Config.AdbDevice.AdbPath == "adb"
            && hasSavedDevice;

        if (!allowAutoDetect && !shouldKeepMatchingSavedDeviceStrictly)
        {
            if (CurrentController != MaaControllerTypes.Adb
                || !rememberAdb
                || !hasSavedDevice)
            {
                DispatcherHelper.RunOnMainThread(() =>
                {
                    _suppressAutoConnect = true;
                    try
                    {
                        SetEmptyDeviceState(MaaControllerTypes.Adb);
                    }
                    finally
                    {
                        _suppressAutoConnect = false;
                    }
                });
                return;
            }

            var savedDevice = savedDevice1;
            DispatcherHelper.RunOnMainThread(() =>
            {
                _suppressAutoConnect = true;
                try
                {
                    Devices = [savedDevice];
                    CurrentDevice = savedDevice;
                }
                finally
                {
                    _suppressAutoConnect = false;
                }
            });
            return;
        }

        if ((refresh && !shouldKeepMatchingSavedDeviceStrictly)
            || CurrentController != MaaControllerTypes.Adb
            || !rememberAdb
            || Processor.Config.AdbDevice.AdbPath != "adb"
            || !hasSavedDevice)
        {
            _refreshCancellationTokenSource?.Cancel();
            _refreshCancellationTokenSource = new CancellationTokenSource();
            if (inTask)
                TaskManager.RunTask(() => AutoDetectDevice(_refreshCancellationTokenSource.Token, showToast, strictLaunchTarget), name: "刷新设备");
            else
                AutoDetectDevice(_refreshCancellationTokenSource.Token, showToast, strictLaunchTarget);
            return;
        }
        // 检查是否启用指纹匹配功能
        var useFingerprintMatching = shouldKeepMatchingSavedDeviceStrictly
            || Processor.InstanceConfiguration.GetValue(ConfigurationKeys.UseFingerprintMatching, true);

        if (useFingerprintMatching)
        {
            // 使用指纹匹配设备，而不是直接使用保存的设备信息
            // 因为雷电模拟器等的AdbSerial每次启动都会变化
            LoggerHelper.Info(shouldKeepMatchingSavedDeviceStrictly
                ? "严格匹配模式已启用，持续按已保存设备指纹匹配 ADB 设备。"
                : "正在从配置中读取已保存的 ADB 设备，并启用指纹匹配。");
            LoggerHelper.Info($"已保存设备的指纹：{savedDevice1.GenerateDeviceFingerprint()}");

            // 搜索当前可用的设备
            var adbSw = Stopwatch.StartNew();
            var currentDevices = MaaProcessor.Toolkit.AdbDevice.Find();
            adbSw.Stop();
            LoggerHelper.Info($"指纹匹配ADB设备枚举完成：数量={currentDevices.Count}，耗时={adbSw.ElapsedMilliseconds}ms");
            if (currentDevices.Count == 0 && !IsAdbExecutableAvailable(Processor.Config.AdbDevice.AdbPath))
            {
                LoggerHelper.Warning($"指纹匹配时未找到可用的 ADB 程序（耗时={adbSw.ElapsedMilliseconds}ms，配置路径={Processor.Config.AdbDevice.AdbPath}）。");
                ShowMissingAdbWarning();
            }

            var preferredDeviceIndex = FindPreferredAdbDeviceIndexByLaunchConfig(currentDevices);
            if (preferredDeviceIndex >= 0)
            {
                var preferredDevice = currentDevices[preferredDeviceIndex];
                DispatcherHelper.RunOnMainThread(() =>
                {
                    _suppressAutoConnect = true;
                    try
                    {
                        SetAdbRecoverySelectionLock(false);
                        Devices = new ObservableCollection<object>(currentDevices);
                    }
                    finally
                    {
                        _suppressAutoConnect = false;
                    }
                });
                ApplyCurrentDeviceSelection(preferredDevice);
                return;
            }

            if (strictLaunchTarget && GetPreferredEmulatorIndexFromLaunchConfig() >= 0)
            {
                LoggerHelper.Info("启动阶段启用了严格多开匹配：目标多开号设备尚未出现，本次不回退到历史设备。");
                DispatcherHelper.RunOnMainThread(() =>
                {
                    _suppressAutoConnect = true;
                    try
                    {
                        ClearActiveAdbDeviceConfig();
                    }
                    finally
                    {
                        _suppressAutoConnect = false;
                    }
                });
                return;
            }

            // 尝试通过指纹匹配找到对应的设备（当任一方index为-1时不比较index）
            var matchedDevice = FindBestFingerprintMatchedAdbDevice(currentDevices, savedDevice1);

            if (matchedDevice != null)
            {
                LoggerHelper.Info($"已通过指纹匹配到设备：名称={matchedDevice.Name}，ADB 序列号={matchedDevice.AdbSerial}");
                // 使用新搜索到的设备信息（AdbSerial等可能已更新）
                DispatcherHelper.RunOnMainThread(() =>
                {
                    _suppressAutoConnect = true;
                    try
                    {
                        SetAdbRecoverySelectionLock(false);
                        Devices = new ObservableCollection<object>(currentDevices);
                    }
                    finally
                    {
                        _suppressAutoConnect = false;
                    }
                });
                ApplyCurrentDeviceSelection(matchedDevice);
            }
            else
            {
                if (shouldKeepMatchingSavedDeviceStrictly)
                {
                    LoggerHelper.Info("严格匹配模式下暂未匹配到已保存设备，保留等待并继续按指纹匹配。");
                    DispatcherHelper.RunOnMainThread(() =>
                    {
                        _suppressAutoConnect = true;
                        try
                        {
                            ClearActiveAdbDeviceConfig();
                        }
                        finally
                        {
                            _suppressAutoConnect = false;
                        }
                    });
                    return;
                }

                // 没有找到匹配的设备，执行自动检测
                LoggerHelper.Info("未通过指纹匹配到设备，开始自动检测。");
                _refreshCancellationTokenSource?.Cancel();
                _refreshCancellationTokenSource = new CancellationTokenSource();
                if (inTask)
                    TaskManager.RunTask(() => AutoDetectDevice(_refreshCancellationTokenSource.Token, true, strictLaunchTarget), name: "刷新设备");
                else
                    AutoDetectDevice(_refreshCancellationTokenSource.Token, true, strictLaunchTarget);
            }
        }
        else
        {
            // 不使用指纹匹配，直接使用保存的设备信息
            LoggerHelper.Info("正在从配置中读取已保存的 ADB 设备，当前未启用指纹匹配。");
            DispatcherHelper.RunOnMainThread(() =>
            {
                _suppressAutoConnect = true;
                try
                {
                    Devices = [savedDevice1];
                    CurrentDevice = savedDevice1;
                }
                finally
                {
                    _suppressAutoConnect = false;
                }
            });
        }
    }
}
