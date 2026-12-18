using Avalonia.Controls;
using Avalonia.Controls.Notifications;
using System.Collections.Generic;
using Avalonia.Media;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Pages;
using MFAAvalonia.ViewModels.Windows;
using SukiUI.Dialogs;
using System;
using System.IO;
using System.Linq;
using System.Threading.Tasks;

namespace MFAAvalonia.Views.Windows;

public partial class RootView
{
#pragma warning  disable CS4014 // 由于此调用不会等待，因此在此调用完成之前将会继续执行当前方法。请考虑将 "await" 运算符应用于调用结果。
    public void LoadUI()
    {
        if (AppRuntime.IsNewInstance)
        {
            foreach (var rfile in Directory.EnumerateFiles(AppPaths.DataRoot, "*.backupMFA", SearchOption.AllDirectories))
            {
                try
                {
                    var lastWriteTime = File.GetLastWriteTimeUtc(rfile);
                    if (lastWriteTime > DateTime.UtcNow.AddDays(-7))
                    {
                        LoggerHelper.Info("保留最近的备份文件：" + rfile);
                        continue;
                    }
                    File.SetAttributes(rfile, FileAttributes.Normal);
                    LoggerHelper.Info("正在删除文件：" + rfile);
                    File.Delete(rfile);
                }
                catch (Exception ex)
                {
                    LoggerHelper.Error($"文件删除失败：{rfile}", ex);
                }
            }

            var vm = Instances.InstanceTabBarViewModel.ActiveTab?.TaskQueueViewModel;
            if (vm == null) return;

            if (AppRuntime.IsAutoStart)
            {
                StartCommandLineAutoRun(vm, AppRuntime.QuitAfterRun, AppRuntime.ForceStart);
                return;
            }

            // 全局启动设置：启动所有模拟器并执行所有实例任务
            var globalStartEnabled = GlobalConfiguration.GetValue(ConfigurationKeys.GlobalStartEnabled, bool.FalseString) == bool.TrueString;
            if (globalStartEnabled && !Convert.ToBoolean(GlobalConfiguration.GetValue(ConfigurationKeys.NoAutoStart, bool.FalseString)))
            {
                DispatcherHelper.RunOnMainThread((Action)(async () =>
                {
                    await Task.Delay(500);
                    await StartAllGlobalEmulatorsAndTasks();
                }));
                return;
            }

            if (!vm.Processor.IsV3)
            {
                DispatcherHelper.RunOnMainThread(
                    (Action)(async () =>
                    {
                        await Task.Delay(300);
                        if ((MaaProcessor.Interface?.Controller?.Count ?? 0) == 1 || !ConfigurationManager.CurrentInstance.ContainsKey(ConfigurationKeys.CurrentController))
                            vm.CurrentController = (MaaProcessor.Interface?.Controller?.FirstOrDefault()?.Type).ToMaaControllerTypes(vm.CurrentController);
                        var beforeTask = ConfigurationManager.CurrentInstance.GetValue(ConfigurationKeys.BeforeTask, "None");
                        var startupScriptOnly = beforeTask.Equals("StartupScriptOnly", StringComparison.OrdinalIgnoreCase);
                        var delayFingerprintMatching = beforeTask.Contains("StartupSoftware", StringComparison.OrdinalIgnoreCase);
                        if (!Convert.ToBoolean(GlobalConfiguration.GetValue(ConfigurationKeys.NoAutoStart, bool.FalseString))
                            && (beforeTask.Contains("Startup", StringComparison.OrdinalIgnoreCase) || startupScriptOnly))
                        {
                            // 只有当不是 StartupScriptOnly 时才启动游戏
                            if (!startupScriptOnly)
                            {
                                vm.Processor.TaskQueue.Enqueue(new MFATask
                                {
                                    Name = "启动前",
                                    Type = MFATask.MFATaskType.MFA,
                                    Action = async () => await vm.Processor.WaitSoftware(),
                                    OwnerViewModel = vm,
                                });
                            }
                            // StartupScriptOnly 或 StartupSoftwareAndScript 时启动脚本 (onlyStart = false)
                            // StartupSoftware 时只启动游戏不启动脚本 (onlyStart = true)
                            var controllerType = vm.CurrentController;
                            if (controllerType == MaaControllerTypes.PlayCover)
                            {
                                vm.TryReadPlayCoverConfig();
                            }
                            else if (ConfigurationManager.CurrentInstance.GetValue(ConfigurationKeys.RememberAdb, true) && !delayFingerprintMatching)
                            {
                                vm.TryReadAdbDeviceFromConfig(false, false);
                            }
                            var onlyStart = beforeTask.Equals("StartupSoftware", StringComparison.OrdinalIgnoreCase);
                            vm.Processor.Start(onlyStart, checkUpdate: false);
                        }
                        else
                        {
                            var controllerType = vm.CurrentController;
                            var controllerKey = controllerType switch
                            {
                                MaaControllerTypes.Adb => "Emulator",
                                MaaControllerTypes.Win32 => "Window",
                                MaaControllerTypes.MacOS => "Window",
                                MaaControllerTypes.PlayCover => "TabPlayCover",
                                _ => "Window"
                            };

                            vm.AddLogByKey("ConnectingTo", (IBrush?)null, true, true, controllerKey);

                            if (controllerType == MaaControllerTypes.PlayCover)
                            {
                                vm.TryReadPlayCoverConfig();
                            }
                            else if (controllerType != MaaControllerTypes.Adb)
                            {
                                vm.TryReadAdbDeviceFromConfig();
                            }

                            vm.Processor.TaskQueue.Enqueue(new MFATask
                            {
                                Name = "连接检测",
                                Type = MFATask.MFATaskType.MFA,
                                Action = async () =>
                                {
                                    // Complete discovery and commit the selected device in this
                                    // queue item before the first controller reads its serial.
                                    if (controllerType == MaaControllerTypes.Adb && vm.CurrentController == controllerType)
                                    {
                                        var useFingerprint = vm.Processor.InstanceConfiguration.GetValue(ConfigurationKeys.UseFingerprintMatching, true);
                                        vm.TryReadAdbDeviceFromConfig(inTask: false, strictLaunchTarget: useFingerprint);
                                    }
                                    await vm.Processor.TestConnecting();
                                },
                                OwnerViewModel = vm,
                            });
                            vm.Processor.Start(true, checkUpdate: false);
                        }

                        GlobalConfiguration.SetValue(ConfigurationKeys.NoAutoStart, bool.FalseString);

                        // 重新初始化控制器选项，确保 ControllerOptions 包含正确的控制器列表
                        // 因为 TaskQueueViewModel.Initialize() 可能在 MaaProcessor.Interface初始化之前被调用
                        vm.InitializeControllerOptions();

                        // 只有当 SelectedController 不为 null 时才锁定控制器
                        // Instances.RootViewModel.LockController = (MaaProcessor.Interface?.Controller?.Count ?? 0) == 1
                        //     && Instances.TaskQueueViewModel.SelectedController != null;

                        ConfigurationManager.Current.SetValue(ConfigurationKeys.EnableEdit, ConfigurationManager.Current.GetValue(ConfigurationKeys.EnableEdit, false));
                        DragItemViewModel? tempTask = null;
                        foreach (var task in vm.TaskItemViewModels)
                        {
                            // 优先选择资源选项项
                            if (task.IsResourceOptionItem && task.ResourceItem?.SelectOptions is { Count: > 0 })
                            {
                                tempTask ??= task;
                            }
                            else if (task.InterfaceItem?.Advanced is { Count: > 0 }
                                     || task.InterfaceItem?.Option is { Count: > 0 }
                                     || !string.IsNullOrWhiteSpace(task.InterfaceItem?.Description)
                                     || task.InterfaceItem?.Document != null
                                     || task.InterfaceItem?.Repeatable == true)
                            {
                                // 如果还没有找到资源选项项，则选择第一个有配置的普通任务
                                tempTask ??= task;
                            }
                        }

                        // 只对最终选中的任务设置 EnableSetting = true，这会触发面板显示
                        if (tempTask != null)
                            tempTask.EnableSetting = true;

                        if (!string.IsNullOrWhiteSpace(MaaProcessor.Interface?.Message))
                        {
                            ToastHelper.Info(MaaProcessor.Interface.Message);
                        }

                        await AnnouncementViewModel.SetWelcomeAnnouncementsAsync(
                            MaaProcessor.Interface?.Welcome,
                            AppPaths.DataRoot);
                    }));


                TaskManager.RunTaskAsync(async () =>
                {
                    await Task.Delay(1000);
                    DispatcherHelper.RunOnMainThread(() =>
                    {
                        VersionChecker.CheckMinVersion();
                        if (ConfigurationManager.Current.GetValue(ConfigurationKeys.AutoMinimize, false))
                        {
                            WindowState = WindowState.Minimized;
                        }
                        if (ConfigurationManager.Current.GetValue(ConfigurationKeys.AutoHide, false))
                        {
                            Hide();
                        }
                    });

                    await Task.Delay(300);
                    await AnnouncementViewModel.CheckAnnouncement();
                }, name: "公告和最新版本检测");
            }
            else
            {
                DispatcherHelper.RunOnMainThread(async () =>
                {
                    await Task.Delay(1000);
                    Instances.DialogManager.CreateDialog().OfType(NotificationType.Error).WithContent(LangKeys.UiDoesNotSupportCurrentResource.ToLocalization())
                        .WithActionButton(LangKeys.Ok.ToLocalization(), _ => { Instances.ShutdownApplication(); }, true).TryShow();
                });
            }
        }
        else
        {
            DispatcherHelper.RunOnMainThread(async () =>
            {
                await Task.Delay(1000);
                Instances.DialogManager.CreateDialog().OfType(NotificationType.Warning).WithContent(LangKeys.MultiInstanceUnderSamePath.ToLocalization())
                    .WithActionButton(LangKeys.Ok.ToLocalization(), dialog => { Instances.ShutdownApplication(); }, true).TryShow();
            });
        }
    }


    public void ClearTasks(Action? action = null)
    {
        DispatcherHelper.RunOnMainThread(() =>
        {
            var vm = Instances.InstanceTabBarViewModel.ActiveTab?.TaskQueueViewModel;
            if (vm != null)
            {
                vm.TaskItemViewModels = new();
            }
            action?.Invoke();
        });
    }

    private async Task StartAllGlobalEmulatorsAndTasks()
    {
        await GlobalStartManager.StartAllAndRunTasks();
    }
}
