using Avalonia.Threading;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    private readonly DispatcherTimer _taskRunElapsedTimer;
    private long _taskRunId;

    private void OnTaskQueueCountChanged(object? sender, ObservableQueue<MFATask>.CountChangedEventArgs e)
    {
        DispatcherHelper.RunOnMainThread(() =>
        {
            var stopRequested = Processor.CancellationTokenSource?.IsCancellationRequested == true;
            IsRunning = e.NewValue > 0 || (Processor.IsTaskRunActive && !stopRequested);
        });
    }

    public bool Idle => !IsRunning;

    public long BeginTaskRun(IReadOnlyCollection<DragItemViewModel> tasks)
    {
        return DispatcherHelper.RunOnMainThread(() =>
        {
            var runId = Interlocked.Increment(ref _taskRunId);
            _taskRunElapsedTimer.Stop();

            foreach (var item in TaskItemViewModels)
            {
                item.RunId = runId;
                item.RunState = TaskRunState.None;
                item.RunElapsed = TimeSpan.Zero;
                item.RunStartedAt = null;
                item.CompletedRunCount = 0;
                item.TotalRunCount = 0;
                item.RunErrorMessage = null;
            }

            foreach (var item in tasks.Where(item => !item.IsResourceOptionItem))
            {
                item.RunId = runId;
                item.RunState = TaskRunState.Queued;
                item.TotalRunCount = item.InterfaceItem?.Repeatable == true
                    ? item.InterfaceItem.RepeatCount ?? 1
                    : 1;
            }

            PublishPlatformRunProgress(runId, LangKeys.Running.ToLocalization());
            return runId;
        });
    }

    public void MarkTaskRunning(DragItemViewModel? item, long runId)
    {
        UpdateTaskRunState(item, runId, task =>
        {
            if (task.RunState == TaskRunState.Running)
                return;

            task.RunState = TaskRunState.Running;
            task.RunStartedAt = DateTimeOffset.UtcNow - task.RunElapsed;
            _taskRunElapsedTimer.Start();
            PublishPlatformRunProgress(runId, LangKeys.Running.ToLocalization());
        });
    }

    public void MarkTaskIterationCompleted(DragItemViewModel? item, long runId)
    {
        UpdateTaskRunState(item, runId, task =>
        {
            task.CompletedRunCount++;
            PublishPlatformRunProgress(runId, LangKeys.Running.ToLocalization());
        });
    }

    public void MarkTaskSucceeded(DragItemViewModel? item, long runId)
    {
        CompleteTaskRun(item, runId, TaskRunState.Succeeded, null);
    }

    public void MarkTaskFailed(DragItemViewModel? item, long runId, string? errorMessage = null)
    {
        CompleteTaskRun(item, runId, TaskRunState.Failed, errorMessage);
    }

    public void MarkTaskStopped(DragItemViewModel? item, long runId)
    {
        CompleteTaskRun(item, runId, TaskRunState.Stopped, null);
    }

    public void FinalizeTaskRun(long runId)
    {
        DispatcherHelper.RunOnMainThread(() =>
        {
            foreach (var item in TaskItemViewModels.Where(item => item.RunId == runId))
            {
                if (item.RunState == TaskRunState.Queued)
                    item.RunState = TaskRunState.Skipped;
                else if (item.RunState == TaskRunState.Running)
                    CompleteTaskRunCore(item, TaskRunState.Stopped, null);
            }

            StopTaskRunElapsedTimerIfIdle();
            PlatformRunProgress.Stop?.Invoke(Processor.InstanceId);
        });
    }

    private void PublishPlatformRunProgress(long runId, string state)
    {
        if (!OperatingSystem.IsAndroid() || runId <= 0)
            return;
        var runTasks = TaskItemViewModels
            .Where(item => item.RunId == runId && !item.IsResourceOptionItem)
            .ToList();
        var completed = runTasks.Count(item => item.RunState is
            TaskRunState.Succeeded or TaskRunState.Failed or TaskRunState.Stopped or TaskRunState.Skipped);
        var current = runTasks.FirstOrDefault(item => item.RunState == TaskRunState.Running);
        var currentName = current?.InterfaceItem?.Name ?? current?.Name ?? CurrentTaskName ?? string.Empty;
        PlatformRunProgress.Update?.Invoke(new RunProgressSnapshot(
            Processor.InstanceId,
            MaaProcessor.Interface?.Name ?? "MFA",
            state,
            LanguageHelper.GetLocalizedString(currentName),
            completed,
            runTasks.Count,
            runTasks.Count == 0));
    }

    private void CompleteTaskRun(DragItemViewModel? item, long runId, TaskRunState state, string? errorMessage)
    {
        UpdateTaskRunState(item, runId, task =>
        {
            CompleteTaskRunCore(task, state, errorMessage);
            StopTaskRunElapsedTimerIfIdle();
            PublishPlatformRunProgress(runId, LangKeys.Running.ToLocalization());
        });
    }

    private static void CompleteTaskRunCore(DragItemViewModel item, TaskRunState state, string? errorMessage)
    {
        if (item.RunStartedAt is { } startedAt)
            item.RunElapsed = DateTimeOffset.UtcNow - startedAt;

        item.RunStartedAt = null;
        item.RunErrorMessage = errorMessage;
        item.RunState = state;
    }

    private void UpdateTaskRunState(DragItemViewModel? item, long runId, Action<DragItemViewModel> update)
    {
        if (item == null)
            return;

        DispatcherHelper.RunOnMainThread(() =>
        {
            if (item.RunId == runId && runId == Volatile.Read(ref _taskRunId))
                update(item);
        });
    }

    private void OnTaskRunElapsedTimerTick(object? sender, EventArgs e)
    {
        var now = DateTimeOffset.UtcNow;
        var hasRunningTask = false;
        foreach (var item in TaskItemViewModels)
        {
            if (item.RunState != TaskRunState.Running || item.RunStartedAt is not { } startedAt)
                continue;

            item.RunElapsed = now - startedAt;
            hasRunningTask = true;
        }

        if (!hasRunningTask)
            _taskRunElapsedTimer.Stop();
    }

    private void StopTaskRunElapsedTimerIfIdle()
    {
        if (TaskItemViewModels.All(item => item.RunState != TaskRunState.Running))
            _taskRunElapsedTimer.Stop();
    }
}
