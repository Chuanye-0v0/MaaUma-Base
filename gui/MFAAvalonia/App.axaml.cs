using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Controls.Notifications;
using Avalonia.Markup.Xaml;
using Avalonia.Threading;
using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.ViewModels.Other;
using MFAAvalonia.ViewModels.Pages;
using MFAAvalonia.ViewModels.UsersControls;
using MFAAvalonia.ViewModels.UsersControls.Settings;
using MFAAvalonia.ViewModels.Windows;
using MFAAvalonia.Views.Mobile;
using MFAAvalonia.Views.Pages;
using MFAAvalonia.Views.UserControls;
using MFAAvalonia.Views.UserControls.Settings;
using MFAAvalonia.Views.Windows;
using Microsoft.Extensions.DependencyInjection;
using SukiUI.Dialogs;
using SukiUI.Toasts;
using System;
using System.Threading.Tasks;

namespace MFAAvalonia;

public partial class App : Application
{
    /// <summary>
    /// Gets services.
    /// </summary>
    public static IServiceProvider Services { get; private set; }

    /// <summary>
    /// 内存优化器实例（保存引用以便在退出时释放）
    /// </summary>
    private static AvaloniaMemoryCracker? _memoryCracker;

    /// <summary>
    /// 标记是否已经显示过启动错误对话框（确保只显示一次）
    /// 使用 int 类型以便使用 Interlocked 原子操作
    /// 0 = 未显示，1 = 已显示
    /// </summary>
    private static int _hasShownStartupError = 0;

    /// <summary>
    /// 是否处于运行库缺失模式（仅显示下载窗口）
    /// </summary>
    public static bool IsRuntimeMissingMode = false;

    /// <summary>
    /// 是否处于临时目录运行模式（显示警告窗口）
    /// </summary>
    public static bool IsTempDirMode = false;

    public override void Initialize()
    {
        try
        {
            AppRuntime.EnsureWritableProcessEnvironment();
            UmaPublicRuntime.AcquireApplicationLock();
            TelemetryService.InitializeBootstrapFromInterface(AppContext.BaseDirectory);
            base.Initialize();
            AppPaths.Initialize();
            LoggerHelper.InitializeLogger();
            if (!IsRuntimeMissingMode && !IsTempDirMode)
            {
                MaaProcessor.StartInterfacePreload();
            }
            AppPaths.CleanupObsoleteExecutableBackups(
                message => LoggerHelper.Info(message),
                message => LoggerHelper.Warning(message));
            AvaloniaXamlLoader.Load(this);
            LanguageHelper.Initialize();
            ConfigurationManager.Initialize();
            SystemSleepHelper.ApplyPreventSleep();
            FontService.Initialize();

            // 保存引用以便在退出时正确释放
            _memoryCracker = new AvaloniaMemoryCracker();
            _memoryCracker.Cracker();

            GlobalHotkeyService.Initialize();
            TaskScheduler.UnobservedTaskException += TaskScheduler_UnobservedTaskException; //Task线程内未捕获异常处理事件
            AppDomain.CurrentDomain.UnhandledException += CurrentDomain_UnhandledException; //非UI线程内未捕获异常处理事件
            Dispatcher.UIThread.UnhandledException += OnDispatcherUnhandledException; //UI线程内未捕获异常处理事件
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"应用初始化失败：原因={ex.Message}", ex);
            ShowStartupErrorAndExit(ex, "应用初始化");
        }
    }


    public override void OnFrameworkInitializationCompleted()
    {
        try
        {
            if (IsRuntimeMissingMode)
            {
                if (ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktop1)
                {
                    desktop1.MainWindow = new RuntimeMissingWindow();
                }
                base.OnFrameworkInitializationCompleted();
                return;
            }

            if (IsTempDirMode)
            {
                if (ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktopTemp)
                {
                    desktopTemp.MainWindow = new TempDirWarningWindow();
                }
                base.OnFrameworkInitializationCompleted();
                return;
            }

            if (ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktop)
            {
                desktop.ShutdownRequested += OnShutdownRequested;
                var services = new ServiceCollection();

                services.AddSingleton(desktop);

                ConfigureServices(services);

                var views = ConfigureViews(services);

                Services = services.BuildServiceProvider();

                MaaProcessorManager.Instance.LoadInstanceConfig();
                if (!OperatingSystem.IsAndroid())
                {
                    TelemetryService.InitializeFromInterface();

                    // 启动懒加载：先加载 ActiveTab，再加载有定时任务的，最后加载其余
                    _ = MaaProcessorManager.Instance.StartLazyLoadingAsync();
                }

                DataTemplates.Add(new ViewLocator(views));

                var window = views.CreateView<RootViewModel>(Services) as Window;

                desktop.MainWindow = window;

                TrayIconManager.InitializeTrayIcon(this, Instances.RootView, Instances.RootViewModel);

                if (GlobalConfiguration.HasFileAccessError)
                {
                    var reason = (GlobalConfiguration.LastFileAccessErrorMessage ?? string.Empty).Trim();
                    if (string.IsNullOrWhiteSpace(reason))
                    {
                        reason = "GlobalConfigFileReasonUnknown".ToLocalization();
                    }
                    var message = "GlobalConfigFileAccessError".ToLocalizationFormatted(false, GlobalConfiguration.ConfigPath, reason);
                    DispatcherHelper.PostOnMainThread(() =>
                        Instances.DialogManager.CreateDialog()
                            .OfType(NotificationType.Error)
                            .WithContent(message)
                            .WithActionButton(LangKeys.Ok.ToLocalization(), _ => { }, true)
                            .TryShow());
                }
            }
            else if (ApplicationLifetime is ISingleViewApplicationLifetime singleView)
            {
                var services = new ServiceCollection();

                services.AddSingleton(singleView);

                ConfigureServices(services);

                var views = ConfigureViews(services);

                Services = services.BuildServiceProvider();

                MaaProcessorManager.Instance.LoadInstanceConfig();
                if (!OperatingSystem.IsAndroid())
                {
                    TelemetryService.InitializeFromInterface();

                    // 启动懒加载
                    _ = MaaProcessorManager.Instance.StartLazyLoadingAsync();
                }

                DataTemplates.Add(new ViewLocator(views));

                var mainView = views.CreateView<RootViewModel>(Services);

                singleView.MainView = mainView;

                if (OperatingSystem.IsAndroid())
                {
                    MaaProcessorManager.Instance.Current.InitializeData();
                    TimerModel.Instance.RefreshInstanceList();
                }

                if (GlobalConfiguration.HasFileAccessError)
                {
                    var reason = (GlobalConfiguration.LastFileAccessErrorMessage ?? string.Empty).Trim();
                    if (string.IsNullOrWhiteSpace(reason))
                    {
                        reason = "GlobalConfigFileReasonUnknown".ToLocalization();
                    }
                    var message = "GlobalConfigFileAccessError".ToLocalizationFormatted(false, GlobalConfiguration.ConfigPath, reason);
                    DispatcherHelper.PostOnMainThread(() =>
                        Instances.DialogManager.CreateDialog()
                            .OfType(NotificationType.Error)
                            .WithContent(message)
                            .WithActionButton(LangKeys.Ok.ToLocalization(), _ => { }, true)
                            .TryShow());
                }
            }

            base.OnFrameworkInitializationCompleted();
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"框架初始化失败：原因={ex.Message}", ex);
            ShowStartupErrorAndExit(ex, "框架初始化");
        }
    }


    private void OnShutdownRequested(object sender, ShutdownRequestedEventArgs e)
    {
        TelemetryService.Shutdown();
        TrayIconManager.DisposeTrayIcon(this);

        Instances.PersistRuntimeState();

        foreach (var p in MaaProcessor.Processors)
        {
            p.SetTasker();
        }
        GlobalHotkeyService.Shutdown();

        // 强制清理所有应用资源（包括字体）
        ForceCleanupAllResources();

        // 释放内存优化器
        _memoryCracker?.Dispose();
        _memoryCracker = null;

        // 取消全局异常事件订阅，避免内存泄漏
        TaskScheduler.UnobservedTaskException -= TaskScheduler_UnobservedTaskException;
        AppDomain.CurrentDomain.UnhandledException -= CurrentDomain_UnhandledException;
        Dispatcher.UIThread.UnhandledException -= OnDispatcherUnhandledException;
    }

    /// <summary>
    /// 手动清理内存缓存（用于降低内存占用）
    /// 此方法会清除字体缓存等非必要的内存占用
    /// </summary>
    public static void ClearMemoryCaches()
    {
        try
        {
            // 清除字体缓存（保留当前使用的字体）
            FontService.Instance.ClearFontCache();

            LoggerHelper.Info("[内存管理] 已清除应用程序缓存。");
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"[内存管理] 清除缓存失败：原因={ex.Message}");
        }
    }

    /// <summary>
    /// 强制清理所有资源（用于应用退出）
    /// </summary>
    private static void ForceCleanupAllResources()
    {
        try
        {
            // 强制清理所有字体资源
            FontService.Instance.ForceCleanupAllFontResources();

            LoggerHelper.Info("[内存管理] 已强制清理所有应用资源。");
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"[内存管理] 强制清理资源失败：原因={ex.Message}");
        }
    }

    private static ViewsHelper ConfigureViews(ServiceCollection services)
    {

        var views = new ViewsHelper();

        if (OperatingSystem.IsAndroid())
        {
            views.AddView<RootViewMobile, RootViewModel>(services);
        }
        else
        {
            views.AddView<RootView, RootViewModel>(services);
        }

        return views

            // Add pages
            .AddView<InstanceContainerView, InstanceTabBarViewModel>(services)
            .AddView<TaskQueueView, TaskQueueViewModel>(services)
            .AddView<MonitorView, MonitorViewModel>(services)
            .AddView<ResourcesView, ResourcesViewModel>(services)
            .AddView<SettingsView, SettingsViewModel>(services)
            .AddView<ScreenshotView, ScreenshotViewModel>(services)

            // Add additional views
            .AddView<AddTaskDialogView, AddTaskDialogViewModel>(services)
            .AddView<TaskRemarkDialogView, TaskRemarkDialogViewModel>(services)
            .AddView<ExportLogDialogView, ExportLogDialogViewModel>(services)
            .AddView<AdbEditorDialogView, AdbEditorDialogViewModel>(services)
            .AddView<PlayCoverEditorDialog, PlayCoverEditorDialogViewModel>(services)
            .AddView<RenameInstanceDialog, RenameInstanceDialogViewModel>(services)
            .AddView<MultiInstanceEditorDialogView, MultiInstanceEditorDialogViewModel>(services)
            .AddView<CustomThemeDialogView, CustomThemeDialogViewModel>(services)
            .AddView<ConnectSettingsUserControl, ConnectSettingsUserControlModel>(services)
            .AddView<GameSettingsUserControl, GameSettingsUserControlModel>(services)
            .AddView<GuiSettingsUserControl, GuiSettingsUserControlModel>(services)
            .AddView<StartSettingsUserControl, StartSettingsUserControlModel>(services)
            .AddView<ExternalNotificationSettingsUserControl, ExternalNotificationSettingsUserControlModel>(services)
            .AddView<TimerSettingsUserControl, TimerSettingsUserControlModel>(services)
            .AddView<PerformanceUserControl, PerformanceUserControlModel>(services)
            .AddView<VersionUpdateSettingsUserControl, VersionUpdateSettingsUserControlModel>(services)
            .AddOnlyView<AboutUserControl, SettingsViewModel>(services)
            .AddOnlyView<HotKeySettingsUserControl, SettingsViewModel>(services)
            .AddOnlyView<ConfigurationMgrUserControl, SettingsViewModel>(services);
    }

    private static void ConfigureServices(ServiceCollection services)
    {
        services.AddSingleton<UmaParentLibraryPage>();
        services.AddSingleton<MaaUmaActivationView>();
        services.AddSingleton<MaaUmaPacerPage>();
        services.AddSingleton<UmaParentPlannerPage>();
        services.AddSingleton<UmaKnowledgeToolsPage>();
        services.AddSingleton<UmaParentWorkspacePage>(provider => new UmaParentWorkspacePage(
            () => provider.GetRequiredService<UmaParentLibraryPage>(),
            UmaParentPlannerPage.CreateDetachedWorkspaceSections,
            () => provider.GetRequiredService<UmaKnowledgeToolsPage>()));
        services.AddSingleton<ISukiToastManager, SukiToastManager>();
        services.AddSingleton<ISukiDialogManager, SukiDialogManager>();
    }
}
