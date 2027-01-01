using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Threading;
using Newtonsoft.Json.Linq;
using SukiUI.Controls;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Native independent page. Hiding it never stops the career.</summary>
public sealed partial class UmaPacerView : UserControl
{
    private readonly IUmaPacerBridge bridge;
    private readonly Func<UmaPacerContext> context;
    private readonly Func<string,bool> endpointAllowed;
    private readonly string? fixedMode;
    private readonly bool standaloneCutProfiles;
    private readonly bool pacerCenter;
    private int displayedModeIndex;

    // MaaUma mode-switch drafts v1
    private readonly Dictionary<(string Mode,int Slot),ModeSwitchDraft> modeSwitchDrafts=new();
    private readonly Dictionary<(string Mode,int Slot),JObject> savedContinuationSettings=new();
    private readonly Dictionary<(string Mode,int Slot),JObject> unsubmittedContinuationDrafts=new();
    private bool restoringContinuationModeDraft;
    private JObject? currentRecord;
    private readonly TextBlock presetModeCaption=Label("常用配置",12);
    private readonly Button resumeRecord=new(){Name="PacerResumeRecord",Content="按原记录续跑",IsVisible=false};
    private readonly Button continueFound=new(){Name="PacerContinueFound",Content="原局转自动育成",IsVisible=false};
    private readonly Button resumeManualHandoff=new(){Name="PacerResumeManualHandoff",Content="技能已学完，继续本局",IsVisible=false};
    private readonly CheckBox newCareerAfterHandoff=new(){Name="PacerNewCareerAfterHandoff",Content="旧局已手动结束，按当前配置开始新一轮",IsVisible=false};
    private string? newCareerHandoffRun;
    private string? newCareerHandoffEndpoint;
    public string CurrentMode=>Mode;
    private string PresetKind=>pacerCenter&&!IsCut?"career":"cut";
    private readonly ComboBox presetSlots = new() {Name="PacerPresetSlot",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly Button savePreset = new() {Name="PacerSavePreset",Content="保存配置"};
    private readonly Grid presetRow = new() {ColumnDefinitions=new("*,Auto"),ColumnSpacing=8};
    private bool settingsHostedSeparately;
    public bool SupportsSettingsPages => standaloneCutProfiles;
    private int presetId=1;
    private bool presetBusy;
    private readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(1) };
    private readonly ComboBox records = new() { Name="PacerRecords", HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly ComboBox mode = new() { Name="PacerMode", ItemsSource=new[] { "普通育成", "刷切 · 才能出众" }, SelectedIndex=0 };
    private readonly TextBlock recordLabel = Label("当前局记录",12);
    private readonly TextBlock recordNote = Label("记录只建立本地档案；点击开始时根据现场继续育成或按配置开局。",12);
    private readonly TextBlock subtitle = Label("接管当前育成 / 按配置开局 · 凯旋门",12);
    private readonly StackPanel careerOptions = new() { Spacing=12 };
    private readonly StackPanel cutOptions = new() { Spacing=10, IsVisible=false };
    private readonly UmaDecisionPreferences decisionPreferences = new();
    private readonly Expander decisionPreferencesSection;
    private bool decisionPreferencesAvailable;
    private readonly HashSet<string> resolvedSchemas = new(StringComparer.Ordinal);
    private readonly Dictionary<string, int> schemaAttempts = new(StringComparer.Ordinal);
    private readonly UmaAiOptions aiOptions=new();
    private readonly MaaUmaAiStatusPanel aiStatus=new();
    private readonly Expander aiSection;
    private bool aiAvailable;
    private readonly UmaContinuationOptions continuation = new() { Name="PacerContinuationOptions" };
    private readonly Expander continuationSection;
    private readonly TextBlock continuationStatus = Label("续养节点：尚未启用",12);
    private readonly TextBlock continuationDetails = Label("",12);
    private readonly Expander continuationResults;
    private bool continuationAvailable;
    private readonly ComboBox careerCharacter = new() { Name="PacerCareerCharacter" };
    private readonly IReadOnlyList<UmaTraineeChoice> careerCharacters;
    private readonly TextBox careerCharacterName = new() { Name="PacerCareerCharacterName", Watermark="当前角色的确切中文名" };
    private readonly ComboBox careerDeck = new() { Name="PacerCareerDeck", ItemsSource=Enumerable.Range(0,11).Select(i=>i==0 ? "沿用当前卡组" : $"卡组 {i}").ToArray(), SelectedIndex=0 };
    private readonly ComboBox careerBorrow = new() { Name="PacerCareerBorrow" };
    private readonly IReadOnlyList<UmaSupportChoice> careerBorrowChoices;
    private readonly TextBox careerBorrowLevel = new() { Name="PacerCareerBorrowLevel", Text="1" };
    private readonly ComboBox careerBorrowBreak = new() { Name="PacerCareerBorrowBreak", ItemsSource=new[] {
        "不限突破", "至少 1 破", "至少 2 破", "至少 3 破", "满破（4 破）" }, SelectedIndex=0 };
    private readonly ComboBox cutCharacter = new() { Name="PacerCutCharacter" };
    private readonly TextBox cutCharacterSearch=new() {Name="PacerCutCharacterSearch",Watermark="输入角色名、服装名或编号"};
    private readonly IReadOnlyList<UmaTraineeChoice> cutCharacters;
    private readonly TextBlock cutCharacterHint = Label("",12);
    private readonly TextBox cutName = new() { Name="PacerCutName", Watermark="当前所选角色的确切中文名" };
    private readonly TextBox cutAttempts = new() { Name="PacerCutAttempts", Text="20" };
    private readonly TextBox cutItems = new() { Name="PacerCutItems", Text="0" };
    private readonly TextBox cutCarrots = new() { Name="PacerCutCarrots", Text="0" };
    private readonly ComboBox cutCheckMode = new() { ItemsSource=new[] { "事件触发＋间隔补查", "每回合检查（对照）" }, SelectedIndex=0 };
    private readonly TextBox cutInterval = new() { Text="4" };
    private readonly CheckBox cutDebutRetry = new() { Content="出道失利用已有闹钟重赛", IsChecked=true };
    private readonly CheckBox cutCharacterMiss = new() { Name="PacerCutCharacterMiss", Content=new TextBlock {Text="角色专属小切事件后，查无切则重开",TextWrapping=TextWrapping.Wrap}, IsChecked=false };
    private readonly CheckBox cutTrainingFailure = new() { Name="PacerCutTrainingFailure", Content="训练失败后弃养重开", IsChecked=false };
    private readonly CheckBox cutRetain = new() { Content="详细过程记录（时限见组件维护说明）", IsChecked=false };
    private readonly CheckBox cutDiscardFound = new() { Name="PacerCutDiscardFound", Content="耐久测试：有切通知后弃养并继续（仅流程验证）", IsChecked=false };
    private readonly TextBox cutTokenFile = new() { Watermark="可留空；选择已保存的 PushPlus 令牌文件" };
    private readonly TextBox cutPushToken = new() {Name="PacerPushToken",PasswordChar='●',Watermark="直接粘贴 PushPlus token；保存后隐藏"};
    private readonly TextBlock pushStatus = new() {Name="PacerPushStatus",Text="推送设置加载中……",TextWrapping=TextWrapping.Wrap,FontSize=12};
    private readonly Button pushSave = new() {Name="PacerPushSave",Content="保存令牌"};
    private readonly Button pushClear = new() {Name="PacerPushClear",Content="关闭推送"};
    private readonly Button pushTest = new() {Name="PacerPushTest",Content="发送测试通知"};
    private bool pushBusy;
    private readonly TextBox cutTemplate = new() { Watermark="可留空；已有育成记录目录" };
    private readonly ComboBox cutDeck = new() { Name="PacerCutDeck", ItemsSource=Enumerable.Range(0,11).Select(i=>i==0 ? "沿用当前卡组" : $"卡组 {i}").ToArray(), SelectedIndex=0 };
    private readonly ComboBox cutBorrow = new() { Name="PacerCutBorrow" };
    private readonly TextBox cutBorrowSearch=new() {Name="PacerCutBorrowSearch",Watermark="输入角色名、卡名、类型或编号"};
    private readonly IReadOnlyList<UmaSupportChoice> cutBorrowChoices;
    private readonly TextBox cutBorrowLevel = new() { Name="PacerCutBorrowLevel", Text="1" };
    private readonly ComboBox cutBorrowBreak = new() { Name="PacerCutBorrowBreak", ItemsSource=new[] {
        "不限突破", "至少 1 破", "至少 2 破", "至少 3 破", "满破（4 破）" }, SelectedIndex=0 };
    private readonly CheckBox cutConfirmed = new() { Name="PacerCutSetupConfirmed", Content="已配好角色、卡组和种马，当前在该局第一回合" };
    private readonly StackPanel cutRuntime = new() { Spacing=7, IsVisible=false };
    private readonly TextBlock cutProgress = Label("刷切尚未开始",18);
    private readonly TextBlock cutTiming = Label("已完成局平均耗时 —",12);
    private readonly TextBlock cutCheck = Label("查切结果：待检查",12);
    private readonly TextBlock cutResources = Label("TP 药 0 · 萝卜 0",12);
    private readonly TextBlock cutNotification = Label("通知：有切时保留本局并通知",12);
    private readonly TextBlock ssSieveRuntime = Label("",12);
    private readonly ComboBox strategy = new() { Name="PacerStrategy", ItemsSource=StrategyRevisionItems, SelectedIndex=FactoryStrategyIndex, HorizontalAlignment=HorizontalAlignment.Stretch };
    private readonly TextBlock strategyStatus = Label("策略版本只对下次新建生效；继续原局沿用开局时的版本。",12);
    private readonly Dictionary<string, TextBox> targets = new();
    private readonly TextBox risk = new() { Text = "25" };
    private readonly TextBox mei = new() { Watermark = "未知可留空" };
    private readonly TextBox limit = new() { Text = "72" };
    private readonly MidSkillLearningEditor midSkillLearning;
    private readonly UmaArcSkillPolicyEditor arcSkillPolicy;
    private readonly Expander arcSkillSection;
    private readonly Expander midSkillSection;
    private readonly TextBlock midSkillSummary=Label("中途学习：未启用",12);
    private readonly Button midSkillOpen=new() {Name="PacerOpenMidSkillSettings",Content="前往技能学习",IsVisible=false};
    public event Action? MidSkillSettingsRequested;
    private readonly CheckBox retain = new() { Content = "详细五页训练记录（时限见组件维护说明）" };
    private readonly CheckBox manualFirstArc = new() { Name="PacerManualFirstArc", Content="首次凯旋门前停下，手动学技能", IsChecked=false };
    private readonly CheckBox manualFinalArc = new() { Name="PacerManualFinalArc", Content="末次凯旋门前交还操作", IsChecked=false };
    private readonly TextBlock manualHandoffStatus = new() { Name="PacerManualHandoffStatus",TextWrapping=TextWrapping.Wrap,IsVisible=false };
    private readonly TextBlock device = Label("设备：尚未选择");
    private readonly TextBlock account = Label("账号：未从游戏确认（不登录、不切号）", 12);
    private readonly TextBlock owner = Label("占用：等待读取", 12);
    private readonly TextBlock stateText = Label("待开始", 16);
    private readonly TextBlock career = Label("等待读取当前育成", 20);
    private readonly TextBlock date = Label("启动后从当前局记录显示阶段与回合", 12);
    private readonly TextBlock stats = Label("速度 —     耐力 —     力量 —     毅力 —     智力 —", 16);
    private readonly TextBlock currentStep = Label("当前步骤：等待开始",12);
    private readonly TextBlock action = Label("尚未连接运行记录");
    private readonly TextBlock lastSegmentText=new() {Name="PacerLastSegmentResult",TextWrapping=TextWrapping.Wrap,FontSize=12,IsVisible=false};

    // MaaUma Pacer entry help and stop report v1
    private readonly Button submitStopReport = new() { Name="PacerSubmitStopReport", Content="查看并提交停止报告", IsEnabled=false };
    private readonly MaaUmaNativeStopDiagnosticsButton exportStopDiagnostics = new();
    private readonly Button openGettingStarted = new() { Name="PacerOpenGettingStarted", Content="查看新手指南" };
#pragma warning disable CS0067 // Preserved for existing subscribers.
    public event Action? GettingStartedRequested;
#pragma warning restore CS0067
    private bool stopReportBusy, stopReportAvailable;

    private readonly TextBlock timing = Label("本次运行 —   暂停 —   墙钟时间 —", 12);
    private readonly TextBlock midSkillRuntimeStatus = Label("", 12);
    private readonly TextBlock log = Label("尚无运行记录。", 12);
    private readonly TextBlock hint = Label("已有育成就继续；主页没有育成时按选马、卡组与借卡配置开局。", 12);
    private readonly TextBlock overviewProgress = Label("本轮 · 尚未开始", 15);
    private readonly TextBlock overviewEquipment = Label("", 14);
    private readonly Button start = new() { Name="PacerStart", Content = "开始育成", IsEnabled = false };
    private readonly Button pause = new() { Name="PacerPause", Content = "暂停", IsEnabled = false };
    private readonly Button stop = new() { Name="PacerStop", Content = "停止脚本", IsEnabled = false };
    private readonly StackPanel configuration = new() { Spacing = 12 };
    private readonly Grid body = new() { ColumnDefinitions = new("360,*"), RowDefinitions = new("*") };
    private readonly Control configCard;
    private readonly Control runtimeCard;
    private readonly WrapPanel footerButtons;
    private PacerOverviewPreflightCard? overviewPreflightCard;
    private EventPreferenceEditor? boundEventEditor;
#pragma warning disable CS0067 // Preserved for existing subscribers.
    public event Action? CustomWeightsRequested;
#pragma warning restore CS0067
    public event Action? ConfigStrategyRequested;
    internal void OpenUafTuning()
    {
        ConfigStrategyRequested?.Invoke();
        Avalonia.Threading.Dispatcher.UIThread.Post(() => {
            if(WorkflowStrategyTargetsPage is not Control page)return;
            var item=Avalonia.LogicalTree.LogicalExtensions.GetLogicalDescendants(page)
                .OfType<Expander>().FirstOrDefault(x=>x.IsVisible && x.Name?.EndsWith("UafAdvanced",StringComparison.Ordinal)==true);
            if(item!=null){item.IsExpanded=true;item.BringIntoView();}
        },Avalonia.Threading.DispatcherPriority.Loaded);
    }
    public event Action? ConfigEventsRequested;
    public event Action<string, bool, bool>? PrimaryRunStateChanged;
    internal void RefreshOverviewPreflightCard()
    {
        if (overviewPreflightCard == null || workflowLibrary == null) return;
        var ov = workflowLibrary.ReadOverviewSummary();
        var (evScope, evManual, withStr) = boundEventEditor?.ReadPreflightSummary() ?? ("全局事件库", 0, "自动选择");
        overviewPreflightCard.Update(
            ov.ModeProfile,
            ov.EquipmentBatch,
            ov.State,
            ov.PuritySummary,
            OverviewTargetsSummary(),
            $"{evScope} · 已指定 {evManual} 项事件",
            workflowLibrary.HasCompanionEvent ? $"同行角色优先：{withStr}" : null);
        var record=snapshot.Obj("record");var runtime=snapshot.Obj("control").Obj("runtime");
        UpdateOverviewProgressBars(record,runtime,record.Obj("last_turn").Obj("before").Obj("current_stats"));
    }
    private JObject? snapshot;
    private JObject? cutDraft;
    private JObject? loadedLarcPolicy;
    private string? commandError;
    private string listedEndpoint = "";
    private string listedMode = "";
    private bool refreshing;
    private bool submitting;
    private bool applying;
    private string? runRoot;
    private static readonly HashSet<string> Active = new() { "starting", "running", "pause_requested", "paused", "resume_requested", "stop_requested", "unresponsive" };
    internal bool IsRunActive => submitting || Active.Contains(snapshot?.Obj("control").Str("state") ?? "idle");
    private static readonly Dictionary<string, string> States = new() {
        ["idle"]="待开始", ["starting"]="正在启动", ["running"]="运行中", ["pause_requested"]="正在暂停",
        ["paused"]="已暂停", ["resume_requested"]="正在继续", ["stop_requested"]="正在停止", ["stopped"]="已停止", ["unresponsive"]="任务无响应"
    };
    private bool IsCut => mode.SelectedIndex==1;
    private string Mode => IsCut ? "cut" : "career";
    private UmaTraineeChoice? CutCharacter => cutCharacter.SelectedItem as UmaTraineeChoice;
    private UmaTraineeChoice? CareerCharacter => careerCharacter.SelectedItem as UmaTraineeChoice;
    private static readonly Dictionary<string,string> CutStates = new() {
        ["ready"]="待开始", ["running"]="运行中", ["found"]="已确认才能出众 · 本局已保留",
        ["unknown"]="状态未读清 · 本局已保留", ["stopped"]="已停止 · 当前局已保留",
        ["limit_reached"]="已达到本批次次数上限", ["route_failed"]="流程中断 · 查看停点后可续跑"
    };

    private static readonly Dictionary<string,string> RuntimeSteps = new() {
        ["ai_decision"]="正在等待AI选择", ["larc_ai_pause"]="AI暂不可用，已暂停保留；恢复后重新观察当前页面",
        ["starting"]="启动育成流程", ["turn_start"]="读取本回合状态", ["capture"]="采集游戏画面",
        ["read_training"]="读取训练选项", ["execute_training"]="执行训练",
        ["execute_mei_outing"]="安排黄帽外出", ["execute_rest"]="安排休息",
        ["execute_low_vitality_rest_from_main_menu"]="安排休息", ["execute_clinic"]="前往医务室",
        ["career_license_start"]="准备运行", ["career_batch_next"]="准备下一局",
        ["career_batch_current"]="准备当前局", ["ss_sieve_attempt_start"]="开始群星赛筛选",
        ["ss_sieve_opening"]="准备开局", ["ss_sieve_abandon"]="结束未达标的育成局",
        ["before_input"]="准备操作游戏画面", ["waiting"]="等待画面或当前操作完成",
        ["loading"]="等待游戏画面加载", ["enter_race_from_race_day"]="从比赛日进入赛事",
        ["go_to_race_from_detail"]="进入本场比赛", ["confirm_race_entry"]="确认参赛",
        ["view_race_result"]="查看比赛结果", ["race_result_continue"]="继续比赛结算",
        ["cut_attempt_start"]="开始本局刷切", ["cut_before_turn"]="检查下一回合的续养条件",
        ["cut_restart"]="结束上一局并准备重新开局", ["cut_safe_boundary"]="等待当前操作结束",
        ["cut_license_start"]="准备运行", ["skills_start"]="准备读取技能列表",
        ["skills_capture"]="识别技能列表", ["run_once"]="分析本回合并选择行动",
        ["race_freeze_observation"]="检查比赛画面是否卡住", ["race_freeze_restart"]="恢复卡住的比赛流程",
        ["larc_ss_information.open"]="打开群星赛信息", ["larc_ss_information.scroll_up"]="向上翻阅群星赛信息",
        ["larc_ss_information.scroll_down"]="向下翻阅群星赛信息", ["larc_ss_information.close"]="关闭群星赛信息并返回训练页",
        ["tap"]="点击游戏画面", ["tap_no_wait"]="点击游戏画面", ["swipe"]="滑动游戏列表",
        ["training"]="执行训练", ["train"]="执行训练", ["race"]="处理比赛流程",
        ["event_choice"]="选择事件选项", ["rest"]="安排休息", ["outing"]="处理外出",
        ["adaptation"]="检查海外适应性", ["ss_reward_information"]="读取群星赛奖励信息",
        ["main_menu_state"]="读取育成主页状态", ["home_preparation"]="准备进入训练页",
        ["cut_status"]="检查才能出众", ["finished"]="本次运行已结束"
    };
    private static readonly Dictionary<string,string> RuntimeReasons = new() {
        ["larc_ss_information_failed"]="读取群星赛信息失败",
        ["unsupported_screen:loading"]="比赛画面仍在加载，尚未识别到下一步操作",
        ["unsupported_screen"]="当前页面尚未识别到可继续的操作",
        ["input_not_confirmed"]="尚未确认操作是否执行成功",
        ["information_open_frozen"]="打开群星赛信息后，画面持续没有变化",
        ["information_open_deferred"]="等待群星赛信息页打开",
        ["information_entry_unverified"]="尚未识别到群星赛信息入口",
        ["information_page_lost"]="当前画面已不在群星赛信息页",
        ["return_training_unverified"]="尚未确认已返回训练页",
        ["training_hud_changed"]="返回后的回合或属性发生变化，需要重新识别",
        ["scroll_coverage_incomplete"]="群星赛信息尚未完整读取",
        ["returned_after_collection"]="群星赛信息读取完成，已返回训练页",
        ["ss_not_unlocked"]="群星赛尚未解锁",
        ["freeze_navigation_not_proved"]="暂未满足自动恢复条件",
        ["race_transition_no_progress_timeout"]="比赛页面长时间没有推进",
        ["career_transition_no_progress_timeout"]="育成页面长时间没有推进",
        ["restart_page_unrecognized"]="重新开局时未识别当前页面",
        ["restart_action_repeated_surface"]="重新开局操作后仍停在同一页面",
        ["refill_page_unrecognized"]="未识别到训练值恢复页面",
        ["tp_refill_limit_or_item_not_visible"]="补给额度不足，或未找到可用的TP药和宝石",
        ["tp_item_stock_unknown"]="未读清TP药库存",
        ["tp_insufficient_no_allowed_resources"]="当前TP不足，没有可用药品或已允许的后备补给",
        ["tp_carrots_insufficient"]="萝卜不足，本次TP补给已结束",
        ["tp_refill_limit"]="本次TP补给次数或消费额度已用完",
        ["refill_unit_cost_unknown"]="尚未识别本次萝卜花费，当前页面已保留",
        ["event_route_preflight"]="事件选项操作前检查未通过",
        ["transition_contract_missing"]="页面切换状态尚未确认",
        ["terminal_rating_without_finish_receipt"]="已到结算评分页，但结算完成尚未确认",
        ["cut_cutoff_absent"]="已到刷切截止点，未发现才能出众",
        ["cut_character_event_absent"]="角色事件后无切，按批次规则处理重开",
        ["cut_found"]="已确认才能出众，当前局已保留",
        ["cut_condition_found"]="已确认才能出众，当前局已保留",
        ["cut_character_mismatch"]="游戏角色与配置不一致",
        ["new_cycle_current_scene_unverified"]="尚未识别到可接手的育成画面，本局已保留；请保持育成主页面稳定，无弹窗时可提交报告。",
        ["larc_adaptation_unreadable"]="海外适应性页面读取未完成，已保留本局，可提交诊断。",
        ["training_failed"]="检测到训练失败",
        ["mei_unlock_failed"]="黄帽外出解锁失败",
        ["supporter_deadline_missed"]="期限所需协助者积分未达标",
        ["no_cut_after_character_event"]="角色切事件结束，未发现才能出众",
        ["ordinary_abandon_confirmed"]="已确认放弃上一局",
        ["attempt_limit_after_abandon"]="本轮次数已用完",
        ["user_stop"]="已按要求停止，当前育成保留",
        ["execution_exception"]="执行过程出现异常",
        ["coordinate_unverified"]="操作位置尚未识别清楚",
        ["capture_failed"]="未能取得游戏截图", ["unsupported_capture"]="不支持当前游戏截图尺寸",
        ["adb_connect_failed"]="未能连接模拟器", ["device_busy"]="设备正被其他任务使用",
        ["backend_running"]="后台任务尚未退出", ["application_running"]="程序或更新助手仍在运行",
        ["ready_main_menu"]="已回到育成主页", ["route_state_out_of_scope"]="当前页面尚未识别到可继续的流程",
        ["max_steps_reached"]="达到本段处理步数上限", ["started"]="已启动本轮任务",
        ["paused"]="已暂停", ["stopped"]="已停止", ["resumed"]="已继续运行",
        ["ready"]="准备就绪", ["completed"]="本段处理已完成",
        ["resume_partial_action_requires_reconciliation"]="暂停前的操作结果尚未确认，需要重新读取现场",
        ["service_unavailable"]="暂时无法连接服务",
        ["ModuleNotFoundError"]="缺少运行所需模块", ["ImportError"]="无法加载运行所需模块",
        ["FileNotFoundError"]="缺少运行所需文件", ["TimeoutError"]="操作等待超时",
        ["TimeoutExpired"]="操作等待超时", ["PermissionError"]="没有权限访问所需文件或设备",
        ["ValueError"]="读取的参数或状态不符合预期", ["RuntimeError"]="运行过程出现异常"
    };

    public void SetSettingsHostVisible(bool visible)
    {
        if(!settingsHostedSeparately)return;
        if(visible)timer.Start();
        else {timer.Stop();schemaAttempts.Clear();}
    }

    private static TextBlock Label(string text, double size=14) => new() { Text=text, FontSize=size, TextWrapping=TextWrapping.Wrap };
    private static Border Card(Control content)
    {
        var card=new Border {Child=content,Padding=new Thickness(18),CornerRadius=new CornerRadius(10),BorderThickness=new Thickness(1)};
        card.Bind(Border.BorderBrushProperty,new DynamicResourceExtension("SukiControlBorderBrush"));return card;
    }
    private static GlassCard CenterCard(Control content)=>new(){Content=content,Padding=new Thickness(22),
        CornerRadius=new CornerRadius(14),IsAnimated=false,IsOpaque=true};
    private static StackPanel Field(string label, Control control)
    {
        var panel = new StackPanel { Spacing=5 }; panel.Children.Add(Label(label,12)); panel.Children.Add(control); return panel;
    }
    private bool? lastShowSideLuck, lastLegacyNarrow;
    private void Reflow()
    {
        if(pacerCenter&&workflowLibrary!=null) {
            if(Bounds.Width<=0)return;
            ReflowPolishedOverview();
            RenderRealtimeLuckMascot(realtimeLuckCard?.IsVisible==true);
            return;
        }
        if(Bounds.Width<=0)return;
        var narrow = PacerLayoutGuard.NextNarrow(Bounds.Width, 770, lastLegacyNarrow, 24);
        if(lastLegacyNarrow==narrow)return;
        lastLegacyNarrow=narrow;
        body.ColumnDefinitions = new(narrow ? "*" : "360,*"); body.RowDefinitions = new(narrow ? "Auto,Auto" : "*");
        Grid.SetRow(configCard,narrow&&pacerCenter?1:0);
        Grid.SetColumn(runtimeCard,narrow ? 0 : 1); Grid.SetRow(runtimeCard,narrow&&!pacerCenter?1:0);
        runtimeCard.Margin = narrow ? (pacerCenter?new Thickness(0,0,0,16):new Thickness(0,16,0,0)) : new Thickness(16,0,0,0);
    }
    private async Task ReadSchemaAsync(string action, Action<JObject> configure, Action<bool> show)
    {
        // Cache an explicit unsupported response too. Transport failures get
        // one retry on a later refresh, with a fresh budget on reattachment.
        if(resolvedSchemas.Contains(action) || schemaAttempts.GetValueOrDefault(action)>=2)return;
        schemaAttempts[action]=schemaAttempts.GetValueOrDefault(action)+1;
        try {
            var schema=await bridge.Request(new JObject {["action"]=action});
            if(schema.Bool("available") is not bool available) { show(false); return; }
            if(available)configure(schema);
            show(available);
            resolvedSchemas.Add(action);
        } catch (Exception) {
            show(false);
        }
    }

    public async Task Refresh()
    {
        if (refreshing || submitting || presetBusy) return;
        refreshing = true;
        try
        {
            // Legacy dedicated panels keep their target restriction. The
            // shared center can prepare application-local settings first.
            if (!standaloneCutProfiles && !endpointAllowed(context().Endpoint)) {
                DisplayRefreshError("请先在系统设置中选择模拟器，任务会沿用同一连接。");
                return;
            }
            await ReadSchemaAsync("decision_preferences_schema",
                schema=>decisionPreferences.Configure(schema["tuning_schema"] as JObject,
                    value=>bridge.Request(new JObject {["action"]="validate_decision_preferences",["profile"]=value}),
                    value=>bridge.Request(new JObject {["action"]="preview_decision_preferences",["profile"]=value["profile"],["scenario"]=value["scenario"]})),
                available=>decisionPreferencesSection.IsVisible=decisionPreferencesAvailable=available);
            await ReadSchemaAsync("ai_schema", schema=>aiOptions.SetProvider(schema["provider"] as JObject),
                available=>aiSection.IsVisible=aiAvailable=available);
            await ReadSchemaAsync("continuation_schema", _=>{},
                available=>continuationSection.IsVisible=continuationAvailable=available);
            var current = context();
            var endpoint = current.Endpoint;
            ApplyIdleModeFromWorkflowLibrary();
            var requestedMode=Mode;
            if(standaloneCutProfiles && !endpointAllowed(endpoint))
            {
                var local=await bridge.Request(new JObject {["action"]="configuration_snapshot",["mode"]=requestedMode});
                if(submitting || Mode!=requestedMode)return;
                snapshot=local["snapshot"] as JObject??throw new InvalidOperationException("本地配置状态未读完整，请稍后重试。");
                if(listedMode!=requestedMode) {
                    var profiles=local[$"{PresetKind}_presets"] as JObject??throw new InvalidOperationException("本地配置未读完整，请稍后重试。");
                    LoadPresets(profiles,true);listedMode=requestedMode;
                }
                listedEndpoint="";
                Render(context());
                if(!Active.Contains(snapshot.Obj("control").Str("state")??"idle")&&commandError==null)
                    hint.Text="可以先编辑并保存配置；开始任务前，请在系统设置中选择模拟器连接。";
                return;
            }
            if (!endpointAllowed(endpoint))
            {
                DisplayRefreshError("请先在系统设置中选择 MuMu 设备，随后回到育成中心。");
                // Continue polling an already running career even if selection changes.
                if (snapshot.Obj("control").Str("state") is not string prior || !Active.Contains(prior)) return;
                endpoint = (string?)snapshot?["endpoint"] ?? "";
            }
            if ((listedEndpoint != endpoint || listedMode != Mode) && !Active.Contains(snapshot.Obj("control").Str("state") ?? "idle"))
            {
                var result = await bridge.Request(new JObject { ["action"]="list", ["endpoint"]=endpoint, ["mode"]=Mode });
                if(submitting || context().Endpoint!=endpoint || Mode!=requestedMode)return;
                var listedSnapshot=result.RequireObj("snapshot");
                var defaults=result["defaults"] as JObject ?? new();
                var choices = new List<Choice> { new("", IsCut ? "新建刷切批次（接管首局）" : "新建当前局记录（不是开新局）", defaults) };
                if(!standaloneCutProfiles && result.Arr("records") is JArray rows)
                    foreach(var row in rows.OfType<JObject>())
                        if(row.Str("path") is string path && row.Str("label") is string label && row.Obj("settings") is JObject settings)
                            choices.Add(new(path,label,settings,(bool?)row["can_resume"]!=false,(string?)row["resume_reason"],row.Obj("cut")));
                var confirmed=cutConfirmed.IsChecked==true && (listedEndpoint=="" || listedEndpoint==endpoint);
                applying=true; records.ItemsSource=choices; records.SelectedIndex=0; applying=false;
                snapshot=listedSnapshot; listedEndpoint=endpoint; listedMode=Mode;
                if(pacerCenter&&Active.Contains(snapshot.Obj("control").Str("state")??"idle")&&
                    (string?)snapshot["mode"] is "career" or "cut") {
                    applying=true;mode.SelectedIndex=(string?)snapshot["mode"]=="cut"?1:0;displayedModeIndex=mode.SelectedIndex;applying=false;
                    listedMode=Mode;ApplyModePresentation();
                }
                if(standaloneCutProfiles) {
                    var profiles=result[$"{PresetKind}_presets"] as JObject ?? await bridge.Request(new JObject {["action"]=$"{PresetKind}_presets",["mode"]=Mode,["endpoint"]=endpoint});
                    LoadPresets(profiles,true);
                } else if(IsCut) {
                    ApplySettings(cutDraft ?? defaults);
                    if(cutDraft!=null)cutConfirmed.IsChecked=confirmed;
                }
            }
            else {
                var result=await bridge.Request(new JObject { ["action"]="snapshot", ["endpoint"]=endpoint, ["mode"]=Mode,
                    ["run_root"]=string.IsNullOrEmpty((records.SelectedItem as Choice)?.Path) ? null : (records.SelectedItem as Choice)!.Path });
                if(submitting || context().Endpoint!=endpoint || Mode!=requestedMode)return;
                snapshot=result;
                if(pacerCenter&&result["current_record"] is JObject record)currentRecord=record;
            }
            Render(current);
        }
        catch (Exception error)
        {
            FreezeRuntimeClock();
            DisplayRefreshError(error.Message.Contains("larc_policy_revision_unknown",StringComparison.Ordinal)
                ? "旧配置的策略不可用，请切换配置或复制为标准策略。"
                : "读取育成状态失败，"+RuntimeText(error.Message));
        }
        finally { refreshing=false; }
    }
}
