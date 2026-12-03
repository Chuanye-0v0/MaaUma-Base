using MaaFramework.Binding;
using MaaFramework.Binding.Buffers;
using MFAAvalonia.Helper;
using System;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;
using Bitmap = Avalonia.Media.Imaging.Bitmap;
using MaaController = MaaFramework.Binding.MaaController;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region 属性

    private MaaController? GetScreenshotController(bool test)
    {
        if (test && !_isClosed)
            _ = TryConnectForLiveViewAsync();

        return GetScreenshotTasker(CancellationToken.None)?.Controller;
    }

    private async Task TryConnectForLiveViewAsync()
    {
        try
        {
            await TryConnectAsync(CancellationToken.None);
        }
        catch (OperationCanceledException)
        {
            // Shutdown can cancel a pending live-view probe.
            return;
        }
        catch (Exception ex)
        {
            // A live-view refresh must never create an unobserved background exception.
            LoggerHelper.Debug($"实时画面后台连接探测失败：{ex.Message}");
        }
    }

    private bool ShouldScreencapForLiveView()
    {
        return MaaTasker?.IsRunning != true && !_isClosed;
    }

    public Bitmap? GetBitmapImage(bool test = true)
    {
        var controller = GetScreenshotController(test);
        using var buffer = GetImage(controller);
        return buffer?.ToBitmap();
    }

    public Bitmap? GetLiveView(bool test = true)
    {
        var controller = GetScreenshotController(test);
        if (controller == null || !controller.IsConnected)
            return null;
        using var buffer = GetImage(controller, ShouldScreencapForLiveView());
        return buffer?.ToBitmap();
    }

    public Bitmap? GetLiveViewCached()
    {
        var controller = GetScreenshotController(false);
        if (controller == null || !controller.IsConnected)
            return null;

        using var buffer = GetImage(controller, false);
        return buffer?.ToBitmap();
    }

    public MaaJobStatus PostScreencap()
    {
        var controller = GetScreenshotController(false);

        if (controller == null)
            return MaaJobStatus.Invalid;

        if (!controller.IsConnected)
        {
            if (IsAnyScreenshotRelatedWorkRunning(controller))
            {
                return MaaJobStatus.Succeeded;
            }

            return MaaJobStatus.Invalid;
        }

        try
        {
            return controller.Screencap().Wait();
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"提交截图任务失败：{ex.Message}");
            return MaaJobStatus.Invalid;
        }
    }

    /// <summary>
    /// 实时视图在途截图任务（流水线复用，非阻塞）。
    /// </summary>
    private MaaJob? _liveViewScreencapJob;
    private long _liveViewScreencapStartedAt;

    /// <summary>
    /// 流水线式提交实时视图截图：非阻塞，提交后立即返回，截图由控制器在后台执行。
    /// 若上一帧截图仍在执行则复用而不重复提交，避免任务堆积。
    /// 相比原 PostScreencap 的同步 Screencap().Wait()，定时器不再被截图耗时阻塞，
    /// 实时视图刷新率可真正由 LiveViewRefreshRate 决定。
    /// </summary>
    /// <returns>null 表示控制器不可用；Succeeded 表示已提交或仍有正常在途截图；
    /// Failed/Invalid 表示上一帧截图失败（与 PostScreencap 的失败语义一致）。</returns>
    public MaaJobStatus? PostScreencapPipelined()
    {
        // UMAA public preview recovery: a pending native retry is not a frame
        // and not twenty separate failures at the UI refresh rate.
        var frameReady = false;
        var job = Volatile.Read(ref _liveViewScreencapJob);
        if (job != null)
        {
            MaaJobStatus status;
            try
            {
                status = job.Status;
            }
            catch (ObjectDisposedException)
            {
                ResetLiveViewScreencapJob();
                return MaaJobStatus.Invalid;
            }
            catch
            {
                ResetLiveViewScreencapJob();
                return MaaJobStatus.Invalid;
            }

            if (status.IsRunning() || status.IsPending())
            {
                if (UseSeparateScreenshotTasker
                    && Stopwatch.GetElapsedTime(_liveViewScreencapStartedAt) >= TimeSpan.FromSeconds(5))
                {
                    LoggerHelper.Warning("实时画面截图超过 5 秒未完成，回收独立预览连接；不停止主任务。");
                    ResetLiveViewScreencapJob();
                    DetachScreenshotTasker();
                    return MaaJobStatus.Failed;
                }
                return MaaJobStatus.Pending;
            }

            ResetLiveViewScreencapJob();
            if (status is MaaJobStatus.Failed or MaaJobStatus.Invalid)
                return status; // Report this completed native failure once.
            frameReady = status == MaaJobStatus.Succeeded;
        }

        var controller = GetScreenshotController(false);
        if (controller == null)
            return IsMainControllerConnected() ? MaaJobStatus.Pending : MaaJobStatus.Invalid;
        if (!controller.IsConnected)
            return IsMainControllerConnected() || IsAnyScreenshotRelatedWorkRunning(controller)
                ? MaaJobStatus.Pending : MaaJobStatus.Invalid;

        try
        {
            _liveViewScreencapStartedAt = Stopwatch.GetTimestamp();
            Volatile.Write(ref _liveViewScreencapJob, controller.Screencap());
            return frameReady ? MaaJobStatus.Succeeded : MaaJobStatus.Pending;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"提交截图任务失败：{ex.Message}");
            ResetLiveViewScreencapJob();
            return MaaJobStatus.Invalid;
        }
    }

    /// <summary>
    /// 实时视图流水线清理：放弃在途截图任务（截图任务器重建/断开时调用）。
    /// </summary>
    public void ResetLiveViewScreencapJob()
    {
        Volatile.Write(ref _liveViewScreencapJob, null);
        _liveViewScreencapStartedAt = 0;
    }

    public bool IsMainControllerConnected()
    {
        try
        {
            return MaaTasker?.Controller?.IsConnected == true;
        }
        catch (ObjectDisposedException)
        {
            return false;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"检查主控制器连接状态失败：{ex.Message}");
            return false;
        }
    }

    public void ResetLiveViewTasker()
    {
        ResetActionFailedCount();
        DisposeScreenshotTasker();
    }

    private bool IsAnyScreenshotRelatedWorkRunning(MaaController? controller)
    {
        return controller?.IsConnected == true || _screenshotTasker?.IsRunning == true || MaaTasker?.IsRunning == true;
    }

    private static bool IsControllerRunning(IMaaController? controller)
    {
        if (controller == null)
            return false;

        try
        {
            var property = controller.GetType().GetProperty("IsRunning");
            return property?.PropertyType == typeof(bool) && property.GetValue(controller) is true;
        }
        catch
        {
            return false;
        }
    }

    public MaaImageBuffer? GetLiveViewBuffer(bool test = true)
    {
        var controller = GetScreenshotController(test);
        return GetImage(controller, false);
    }

    /// <summary>
    /// 获取截图的MaaImageBuffer。调用者必须负责释放返回的 buffer。
    /// </summary>
    /// <param name="maaController">控制器实例</param>
    /// <param name="screencap">是否主动截图</param>
    /// <returns>包含截图的 MaaImageBuffer，如果失败则返回 null</returns>
    public MaaImageBuffer? GetImage(IMaaController? maaController, bool screencap = true)
    {
        if (maaController == null)
            return null;

        var buffer = new MaaImageBuffer();
        try
        {
            if (screencap)
            {
                var status = maaController.Screencap().Wait();
                if (status != MaaJobStatus.Succeeded)
                {
                    buffer.Dispose();
                    return null;
                }
            }
            if (!maaController.GetCachedImage(buffer))
            {
                buffer.Dispose();
                return null;
            }

            return buffer;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"获取图像失败：{ex.Message}");
            buffer.Dispose();
            return null;
        }
    }

    #endregion
}
