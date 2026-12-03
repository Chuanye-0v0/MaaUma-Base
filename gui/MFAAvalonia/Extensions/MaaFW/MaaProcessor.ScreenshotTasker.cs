using Avalonia.Controls;
using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using MaaController = MaaFramework.Binding.MaaController;
using MaaResource = MaaFramework.Binding.MaaResource;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region 属性

    private async Task PrewarmScreenshotTaskerAsync(CancellationToken token)
    {
        // UMAA public preview quarantine: prewarm cannot bypass pending release.
        lock (_detachedScreenshotTaskersLock)
        {
            if (_detachedScreenshotTaskers.Count != 0)
                return;
        }

        if (!UseSeparateScreenshotTasker || _isClosed || MaaTasker == null || _screenshotTasker != null)
            return;

        Task<MaaTasker?> initTask;
        long initGeneration;
        lock (_screenshotTaskerInitLock)
        {
            if (_screenshotTaskerInitTask == null)
            {
                _screenshotTaskerInitGeneration = _screenshotTaskerGeneration;
                _screenshotTaskerInitTask = InitializeScreenshotTaskerAsync(token);
            }
            initTask = _screenshotTaskerInitTask;
            initGeneration = _screenshotTaskerInitGeneration;
        }

        MaaTasker? tasker = null;
        try
        {
            tasker = await initTask;
        }
        catch (OperationCanceledException)
        {
            LoggerHelper.Debug("截图任务执行器预热已取消。");
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"截图任务执行器预热失败：{ex.Message}");
        }

        PublishInitializedScreenshotTasker(initTask, tasker, initGeneration);
    }

    private bool UseSeparateScreenshotTasker =>
        !PlatformControllerFactory.CanInitializeWithoutDevice
        && InstanceConfiguration.GetValue(ConfigurationKeys.UseSeparateScreenshotTasker, true);

    private MaaTasker? GetScreenshotTasker(CancellationToken token = default)
    {
        // UMAA public preview quarantine: keep old native ownership until release.
        if (_isClosed || MaaTasker == null)
            return null;
        if (UseSeparateScreenshotTasker)
        {
            lock (_detachedScreenshotTaskersLock)
            {
                if (_detachedScreenshotTaskers.Count != 0)
                    return null;
            }
        }

        if (!UseSeparateScreenshotTasker)
        {
            DisposeScreenshotTasker();
            return MaaTasker;
        }

        if (ShouldRecreateScreenshotTasker())
        {
            DisposeScreenshotTasker();
        }

        if (_screenshotTasker == null && !_isClosed)
        {
            Task<MaaTasker?> initTask;
            long initGeneration;
            lock (_screenshotTaskerInitLock)
            {
                // UMAA public preview quarantine: recheck after a same-call disposal.
                lock (_detachedScreenshotTaskersLock)
                {
                    if (_detachedScreenshotTaskers.Count != 0)
                        return null;
                }
                if (_screenshotTaskerInitTask == null)
                {
                    _screenshotTaskerInitGeneration = _screenshotTaskerGeneration;
                    _screenshotTaskerInitTask = InitializeScreenshotTaskerAsync(token);
                }
                initTask = _screenshotTaskerInitTask;
                initGeneration = _screenshotTaskerInitGeneration;
            }

            initTask.Wait(token);
            var tasker = initTask.Result;

            PublishInitializedScreenshotTasker(initTask, tasker, initGeneration);
        }

        return _screenshotTasker;
    }

    private void PublishInitializedScreenshotTasker(
        Task<MaaTasker?> initTask,
        MaaTasker? tasker,
        long initGeneration)
    {
        var accepted = false;
        lock (_screenshotTaskerInitLock)
        {
            if (ReferenceEquals(_screenshotTaskerInitTask, initTask))
                _screenshotTaskerInitTask = null;

            if (tasker != null
                && initGeneration == _screenshotTaskerGeneration
                && MaaTasker != null
                && !_isClosed)
            {
                _screenshotTasker ??= tasker;
                accepted = ReferenceEquals(_screenshotTasker, tasker);
            }
        }

        if (!accepted)
            QueueDetachedScreenshotTasker(tasker);
    }

    private bool ShouldRecreateScreenshotTasker()
    {
        var screenshotTasker = _screenshotTasker;
        if (screenshotTasker == null)
            return false;

        try
        {
            var controller = screenshotTasker.Controller;
            if (controller == null)
                return true;

            // 主任务仍然在线时，独立截图 tasker 断连说明实时视图链路已经单独失效，需要重建。
            if (MaaTasker?.Controller?.IsConnected == true && !controller.IsConnected)
                return true;
        }
        catch (ObjectDisposedException)
        {
            return true;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"检查截图任务执行器状态失败：{ex.Message}");
            return true;
        }

        return false;
    }

    #endregion

    #region MaaTasker初始化

    private async Task<IMaaController?> InitializeScreenshotControllerAsync(CancellationToken token)
    {
        if (!UseSeparateScreenshotTasker)
            return MaaTasker?.Controller;

        if (Design.IsDesignMode)
            return null;

        MaaController controller = null;
        try
        {
            controller = await TaskManager.RunTaskAsync(() =>
            {
                token.ThrowIfCancellationRequested();
                return InitializeController(ViewModel?.CurrentController ?? MaaControllerTypes.Adb, logConfig: false);
            }, token: token, name: "截图控制器检测", catchException: true, shouldLog: false, noMessage: true);

            var displayShortSide = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayShortSide;
            var displayLongSide = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayLongSide;
            var displayRaw = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayRaw;

            if (displayLongSide != null && displayShortSide == null && displayRaw == null)
                controller.SetOption_ScreenshotTargetLongSide(Convert.ToInt32(displayLongSide.Value));
            if (displayShortSide != null && displayLongSide == null && displayRaw == null)
                controller.SetOption_ScreenshotTargetShortSide(Convert.ToInt32(displayShortSide.Value));
            if (displayRaw != null && displayShortSide == null && displayLongSide == null)
                controller.SetOption_ScreenshotUseRawSize(displayRaw.Value);
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"截图控制器初始化失败：{ex.Message}");
            try
            {
                controller?.Dispose();
            }
            catch (Exception disposeEx)
            {
                LoggerHelper.Warning($"释放截图控制器失败：{disposeEx.Message}");
            }
            return null;
        }
        try
        {
            token.ThrowIfCancellationRequested();
            var linkStatus = controller.LinkStart().Wait();
            if (linkStatus != MaaJobStatus.Succeeded)
            {
                controller.Dispose();
                return null;
            }

            return controller;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"截图控制器连接失败：{ex.Message}");
            return null;
        }
    }

    private async Task<MaaTasker?> InitializeScreenshotTaskerAsync(CancellationToken token)
    {
        if (!UseSeparateScreenshotTasker)
            return MaaTasker;

        if (Design.IsDesignMode)
            return null;

        MaaResource? maaResource = null;
        try
        {
            // var currentResource = ViewModel?.CurrentResources
            //     .FirstOrDefault(c => c.Name == ViewModel?.CurrentResource);
            // var resources = currentResource?.ResolvedPath ?? currentResource?.Path ?? [];
            // resources = resources.Select(Path.GetFullPath).ToList();

            var resources = new List<string>();
            var controllerType = ViewModel?.CurrentController ?? MaaControllerTypes.Adb;
            var controllerName = controllerType.ToJsonKey();
            var controllerConfig = Interface?.Controller?.FirstOrDefault(c =>
                c.Type != null && c.Type.Equals(controllerName, StringComparison.OrdinalIgnoreCase));

            if (controllerConfig?.AttachResourcePath != null)
            {
                var attachedPaths = MaaInterface.ReplacePlaceholder(controllerConfig.AttachResourcePath, AppPaths.DataRoot);
                if (attachedPaths != null)
                {
                    resources.AddRange(attachedPaths.Select(Path.GetFullPath));
                }
            }

            maaResource = await TaskManager.RunTaskAsync(() =>
            {
                token.ThrowIfCancellationRequested();
                if (resources.Count > 0)
                {
                    return new MaaResource(resources);
                }
                return new MaaResource();
            }, token: token, name: "截图资源检测", catchException: true, shouldLog: false, noMessage: true);
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"截图任务资源初始化失败：{ex.Message}");
            return null;
        }

        MaaController controller = null;
        try
        {
            controller = await TaskManager.RunTaskAsync(() =>
            {
                token.ThrowIfCancellationRequested();
                return InitializeController(ViewModel?.CurrentController ?? MaaControllerTypes.Adb, logConfig: false);
            }, token: token, name: "截图控制器检测", catchException: true, shouldLog: false, noMessage: true);

            var displayShortSide = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayShortSide;
            var displayLongSide = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayLongSide;
            var displayRaw = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayRaw;

            if (displayLongSide != null && displayShortSide == null && displayRaw == null)
                controller.SetOption_ScreenshotTargetLongSide(Convert.ToInt32(displayLongSide.Value));
            if (displayShortSide != null && displayLongSide == null && displayRaw == null)
                controller.SetOption_ScreenshotTargetShortSide(Convert.ToInt32(displayShortSide.Value));
            if (displayRaw != null && displayShortSide == null && displayLongSide == null)
                controller.SetOption_ScreenshotUseRawSize(displayRaw.Value);
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"截图任务控制器初始化失败：{ex.Message}");
            return null;
        }

        try
        {
            token.ThrowIfCancellationRequested();

            var tasker = new MaaTasker
            {
                Controller = controller,
                Resource = maaResource,
                Toolkit = MaaProcessor.Toolkit,
                Global = MaaProcessor.Global,
                DisposeOptions = DisposeOptions.All,
            };

            // ConfigureScreenshotTasker(tasker);

            var linkStatus = tasker.Controller?.LinkStart().Wait();
            if (linkStatus != MaaJobStatus.Succeeded)
            {
                tasker.Dispose();
                return null;
            }

            return tasker;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"截图任务执行器初始化失败：{ex.Message}");
            return null;
        }
    }

    private void ConfigureScreenshotTasker(MaaTasker tasker)
    {
        var logDir = Path.Combine(AppPaths.LogsDirectory, "log_screencap");
        // if (!Directory.Exists(logDir))
        //     Directory.CreateDirectory(logDir);
        LoggerHelper.Info("截图日志目录：" + logDir);
        tasker.Global.SetOption_LogDir(logDir);
    }

    #endregion
}
