using Avalonia;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Avalonia.Platform;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.Input;
using MaaFramework.Binding;
using MaaFramework.Binding.Buffers;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using System;
using System.Buffers;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    /// <summary>
    /// Live View 刷新率变化事件，参数为计算后的间隔（秒）
    /// </summary>
    public event Action<double>? LiveViewRefreshRateChanged;

    private readonly System.Timers.Timer _liveViewTimer;
    private int _liveViewTickInProgress;
    private bool _liveViewNoImageLogged;

    private void UpdateLiveViewTimerInterval()
    {
        var interval = GetLiveViewRefreshInterval();
        _liveViewTimer.Interval = Math.Max(1, interval * 1000);
    }

    private void OnLiveViewTimerElapsed(object? sender, System.Timers.ElapsedEventArgs e)
    {
        // Android renders the Shizuku virtual display through
        // IMobileVirtualDisplayBackend.FrameReady.  Running the desktop live-view
        // poller as well submits synchronous Screencap jobs to the same native
        // controller while MaaFramework is executing actions.  Besides producing
        // a false "screenshot timed out" message during connection, that can block
        // both the action and UI paths on the controller's native lock.
        if (OperatingSystem.IsAndroid())
            return;

        if (Volatile.Read(ref _isDisposed) != 0)
            return;

        if (Interlocked.Exchange(ref _liveViewTickInProgress, 1) == 1)
        {
            return;
        }

        try
        {
            if (Processor.IsClosed)
                return;

            if (Processor.TryConsumeScreencapFailureLog(out var shouldAbort, out var shouldDisconnected))
            {
                // UI updates must be dispatched
                DispatcherHelper.PostOnMainThread(() =>
                {
                    if (shouldAbort)
                    {
                        AddLogByKey(LangKeys.ScreencapTimeoutAbort, Brushes.OrangeRed, changeColor: false);
                    }
                    if (shouldDisconnected)
                    {
                        AddLogByKey(LangKeys.ScreencapTimeoutDisconnected, Brushes.OrangeRed, changeColor: false);
                    }
                });
            }
            if (!IsLiveViewExpanded)
                return;
            if (EnableLiveView && IsConnected)
            {
                // 流水线：非阻塞提交下一帧截图（若上一帧仍在执行则复用，避免任务堆积），
                // 随后读取最近完成的一帧进行显示。相比原来的同步 Screencap().Wait()，
                // 定时器不再被截图耗时阻塞，实际刷新率可真正由 LiveViewRefreshRate 决定。
                // 返回值为上一帧的失败终态（Failed/Invalid）时走既有恢复逻辑（连续失败达阈值才重建/断开）。
                // UMAA public preview recovery: main and preview have separate health.
                var status = Processor.PostScreencapPipelined();
                if (status is MaaJobStatus.Failed or MaaJobStatus.Invalid)
                {
                    if (!Processor.IsMainControllerConnected())
                    {
                        SetConnected(false);
                        DispatcherHelper.PostOnMainThread(() =>
                        {
                            AddLogByKey(LangKeys.ScreencapTimeoutDisconnected, Brushes.OrangeRed, changeColor: false);
                        });
                    }
                    else if (Processor.HandleScreencapStatus(status.Value))
                    {
                        LoggerHelper.Warning("实时画面截图链路失效，但主控制器仍在线，只重建独立预览。");
                        Processor.ResetLiveViewTasker();
                    }
                }

                if (status != MaaJobStatus.Succeeded)
                {
                    if (status is MaaJobStatus.Failed or MaaJobStatus.Invalid)
                        DispatcherHelper.PostOnMainThread(() => { LiveViewFps = 0; });
                    return;
                }
                Processor.HandleScreencapStatus(MaaJobStatus.Succeeded);

                var buffer = Processor.GetLiveViewBuffer(false);
                if (buffer == null)
                {
                    if (!_liveViewNoImageLogged)
                    {
                        _liveViewNoImageLogged = true;
                        var screencapType = Processor.ScreenshotType();
                        var controllerType = CurrentController;
                        var reason = controllerType == MaaControllerTypes.Adb
                            ? LangKeys.LiveViewNoImageReasonAdb.ToLocalization()
                            : LangKeys.LiveViewNoImageReasonWindow.ToLocalization();
                        LoggerHelper.Warning($"实时画面为空：截图方式={screencapType}，控制器={controllerType}，原因={reason}");
                        AddLog($"warn: {LangKeys.LiveViewNoImageWarning.ToLocalizationFormatted(false, screencapType, reason)}", (IBrush?)null);
                    }
                }
                else
                {
                    _liveViewNoImageLogged = false;
                    _ = UpdateLiveViewImageAsync(buffer);
                }
            }
            else
            {
                _ = UpdateLiveViewImageAsync(null);
            }
        }
        catch (Exception ex)
        {
            // 单帧失败后由下一次定时器回调重试。
            LoggerHelper.Debug($"实时画面取帧失败：{ex.Message}");
        }
        finally
        {
            Interlocked.Exchange(ref _liveViewTickInProgress, 0);
        }
    }

    partial void OnEnableLiveViewChanged(bool value)
    {
        OnPropertyChanged(nameof(IsLiveViewVisible));
        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.EnableLiveView, value);
    }

    partial void OnLiveViewRefreshRateChanged(double value)
    {
        // 限制范围在 1 到 60 FPS 之间，不允许 0 以防止除零错误
        if (value < 1)
        {
            LiveViewRefreshRate = 1;
            return;
        }
        if (value > 120)
        {
            LiveViewRefreshRate = 120;
            return;
        }

        Processor.InstanceConfiguration.SetValue(ConfigurationKeys.LiveViewRefreshRate, value);
        // 将 FPS 转换为间隔（秒）并触发事件
        UpdateLiveViewTimerInterval();
        var interval = 1.0 / value;
        LiveViewRefreshRateChanged?.Invoke(interval);
    }

    /// <summary>
    /// 获取当前刷新间隔（秒），用于定时器
    /// </summary>
    public double GetLiveViewRefreshInterval() => 1.0 / LiveViewRefreshRate;

    private WriteableBitmap? _liveViewWriteableBitmap;
    private DateTime _liveViewFpsWindowStart = DateTime.UtcNow;
    private int _liveViewFrameCount;

    private int _liveViewImageCount;
    private int _liveViewImageNewestCount;

    private const int LiveViewSemaphoreMaxCount = 5;
    private static readonly SemaphoreSlim _liveViewSemaphore = new(2, LiveViewSemaphoreMaxCount);

    private readonly WriteableBitmap?[] _liveViewImageCache = new WriteableBitmap?[LiveViewSemaphoreMaxCount];

    /// <summary>
    /// Live View 是否可见（已连接且有图像）
    /// </summary>
    public bool IsLiveViewVisible => EnableLiveView && IsConnected && LiveViewImage != null;

    partial void OnIsConnectedChanged(bool value)
    {
        OnPropertyChanged(nameof(IsLiveViewVisible));
        _liveViewNoImageLogged = false;
        LoggerHelper.Info(value ? "连接状态变更：已连接。" : "连接状态变更：未连接。");
    }

    partial void OnLiveViewImageChanged(Bitmap? value)
    {
        OnPropertyChanged(nameof(IsLiveViewVisible));
    }

    [RelayCommand]
    private void ToggleLiveViewExpanded()
    {
        IsLiveViewExpanded = !IsLiveViewExpanded;
    }

    public void PauseLiveView()
    {
        _liveViewTimer.Stop();
    }

    public void ResumeLiveView()
    {
        if (Processor.IsClosed || OperatingSystem.IsAndroid())
            return;

        UpdateLiveViewTimerInterval();
        _liveViewTimer.Start();
    }

    /// <summary>
    /// 更新当前任务名称
    /// </summary>
    public void SetCurrentTaskName(string taskName)
    {
        DispatcherHelper.PostOnMainThread(() => CurrentTaskName = taskName);
    }

    /// <summary>
    /// 更新 Live View 图像（仿 WPF：直接写入缓冲）
    /// </summary>
    public async Task UpdateLiveViewImageAsync(MaaImageBuffer? buffer)
    {
        if (!await _liveViewSemaphore.WaitAsync(0))
        {
            buffer?.Dispose();
            return;
        }

        try
        {
            var count = Interlocked.Increment(ref _liveViewImageCount);
            var index = count % _liveViewImageCache.Length;

            if (buffer == null)
            {
                await Dispatcher.UIThread.InvokeAsync(() =>
                {
                    LiveViewImage = null;
                    DisposeLiveViewBitmaps();
                    _liveViewImageNewestCount = 0;
                    _liveViewImageCount = 0;
                });
                return;
            }

            if (!buffer.TryGetRawData(out var rawData, out var width, out var height, out _))
            {
                return;
            }

            if (rawData == IntPtr.Zero || width <= 0 || height <= 0)
            {
                return;
            }

            if (buffer.Channels is not (3 or 4))
            {
                return;
            }

            if (count <= _liveViewImageNewestCount)
            {
                return;
            }

            // 关键修复：在 UI 线程调用中使用 buffer，确保在使用期间不会被释放
            // 使用 Invoke 而不是 InvokeAsync，确保同步执行完成后再释放 buffer
            await Dispatcher.UIThread.InvokeAsync(() =>
            {
                if (Volatile.Read(ref _isDisposed) != 0)
                    return;

                try
                {
                    // 再次验证指针有效性（防止在等待期间失效）
                    if (rawData != IntPtr.Zero && width > 0 && height > 0)
                    {
                        _liveViewImageCache[index] = WriteBgrToBitmap(rawData, width, height, buffer.Channels, _liveViewImageCache[index]);
                        LiveViewImage = _liveViewImageCache[index];
                    }
                }
                catch (Exception ex)
                {
            LoggerHelper.Warning($"实时画面写入位图失败：{ex.Message}");
                }
            });

            Interlocked.Exchange(ref _liveViewImageNewestCount, count);

            var now = DateTime.UtcNow;
            Interlocked.Increment(ref _liveViewFrameCount);
            var totalSeconds = (now - _liveViewFpsWindowStart).TotalSeconds;
            if (totalSeconds >= 1)
            {
                var frameCount = Interlocked.Exchange(ref _liveViewFrameCount, 0);
                _liveViewFpsWindowStart = now;
                await Dispatcher.UIThread.InvokeAsync(() =>
                {
                    LiveViewFps = frameCount / totalSeconds;
                });
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"实时画面更新失败：{ex.Message}");
        }
        finally
        {
            buffer?.Dispose();
            _liveViewSemaphore.Release();
        }
    }

    private static WriteableBitmap WriteBgrToBitmap(IntPtr bgrData, int width, int height, int channels, WriteableBitmap? targetBitmap)
    {
        const int dstBytesPerPixel = 4;

        if (width <= 0 || height <= 0)
        {
            return targetBitmap
                ?? new WriteableBitmap(
                    new PixelSize(1, 1),
                    new Vector(96, 96),
                    PixelFormat.Bgra8888,
                    AlphaFormat.Premul);
        }

        if (targetBitmap == null
            || targetBitmap.PixelSize.Width != width
            || targetBitmap.PixelSize.Height != height)
        {
            targetBitmap?.Dispose();
            targetBitmap = new WriteableBitmap(
                new PixelSize(width, height),
                new Vector(96, 96),
                PixelFormat.Bgra8888,
                AlphaFormat.Premul);
        }

        using var framebuffer = targetBitmap.Lock();
        unsafe
        {
            var dstStride = framebuffer.RowBytes;
            if (dstStride <= 0)
            {
                return targetBitmap;
            }

            var dstPtr = (byte*)framebuffer.Address;

            if (channels == 4)
            {
                var srcStride = width * dstBytesPerPixel;
                var rowCopy = Math.Min(srcStride, dstStride);
                var srcPtr = (byte*)bgrData;
                for (var y = 0; y < height; y++)
                {
                    Buffer.MemoryCopy(srcPtr + y * srcStride, dstPtr + y * dstStride, dstStride, rowCopy);
                }

                return targetBitmap;
            }

            if (channels == 3)
            {
                var srcStride = width * 3;
                var rowBuffer = ArrayPool<byte>.Shared.Rent(width * dstBytesPerPixel);
                try
                {
                    var srcPtr = (byte*)bgrData;
                    var rowCopy = Math.Min(width * dstBytesPerPixel, dstStride);
                    for (var y = 0; y < height; y++)
                    {
                        var srcRow = srcPtr + y * srcStride;
                        for (var x = 0; x < width; x++)
                        {
                            var srcIndex = x * 3;
                            var dstIndex = x * dstBytesPerPixel;
                            rowBuffer[dstIndex] = srcRow[srcIndex];
                            rowBuffer[dstIndex + 1] = srcRow[srcIndex + 1];
                            rowBuffer[dstIndex + 2] = srcRow[srcIndex + 2];
                            rowBuffer[dstIndex + 3] = 255;
                        }

                        fixed (byte* rowPtr = rowBuffer)
                        {
                            Buffer.MemoryCopy(rowPtr, dstPtr + y * dstStride, dstStride, rowCopy);
                        }
                    }
                }
                finally
                {
                    ArrayPool<byte>.Shared.Return(rowBuffer);
                }

                return targetBitmap;
            }
        }

        return targetBitmap;
    }

    private void DisposeLiveViewBitmaps()
    {
        var activeBitmap = _liveViewWriteableBitmap;
        _liveViewWriteableBitmap = null;

        foreach (var bitmap in _liveViewImageCache)
        {
            if (bitmap != null && !ReferenceEquals(bitmap, activeBitmap))
                bitmap.Dispose();
        }

        Array.Fill(_liveViewImageCache, null);
        activeBitmap?.Dispose();
    }
}
