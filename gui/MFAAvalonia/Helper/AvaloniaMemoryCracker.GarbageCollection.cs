using System;
using System.Runtime;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public partial class AvaloniaMemoryCracker
{
    #region GC 请求结构

    private class GcRequest
    {
        public GcIntensity Intensity { get; init; }
        public bool CompactLoh { get; init; }
        public long BeforeMemory { get; init; }
        public TaskCompletionSource<GcResult> Completion { get; } = new();
    }

    private enum GcIntensity
    {
        Light, // 轻量级：Gen0/Gen1
        Medium, // 中等：Gen2 非压缩
        Heavy, // 重度：Gen2 +压缩
        Aggressive // 激进：完整 GC + LOH 压缩+ 终结器
    }

    private readonly struct GcResult
    {
        public long FreedMemory { get; init; }
        public long AfterMemory { get; init; }
        public bool Success { get; init; }
    }

    #endregion

    #region GC 线程

    /// <summary>GC 线程主循环 - 在独立线程执行阻塞式 GC</summary>
    private void GcThreadLoop()
    {
        while (!_disposed)
        {
            try
            {
                // 等待 GC 请求
                if (!_gcTrigger.WaitOne(1000))
                    continue;

                var request = _pendingGcRequest;
                if (request == null)
                    continue;

                _gcComplete.Reset();

                try
                {
                    var result = ExecuteGcOnDedicatedThread(request);
                    request.Completion.TrySetResult(result);
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"[内存管理]GC线程执行异常: {ex.Message}");
                    request.Completion.TrySetResult(new GcResult
                    {
                        Success = false
                    });
                }
                finally
                {
                    _pendingGcRequest = null;
                    _gcComplete.Set();
                }
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"[内存管理]GC线程循环异常: {ex.Message}");
            }
        }
    }

    /// <summary>在专用线程上执行 GC（可以使用阻塞模式）</summary>
    private GcResult ExecuteGcOnDedicatedThread(GcRequest request)
    {
        var beforeMemory = request.BeforeMemory;

        try
        {
            switch (request.Intensity)
            {
                case GcIntensity.Light:
                    // 轻量级：仅 Gen0/Gen1，非阻塞
                    GC.Collect(1, GCCollectionMode.Optimized, blocking: false);
                    break;

                case GcIntensity.Medium:
                    // 中等：Gen2，阻塞但不压缩（在后台线程阻塞不影响 UI）
                    GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true, compacting: false);
                    GC.WaitForPendingFinalizers();
                    GC.Collect(1, GCCollectionMode.Forced, blocking: true, compacting: false);
                    break;

                case GcIntensity.Heavy:
                    // 重度：Gen2 + 压缩
                    GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true, compacting: true);
                    GC.WaitForPendingFinalizers();
                    GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true, compacting: true);
                    break;

                case GcIntensity.Aggressive:
                    // 激进：完整清理
                    if (request.CompactLoh)
                    {
                        GCSettings.LargeObjectHeapCompactionMode = GCLargeObjectHeapCompactionMode.CompactOnce;
                    }

                    // 第一轮：强制完整 GC
                    GC.Collect(GC.MaxGeneration, GCCollectionMode.Aggressive, blocking: true, compacting: true);
                    GC.WaitForPendingFinalizers();

                    // 第二轮：清理终结器释放的对象
                    GC.Collect(GC.MaxGeneration, GCCollectionMode.Aggressive, blocking: true, compacting: true);
                    GC.WaitForPendingFinalizers();

                    // 第三轮：最终清理
                    GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true, compacting: true);
                    break;
            }

            // 执行平台特定优化
            PerformPlatformSpecificOptimization(request.Intensity >= GcIntensity.Heavy);

            var afterMemory = GC.GetTotalMemory(false);
            return new GcResult
            {
                FreedMemory = beforeMemory - afterMemory,
                AfterMemory = afterMemory,
                Success = true
            };
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"[内存管理]GC执行失败: {ex.Message}");
            return new GcResult
            {
                Success = false,
                AfterMemory = GC.GetTotalMemory(false)
            };
        }
    }

    /// <summary>请求在后台线程执行 GC</summary>
    private async Task<GcResult> RequestGcAsync(GcIntensity intensity, bool compactLoh = false)
    {
        var beforeMemory = GC.GetTotalMemory(false);

        // 如果上一次 GC 还在执行，等待完成
        if (!_gcComplete.Wait(5000))
        {
            LoggerHelper.Warning("[内存管理]等待上次GC超时");
            return new GcResult
            {
                Success = false,
                AfterMemory = beforeMemory
            };
        }

        var request = new GcRequest
        {
            Intensity = intensity,
            CompactLoh = compactLoh,
            BeforeMemory = beforeMemory
        };

        _pendingGcRequest = request;
        _gcTrigger.Set();

        try
        {
            // 等待 GC 完成，设置超时
            var timeout = intensity switch
            {
                GcIntensity.Light => 2000,
                GcIntensity.Medium => 5000,
                GcIntensity.Heavy => 10000,
                GcIntensity.Aggressive => 15000,
                _ => 5000
            };

            using var cts = new CancellationTokenSource(timeout);
            return await request.Completion.Task.WaitAsync(cts.Token);
        }
        catch (OperationCanceledException)
        {
            LoggerHelper.Warning($"[内存管理]GC请求超时 (强度: {intensity})");
            return new GcResult
            {
                Success = false,
                AfterMemory = GC.GetTotalMemory(false)
            };
        }
    }

    #endregion
}
