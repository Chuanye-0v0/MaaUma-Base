using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region 属性

    public void SetTasker(MaaTasker? maaTasker = null, bool requireAllStopped = false)
    {
        ResetActionFailedCount();
        if (maaTasker == null)
        {
            var oldTasker = MaaTasker;
            MaaTasker = null; // 先设置为 null，防止重复释放
            var taskerStopped = true;

            if (oldTasker != null)
            {
                try
                {
                    // 使用超时机制避免无限等待，最多等待 5 秒
                    var stopTask = Task.Run(() => oldTasker.Stop().Wait());
                    if (!stopTask.Wait(TimeSpan.FromSeconds(5)))
                    {
                        taskerStopped = false;
                        LoggerHelper.Warning("停止 MaaTasker 超时：已等待 5 秒。");
                    }
                    else if (stopTask.IsFaulted)
                    {
                        taskerStopped = false;
                        LoggerHelper.Warning($"停止 MaaTasker 内部任务失败：{stopTask.Exception?.GetBaseException().Message}");
                    }
                }
                catch (Exception e)
                {
                    taskerStopped = false;
                    LoggerHelper.Warning($"停止 MaaTasker 失败：{e.Message}");
                }
            }

            _agentStarted = false;
            // Agent contexts can outlive MaaTasker after an earlier partial cleanup. Always
            // terminate them, even when MaaTasker is already null.
            var agentsStopped = AgentHelper.KillAllAgents(_agentContexts, oldTasker);
            ViewModel?.SetConnected(false);
            var screenshotTaskerStopped = DetachScreenshotTasker(requireAllStopped);

            if (requireAllStopped && (!taskerStopped || !agentsStopped || !screenshotTaskerStopped))
                throw new InvalidOperationException("更新前未能停止所有 MaaTasker、截图 Tasker 或 Agent 进程。");
        }
        else if (maaTasker != null)
        {
            MaaTasker = maaTasker;
            DetachScreenshotTasker();
            ResetScreencapFailureLogFlags();
        }
    }

    private bool DetachScreenshotTasker(bool requireStopped = false)
    {
        MaaTasker? screenshotTasker;
        Task<MaaTasker?>? initTask;
        lock (_screenshotTaskerInitLock)
        {
            _screenshotTaskerGeneration++;
            screenshotTasker = _screenshotTasker;
            _screenshotTasker = null;
            initTask = _screenshotTaskerInitTask;
            _screenshotTaskerInitTask = null;
        }

        if (!requireStopped)
        {
            QueueDetachedScreenshotTasker(screenshotTasker);
            return true;
        }

        var taskersToStop = new List<MaaTasker>();
        AddUniqueScreenshotTasker(taskersToStop, screenshotTasker);

        List<DetachedScreenshotTaskerRecord> detachedSnapshot;
        lock (_detachedScreenshotTaskersLock)
        {
            detachedSnapshot = _detachedScreenshotTaskers.ToList();
            _detachedScreenshotTaskers.Clear();
        }
        foreach (var record in detachedSnapshot)
            AddUniqueScreenshotTasker(taskersToStop, record.Tasker);

        var allStopped = true;
        if (initTask != null)
        {
            try
            {
                if (!initTask.Wait(TimeSpan.FromSeconds(5)))
                {
                    allStopped = false;
                    LoggerHelper.Warning("等待截图 Tasker 初始化结束超时：已等待 5 秒。");
                }
                else if (initTask.Status == TaskStatus.RanToCompletion)
                {
                    AddUniqueScreenshotTasker(taskersToStop, initTask.Result);
                }
                else if (initTask.IsFaulted)
                {
                    LoggerHelper.Warning($"截图 Tasker 初始化失败：{initTask.Exception?.GetBaseException().Message}");
                }
            }
            catch (Exception ex)
            {
                allStopped = false;
                LoggerHelper.Warning($"等待截图 Tasker 初始化结束失败：{ex.Message}");
            }
        }

        foreach (var tasker in taskersToStop)
        {
            if (StopAndDisposeScreenshotTasker(tasker)) continue;
            allStopped = false;
            QueueDetachedScreenshotTasker(tasker);
        }

        return allStopped;
    }

    private static void AddUniqueScreenshotTasker(List<MaaTasker> taskers, MaaTasker? tasker)
    {
        if (tasker != null && taskers.All(existing => !ReferenceEquals(existing, tasker)))
            taskers.Add(tasker);
    }

    private void QueueDetachedScreenshotTasker(MaaTasker? screenshotTasker)
    {
        if (screenshotTasker == null)
            return;

        lock (_detachedScreenshotTaskersLock)
        {
            if (_detachedScreenshotTaskers.Any(record => ReferenceEquals(record.Tasker, screenshotTasker)))
                return;
            _detachedScreenshotTaskers.Add(new DetachedScreenshotTaskerRecord
            {
                Tasker = screenshotTasker
            });
        }
        EnsureDetachedScreenshotTaskerCleanupLoop();
        LoggerHelper.Warning("主连接上下文已变化，旧截图任务执行器已脱钩，等待按新连接重建。");
    }

    private bool StopAndDisposeScreenshotTasker(MaaTasker screenshotTasker)
    {
        try
        {
            var stopTask = Task.Run(() =>
            {
                if (screenshotTasker.IsStopping)
                    throw new InvalidOperationException("截图 Tasker 仍处于停止过程中。");
                if (screenshotTasker.IsRunning && !screenshotTasker.IsStopping)
                    screenshotTasker.Stop().Wait();
            });
            if (!stopTask.Wait(TimeSpan.FromSeconds(5)))
            {
                LoggerHelper.Warning("停止截图 Tasker 超时：已等待 5 秒。");
                return false;
            }
            if (stopTask.IsFaulted)
            {
                LoggerHelper.Warning($"停止截图 Tasker 失败：{stopTask.Exception?.GetBaseException().Message}");
                return false;
            }

            screenshotTasker.Dispose();
            return true;
        }
        catch (ObjectDisposedException)
        {
            return true;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"停止或释放截图 Tasker 失败：{ex.Message}");
            return false;
        }
    }

    private void EnsureDetachedScreenshotTaskerCleanupLoop()
    {
        lock (_detachedScreenshotTaskersLock)
        {
            if (_detachedScreenshotCleanupTask is { IsCompleted: false })
                return;

            _detachedScreenshotCleanupCancellationTokenSource?.Cancel();
            _detachedScreenshotCleanupCancellationTokenSource?.Dispose();
            _detachedScreenshotCleanupCancellationTokenSource = new CancellationTokenSource();
            var token = _detachedScreenshotCleanupCancellationTokenSource.Token;
            _detachedScreenshotCleanupTask = Task.Run(() => CleanupDetachedScreenshotTaskersLoopAsync(token), token);
        }
    }

    private async Task CleanupDetachedScreenshotTaskersLoopAsync(CancellationToken token)
    {
        while (!token.IsCancellationRequested)
        {
            List<DetachedScreenshotTaskerRecord> snapshot;
            lock (_detachedScreenshotTaskersLock)
            {
                snapshot = _detachedScreenshotTaskers.ToList();
            }

            if (snapshot.Count == 0)
                return;

            var nowUtc = DateTime.UtcNow;
            foreach (var record in snapshot)
            {
                token.ThrowIfCancellationRequested();
                if (record.NextCleanupAttemptUtc > nowUtc)
                    continue;

                if (TryDisposeDetachedScreenshotTasker(record))
                {
                    lock (_detachedScreenshotTaskersLock)
                    {
                        _detachedScreenshotTaskers.Remove(record);
                    }
                }
                else
                {
                    record.Attempts++;
                    var delaySeconds = Math.Min(60, 15 + record.Attempts * 10);
                    record.NextCleanupAttemptUtc = DateTime.UtcNow.AddSeconds(delaySeconds);
                }
            }

            await Task.Delay(TimeSpan.FromSeconds(5), token);
        }
    }

    private bool TryDisposeDetachedScreenshotTasker(DetachedScreenshotTaskerRecord record)
    {
        var screenshotTasker = record.Tasker;

        try
        {
            if (screenshotTasker.IsStopping)
                return false;

            if (screenshotTasker.IsRunning)
            {
                LoggerHelper.Info("延迟回收旧截图任务执行器：检测到仍在运行，稍后重试。");
                return false;
            }
        }
        catch (ObjectDisposedException)
        {
            return true;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"检查旧截图任务执行器状态失败：{ex.Message}");
            return false;
        }

        try
        {
            screenshotTasker.Dispose();
            LoggerHelper.Info("延迟回收旧截图任务执行器成功。");
            return true;
        }
        catch (ObjectDisposedException)
        {
            return true;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"延迟回收旧截图任务执行器失败：{ex.Message}");
            return false;
        }
    }

    private void DisposeScreenshotTasker()
    {
        ResetLiveViewScreencapJob();
        DetachScreenshotTasker(requireStopped: true);
    }

    #endregion
}
