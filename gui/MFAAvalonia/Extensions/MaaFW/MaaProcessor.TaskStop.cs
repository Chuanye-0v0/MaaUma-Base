using Avalonia.Media;
using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

#pragma warning  disable CS4014 // 由于此调用不会等待，因此在此调用完成之前将会继续执行当前方法.
public partial class MaaProcessor
{
    #region 停止任务

    public void Stop(MFATask.MFATaskStatus status, bool finished = false, bool onlyStart = false,
        Action? action = null, bool queueCompleted = false)
    {
        EnqueueCommand(() => StopInternal(status, finished, onlyStart, queueCompleted, action));
    }

    private Task StopInternal(MFATask.MFATaskStatus status, bool finished, bool onlyStart,
        bool queueCompleted, Action? action)
    {
        using var logScope = BeginInstanceLogScope("StopTask", "Worker");
        ResetActionFailedCount();
        ClearTaskbarProgress();
        _taskQueueTotal = 0;

        lock (_stopLock)
        {
            LoggerHelper.Info("停止前状态：" + Status);
            if (Status == MFATask.MFATaskStatus.STOPPING)
                return Task.CompletedTask;
            Status = MFATask.MFATaskStatus.STOPPING;
            ViewModel?.SetAdbRecoverySelectionLock(false);
            DispatcherHelper.PostOnMainThread(() =>
            {
                if (ViewModel != null) ViewModel.ToggleEnable = false;
            });
            try
            {
                var isUpdateRelated = TaskQueue.Any(task => task.IsUpdateRelated);
                ViewModel?.SetCurrentTaskName(string.Empty);
                if (!ShouldProcessStop(finished))
                {
                    ToastHelper.Warn(LangKeys.NoTaskToStop.ToLocalization());

                    TaskQueue.Clear();
                    // No work was stopped; do not leave an idle instance STOPPING.
                    Status = status;
                    return Task.CompletedTask;
                }

                CancelOperations(status == MFATask.MFATaskStatus.STOPPED && !_agentStarted && _agentContexts.Count > 0);

                TaskQueue.Clear();

                ExecuteStopCore(finished, async () =>
                {
                    var stopResult = MaaJobStatus.Succeeded;

                    if (MaaTasker is { IsRunning: true, IsStopping: false } && status != MFATask.MFATaskStatus.FAILED && status != MFATask.MFATaskStatus.SUCCEEDED)
                    {

                        // 持续尝试停止直到返回 Succeeded
                        const int maxRetries = 10;
                        const int retryDelayMs = 500;

                        for (int i = 0; i < maxRetries; i++)
                        {
                            LoggerHelper.Info($"正在尝试停止任务执行器，第 {i + 1} 次。");
                            stopResult = AbortCurrentTasker();
                            LoggerHelper.Info($"第 {i + 1} 次停止任务执行器返回：{stopResult}，准备重试。");

                            if (stopResult == MaaJobStatus.Succeeded)
                                break;

                            await Task.Delay(retryDelayMs);
                        }

                    }
                    HandleStopResult(status, stopResult, onlyStart, queueCompleted, action, isUpdateRelated);
                    DispatcherHelper.PostOnMainThread(() =>
                    {
                        if (ViewModel != null) ViewModel.ToggleEnable = true;
                    });
                });
            }
            catch (Exception ex)
            {
                DispatcherHelper.PostOnMainThread(() =>
                {
                    if (ViewModel != null) ViewModel.ToggleEnable = true;
                });
                HandleStopException(ex);
            }
        }

        return Task.CompletedTask;
    }


    private void CancelOperations(bool killAgent = false)
    {
        SetWaitingForModal(false);
        _emulatorCancellationTokenSource?.SafeCancel();
        CancellationTokenSource.SafeCancel();
        if (killAgent)
        {
            AgentHelper.KillAllAgents(_agentContexts);
            _agentContexts = [];
        }
    }

    private bool ShouldProcessStop(bool finished)
    {
        return CancellationTokenSource?.IsCancellationRequested == false
            || finished;
    }

    private void ExecuteStopCore(bool finished, Action stopAction)
    {
        TaskManager.RunTaskAsync(() =>
        {
            if (!finished) DispatcherHelper.PostOnMainThread(() => AddLogByKey(LangKeys.Stopping, (IBrush?)null));

            stopAction.Invoke();

            DispatcherHelper.PostOnMainThread(() => Instances.RootViewModel.Idle = true);
        }, null, "停止maafw任务");
    }

    private MaaJobStatus AbortCurrentTasker()
    {
        if (MaaTasker == null)
            return MaaJobStatus.Succeeded;
        var status = MaaTasker.Stop().Wait();

        return status;
    }

    private void HandleStopResult(MFATask.MFATaskStatus status, MaaJobStatus success, bool onlyStart,
        bool queueCompleted = false, Action? action = null, bool isUpdateRelated = false)
    {
        if (success == MaaJobStatus.Succeeded)
        {
            // UMAA public stop guard: only a confirmed stop releases STOPPING.
            Status = status;
            DisplayTaskCompletionMessage(status, onlyStart, queueCompleted, action);
        }
        else if (success == MaaJobStatus.Invalid)
        {
            AddLog(LangKeys.StoppingInternalTask.ToLocalization(), (IBrush?)null);
        }
        else
        {
            ToastHelper.Error(LangKeys.StoppingFailed.ToLocalization());
        }
        if (isUpdateRelated)
        {
            VersionChecker.Check();
        }
        _tempTasks = [];
    }

    private void DisplayTaskCompletionMessage(MFATask.MFATaskStatus status, bool onlyStart = false,
        bool queueCompleted = false, Action? action = null)
    {
        if (Interlocked.Exchange(ref _stopCompletionMessageHandled, 1) == 1)
        {
            action?.Invoke();
            _startTime = null;
            return;
        }

        if (status == MFATask.MFATaskStatus.FAILED)
        {
            ToastHelper.Info(LangKeys.TaskFailed.ToLocalization());
            AddLogByKey(LangKeys.TaskFailed, (IBrush?)null);
            _ = MaaUmaNotifications.SendQueueResultAsync(false,_notificationQueueId);
            ExternalNotificationHelper.ExternalNotificationAsync(Instances.ExternalNotificationSettingsUserControlModel.EnabledCustom
                ? Instances.ExternalNotificationSettingsUserControlModel.CustomFailureText
                : LangKeys.TaskFailed.ToLocalization());

            if (queueCompleted && !onlyStart)
                HandleAfterTaskOperation();
        }
        else if (status == MFATask.MFATaskStatus.STOPPED)
        {
            TaskManager.RunTask(() =>
            {
                Task.Delay(400).ContinueWith(_ =>
                {

                    ToastHelper.Info(LangKeys.TaskStopped.ToLocalization());
                    AddLogByKey(LangKeys.TaskAbandoned, (IBrush?)null);
                });
            });
        }
        else
        {
            if (!onlyStart)
            {
                var list = _tempTasks.Count > 0 ? _tempTasks : ViewModel?.TaskItemViewModels.ToList() ?? new List<DragItemViewModel>();
                list.Where(t => t.IsCheckedWithNull == null && !t.IsTaskSupported).ToList().ForEach(d => d.IsCheckedWithNull = false);

                if (_startTime != null)
                {
                    var elapsedTime = DateTime.Now - (DateTime)_startTime;
                    ToastNotification.Show(LangKeys.TaskCompleted.ToLocalization(), LangKeys.TaskAllCompletedWithTime.ToLocalizationFormatted(false, ((int)elapsedTime.TotalHours).ToString(),
                        ((int)elapsedTime.TotalMinutes % 60).ToString(), ((int)elapsedTime.TotalSeconds % 60).ToString()));
                }
                else
                {
                    ToastNotification.Show(LangKeys.TaskCompleted.ToLocalization());
                }
            }

            if (_startTime != null)
            {
                var elapsedTime = DateTime.Now - (DateTime)_startTime;
                AddLogByKey(LangKeys.TaskAllCompletedWithTime, (IBrush?)null, true, true, ((int)elapsedTime.TotalHours).ToString(),
                    ((int)elapsedTime.TotalMinutes % 60).ToString(), ((int)elapsedTime.TotalSeconds % 60).ToString());
            }
            else
            {
                AddLogByKey(LangKeys.TaskAllCompleted, (IBrush?)null);
            }
            if (!onlyStart)
            {
                _ = MaaUmaNotifications.SendQueueResultAsync(true,_notificationQueueId);
                ExternalNotificationHelper.ExternalNotificationAsync(Instances.ExternalNotificationSettingsUserControlModel.EnabledCustom
                    ? Instances.ExternalNotificationSettingsUserControlModel.CustomSuccessText
                    : LangKeys.TaskAllCompleted.ToLocalization());
                HandleAfterTaskOperation();
            }
        }
        action?.Invoke();
        _startTime = null;
    }

    public void HandleAfterTaskOperation()
    {
        var afterTask = InstanceConfiguration.GetValue(ConfigurationKeys.AfterTask, "None");
        switch (afterTask)
        {
            case "CloseMFA":
                Instances.ShutdownApplication();
                break;
            case "CloseEmulator":
                CloseSoftware(this);
                break;
            case "CloseEmulatorAndMFA":
                CloseSoftwareAndMFA(this);
                break;
            case "ShutDown":
                Instances.ShutdownSystem();
                break;
            case "ShutDownOnce":
                InstanceConfiguration.SetValue(ConfigurationKeys.AfterTask, "None");
                Instances.ShutdownSystem();
                break;
            case "CloseEmulatorAndRestartMFA":
                CloseSoftwareAndRestartMFA(this);
                break;
            case "RestartPC":
                Instances.RestartSystem();
                break;
        }
    }

    public static void CloseSoftwareAndRestartMFA(MaaProcessor? processor = null)
    {
        CloseSoftware(processor);
        Instances.RestartApplication();
    }

    public static void CloseSoftware(MaaProcessor? processor)
    {
        CloseSoftwareInternal(processor, null);
    }

    public static void CloseSoftware(Action? action = null)
    {
        CloseSoftwareInternal(null, action);
    }

    public static void CloseSoftware(MaaProcessor? processor, Action? action)
    {
        CloseSoftwareInternal(processor, action);
    }

    private static void CloseSoftwareInternal(MaaProcessor? processor, Action? action)
    {
        processor ??= MaaProcessorManager.Instance.Current;
        if (processor.ViewModel?.CurrentController == MaaControllerTypes.Adb)
        {
            EmulatorHelper.KillEmulatorModeSwitcher(processor);
        }
        else if (processor.ViewModel?.CurrentController == MaaControllerTypes.Win32)
        {
            if (OperatingSystem.IsWindows())
            {
                var hwnd = processor.Config.DesktopWindow.HWnd;
                var closedByHwnd = ProcessHelper.CloseProcessesByHWnd(hwnd);

                if (!closedByHwnd)
                {
                    if (_softwareProcess != null && !_softwareProcess.HasExited)
                    {
                        _softwareProcess.Kill();
                    }
                    else
                    {
                        ProcessHelper.CloseProcessesByName(processor.Config.DesktopWindow.Name, processor.InstanceConfiguration.GetValue(ConfigurationKeys.EmulatorConfig, string.Empty));
                        _softwareProcess = null;
                    }
                }
            }
        }
        processor.Stop(MFATask.MFATaskStatus.STOPPED);
        action?.Invoke();
    }

    public static void CloseSoftwareAndMFA(MaaProcessor? processor = null)
    {
        CloseSoftware(processor, Instances.ShutdownApplication);
    }

    private void HandleStopException(Exception ex)
    {
        LoggerHelper.Error($"停止操作失败：{ex.Message}");
        ToastHelper.Error(LangKeys.StoppingFailed.ToLocalization());
    }

    #endregion
}
