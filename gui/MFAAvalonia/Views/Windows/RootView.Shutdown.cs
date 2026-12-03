using Avalonia;
using Avalonia.Controls;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using SukiUI.Controls;
using SukiUI.MessageBox;
using System;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Views.Windows;

public partial class RootView
{
    private bool _exitConfirmed;
    private bool _exitConfirmationInProgress;
    private int _beforeClosed;

#pragma warning disable CS4014 // 由于此调用不会等待，因此在此调用完成之前将会继续执行当前方法。请考虑将 "await" 运算符应用于调用结果。
    protected override void OnClosing(WindowClosingEventArgs e)
    {
        if (UmaCutPanel.PacerCenterLayout.TryDelayClose(this,Close))
        {
            e.Cancel=true;
            return;
        }
        if (UmaPacerBridge.DelayClose(Close,ConfirmPacerFrontendExit))
        {
            e.Cancel = true;
            return;
        }
        if (Instances.RootViewModel.IsRunning && !_exitConfirmed)
        {
            e.Cancel = true;
            if (!_exitConfirmationInProgress)
                _ = ConfirmExitAndShutdownAsync();
            return;
        }

        Instances.EnsureShutdownWatchdogStarted();
        base.OnClosing(e);
    }

    private async Task ConfirmExitAndShutdownAsync()
    {
        _exitConfirmationInProgress = true;
        try
        {
            if (!await ConfirmExit()) return;
            ShutdownAfterConfirmedExit();
        }
        finally
        {
            _exitConfirmationInProgress = false;
        }
    }

    public void ShutdownAfterConfirmedExit()
    {
        if (UmaCutPanel.PacerCenterLayout.TryDelayClose(this,ShutdownAfterConfirmedExit)) return;
        if (UmaPacerBridge.DelayClose(ShutdownAfterConfirmedExit,ConfirmPacerFrontendExit)) return;
        _exitConfirmed = true;
        Instances.ShutdownApplication();
    }

    private async Task<bool> ConfirmPacerFrontendExit(string error)
    {
        if(!IsVisible)Show();
        if(WindowState==WindowState.Minimized)WindowState=WindowState.Normal;
        Activate();
        var result=await SukiMessageBox.ShowDialog(new SukiMessageBoxHost
        {
            Content="已请求后台停止，但尚未收到停止确认。当前育成和记录会保留。\n\n是否只关闭面板窗口？后台可能仍在收尾；重新打开后请先查看原记录，不要重复开局。\n\n选择“否”会保留窗口。",
            ActionButtonsPreset=SukiMessageBoxButtons.YesNo,
            IconPreset=SukiMessageBoxIcons.Warning,
        },new SukiMessageBoxOptions {Title="后台尚未确认停止"});
        return result is SukiMessageBoxResult.Yes;
    }

    protected override void OnClosed(EventArgs e)
    {
        BeforeClosed();
        base.OnClosed(e);
    }

    public void BeforeClosed(bool noLog, bool stopTask)
    {
        if (Interlocked.Exchange(ref _beforeClosed, 1) != 0) return;

        if (!GlobalHotkeyService.IsStopped)
        {
            if (Instances.RootViewModel.IsRunning)
            {
                if (stopTask)
                {
                    foreach (var processor in MaaProcessor.Processors)
                    {
                        processor.Stop(MFATask.MFATaskStatus.STOPPED);
                    }
                }
                else
                    DispatcherHelper.PostOnMainThread(() => Instances.RootViewModel.IsRunning = false);
            }
            // Save current instance tasks
            // 注意：必须用 .ToList() 物化最终结果，否则存入 Config 字典的是懒惰 IEnumerable，
            // 后续 GetValue<List<T>> 无法通过类型转换读取，会返回空列表
            var currentVM = Instances.InstanceTabBarViewModel.ActiveTab?.TaskQueueViewModel;
            if (currentVM != null)
            {
                currentVM.PersistConfigurationState();
            }

            // 确保窗口大小和位置被立即保存（绕过防抖机制）
            foreach (var processor in MaaProcessor.Processors.ToList())
            {
                processor.Dispose();
            }
            DispatcherHelper.PostOnMainThread(SaveWindowSizeAndPositionImmediately);
            if (!noLog)
                LoggerHelper.Info("应用已关闭");
            TrayIconManager.DisposeTrayIcon(Application.Current);
            // Instances.TaskQueueViewModel.Processor.SetTasker(); // SetTasker on disposed/stopping processor? Maybe not needed or should be loop?
            // Assuming this was to clean up or reset. Dispose should be enough.
            foreach (var processor in MaaProcessor.Processors) processor.SetTasker();

            CustomClassLoader.Dispose();

            if (!noLog)
                LoggerHelper.DisposeLogger();
            GlobalHotkeyService.Shutdown();
            AppRuntime.ReleaseMutex();
        }
    }

    public void BeforeClosed()
    {
        BeforeClosed(false, true);
    }

    public async Task<bool> ConfirmExit()
    {
        if (!Instances.RootViewModel.IsRunning)
            return true;

        // SukiMessageBox uses the desktop main window as its owner. A tray exit can
        // arrive while that window is hidden, which Avalonia rejects as a dialog owner.
        if (!IsVisible)
        {
            Show();
            Instances.RootViewModel.IsWindowVisible = true;
        }
        if (WindowState == WindowState.Minimized)
            WindowState = WindowState.Normal;
        Activate();

        var result = await SukiMessageBox.ShowDialog(new SukiMessageBoxHost
        {
            Content = LangKeys.ConfirmExitText.ToLocalization(),
            ActionButtonsPreset = SukiMessageBoxButtons.YesNo,
            IconPreset = SukiMessageBoxIcons.Warning,
        }, new SukiMessageBoxOptions()
        {
            Title = LangKeys.ConfirmExitTitle.ToLocalization(),
        });

        if (result is SukiMessageBoxResult.Yes)
            return true;
        return false;
    }
}
