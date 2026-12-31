using Avalonia;
using Avalonia.Controls;
using Avalonia.VisualTree;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.ViewModels.Pages;
using System;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Views.Windows;

public partial class RootView
{
    private CancellationTokenSource? _attentionAnimationCancellation;

    private void HandleForwardedLaunchCommand(AppRuntime.LaunchCommand command)
    {
        var shell = this.GetVisualDescendants().OfType<Mobile.RootViewContent>().FirstOrDefault();
        if (command.AutoStart) shell?.YieldToAutomaticStart();
        var wasActive = IsActive && IsVisible && WindowState != WindowState.Minimized;

        if (WindowState == WindowState.Minimized)
        {
            WindowState = PreviousVisibleWindowState == WindowState.Minimized
                ? WindowState.Normal
                : PreviousVisibleWindowState;
        }

        Show();
        if (wasActive)
        {
            _ = PlayAlreadyActiveAttentionAnimationAsync();
        }
        else
        {
            _ = BringToForegroundAsync();
        }

        if (string.IsNullOrWhiteSpace(command.InstanceSelector) && !command.AutoStart)
        {
            shell?.OnManualOpen();
            return;
        }

        var manager = MaaProcessorManager.Instance;
        var targetId = string.IsNullOrWhiteSpace(command.InstanceSelector)
            ? manager.Current.InstanceId
            : manager.ResolveInstanceId(command.InstanceSelector);

        if (targetId == null)
        {
            LoggerHelper.Warning($"转发启动命令未找到实例：{command.InstanceSelector}");
            return;
        }

        manager.EnsureInstanceLoaded(targetId);
        Instances.InstanceTabBarViewModel.ReloadTabs();
        Instances.InstanceTabBarViewModel.SwitchToInstanceById(targetId);

        if (!command.AutoStart)
        {
            shell?.OnManualOpen();
            return;
        }

        var viewModel = manager.GetViewModel(targetId);
        if (viewModel != null)
            StartCommandLineAutoRun(viewModel, command.QuitAfterRun, command.ForceStart);
    }

    private async Task BringToForegroundAsync()
    {
        var wasTopmost = Topmost;
        try
        {
            if (!wasTopmost)
                Topmost = true;
            Activate();
            await Task.Delay(120);
        }
        finally
        {
            if (!wasTopmost)
                Topmost = false;
        }
    }

    private async Task PlayAlreadyActiveAttentionAnimationAsync()
    {
        _attentionAnimationCancellation?.Cancel();
        var cancellation = new CancellationTokenSource();
        _attentionAnimationCancellation = cancellation;

        try
        {
            if (WindowState == WindowState.Normal)
            {
                var originalPosition = Position;
                int[] offsets = [8, -8, 6, -6, 3, -3, 0];
                try
                {
                    foreach (var offset in offsets)
                    {
                        cancellation.Token.ThrowIfCancellationRequested();
                        Position = new PixelPoint(originalPosition.X + offset, originalPosition.Y);
                        await Task.Delay(35, cancellation.Token);
                    }
                }
                finally
                {
                    if (WindowState == WindowState.Normal)
                        Position = originalPosition;
                }
            }
            else
            {
                var originalOpacity = Opacity;
                try
                {
                    foreach (var opacity in new[] { 0.92, 1.0, 0.92, 1.0 })
                    {
                        cancellation.Token.ThrowIfCancellationRequested();
                        Opacity = opacity;
                        await Task.Delay(55, cancellation.Token);
                    }
                }
                finally
                {
                    Opacity = originalOpacity;
                }
            }
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            // 后续动画接管窗口，finally 负责释放本次动画的资源。
            return;
        }
        finally
        {
            if (ReferenceEquals(_attentionAnimationCancellation, cancellation))
                _attentionAnimationCancellation = null;
            cancellation.Dispose();
        }
    }

    private static void StartCommandLineAutoRun(
        TaskQueueViewModel viewModel,
        bool quitAfterRun,
        bool forceStart = false)
    {
        if (viewModel.IsRunning)
        {
            if (!forceStart)
            {
                LoggerHelper.Info($"命令行自动启动已跳过：实例 {viewModel.Processor.InstanceId} 正在运行");
                return;
            }

            LoggerHelper.Info($"命令行强制启动：正在停止实例 {viewModel.Processor.InstanceId} 的现有任务");
            viewModel.StopTask(() => DispatcherHelper.PostOnMainThread(async () =>
            {
                await Task.Delay(100);
                StartCommandLineAutoRun(viewModel, quitAfterRun);
            }));
            return;
        }

        var hasStarted = viewModel.IsRunning;
        System.ComponentModel.PropertyChangedEventHandler? handler = null;

        if (quitAfterRun)
        {
            handler = (_, args) =>
            {
                if (args.PropertyName != nameof(TaskQueueViewModel.IsRunning)) return;

                if (viewModel.IsRunning)
                {
                    hasStarted = true;
                }
                else if (hasStarted)
                {
                    viewModel.PropertyChanged -= handler;
                    Instances.ShutdownApplication();
                }
            };
            viewModel.PropertyChanged += handler;
        }

        DispatcherHelper.RunOnMainThread(async () =>
        {
            await Task.Delay(500);
            viewModel.StartTask();
            hasStarted |= viewModel.IsRunning;
        });
    }
}
