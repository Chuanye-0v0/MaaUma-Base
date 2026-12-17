using Avalonia.Media;
using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using Microsoft.WindowsAPICodePack.Taskbar;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Brushes = Avalonia.Media.Brushes;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    private void EnsureCommandThread()
    {
        if (_commandThread != null)
            return;

        lock (_commandThreadLock)
        {
            if (_commandThread != null)
                return;

            _commandThread = new Thread(CommandLoop)
            {
                IsBackground = true,
                Name = $"MaaProcessor-{InstanceId}-Command"
            };
            _commandThread.Start();
        }
    }

    private void CommandLoop()
    {
        try
        {
            foreach (var command in _commandQueue.GetConsumingEnumerable(_commandThreadCts.Token))
            {
                try
                {
                    using var logScope = BeginInstanceLogScope("CommandLoop", "Worker");
                    command().GetAwaiter().GetResult();
                }
                catch (OperationCanceledException)
                {
                    // Canceling one queued command leaves the worker available for the next.
                    continue;
                }
                catch (Exception ex)
                {
                    LoggerHelper.Error($"停止窗口焦点监听失败：reason={ex.Message}", ex);
                }
            }
        }
        catch (OperationCanceledException)
        {
            LoggerHelper.Debug("命令队列监听已取消。");
        }
        catch (ObjectDisposedException)
        {
            LoggerHelper.Debug("命令队列已释放，结束监听。");
        }
    }

    private void EnqueueCommand(Func<Task> command)
    {
        if (_commandThreadCts.IsCancellationRequested || _commandQueue.IsAddingCompleted)
        {
            LoggerHelper.Info("命令队列已停止，已忽略本次请求。");
            return;
        }

        EnsureCommandThread();
        _commandQueue.Add(command);
    }

    private void StopCommandThread()
    {
        lock (_commandThreadLock)
        {
            if (_commandThread == null)
                return;

            try
            {
                _commandThreadCts.Cancel();
                _commandQueue.CompleteAdding();
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"停止命令线程失败：{ex.Message}");
            }
        }
    }
    #region 开始任务

    private void MeasureExecutionTime(Action methodToMeasure)
    {
        var stopwatch = Stopwatch.StartNew();

        methodToMeasure();

        stopwatch.Stop();
        long elapsedMilliseconds = stopwatch.ElapsedMilliseconds;

        switch (elapsedMilliseconds)
        {
            case >= 800:
                AddLogByKey(LangKeys.ScreencapErrorTip, BrushHelper.ConvertToBrush("DarkGoldenrod"), false, true, elapsedMilliseconds.ToString(),
                    ScreenshotType());
                break;

            case >= 400:
                AddLogByKey(LangKeys.ScreencapWarningTip, BrushHelper.ConvertToBrush("DarkGoldenrod"), false, true, elapsedMilliseconds.ToString(),
                    ScreenshotType());
                break;

            default:
                AddLogByKey(LangKeys.ScreencapCost, (IBrush?)null, true, false, elapsedMilliseconds.ToString(),
                    ScreenshotType());
                break;
        }
    }

    private async Task MeasureExecutionTimeAsync(Func<Task> methodToMeasure)
    {
        const int sampleCount = 2;
        long totalElapsed = 0;

        long min = 10000;
        long max = 0;
        for (int i = 0; i < sampleCount; i++)
        {
            var sw = Stopwatch.StartNew();
            await methodToMeasure();
            sw.Stop();
            min = Math.Min(min, sw.ElapsedMilliseconds);
            max = Math.Max(max, sw.ElapsedMilliseconds);
            totalElapsed += sw.ElapsedMilliseconds;
        }

        var avgElapsed = totalElapsed / sampleCount;

        switch (avgElapsed)
        {
            case >= 800:
                AddLogByKey(LangKeys.ScreencapErrorTip, BrushHelper.ConvertToBrush("DarkGoldenrod"), false, false, avgElapsed.ToString(),
                    ScreenshotType());
                break;

            case >= 400:
                AddLogByKey(LangKeys.ScreencapWarningTip, BrushHelper.ConvertToBrush("DarkGoldenrod"), false, false, avgElapsed.ToString(),
                    ScreenshotType());
                break;

            default:
                AddLogByKey(LangKeys.ScreencapCost, (IBrush?)null, true, false, avgElapsed.ToString(),
                    ScreenshotType());
                break;
        }
    }

    public void Start(bool onlyStart = false, bool checkUpdate = false)
    {
        if (!TryBeginTaskRun())
        {
            LoggerHelper.Info("任务启动请求已忽略：当前已有任务链正在启动或运行。");
            return;
        }
        EnqueueCommand(() => StartInternal(null, onlyStart, checkUpdate));
    }

    public void Start(List<DragItemViewModel> dragItemViewModels, bool onlyStart = false, bool checkUpdate = false, bool ignoreCheckedState = false)
    {
        if (!TryBeginTaskRun())
        {
            LoggerHelper.Info("任务启动请求已忽略：当前已有任务链正在启动或运行。");
            return;
        }
        EnqueueCommand(() => StartInternal(dragItemViewModels, onlyStart, checkUpdate, ignoreCheckedState));
    }

    private Task StartInternal(List<DragItemViewModel>? dragItemViewModels, bool onlyStart, bool checkUpdate, bool ignoreCheckedState = false)
    {
        using var logScope = BeginInstanceLogScope("StartTask", "Worker");
        // 保存当前的任务列表，以便在重新加载时保留用户调整的顺序和 check 状态
        var currentTasks = new Collection<DragItemViewModel>(ViewModel?.TaskItemViewModels.ToList() ?? new List<DragItemViewModel>());

        if (InitializeData(currentTasks))
        {
            List<DragItemViewModel> tasks;
            if (dragItemViewModels == null)
            {
                tasks = FilterExecutableTasks(ViewModel?.TaskItemViewModels);
            }
            else
            {
                tasks = FilterExecutableTasks(dragItemViewModels, ignoreCheckedState);
            }

            _ = RunTaskChainAsync(tasks, onlyStart, checkUpdate);
            return Task.CompletedTask;
        }

        EndTaskRun();
        return Task.CompletedTask;
    }

    private bool TryBeginTaskRun()
    {
        if (Interlocked.CompareExchange(ref _isTaskRunActive, 1, 0) != 0)
            return false;

        DispatcherHelper.PostOnMainThread(() =>
        {
            if (ViewModel != null)
                ViewModel.IsRunning = true;
        });
        return true;
    }

    private void EndTaskRun()
    {
        Interlocked.Exchange(ref _isTaskRunActive, 0);
        DispatcherHelper.PostOnMainThread(() =>
        {
            if (ViewModel != null)
                ViewModel.IsRunning = TaskQueue.Count > 0;
        });
    }

    private async Task RunTaskChainAsync(List<DragItemViewModel> tasks, bool onlyStart, bool checkUpdate)
    {
        try
        {
            await StartTask(tasks, onlyStart, checkUpdate);
        }
        catch (OperationCanceledException)
        {
            Status = MFATask.MFATaskStatus.STOPPED;
        }
        catch (Exception ex)
        {
            Status = MFATask.MFATaskStatus.FAILED;
            LoggerHelper.Error($"任务链执行异常：reason={ex.Message}", ex);
            if(ex is UmaPublicRuntime.DailyRuntimeDirectoryException runtimeFailure) {
                AddLog(runtimeFailure.Message,Brushes.OrangeRed,changeColor:false);
                if(!UmaPublicRuntime.RecordDailyRuntimeFailure(runtimeFailure))
                    AddLog("本地失败报告也无法写入；请提供上面的错误提示。",Brushes.OrangeRed,changeColor:false);
            }
            Stop(Status, true, onlyStart);
        }
        finally
        {
            EndTaskRun();
        }
    }

    private List<DragItemViewModel> FilterExecutableTasks(IEnumerable<DragItemViewModel>? source, bool ignoreCheckedState = false)
    {
        var currentResourceName = ViewModel?.CurrentResource;
        var currentControllerName = ViewModel?.GetCurrentControllerName();

        return source?
                .Where(task =>
                {
                    if (task.IsResourceOptionItem)
                    {
                        return false;
                    }

                    var isSupported = task.SupportsResource(currentResourceName)
                        && task.SupportsController(currentControllerName);

                    task.IsResourceSupported = task.SupportsResource(currentResourceName);
                    task.IsControllerSupported = task.SupportsController(currentControllerName);
                    task.IsTaskSupported = isSupported;

                    return (ignoreCheckedState || task.IsChecked || task.IsCheckedWithNull == null) && isSupported;
                })
                .ToList()
            ?? new List<DragItemViewModel>();
    }

    public async Task StartTask(List<DragItemViewModel>? tasks, bool onlyStart = false, bool checkUpdate = false)
    {
        using var logScope = BeginInstanceLogScope("ExecuteTaskQueue", "Worker");
        ResetActionFailedCount();
        Interlocked.Exchange(ref _stopCompletionMessageHandled, 0);
        _notificationQueueId=Guid.NewGuid().ToString("N");
        Status = MFATask.MFATaskStatus.NOT_STARTED;
        CancellationTokenSource = new CancellationTokenSource();

        _startTime = DateTime.Now;

        var token = CancellationTokenSource.Token;

        // A python-for-android Agent runs in a separate process. Android may reclaim
        // that service after the previous run moved MFA behind the target game while
        // the controller itself remains connected. Recreate the complete tasker/Agent
        // session for each user-started queue so a stale ZeroMQ client is never reused.
        if (!onlyStart
            && OperatingSystem.IsAndroid()
            && PlatformAgentFactory.Start != null
            && AgentHelper.HasAgentConfigs(Interface?.Agent)
            && MaaTasker != null)
        {
            LoggerHelper.Info("Android Agent session will be recreated before this task queue.");
            SetTasker();
        }

        var runId = 0L;
        string? queueGeneration = null;
        if (!onlyStart)
        {
            tasks ??= new List<DragItemViewModel>();
            _tempTasks = tasks;
            runId = ViewModel?.BeginTaskRun(tasks) ?? 0;
            LoggerHelper.Info($"准备执行任务队列：任务数量={tasks.Count}");
            try
            {
                var taskAndParams = tasks.Select((task, index) => CreateNodeAndParam(task, index + 1, runId)).ToList();
                queueGeneration = await UmaPublicRuntime.PrepareQueue(taskAndParams, Config.AdbDevice.AdbPath, Config.AdbDevice.AdbSerial, InstanceId);
                InitializeConnectionTasksAsync(token);
                AddCoreTasksAsync(taskAndParams, token);
            }
            catch
            {
                ViewModel?.FinalizeTaskRun(runId);
                throw;
            }
        }

        AddPostTasksAsync(onlyStart, checkUpdate, token);
        _taskQueueTotal = TaskQueue.Count;
        if (_taskQueueTotal > 0)
        {
            SetTaskbarProgress(0, _taskQueueTotal);
        }
        else
        {
            ClearTaskbarProgress();
        }

        if (!onlyStart)
        {
            var telemetryTaskNames = (tasks ?? [])
                .Select(task => task.InterfaceItem?.Name ?? task.Name ?? "unknown")
                .ToList();
            var controllerType = ViewModel?.CurrentController ?? MaaControllerTypes.None;
            TelemetryService.StartRun(
                InstanceId,
                telemetryTaskNames,
                ViewModel?.GetCurrentControllerName(),
                controllerType.ToJsonKey());
        }

        try
        {
            await TaskManager.RunTaskAsync(async () =>
            {
                var queueResult = await ExecuteTasks(token, queueGeneration);
                Stop(Status, true, onlyStart, queueCompleted: queueResult.QueueCompleted);
            }, token: token, name: "启动任务");
        }
        finally
        {
            if (!onlyStart)
            {
                TelemetryService.FinishRun(InstanceId, Status);
                ViewModel?.FinalizeTaskRun(runId);
            }
        }

    }

    private readonly record struct TaskQueueResult(bool QueueCompleted);

    async private Task<TaskQueueResult> ExecuteTasks(CancellationToken token, string? queueGeneration)
    {
        var completedWithFailures = false;
        while (!token.IsCancellationRequested && TaskQueue.TryDequeue(out var task))
        {
            // 等待 modal 弹窗确认（display=modal 时任务队列暂停推进）
            while (_isWaitingForModal && !token.IsCancellationRequested)
            {
                await Task.Delay(100, token);
            }
            if (token.IsCancellationRequested) break;

            var result = await task.Run(token);
            // A stopped agent rejects all remaining nodes before dispatch.
            // Leave them queued for FinalizeTaskRun to mark as skipped.
            if (task.Type == MFATask.MFATaskType.MAAFW
                && TaskQueue.Any(next => next.Type == MFATask.MFATaskType.MAAFW)
                && UmaPublicRuntime.IsQueueStopped(queueGeneration))
            {
                Status = result.Status == MFATask.MFATaskStatus.FAILED || completedWithFailures
                    ? MFATask.MFATaskStatus.FAILED
                    : MFATask.MFATaskStatus.STOPPED;
                return new TaskQueueResult(false);
            }

            if (result.Status == MFATask.MFATaskStatus.FAILED)
            {
                completedWithFailures = true;
                if (result.ContinueQueue)
                    continue;
            }

            if (result.Status != MFATask.MFATaskStatus.SUCCEEDED)
            {
                Status = result.Status;
                return new TaskQueueResult(false);
            }
        }
        if (Status == MFATask.MFATaskStatus.NOT_STARTED)
            Status = token.IsCancellationRequested
                ? MFATask.MFATaskStatus.STOPPED
                : completedWithFailures
                    ? MFATask.MFATaskStatus.FAILED
                    : MFATask.MFATaskStatus.SUCCEEDED;

        return new TaskQueueResult(!token.IsCancellationRequested);
    }


    private void AddCoreTasksAsync(List<NodeAndParam> taskAndParams, CancellationToken token)
    {
        foreach (var task in taskAndParams)
        {
            TaskQueue.Enqueue(CreateMaaFWTask(task.Name,
                async () =>
                {
                    token.ThrowIfCancellationRequested();
                    // if (task.Tasks != null)
                    //     NodeDictionary = task.Tasks;
                    return await TryRunTasksAsync(MaaTasker, task.Entry, task.Param, token);
                }, task.Count ?? 1, task.SourceItem, task.RunId
            ));
        }
    }

    async private Task<MaaJobStatus> TryRunTasksAsync(MaaTasker? maa, string? task, string? param, CancellationToken token)
    {
        if (maa == null || task == null) return MaaJobStatus.Invalid;

        var job = maa.AppendTask(task, param ?? "{}");
        TelemetryService.SetActiveTaskId(InstanceId, job.Id);
        return await TaskManager.RunTaskAsync(() => job.Wait(), token, (ex) => throw ex,
            name: "队列任务", catchException: true, shouldLog: false);
    }

    async private Task RunScript(string str = "Prescript")
    {
        await ScriptRunner.RunScriptAsync(str, InstanceConfiguration);
    }

    private void AddPostTasksAsync(bool onlyStart, bool checkUpdate, CancellationToken token)
    {
        if (!onlyStart)
        {
            TaskQueue.Enqueue(CreateMFATask(LangKeys.Postscript.ToLocalization(), async () =>
            {
                await TaskManager.RunTaskAsync(async () => await RunScript("Post-script"), token: token, name: "启动附加结束脚本");
            }));
        }
        if (checkUpdate)
        {
            TaskQueue.Enqueue(CreateMFATask(LangKeys.CheckUpdate.ToLocalization(), async () =>
            {
                await VersionChecker.CheckAsync();
            }, isUpdateRelated: true));
        }
    }

    private MFATask CreateMaaFWTask(string? name, Func<Task<MaaJobStatus>> action, int count = 1,
        DragItemViewModel? sourceItem = null, long runId = 0)
    {
        return new MFATask
        {
            Name = name,
            Count = count,
            Type = MFATask.MFATaskType.MAAFW,
            MaaAction = action,
            OwnerViewModel = ViewModel,
            SourceItem = sourceItem,
            RunId = runId,
            ContinueOnError = InstanceConfiguration.GetValue(ConfigurationKeys.ContinueRunningWhenError, true)
        };
    }

    private MFATask CreateMFATask(string? name, Func<Task> action, bool isUpdateRelated = false)
    {
        return new MFATask
        {
            IsUpdateRelated = isUpdateRelated,
            Name = name,
            Type = MFATask.MFATaskType.MFA,
            Action = action,
            OwnerViewModel = ViewModel
        };
    }

    private static void SetTaskbarProgress(int completed, int total)
    {
        TryUpdateTaskbar(taskbar =>
        {
            taskbar.SetProgressState(TaskbarProgressBarState.Normal);
            taskbar.SetProgressValue(completed, total);
        });
    }

    private static void ClearTaskbarProgress()
    {
        TryUpdateTaskbar(taskbar => taskbar.SetProgressState(TaskbarProgressBarState.NoProgress));
    }

    private static void TryUpdateTaskbar(Action<TaskbarManager> update)
    {
        if (!OperatingSystem.IsWindows())
            return;

        try
        {
            update(TaskbarManager.Instance);
        }
        catch (Exception ex) when (ex is System.Runtime.InteropServices.ExternalException or InvalidOperationException or NotSupportedException)
        {
            LoggerHelper.Debug($"任务栏进度暂不可用：{ex.Message}");
        }
        catch (Exception ex)
        {
            // Optional shell integration must never interrupt the task queue.
            LoggerHelper.Warning($"更新任务栏进度失败：{ex.Message}");
        }
    }

    #endregion
}
