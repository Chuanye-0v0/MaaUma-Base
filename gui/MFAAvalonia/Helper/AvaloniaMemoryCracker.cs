using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

/// <summary>
/// 高性能内存清理器，针对 Avalonia 应用优化
/// 使用后台线程阻塞式 GC 策略，确保清理效果同时避免 UI 卡顿
/// </summary>
public partial class AvaloniaMemoryCracker : IDisposable
{
    #region 配置常量

    // 内存优化阈值（可配置）
    private const long MemoryThresholdBytes = 256 * 1024 * 1024; // 256MB
    private const long HighMemoryPressureThreshold = 512 * 1024 * 1024; // 512MB - 高内存压力阈值
    private const long CriticalMemoryPressureThreshold = 1024 * 1024 * 1024; // 1GB - 临界内存压力阈值
    private const long EmergencyMemoryThreshold = 1536 * 1024 * 1024; // 1.5GB - 紧急内存阈值

    // 内存历史记录配置
    private const int MaxHistoryCount = 10;

    // LOH 压缩间隔（每N次清理执行一次LOH压缩）
    private const int LohCompactionInterval = 5;

    // 用户空闲时间阈值（毫秒）- 超过此时间认为用户空闲
    private const int UserIdleThresholdMs = 2000; // 2秒

    // 清理效果验证的最小释放比例（如果释放内存少于此比例，尝试更激进的策略）
    private const double MinEffectiveCleanupRatio = 0.1; // 10%

    // 连续无效清理次数阈值（超过此次数后强制执行激进清理）
    private const int MaxIneffectiveCleanupCount = 3;

    #endregion

    #region 字段

    private readonly CancellationTokenSource _cts = new();
    private bool _disposed;
    private Task? _monitorTask;

    // 专用 GC 线程（用于执行阻塞式 GC，避免阻塞 UI）
    private readonly Thread _gcThread;
    private readonly AutoResetEvent _gcTrigger = new(false);
    private readonly ManualResetEventSlim _gcComplete = new(true);
    private volatile GcRequest? _pendingGcRequest;

    // 内存历史记录（用于诊断泄漏趋势）
    private readonly Queue<(DateTime Time, long Memory)> _memoryHistory = new();
    private readonly object _historyLock = new();

    // 清理计数器（用于控制LOH压缩频率）
    private int _cleanupCount;
    // 上次清理时间（用于自适应清理间隔）
    private DateTime _lastCleanupTime = DateTime.MinValue;

    // 上次内存使用量（用于判断是否需要清理）
    private long _lastMemoryUsage;

    // 上次激进 GC 时间（避免频繁执行）
    private DateTime _lastAggressiveGcTime = DateTime.MinValue;

    // 连续无效清理计数
    private int _ineffectiveCleanupCount;

    // 已注册的可释放资源（用于管理非托管资源）
    private readonly ConcurrentDictionary<string, WeakReference<IDisposable>> _registeredDisposables = new();

    #endregion

    #region 构造函数

    public AvaloniaMemoryCracker()
    {
        // 创建专用 GC 线程，设置为后台线程
        _gcThread = new Thread(GcThreadLoop)
        {
            Name = "MemoryCracker-GC",
            IsBackground = true,
            Priority = ThreadPriority.BelowNormal // 低优先级，避免影响 UI
        };
        _gcThread.Start();
    }

    #endregion

    /// <summary>
    /// 注册一个可释放的资源，在内存清理时会检查并清理已失效的引用
    /// 使用弱引用避免阻止对象被 GC 回收
    /// </summary>
    /// <param name="key">资源的唯一标识符</param>
    /// <param name="disposable">要注册的可释放资源</param>
    public void RegisterDisposable(string key, IDisposable disposable)
    {
        if (string.IsNullOrEmpty(key) || disposable == null)
            return;

        _registeredDisposables[key] = new WeakReference<IDisposable>(disposable);
    }

    /// <summary>
    /// 取消注册一个可释放的资源
    /// </summary>
    /// <param name="key">资源的唯一标识符</param>
    public void UnregisterDisposable(string key)
    {
        if (string.IsNullOrEmpty(key))
            return;

        _registeredDisposables.TryRemove(key, out _);
    }

    /// <summary>
    /// 强制释放指定的已注册资源
    /// </summary>
    /// <param name="key">资源的唯一标识符</param>
    /// <returns>是否成功释放</returns>
    public bool ForceDisposeResource(string key)
    {
        if (string.IsNullOrEmpty(key))
            return false;

        if (_registeredDisposables.TryRemove(key, out var weakRef))
        {
            if (weakRef.TryGetTarget(out var disposable))
            {
                try
                {
                    disposable.Dispose();
                    LoggerHelper.Info($"[内存管理]已强制释放资源: {key}");
                    return true;
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"[内存管理]释放资源 {key} 时发生异常: {ex.Message}");
                }
            }
        }

        return false;
    }

    /// <summary>
    /// 强制释放所有已注册的资源
    /// 适用于应用程序退出或需要紧急释放内存的场景
    /// </summary>
    public void ForceDisposeAllResources()
    {
        var keys = _registeredDisposables.Keys.ToArray();
        var disposedCount = 0;
        var failedCount = 0;

        foreach (var key in keys)
        {
            if (_registeredDisposables.TryRemove(key, out var weakRef))
            {
                if (weakRef.TryGetTarget(out var disposable))
                {
                    try
                    {
                        disposable.Dispose();
                        disposedCount++;
                    }
                    catch (Exception ex)
                    {
                        failedCount++;
                        LoggerHelper.Warning($"[内存管理]释放资源 {key} 时发生异常: {ex.Message}");
                    }
                }
            }
        }

        if (disposedCount > 0 || failedCount > 0)
        {
            LoggerHelper.Info($"[内存管理]强制释放资源完成: 成功 {disposedCount} 个, 失败 {failedCount} 个");
        }
    }

    /// <summary>
    /// 清理已失效的弱引用（对象已被 GC 回收）
    /// </summary>
    private void CleanupDeadReferences()
    {
        var deadKeys = new List<string>();

        foreach (var kvp in _registeredDisposables)
        {
            if (!kvp.Value.TryGetTarget(out _))
            {
                deadKeys.Add(kvp.Key);
            }
        }

        foreach (var key in deadKeys)
        {
            _registeredDisposables.TryRemove(key, out _);
        }

        if (deadKeys.Count > 0)
        {
            LoggerHelper.Info($"[内存管理]清理了 {deadKeys.Count} 个已失效的资源引用");
        }
    }

    #region 资源释放

    public void Dispose()
    {
        Dispose(true);
        GC.SuppressFinalize(this);
    }

    protected virtual void Dispose(bool disposing)
    {
        if (_disposed) return;

        _disposed = true;

        if (disposing)
        {
            _cts.Cancel();

            // 释放所有已注册的可释放资源
            ForceDisposeAllResources();

            // 唤醒 GC 线程让它退出
            _gcTrigger.Set();

            // 等待监控任务完成
            try
            {
                _monitorTask?.Wait(TimeSpan.FromSeconds(2));
            }
            catch
            {
                // 忽略等待异常
            }

            // 等待 GC 线程退出
            try
            {
                _gcThread.Join(TimeSpan.FromSeconds(2));
            }
            catch
            {
                // 忽略
            }

            _cts.Dispose();
            _gcTrigger.Dispose();
            _gcComplete.Dispose();
        }
    }

    ~AvaloniaMemoryCracker() => Dispose(false);

    #endregion
}
