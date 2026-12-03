using System;
using System.Runtime.InteropServices;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public partial class AvaloniaMemoryCracker
{
    #region 平台相关API

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetProcessWorkingSetSize(IntPtr proc, IntPtr min, IntPtr max);

    [DllImport("kernel32.dll")]
    private static extern IntPtr GetCurrentProcess();

    [DllImport("psapi.dll", SetLastError = true)]
    private static extern bool EmptyWorkingSet(IntPtr hProcess);

    [DllImport("user32.dll")]
    private static extern bool GetLastInputInfo(ref LASTINPUTINFO plii);

    [StructLayout(LayoutKind.Sequential)]
    private struct LASTINPUTINFO
    {
        public uint cbSize;
        public uint dwTime;
    }

    #endregion

    #region 核心逻辑

    /// <summary>启动内存优化守护进程</summary>
    /// <param name="intervalSeconds">基础清理间隔秒数（默认30秒），实际间隔会根据内存压力自适应调整</param>
    public void Cracker(int intervalSeconds = 30)
    {
        _monitorTask = Task.Run(async () =>
        {
            while (!_cts.IsCancellationRequested)
            {
                try
                {
                    var currentMemory = GetCurrentMemoryUsage();
                    var memoryInfo = GetMemoryPressureInfo();

                    // 根据内存压力决定是否需要清理
                    var shouldCleanup = ShouldPerformCleanup(currentMemory, memoryInfo);

                    if (shouldCleanup)
                    {
                        var beforeMemory = currentMemory;
                        await PerformMemoryCleanupAsync(memoryInfo);
                        var afterMemory = GetCurrentMemoryUsage();

                        // 记录内存变化用于诊断
                        RecordMemorySnapshot(afterMemory);

                        // 验证清理效果
                        ValidateCleanupEffectiveness(beforeMemory, afterMemory, memoryInfo);

                        _lastCleanupTime = DateTime.UtcNow;
                        _lastMemoryUsage = afterMemory;
                    }

                    // 自适应清理间隔：内存压力越大，间隔越短
                    var adaptiveInterval = CalculateAdaptiveInterval(intervalSeconds, memoryInfo);
                    await Task.Delay(TimeSpan.FromSeconds(adaptiveInterval), _cts.Token);
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"[内存管理]内存清理异常: {ex.Message}"); // 发生异常时使用默认间隔
                    await Task.Delay(TimeSpan.FromSeconds(intervalSeconds), _cts.Token).ConfigureAwait(false);
                }
            }
        }, _cts.Token);
    }

    /// <summary>判断是否需要执行清理</summary>
    private bool ShouldPerformCleanup(long currentMemory, MemoryPressureInfo memoryInfo)
    {
        // 如果内存超过阈值，需要清理
        if (currentMemory > MemoryThresholdBytes)
            return true;

        // 如果内存压力高，需要清理
        if (memoryInfo.MemoryLoadPercentage > 70)
            return true;

        // 如果距离上次清理时间过长（超过5分钟），执行一次清理
        if ((DateTime.UtcNow - _lastCleanupTime).TotalMinutes > 5) return true;

        // 如果内存增长超过上次的50%，需要清理
        if (_lastMemoryUsage > 0 && currentMemory > _lastMemoryUsage * 1.5)
            return true;

        return false;
    }

    /// <summary>验证清理效果并调整策略</summary>
    private void ValidateCleanupEffectiveness(long beforeMemory, long afterMemory, MemoryPressureInfo memoryInfo)
    {
        var freedMemory = beforeMemory - afterMemory;
        var freedRatio = beforeMemory > 0 ? (double)freedMemory / beforeMemory : 0;
        var freedMB = freedMemory / (1024.0 * 1024.0);

        if (freedMemory > 1024 * 1024) // 只记录释放超过1MB的情况
        {
            LoggerHelper.Info($"[内存管理]释放了{freedMB:F2} MB ({freedRatio * 100:F1}%)");
            _ineffectiveCleanupCount = 0; // 重置无效计数
        }
        else if (beforeMemory > HighMemoryPressureThreshold)
        {
            // 高内存但清理效果差
            _ineffectiveCleanupCount++;
            LoggerHelper.Info($"[内存管理]清理效果不佳 (释放 {freedMB:F2} MB)，连续无效次数: {_ineffectiveCleanupCount}");

            // 如果连续多次清理无效，下次将使用更激进的策略
            if (_ineffectiveCleanupCount >= MaxIneffectiveCleanupCount)
            {
                LoggerHelper.Info("[内存管理]连续清理无效，将在下次使用激进策略");
            }
        }

        // 检查内存是否持续增长（泄漏预警）
        CheckMemoryLeakTrend(beforeMemory, afterMemory);
    }

    /// <summary>计算自适应清理间隔</summary>
    private int CalculateAdaptiveInterval(int baseInterval, MemoryPressureInfo memoryInfo)
    {
        // 根据内存压力调整间隔
        if (memoryInfo.TotalMemory > EmergencyMemoryThreshold)
            return Math.Max(5, baseInterval / 4); // 紧急：间隔缩短到1/4，最少5秒
        if (memoryInfo.MemoryLoadPercentage > 90 || memoryInfo.TotalMemory > CriticalMemoryPressureThreshold)
            return Math.Max(10, baseInterval / 2); // 高压力：间隔缩短到1/2，最少10秒
        if (memoryInfo.MemoryLoadPercentage > 70 || memoryInfo.TotalMemory > HighMemoryPressureThreshold)
            return Math.Max(15, baseInterval * 2 / 3); // 中等压力：间隔缩短到2/3
        if (memoryInfo.MemoryLoadPercentage < 30 && memoryInfo.TotalMemory < MemoryThresholdBytes)
            return baseInterval * 2; // 低压力：间隔延长到2倍

        return baseInterval;
    }

    /// <summary>记录内存快照用于趋势分析</summary>
    private void RecordMemorySnapshot(long memory)
    {
        lock (_historyLock)
        {
            _memoryHistory.Enqueue((DateTime.UtcNow, memory));
            while (_memoryHistory.Count > MaxHistoryCount)
            {
                _memoryHistory.Dequeue();
            }
        }
    }

    /// <summary>检测内存泄漏趋势</summary>
    private void CheckMemoryLeakTrend(long beforeCleanup, long afterCleanup)
    {
        // 检查内存是否持续增长（泄漏预警）
        lock (_historyLock)
        {
            if (_memoryHistory.Count >= 5)
            {
                var snapshots = _memoryHistory.ToArray();
                var firstMemory = snapshots[0].Memory;
                var lastMemory = snapshots[^1].Memory;

                if (firstMemory > 200 * 1024 * 1024) // 只在内存超过200MB时检测
                {
                    var growthRate = (lastMemory - firstMemory) / (double)firstMemory;

                    // 如果在多次清理后内存仍持续增长超过 50%，发出警告
                    if (growthRate > 0.5)
                    {
                        LoggerHelper.Warning($"[内存管理]检测到潜在内存泄漏:内存从 {firstMemory / (1024 * 1024)} MB 增长到 {lastMemory / (1024 * 1024)} MB (增长 {growthRate * 100:F1}%)");
                    }
                }
            }
        }
    }

    /// <summary>执行内存清理策略（异步，在后台线程执行阻塞式GC）</summary>
    private async Task PerformMemoryCleanupAsync(MemoryPressureInfo memoryInfo)
    {
        _cleanupCount++;

        var isUserIdle = IsUserIdle();
        var timeSinceLastAggressiveGc = DateTime.UtcNow - _lastAggressiveGcTime;
        var shouldCompactLoh = _cleanupCount % LohCompactionInterval == 0;

        // 根据内存压力和清理效果选择策略
        GcIntensity intensity;

        if (_ineffectiveCleanupCount >= MaxIneffectiveCleanupCount && memoryInfo.TotalMemory > HighMemoryPressureThreshold)
        {
            // 连续清理无效且内存高：强制使用激进策略
            intensity = GcIntensity.Aggressive;
            _ineffectiveCleanupCount = 0; // 重置计数
            LoggerHelper.Info("[内存管理]由于连续清理无效，执行激进清理");
        }
        else if (memoryInfo.TotalMemory > EmergencyMemoryThreshold)
        {
            // 紧急情况：内存超过 1.5GB
            intensity = GcIntensity.Aggressive;
            LoggerHelper.Info($"[内存管理]内存紧急({memoryInfo.TotalMemory / (1024 * 1024)} MB)，执行激进清理");
        }
        else if (memoryInfo.TotalMemory > CriticalMemoryPressureThreshold)
        {
            // 临界情况：内存超过 1GB
            intensity = isUserIdle ? GcIntensity.Aggressive : GcIntensity.Heavy;
            LoggerHelper.Info($"[内存管理]内存临界({memoryInfo.TotalMemory / (1024 * 1024)} MB)，执行{(isUserIdle ? "激进" : "重度")}清理");
        }
        else if (memoryInfo.TotalMemory > HighMemoryPressureThreshold)
        {
            // 高压力：内存超过 512MB
            if (isUserIdle && timeSinceLastAggressiveGc.TotalMinutes > 2)
            {
                intensity = GcIntensity.Heavy;
            }
            else
            {
                intensity = GcIntensity.Medium;
            }
        }
        else if (memoryInfo.TotalMemory > MemoryThresholdBytes)
        {
            // 中等压力：内存超过 256MB
            intensity = isUserIdle ? GcIntensity.Medium : GcIntensity.Light;
        }
        else
        {
            // 低压力
            intensity = GcIntensity.Light;
        }

        // 在后台线程执行 GC
        var result = await RequestGcAsync(intensity, shouldCompactLoh && intensity >= GcIntensity.Heavy);

        if (result.Success && intensity >= GcIntensity.Heavy)
        {
            _lastAggressiveGcTime = DateTime.UtcNow;
        }

        // 如果是激进清理，额外等待一下让系统稳定
        if (intensity == GcIntensity.Aggressive)
        {
            await Task.Delay(100, _cts.Token).ConfigureAwait(false);
        }

        // 在高内存压力时，清理已失效的弱引用
        if (intensity >= GcIntensity.Heavy)
        {
            CleanupDeadReferences();
        }
    }

    /// <summary>检测用户是否空闲</summary>
    private static bool IsUserIdle()
    {
        if (!OperatingSystem.IsWindows())
        {
            // 非 Windows 平台，假设用户不空闲，使用保守策略
            return false;
        }

        try
        {
            var lastInputInfo = new LASTINPUTINFO
            {
                cbSize = (uint)Marshal.SizeOf<LASTINPUTINFO>()
            };
            if (GetLastInputInfo(ref lastInputInfo))
            {
                var idleTime = (uint)Environment.TickCount - lastInputInfo.dwTime;
                return idleTime > UserIdleThresholdMs;
            }
        }
        catch
        {
            // 忽略异常
        }

        return false;
    }

    /// <summary>执行平台特定优化</summary>
    private static void PerformPlatformSpecificOptimization(bool aggressive)
    {
        if (OperatingSystem.IsWindows())
        {
            WindowsMemoryOptimization(aggressive);
        }
        // Linux 和 macOS 的优化通过 GC 已经处理
    }

    #endregion

    #region 平台特定实现

    /// <summary>Windows平台优化（工作集调整）</summary>
    /// <param name="aggressive">是否使用激进模式（已禁用，因为会导致严重卡顿）</param>
    private static void WindowsMemoryOptimization(bool aggressive)
    {
        try
        {
            var processHandle = GetCurrentProcess();

            // 注意：EmptyWorkingSet 会导致大量页面错误，造成后续操作严重卡顿
            // 因此我们只使用 SetProcessWorkingSetSize 来提示系统可以回收内存
            // 这样既能降低内存占用，又不会导致严重的性能问题
            SetProcessWorkingSetSize(processHandle, (IntPtr)(-1), (IntPtr)(-1));
        }
        catch (Exception ex)
        {
            LoggerHelper.Info($"[内存管理]Windows内存优化失败: {ex.Message}");
        }
    }

    #endregion

    #region 内存信息获取

    /// <summary>获取当前进程内存占用（字节）</summary>
    private static long GetCurrentMemoryUsage()
    {
        try
        {
            return GC.GetTotalMemory(false);
        }
        catch
        {
            return 0;
        }
    }

    /// <summary>获取内存压力信息</summary>
    private static MemoryPressureInfo GetMemoryPressureInfo()
    {
        try
        {
            var gcMemoryInfo = GC.GetGCMemoryInfo();
            var totalMemory = GC.GetTotalMemory(false);

            // 计算内存负载百分比
            var memoryLoadPercentage = gcMemoryInfo.HighMemoryLoadThresholdBytes > 0
                ? (int)((double)gcMemoryInfo.MemoryLoadBytes / gcMemoryInfo.HighMemoryLoadThresholdBytes * 100)
                : 0;

            return new MemoryPressureInfo
            {
                TotalMemory = totalMemory,
                HeapSize = gcMemoryInfo.HeapSizeBytes,
                FragmentedBytes = gcMemoryInfo.FragmentedBytes,
                MemoryLoadBytes = gcMemoryInfo.MemoryLoadBytes,
                HighMemoryLoadThreshold = gcMemoryInfo.HighMemoryLoadThresholdBytes,
                MemoryLoadPercentage = Math.Min(100, Math.Max(0, memoryLoadPercentage)),
                PinnedObjectsCount = gcMemoryInfo.PinnedObjectsCount,
                Generation0Count = GC.CollectionCount(0),
                Generation1Count = GC.CollectionCount(1),
                Generation2Count = GC.CollectionCount(2)
            };
        }
        catch
        {
            return new MemoryPressureInfo
            {
                TotalMemory = GC.GetTotalMemory(false),
                MemoryLoadPercentage = 50 // 默认中等压力
            };
        }
    }

    /// <summary>内存压力信息</summary>
    private readonly struct MemoryPressureInfo
    {
        public long TotalMemory { get; init; }
        public long HeapSize { get; init; }
        public long FragmentedBytes { get; init; }
        public long MemoryLoadBytes { get; init; }
        public long HighMemoryLoadThreshold { get; init; }
        public int MemoryLoadPercentage { get; init; }
        public long PinnedObjectsCount { get; init; }
        public int Generation0Count { get; init; }
        public int Generation1Count { get; init; }
        public int Generation2Count { get; init; }
    }

    #endregion
}
