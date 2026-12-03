using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Platform.Storage;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using SukiUI.Controls;
using SukiUI.MessageBox;
using System;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Views.Windows;

public partial class RootView : SukiWindow
{
    public RootView()
    {
        // 添加初始化标志
        _isInitializing = true;

        // 先从配置中加载窗口大小和位置，在窗口显示前设置
        LoadWindowSizeAndPosition();

        // 初始化组件
        InitializeComponent();
        MaaUmaWindowTitle.Apply(this, AppContext.BaseDirectory);
        MaaUmaActivationView.AttachStartupMaintenance(this,
            ()=>(MaaUmaActivationView)App.Services.GetService(typeof(MaaUmaActivationView))!,
            text=>ToastHelper.Warn("自动整理",text));
        DragDrop.SetAllowDrop(this, true);
        AddHandler(DragDrop.DragOverEvent, OnResourcePackageDragOver);
        AddHandler(DragDrop.DropEvent, OnResourcePackageDrop);
        AppRuntime.RegisterLaunchCommandHandler(command =>
        {
            var completion = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            DispatcherHelper.PostOnMainThread(() =>
            {
                try
                {
                    HandleForwardedLaunchCommand(command);
                    completion.TrySetResult(true);
                }
                catch (Exception e)
                {
                    LoggerHelper.Error($"处理转发启动命令失败：{e.Message}", e);
                    completion.TrySetResult(false);
                }
            });
            return completion.Task;
        });

        // 设置事件处理
        PropertyChanged += (_, e) =>
        {
            if (e.Property == WindowStateProperty)
            {
                HandleWindowStateChange();
            }
        };

        // 为窗口大小变化添加监听，保存窗口大小
        SizeChanged += SaveWindowSizeOnChange;
        // 为窗口位置变化添加监听，保存窗口位置
        PositionChanged += SaveWindowPositionOnChange;

        // 修改Loaded事件处理
        Loaded += (_, _) =>
        {
            LoggerHelper.Info("界面初始化开始");
            _ = InitializeAfterLoadedAsync();
            // MaaUma local update announcement v1
            MaaUmaUpdateAnnouncement.Attach(this);
        };
        if (AppRuntime.IsNewInstance)
        {
            MaaProcessorManager.Instance.LoadInstanceConfig();
            // 启动懒加载（LoadInstanceConfig 已加载 ActiveTab 实例）
            _ = MaaProcessorManager.Instance.StartLazyLoadingAsync();
        }
    }


    private bool _isInitializing = true;
    private int _loadedInitializationStarted;

    private int _resourcePackageDropInProgress;

    private void HandleWindowStateChange()
    {
        if (ConfigurationManager.Current.GetValue(ConfigurationKeys.ShouldMinimizeToTray, false))
        {
            Instances.RootViewModel.IsWindowVisible = WindowState != WindowState.Minimized;
        }
    }

    private void OnResourcePackageDragOver(object? sender, DragEventArgs e)
    {
        var files = e.DataTransfer.TryGetFiles()?.ToList();
        var packagePath = files is { Count: 1 } ? files[0].TryGetLocalPath() : null;
        e.DragEffects = !Instances.RootViewModel.IsRunning
                        && !Instances.RootViewModel.IsUpdating
                        && packagePath != null
                        && VersionChecker.IsSupportedLocalResourcePackage(packagePath)
            ? DragDropEffects.Copy
            : DragDropEffects.None;
        e.Handled = true;
    }

    private async void OnResourcePackageDrop(object? sender, DragEventArgs e)
    {
        e.Handled = true;
        var files = e.DataTransfer.TryGetFiles()?.ToList();
        var packagePath = files is { Count: 1 } ? files[0].TryGetLocalPath() : null;
        if (packagePath == null || !VersionChecker.IsSupportedLocalResourcePackage(packagePath))
            return;

        if (IsResourcePackageDropBlocked(showMessage: true))
            return;

        if (Interlocked.Exchange(ref _resourcePackageDropInProgress, 1) != 0)
            return;

        try
        {
            var inspection = await VersionChecker.InspectLocalResourcePackageAsync(packagePath);
            if (!inspection.HasInterface)
                return;

            if (IsResourcePackageDropBlocked(showMessage: true))
                return;

            if (!inspection.IsValid)
            {
                ToastHelper.Warn(LangKeys.Warning.ToLocalization(), inspection.ErrorMessage, -1);
                return;
            }

            var result = await SukiMessageBox.ShowDialog(new SukiMessageBoxHost
            {
                Content = LangKeys.DroppedResourceUpdateConfirm.ToLocalizationFormatted(
                    false,
                    inspection.ResourceName,
                    inspection.CurrentVersion,
                    inspection.PackageVersion),
                ActionButtonsPreset = SukiMessageBoxButtons.YesNo,
                IconPreset = SukiMessageBoxIcons.Information
            }, new SukiMessageBoxOptions
            {
                Title = LangKeys.UpdateResource.ToLocalization()
            });

            if (result.Equals(SukiMessageBoxResult.Yes))
            {
                if (IsResourcePackageDropBlocked(showMessage: true))
                    return;

                VersionChecker.UpdateResourceFromLocalPackageAsync(packagePath, inspection.CurrentVersion);
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"处理拖拽资源包失败：文件={packagePath}，原因={ex.Message}", ex);
            ToastHelper.Warn(LangKeys.Warning.ToLocalization(),
                LangKeys.DroppedResourcePackageInvalid.ToLocalization(), -1);
        }
        finally
        {
            Interlocked.Exchange(ref _resourcePackageDropInProgress, 0);
        }
    }

    private static bool IsResourcePackageDropBlocked(bool showMessage)
    {
        if (Instances.RootViewModel.IsRunning)
        {
            if (showMessage)
            {
                ToastHelper.Warn(LangKeys.Warning.ToLocalization(),
                    LangKeys.StopTaskBeforeUpdateResource.ToLocalization());
            }

            return true;
        }

        if (!Instances.RootViewModel.IsUpdating)
            return false;

        if (showMessage)
        {
            ToastHelper.Warn(LangKeys.Warning.ToLocalization(),
                LangKeys.CurrentOtherUpdatingTask.ToLocalization());
        }

        return true;
    }

    public void ShowWindow()
    {
        Show();
        WindowState = WindowState.Normal;
        Activate();
    }

    private async Task InitializeAfterLoadedAsync()
    {
        if (Interlocked.Exchange(ref _loadedInitializationStarted, 1) != 0)
            return;

        _isInitializing = false;

        try
        {
            if (AppRuntime.IsNewInstance)
            {
                // interface/config 就绪且窗口已显示后立即检查更新。
                // 自动启动任务会等待本次检查结束，避免刚启动任务就被自动更新打断。
                await VersionChecker.CheckOnStartupAsync();
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"启动更新检测失败：{ex.Message}", ex);
        }

        if (!VersionChecker.IsRestartPending)
        {
            LoadUI();
        }
    }

    private void ResourceInfo_OnPointerPressed(object? sender, PointerPressedEventArgs e)
    {
        Instances.RootViewModel.TempResourceUpdateAction?.Invoke();
    }
}
