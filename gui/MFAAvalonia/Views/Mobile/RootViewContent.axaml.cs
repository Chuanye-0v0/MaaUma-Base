using Avalonia;
using Avalonia.Controls;
using Avalonia.Styling;
using Avalonia.Threading;
using Avalonia.VisualTree;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Views.Pages;
using MFAAvalonia.Views.UserControls;
using SukiUI.Controls;
using System;
using System.Collections.Generic;
using System.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Views.Mobile;

public partial class RootViewContent : UserControl
{
    // A single marker across instances and subsequent updates. The old MFA tutorial
    // does not cover these pages and must not suppress this tour on upgrade.
    internal const string TourKey = "MaaUma.Tour.0846";
    private bool _automaticLaunch;

    public RootViewContent()
    {
        InitializeComponent();
        Loaded += OnLoaded;
    }

    internal static bool IsInteractiveLaunch(bool autoStart, bool quitAfterRun, bool globalStart,
        bool suppressConfiguredStart, string beforeTask) =>
        !autoStart && !quitAfterRun && (suppressConfiguredStart ||
            (!globalStart && !beforeTask.Contains("Startup", StringComparison.OrdinalIgnoreCase)));

    private void OnLoaded(object? sender, Avalonia.Interactivity.RoutedEventArgs e)
    {
        Loaded -= OnLoaded;
        static bool Flag(string key) => bool.TryParse(GlobalConfiguration.GetValue(key), out var v) && v;
        if (!AppRuntime.IsNewInstance || !IsInteractiveLaunch(AppRuntime.IsAutoStart, AppRuntime.QuitAfterRun,
                Flag(ConfigurationKeys.GlobalStartEnabled), Flag(ConfigurationKeys.NoAutoStart),
                ConfigurationManager.CurrentInstance.GetValue(ConfigurationKeys.BeforeTask, "None"))) return;

        Dispatcher.UIThread.Post(() =>
        {
            if (IsLoaded && !_automaticLaunch) OnManualOpen();
        }, DispatcherPriority.Loaded);
    }

    internal void YieldToAutomaticStart()
    {
        _automaticLaunch = true;
        this.FindControl<TeachingTipOverlay>("TutorialOverlay")?.AbortTutorial();
    }

    internal void OnManualOpen()
    {
        _automaticLaunch = false;
        if (GlobalConfiguration.GetValue(TourKey) != "done") TryStartTutorial();
    }

    public void TryStartTutorial()
    {
        var overlay = this.FindControl<TeachingTipOverlay>("TutorialOverlay");
        var menu = this.FindControl<SukiSideMenu>("MainSidebar");
        if (overlay == null || menu == null || overlay.IsRunning) return;

        var pages = menu.Items.OfType<SukiSideMenuItem>().ToList();
        var pacer = pages.FirstOrDefault(i => i.PageContent is MaaUmaPacerPage);
        var center = pacer?.PageContent as MaaUmaPacerPage;
        var settings = menu.FooterMenuItems?.OfType<SukiSideMenuItem>().FirstOrDefault(i => i.PageContent is SettingsView);
        var home = pages.FirstOrDefault(i => i.PageContent is InstanceContainerView);
        var planning = pages.FirstOrDefault(i => i.PageContent is UmaParentWorkspacePage);
        bool Busy() => center?.RuntimeView.IsRunActive == true || Instances.InstanceTabBarViewModel.Tabs.Any(tab =>
            tab.TaskQueueViewModel is { } queue && (queue.IsRunning || queue.Processor.IsTaskRunActive));

        void Navigate(string section)
        {
            var page = section switch
            {
                "Settings" => settings,
                "Daily" => home,
                "Planning" => planning,
                _ => pacer
            };
            if (page == null) return;
            menu.SelectedItem = page;
            if (page == pacer && center?.Content is PacerCenterLayout layout)
                layout.ShowTourSection(section);
        }

        var required = GlobalConfiguration.GetValue(TourKey) != "done";
        overlay.StartTutorial(TourSteps(Navigate, menu), required,
            completed: () => { if (required) GlobalConfiguration.SetValue(TourKey, "done"); },
            shouldYield: Busy);
    }

    internal static List<TutorialStep> TourSteps(Action<string> navigate, Control host)
    {
        Control? Find(string name)
        {
            var visible = host.GetVisualDescendants().OfType<Control>()
                .Where(c => c.Name != null && c.IsEffectivelyVisible && c.Bounds.Width > 0);
            // Cut-only plans have no calendar. Keep the selected plan intact.
            var target = name switch
            {
                "PacerConfigTabRaces" => visible.FirstOrDefault(c => c.Name!.EndsWith("_RaceRetryCard", StringComparison.Ordinal)),
                "PacerConfigTabSkills" => visible.FirstOrDefault(c => c.Name == "ArcTerminalImportAndUse"),
                _ => null
            };
            return target ?? visible.FirstOrDefault(c => c.Name == name) ??
                (name.StartsWith("PacerConfigTab", StringComparison.Ordinal)
                    ? visible.FirstOrDefault(c => c.Name == "PacerConfigTabBar") : null);
        }
        TutorialStep Step(string page, string anchor, string title, string text) => new()
        {
            Title = title, Description = text,
            OnEnter = () => navigate(page), FindTarget = () => Find(anchor),
            CutoutPadding = new Thickness(3)
        };
        return
        [
            Step("Settings", "MaaUmaSystemDevice", "先选模拟器",
                "日活和育成共用当前设备。先确认实例和端口，游戏用 720 × 1280 竖屏。跟着引导看一遍即可，途中不会启动任务。"),
            Step("Daily", "TaskListHeaderButtons", "今天要做哪些日活？",
                "在任务列表勾选要做的项目，拖动调整顺序。点每项旁边的齿轮检查次数和补给，尤其是开种、收菜和比赛。"),
            Step("Overview", "Nav_运行总览", "新开局还是接着跑？",
                "运行总览会显示当前批次、回合和最近操作。暂停后用「继续本轮」接回原局。新开局先到育成配置选方案。"),
            Step("Deck", "PacerConfigTabDeck", "选马娘、亲代和支援卡",
                "先选剧本和用途，再核对衣装、亲代和支援卡。需要借用时，记得检查借用次数和好友位。"),
            Step("Strategy", "PacerConfigTabStrategy", "定下育成目标",
                "按这局的用途选基础策略。第一次可以沿用默认设置，换方案时再核对一次目标和策略。"),
            Step("Cycle", "PacerConfigTabCycle", "跑几局，用多少补给？",
                "确认局数和停止条件。只勾选允许使用的补给并设置上限，导入别人的方案后也要亲自核对。"),
            Step("Events", "PacerConfigTabEvents", "遇到分支怎么选？",
                "想拿特定技能，可以给关键事件指定选项。手动指定优先，其余交给自动判断。事件偏好和实际购买技能分开设置。"),
            Step("Library", "Nav_技能清单", "给技能排个顺序",
                "在技能清单里按优先级分档，保存后可供多套方案使用。手里已有清单文件？下一页可以直接导入并选用。"),
            Step("Skills", "PacerConfigTabSkills", "学技能和重抽因子",
                "在「学技与收尾」选终局清单、截止档和补学方式。空清单会跳过购买。种马方案的因子重抽也在本页，记得核对次数和消耗。"),
            Step("Races", "PacerConfigTabRaces", "排赛程，设重赛闹钟",
                "在「赛程与跑法」选加赛、指定跑法，再设置哪些比赛失利时用闹钟和使用上限。只刷开局的方案在「育成条件」设置闹钟。"),
            Step("Review", "Nav_复盘与反馈", "这局做了什么？",
                "按角色或日期找到记录，查看每回合的决定、可学和已学技能、因子对比。提交反馈前先检查脱敏预览。"),
            Step("Tools", "Nav_策略与权重", "需要细调时再来",
                "高级工具可以调整策略权重。第一次使用保留原设置即可，熟悉复盘后再按需要调整。"),
            Step("Planning", "ParentWorkspaceTabs", "资料与规划",
                "在这里查资料、做规划。切换账号时先核对当前选择，避免把不同账号的资料混在一起。"),
            Step("Settings", "MaaUmaNotificationToken", "离开电脑也能收到提醒",
                "在消息推送里设置要接收的通知。需要用 PushPlus 时，保存自己的令牌后可以发测试通知。"),
            Step("Settings", "MaaUmaUpdateGroup", "保持客户端更新",
                "平时优先用客户端增量更新。GitHub 可免费使用，Mirror 酱是可选加速。遇到问题时记下版本和最近操作。"),
            Step("Overview", "PacerGettingStartedTopBtn", "准备好了",
                "完成后回到运行总览。需要再看时，打开左下角「新手指南」里的「重看功能引导」。开始前再核对一次设备、方案和消耗。")
        ];
    }

    private void SwitchToDarkTheme(object? sender, Avalonia.Interactivity.RoutedEventArgs e)
    {
        Instances.GuiSettingsUserControlModel.BaseTheme = ThemeVariant.Dark;
    }

    private void SwitchToLightTheme(object? sender, Avalonia.Interactivity.RoutedEventArgs e)
    {
        Instances.GuiSettingsUserControlModel.BaseTheme = ThemeVariant.Light;
    }
}
