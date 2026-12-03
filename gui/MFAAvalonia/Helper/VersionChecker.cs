using Avalonia.Controls.Notifications;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using SukiUI.Dialogs;
using SukiUI.Toasts;
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

#pragma warning  disable CS4014 // 由于此调用不会等待，因此在此调用完成之前将会继续执行当前方法。
public static partial class VersionChecker
{
    private const string ResourceUpdateDebugEnv = "MFA_DEBUG_UPDATE_RESOURCE";
    private const string ResourceUpdateDryRunEnv = "MFA_DEBUG_UPDATE_RESOURCE_DRY_RUN";
    private const string ResourceUpdateKeepArtifactsEnv = "MFA_DEBUG_UPDATE_RESOURCE_KEEP";

    public enum VersionType
    {
        Alpha = 0,
        Beta = 1,
        Stable = 2
    }

    private static readonly ConcurrentQueue<ValueType.MFATask> Queue = new();
    private static readonly SemaphoreSlim CheckExecutionLock = new(1, 1);
    private static readonly object StartupCheckLock = new();
    private static Task? _startupCheckTask;
    private static int _restartPending = 0;

    public static bool IsRestartPending => Volatile.Read(ref _restartPending) != 0;

    public static void Check()
    {
        _ = CheckAsync();
    }

    /// <summary>
    /// 主窗口首次就绪后执行一次启动更新检查。后续调用复用同一个任务，
    /// 避免窗口重复 Loaded 或多个实例初始化导致重复请求与重复更新。
    /// </summary>
    public static Task CheckOnStartupAsync()
    {
        lock (StartupCheckLock)
        {
            return _startupCheckTask ??= CheckAsync(isStartup: true);
        }
    }

    public static async Task CheckAsync(bool isStartup = false)
    {
        return; // Suite updates use MaaUmaActivationView.

#pragma warning disable CS0162 // Legacy update path is intentionally disabled by the suite updater.
        await CheckExecutionLock.WaitAsync();
        try
        {
            var config = new
            {
                AutoUpdateResource = ConfigurationManager.Current.GetValue(ConfigurationKeys.EnableAutoUpdateResource, false),
                CheckVersion = ConfigurationManager.Current.GetValue(ConfigurationKeys.EnableCheckVersion, true),
            };
            var resourceVersion = GetResourceVersion();

            if ((!config.AutoUpdateResource && !config.CheckVersion)
                || resourceVersion.Contains("debug", StringComparison.OrdinalIgnoreCase))
            {
                LoggerHelper.Info("已按更新设置或调试资源版本跳过启动更新检测。");
                return;
            }

            AddCDKCheckTask();

            if (config.AutoUpdateResource)
            {
                AddResourceUpdateTask();
            }
            else if (config.CheckVersion)
            {
                AddResourceCheckTask(notifyWhenUpToDate: !isStartup, notifyOnError: !isStartup);
            }

        // if (config.AutoUpdateMFA)
        // {
        //     AddMFAUpdateTask();
        // }
        // else if (config.CheckVersion)
        // {
        //     AddMFACheckTask();
        // }

            await TaskManager.RunTaskAsync(async () => await ExecuteTasksAsync(),
                () => ToastNotification.Show("自动更新时发生错误！"), isStartup ? "启动更新检测" : "更新检测");
        }
        finally
        {
            CheckExecutionLock.Release();
        }
#pragma warning restore CS0162
    }

    public static void CheckCDKAsync() => TaskManager.RunTaskAsync(() => CheckForCDK(Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0), name: "查询CDK剩余时间");
    public static void CheckMFAVersionAsync() => TaskManager.RunTaskAsync(async () => await CheckForMFAUpdatesAsync(Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0), name: "检测MFA版本");
    public static void CheckResourceVersionAsync() => TaskManager.RunTaskAsync(async () => await CheckForResourceUpdatesAsync(Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0), name: "检测资源版本");
    public static void UpdateResourceAsync(string
        currentVersion = "") => TaskManager.RunTaskAsync(() => UpdateResource(Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0, currentVersion: currentVersion), name: "更新资源");
    public static void UpdateResourceFromLocalPackageAsync(string packagePath, string currentVersion = "") =>
        TaskManager.RunTaskAsync(
            () => Task.Run(() => UpdateResourceFromLocalPackageCoreAsync(packagePath, currentVersion)),
            name: "本地更新包更新");
    public static void UpdateMFAAsync() => TaskManager.RunTaskAsync(() => UpdateMFA(Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0), name: "更新软件");

    public static void UpdateMaaFwAsync() => TaskManager.RunTaskAsync(() => UpdateMaaFw(), name: "更新MaaFw");

    private static void AddResourceCheckTask(bool notifyWhenUpToDate = true, bool notifyOnError = true)
    {
        Queue.Enqueue(new ValueType.MFATask
        {
            Action = async () => await CheckForResourceUpdatesAsync(
                Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0,
                notifyWhenUpToDate,
                notifyOnError),
            Name = "更新资源"
        });
    }

    private static void AddMFACheckTask()
    {
        Queue.Enqueue(new ValueType.MFATask
        {
            Action = async () => await CheckForMFAUpdatesAsync(Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0),
            Name = "更新软件"
        });
    }
    private static void AddCDKCheckTask()
    {
        Queue.Enqueue(new ValueType.MFATask
        {
            Action = async () => CheckForCDK(Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0),
            Name = "查询CDK"
        });
    }
    private static void AddResourceUpdateTask()
    {
        Queue.Enqueue(new ValueType.MFATask
        {
            Action = async () => await UpdateResource(
                Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0,
                closeDialog: true,
                noDialog: true),
            Name = "更新资源"
        });
    }

    private static SemaphoreSlim _queueLock = new(1, 1);

    private static void AddMFAUpdateTask()
    {
        Queue.Enqueue(new ValueType.MFATask
        {

            Action = async () => UpdateMFA(Instances.VersionUpdateSettingsUserControlModel.DownloadSourceIndex == 0),
            Name = "更新软件"
        });
    }

    public static void CheckMinVersion()
    {
        if (IsNewVersionAvailable(GetMinVersion(), GetLocalVersion()))
        {
            Instances.DialogManager.CreateDialog().OfType(NotificationType.Warning).WithContent(LangKeys.UiVersionBelowResourceRequirement.ToLocalizationFormatted(false, GetLocalVersion(), GetMinVersion()))
                .WithActionButton(LangKeys.Ok.ToLocalization(), dialog => { }, true).TryShow();
        }
    }
    public static void CheckForCDK(bool isGithub = true)
    {
        if (isGithub) return;
        try
        {
            GetDownloadUrlFromMirror("v0.0.0", "MFAAvalonia", CDK(), out _, out _, out _, out _, onlyCheck: false, saveAnnouncement: false);
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not check the update mirror download credential: {failure.GetType().Name}");
        }
    }


    public async static Task UpdateResource(bool isGithub = true, bool closeDialog = false, bool noDialog = false, Action action = null, string currentVersion = "", string? localPackagePath = null)
    {
        ToastHelper.Warn("版本更新", MaaUmaActivationView.UpdateNotice);
        await Task.CompletedTask;
    }

    public async static Task UpdateMFA(bool isGithub, bool noDialog = false)
    {
        ToastHelper.Warn("版本更新", MaaUmaActivationView.UpdateNotice);
        await Task.CompletedTask;
    }


    public async static Task UpdateMaaFw()
    {
        ToastHelper.Warn("版本更新", MaaUmaActivationView.UpdateNotice);
        await Task.CompletedTask;
    }

    async private static Task ExecuteTasksAsync()
    {
        try
        {
            while (Queue.TryDequeue(out var task))
            {
                await _queueLock.WaitAsync();
                try
                {
                    LoggerHelper.Info($"开始执行更新任务：名称={task.Name}");
                    await task.Action();
                    LoggerHelper.Info($"更新任务完成：名称={task.Name}");
                }
                finally
                {
                    _queueLock.Release();
                }
            }
        }
        finally
        {
            Instances.RootViewModel.SetUpdating(false);
        }
    }

    private static readonly Dictionary<string, List<string>> ArchitectureAliases = new()
    {
        {
            "x64", new List<string>
            {
                "x64",
                "x86_64"
            }
        }, // x64支持x86_64别名
        {
            "arm64", new List<string>
            {
                "arm64",
                "aarch64"
            }
        }, // arm64支持aarch64别名
        {
            "x86", new List<string>
            {
                "x86"
            }
        }, // x86保持默认
        {
            "arm", new List<string>
            {
                "arm"
            }
        } // arm保持默认
    };
}
