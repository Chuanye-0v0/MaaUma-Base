using Avalonia.Media;
using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.Helper.Converters;
using System;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region 开始任务

    public async Task RestartAdb()
    {
        await ProcessHelper.RestartAdbAsync(Config.AdbDevice.AdbPath);
    }

    public async Task ReconnectByAdb()
    {
        await ProcessHelper.ReconnectByAdbAsync(Config.AdbDevice.AdbPath, Config.AdbDevice.AdbSerial);
    }

    public async Task HardRestartAdb()
    {
        ProcessHelper.HardRestartAdb(Config.AdbDevice.AdbPath);
    }

    public async Task TestConnecting()
    {
        // The startup connection test is queued with Start(onlyStart: true).
        // It must observe the same Stop as a regular queued connection.
        var token = IsTaskRunActive ? CancellationTokenSource?.Token ?? default : default;
        await _connectionGate.WaitAsync(token);
        Interlocked.Exchange(ref _isConnecting, 1);
        try
        {
            if (ViewModel?.CurrentController == MaaControllerTypes.Adb && !PlatformControllerFactory.CanInitializeWithoutDevice
                && string.IsNullOrWhiteSpace(Config.AdbDevice.AdbSerial))
            {
                ViewModel.SetConnected(false);
                LoggerHelper.Info("尚未选定 ADB 设备，跳过本次连接检测。");
                return;
            }
            await GetTaskerAsync(token);
            token.ThrowIfCancellationRequested();
            var task = MaaTasker?.Controller?.LinkStart();
            task?.Wait();
            ViewModel?.SetConnected(task?.Status == MaaJobStatus.Succeeded);
        }
        finally
        {
            Interlocked.Exchange(ref _isConnecting, 0);
            _connectionGate.Release();
        }
    }


    public async Task ReconnectAsync(CancellationToken token = default, bool showMessage = true)
    {
        await HandleDeviceConnectionAsync(token, showMessage);
    }

    private void InitializeConnectionTasksAsync(CancellationToken token)
    {
        TaskQueue.Enqueue(CreateMFATask(LangKeys.Prescript.ToLocalization(), async () =>
        {
            _dailyAttempt?.At("startup_script_failed");
            await TaskManager.RunTaskAsync(async () => await RunScript(), token: token, name: "启动附加开始脚本");
        }));

        TaskQueue.Enqueue(CreateMFATask(LangKeys.Connection.ToLocalization(), async () =>
        {
            _dailyAttempt?.At("device_connect_failed");
            await HandleDeviceConnectionAsync(token);
        }));

        TaskQueue.Enqueue(CreateMFATask(LangKeys.PerformanceBenchmark.ToLocalization(), async () =>
        {
            _dailyAttempt?.At("capture_test_failed");
            await MeasureScreencapPerformanceAsync(token);
        }));
    }

    public async Task MeasureScreencapPerformanceAsync(CancellationToken token)
    {
        await TaskManager.RunTaskAsync(async () =>
        {
            token.ThrowIfCancellationRequested();
            await MeasureExecutionTimeAsync(async () =>
            {
                token.ThrowIfCancellationRequested();
                MaaTasker?.Controller.Screencap().Wait();
            });
        }, token: token, name: "截图测试");
    }

    async private Task HandleDeviceConnectionAsync(CancellationToken token, bool showMessage = true)
    {
        await _connectionGate.WaitAsync(token);
        Interlocked.Exchange(ref _isConnecting, 1);

        var previousSuppressConnectionAttemptErrorToast = _suppressConnectionAttemptErrorToast;
        _suppressConnectionAttemptErrorToast = true;

        try
        {
            if (ViewModel?.IsConnected == true && MaaTasker?.Controller?.IsConnected == true)
            {
                return;
            }

            if (ViewModel?.IsConnected == true && MaaTasker?.Controller?.IsConnected != true)
            {
                LoggerHelper.Warning("检测到 UI 连接状态与底层控制器状态不一致，准备重新建立连接。");
                ViewModel.SetConnected(false);
            }

            var controllerType = ViewModel?.CurrentController ?? MaaControllerTypes.Adb;
            // Android interfaces commonly declare an ADB controller for compatibility,
            // but the registered platform factory owns the complete connection lifecycle.
            var isPlatformController = PlatformControllerFactory.CanInitializeWithoutDevice;
            var isAdb = controllerType == MaaControllerTypes.Adb && !isPlatformController;
            var isPlayCover = controllerType == MaaControllerTypes.PlayCover;
            var strictRecoveryTarget = isAdb && ShouldStrictMatchSavedAdbTarget();
            ViewModel?.SetAdbRecoverySelectionLock(strictRecoveryTarget);
            var targetKey = controllerType switch
            {
                MaaControllerTypes.Adb when !isPlatformController => LangKeys.Emulator,
                MaaControllerTypes.Win32 => LangKeys.Window,
                MaaControllerTypes.PlayCover => LangKeys.TabPlayCover,
                _ => LangKeys.Window
            };
            var beforeTask = InstanceConfiguration.GetValue(ConfigurationKeys.BeforeTask, "None");
            var delayFingerprintMatching = beforeTask.Contains("StartupSoftware", StringComparison.OrdinalIgnoreCase);

            if (showMessage)
                AddLogByKey(LangKeys.ConnectingTo, (IBrush?)null, true, true, targetKey);
            else
                ToastHelper.Info(LangKeys.Tip.ToLocalization(), LangKeys.ConnectingTo.ToLocalizationFormatted(true, targetKey));

            if (isAdb)
            {
                await EnsureAdbTargetReadyAsync(token, showMessage, delayFingerprintMatching);
            }

            if (!isPlatformController && !isPlayCover && ViewModel?.CurrentDevice == null && InstanceConfiguration.GetValue(ConfigurationKeys.AutoDetectOnConnectionFailed, true) && !delayFingerprintMatching)
                ViewModel?.TryReadAdbDeviceFromConfig(false, true, true, false, strictRecoveryTarget);

            var tuple = await TryConnectAsync(token);
            var connected = tuple.Item1;
            var shouldRetry = tuple.Item3;

            if (!connected && isAdb && !tuple.Item2 && shouldRetry)
            {
                connected = await HandleAdbConnectionAsync(token, showMessage);
            }
            else if (!connected && controllerType == MaaControllerTypes.Win32 && !tuple.Item2 && shouldRetry)
            {
                await RetryConnectionAsync(CancellationToken.None, showMessage, StartSoftware, LangKeys.TryToStartGame,
                    InstanceConfiguration.GetValue(ConfigurationKeys.RetryOnDisconnectedWin32, false),
                    () =>
                    {
                        if (InstanceConfiguration.GetValue(ConfigurationKeys.AutoDetectOnConnectionFailed, true))
                            ViewModel?.TryReadAdbDeviceFromConfig(false, true, true, false);
                    });
            }

            if (!connected)
            {
                _suppressConnectionAttemptErrorToast = previousSuppressConnectionAttemptErrorToast;
                // Exhausted connection retries may call Stop(STOPPED) before
                // the MFATask result is delivered. Save the cause first.
                if (!token.IsCancellationRequested) RecordDailyFailure();
                if (!tuple.Item2 && shouldRetry)
                    HandleConnectionFailureAsync(controllerType, token);
                var connectionException = new InvalidOperationException(ConnectionFailedAfterAllRetriesMessage);
                connectionException.Data["controller.type"] = controllerType.ToString();
                // Exhausted connection retries are a user/device state, not an application
                // exception. Keep the task failure detail without creating a Sentry issue.
                TelemetryService.RecordTaskFailure(InstanceId, "connection_failed", "connection", "retries_exhausted");
                throw connectionException;
            }

            if (isAdb)
            {
                ViewModel?.SetAdbRecoverySelectionLock(false);
                ViewModel?.SyncCurrentAdbSelectionToActiveConfig();
            }

            ViewModel?.SetConnected(true);
        }
        finally
        {
            ViewModel?.SetAdbRecoverySelectionLock(false);
            _suppressConnectionAttemptErrorToast = previousSuppressConnectionAttemptErrorToast;
            Interlocked.Exchange(ref _isConnecting, 0);
            _connectionGate.Release();
        }
    }

    private async Task EnsureAdbTargetReadyAsync(CancellationToken token, bool showMessage, bool delayFingerprintMatching)
    {
        if (ViewModel == null)
            return;

        var strictRecoveryTarget = ShouldStrictMatchSavedAdbTarget();

        if (InstanceConfiguration.GetValue(ConfigurationKeys.AutoDetectOnConnectionFailed, true) && !delayFingerprintMatching)
        {
            ViewModel.TryReadAdbDeviceFromConfig(false, true, true, false, strictRecoveryTarget);
            if (!string.IsNullOrWhiteSpace(Config.AdbDevice.AdbSerial))
                return;
        }

        var hasValidAdbSerial = !string.IsNullOrWhiteSpace(Config.AdbDevice.AdbSerial);
        if (hasValidAdbSerial)
            return;

        if (InstanceConfiguration.GetValue(ConfigurationKeys.AutoDetectOnConnectionFailed, true) && !delayFingerprintMatching)
        {
            ViewModel.TryReadAdbDeviceFromConfig(false, true, true, false, strictRecoveryTarget);
            hasValidAdbSerial = !string.IsNullOrWhiteSpace(Config.AdbDevice.AdbSerial);
            if (hasValidAdbSerial)
                return;
        }

        if (!InstanceConfiguration.GetValue(ConfigurationKeys.RetryOnDisconnected, false))
            return;

        if (!CanStartSoftware(out var reason))
        {
            LoggerHelper.Warning($"连接前跳过自动启动模拟器：{reason}");
            return;
        }

        LoggerHelper.Info("ADB 连接目标为空，首次连接前尝试先启动模拟器。");
        await RetryConnectionAsync(token, showMessage, StartSoftware, LangKeys.TryToStartEmulator, true, () =>
        {
            if (InstanceConfiguration.GetValue(ConfigurationKeys.AutoDetectOnConnectionFailed, true))
                ViewModel.TryReadAdbDeviceFromConfig(false, true, true, false, true);
        });
    }

    async private Task<bool> HandleAdbConnectionAsync(CancellationToken token, bool showMessage = true)
    {
        bool connected = false;
        var strictRecoveryTarget = ShouldStrictMatchSavedAdbTarget();
        var retrySteps = new List<Func<CancellationToken, Task<bool>>>
        {
            async t =>
            {
                if (!InstanceConfiguration.GetValue(ConfigurationKeys.RetryOnDisconnected, false))
                    return false;

                if (!CanStartSoftware(out var reason))
                {
                    LoggerHelper.Warning($"ADB 连接失败后跳过自动启动模拟器：{reason}");
                    return false;
                }

                LoggerHelper.Warning("ADB 连接失败，正在尝试启动模拟器并刷新设备目标。");
                return await RetryConnectionAsync(t, showMessage, StartSoftware, LangKeys.TryToStartEmulator, true,
                    () => ViewModel?.TryReadAdbDeviceFromConfig(false, true,
                        InstanceConfiguration.GetValue(ConfigurationKeys.AutoDetectOnConnectionFailed, true), false, strictRecoveryTarget));
            },
            async t => await RetryConnectionAsync(t, showMessage, ReconnectByAdb, LangKeys.TryToReconnect),
            async t => await RetryConnectionAsync(t, showMessage, RestartAdb, LangKeys.RestartAdb, InstanceConfiguration.GetValue(ConfigurationKeys.AllowAdbRestart, true)),
            async t => await RetryConnectionAsync(t, showMessage, HardRestartAdb, LangKeys.HardRestartAdb, InstanceConfiguration.GetValue(ConfigurationKeys.AllowAdbHardRestart, true))
        };

        foreach (var step in retrySteps)
        {
            if (token.IsCancellationRequested) break;
            connected = await step(token);
            if (connected) break;
        }

        return connected;
    }

    private bool ShouldStrictMatchSavedAdbTarget()
    {
        return (ViewModel?.CurrentController ?? MaaControllerTypes.Adb) == MaaControllerTypes.Adb
            && InstanceConfiguration.GetValue(ConfigurationKeys.RememberAdb, true)
            && InstanceConfiguration.TryGetValue(ConfigurationKeys.AdbDevice, out AdbDeviceInfo _,
                new UniversalEnumConverter<AdbInputMethods>(), new UniversalEnumConverter<AdbScreencapMethods>())
            && InstanceConfiguration.GetValue(ConfigurationKeys.RetryOnDisconnected, false)
            && CanStartSoftware(out _);
    }

    async private Task<bool> RetryConnectionAsync(CancellationToken token, bool showMessage, Func<Task> action, string logKey, bool enable = true, Action? other = null)
    {
        if (!enable) return false;
        token.ThrowIfCancellationRequested();
        if (showMessage)
            AddLog(LangKeys.ConnectFailed.ToLocalization() + "\n" + logKey.ToLocalization(), (IBrush?)null);
        else
            ToastHelper.Info(LangKeys.ConnectFailed.ToLocalization(), logKey.ToLocalization());
        await action();
        if (token.IsCancellationRequested)
        {
            Stop(MFATask.MFATaskStatus.STOPPED);
            return false;
        }
        other?.Invoke();
        var tuple = await TryConnectAsync(token);
        // 如果不应该重试（Agent启动失败或资源加载失败），直接返回 false
        if (!tuple.Item3)
        {
            return false;
        }
        return tuple.Item1;
    }

    async private Task<(bool, bool, bool)> TryConnectAsync(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var tuple = await GetTaskerAndBoolAsync(token);
        return (tuple.Item1 is { IsInitialized: true }, tuple.Item2, tuple.Item3);
    }

    private void HandleConnectionFailureAsync(MaaControllerTypes controllerType, CancellationToken token)
    {
        // 如果 token 已取消，不需要再调用 Stop，因为已经在其他地方处理了
        if (token.IsCancellationRequested)
        {
            LoggerHelper.Info("处理连接失败时发现令牌已取消，跳过 Stop 调用。");
            return;
        }
        AddLogByKey(LangKeys.ConnectFailed, (IBrush?)null);
        ViewModel?.SetConnected(false);
        var targetKey = controllerType switch
        {
            MaaControllerTypes.Adb => LangKeys.Emulator,
            MaaControllerTypes.Win32 => LangKeys.Window,
            MaaControllerTypes.PlayCover => LangKeys.TabPlayCover,
            _ => LangKeys.Window
        };
        ToastHelper.Warn(LangKeys.Warning_CannotConnect.ToLocalizationFormatted(true, targetKey));
        Stop(MFATask.MFATaskStatus.STOPPED);
    }

    #endregion
}
