using CommunityToolkit.Mvvm.Input;
using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.ViewModels.UsersControls;
using SukiUI.Dialogs;
using System;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    [RelayCommand]
    private void CustomAdb()
    {
        using var _ = BeginUiLogScope("OpenAdbEditor");
        LoggerHelper.UserAction("打开 ADB 编辑器", DescribeCurrentSelection(),
            operation: "OpenAdbEditor", instanceId: Processor.InstanceId, instanceName: InstanceName);
        var deviceInfo = CurrentDevice as AdbDeviceInfo;

        Instances.DialogManager.CreateDialog().WithTitle(LangKeys.AdbEditor.ToLocalization()).WithViewModel(dialog => new AdbEditorDialogViewModel(deviceInfo, dialog)).Dismiss().ByClickingBackground().TryShow();
    }

    [RelayCommand]
    private void EditPlayCover()
    {
        using var _ = BeginUiLogScope("OpenPlayCoverEditor");
        LoggerHelper.UserAction("打开 PlayCover 编辑器", DescribeCurrentSelection(),
            operation: "OpenPlayCoverEditor", instanceId: Processor.InstanceId, instanceName: InstanceName);
        Instances.DialogManager.CreateDialog().WithTitle(LangKeys.PlayCoverEditor.ToLocalization())
            .WithViewModel(dialog => new PlayCoverEditorDialogViewModel(Processor.Config.PlayCover, dialog))
            .Dismiss().ByClickingBackground().TryShow();
    }

    private CancellationTokenSource? _refreshCancellationTokenSource;

    [RelayCommand]
    private async Task Reconnect()
    {
        using var _ = BeginUiLogScope("Reconnect");
        LoggerHelper.UserAction("重新连接", DescribeCurrentSelection(),
            operation: "Reconnect", instanceId: Processor.InstanceId, instanceName: InstanceName);
        if (CurrentResources.Count == 0 || string.IsNullOrWhiteSpace(CurrentResource)
            || CurrentResources.All(r => !string.Equals(r.Name?.Trim(), CurrentResource.Trim(), StringComparison.OrdinalIgnoreCase)))
        {
            ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), LangKeys.ResourceNotSelected.ToLocalization());
            LogStartBlocked("重新连接被拒绝：未选择有效资源");
            return;
        }

        if (await RefreshConnectionTargetIfNeededAsync())
        {
            LoggerHelper.Info("重新连接前发现连接目标为空，已先刷新设备列表。");
        }

        if (CurrentController != MaaControllerTypes.PlayCover && CurrentDevice == null)
        {
            ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), LangKeys.DeviceNotSelected.ToLocalization());
            LogStartBlocked("重新连接被拒绝：未选择连接目标");
            return;
        }

        if (CurrentController == MaaControllerTypes.Adb
            && CurrentDevice is AdbDeviceInfo adbInfo
            && string.IsNullOrWhiteSpace(adbInfo.AdbSerial))
        {
            ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), LangKeys.AdbAddressEmpty.ToLocalization());
            LogStartBlocked("重新连接被拒绝：ADB 序列号为空");
            return;
        }

        if (CurrentController == MaaControllerTypes.PlayCover
            && string.IsNullOrWhiteSpace(Processor.Config.PlayCover.PlayCoverAddress))
        {
            ToastHelper.Warn(LangKeys.CannotStart.ToLocalization(), LangKeys.PlayCoverAddressEmpty.ToLocalization());
            LogStartBlocked("重新连接被拒绝：PlayCover 地址为空");
            return;
        }

        try
        {
            using var tokenSource = new CancellationTokenSource();
            await Processor.ReconnectAsync(tokenSource.Token);
            await Processor.TestConnecting();
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"重新连接失败：原因={ex.Message}");
        }
    }

    private bool NeedsRefreshBeforeReconnect()
    {
        if (CurrentController == MaaControllerTypes.None)
            return true;

        return CurrentController switch
        {
            MaaControllerTypes.PlayCover => false,
            MaaControllerTypes.Adb => CurrentDevice is not AdbDeviceInfo adbInfo
                || string.IsNullOrWhiteSpace(adbInfo.AdbSerial),
            MaaControllerTypes.Win32 or MaaControllerTypes.Gamepad => CurrentDevice is not DesktopWindowInfo window
                || window.Handle == IntPtr.Zero,
            MaaControllerTypes.MacOS => CurrentDevice is not MacOSWindowInfo macOSWindow
                || macOSWindow.WindowId == 0,
            MaaControllerTypes.WlRoots => CurrentDevice is not WlRootsSocketInfo socket
                || string.IsNullOrWhiteSpace(socket.SocketPath),
            _ => CurrentDevice == null,
        };
    }

    private async Task<bool> RefreshConnectionTargetIfNeededAsync()
    {
        if (!NeedsRefreshBeforeReconnect())
            return false;

        if (CurrentController == MaaControllerTypes.PlayCover)
            return false;

        try
        {
            await Task.Run(() => AutoDetectDevice());
        }
        catch (OperationCanceledException)
        {
            throw;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"重新连接前刷新连接目标失败：{ex.Message}");
        }

        return true;
    }

    [RelayCommand]
    private void Refresh()
    {
        using var _ = BeginUiLogScope("RefreshDevices");
        LoggerHelper.UserAction("刷新连接目标", DescribeCurrentSelection(),
            operation: "RefreshDevices", instanceId: Processor.InstanceId, instanceName: InstanceName);
        if (Processor.IsConnecting)
        {
            ToastHelper.Info(LangKeys.Tip.ToLocalization(), LangKeys.ConnectingInProgress.ToLocalization());
            return;
        }

        if (CurrentController == MaaControllerTypes.PlayCover)
        {
            SetConnected(false);
            return;
        }

        _refreshCancellationTokenSource?.Cancel();
        _refreshCancellationTokenSource = new CancellationTokenSource();
        var controllerType = CurrentController;
        TaskManager.RunTask(() =>
            {
                AutoDetectDevice(_refreshCancellationTokenSource.Token);

                // 刷新后自动连接（仅按钮触发的刷新）
                if (CurrentDevice != null
                    && Instances.ConnectSettingsUserControlModel.AutoConnectAfterRefresh)
                {
                    try
                    {
                        _refreshCancellationTokenSource.Token.ThrowIfCancellationRequested();
                        Processor.TestConnecting().GetAwaiter().GetResult();
                    }
                    catch (OperationCanceledException) { throw; }
                    catch (Exception ex)
                    {
                        LoggerHelper.Warning($"刷新后自动连接失败：{ex.Message}");
                    }
                }
            }, _refreshCancellationTokenSource.Token, name: "刷新", handleError: (e) => HandleDetectionError(e, controllerType),
            catchException: true, shouldLog: true);
    }

    public void TryReadPlayCoverConfig()
    {
        if (Processor.InstanceConfiguration.TryGetValue(ConfigurationKeys.PlayCoverConfig, out PlayCoverCoreConfig savedConfig))
        {
            Processor.Config.PlayCover = savedConfig;
        }
    }
}
