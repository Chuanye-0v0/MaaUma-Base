using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using SukiUI.Controls;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>The mode library is shared by the run overview and the editor; each configuration owns its values.</summary>
public sealed partial class UmaWorkflowLibraryView : StackPanel
{
    private readonly Func<JObject, Task<JObject>> request;
    private readonly Action<JObject> started;
    private readonly Func<Task<JObject>>? seedPolicies;
    private readonly UmaDecisionPreferences preferences;
    private readonly UmaCareerWorkflowEditor editor;
    private readonly ComboBox modes = new() { Name="WorkflowLibraryMode", MinWidth=190, Height=34, HorizontalAlignment=HorizontalAlignment.Stretch };
    private readonly ComboBox profiles = new() { Name="WorkflowLibraryConfiguration", MinWidth=190, Height=34, HorizontalAlignment=HorizontalAlignment.Stretch };
    private readonly TextBlock summary = new() { Name="WorkflowNextEquipment", FontSize=14, FontWeight=FontWeight.SemiBold,
        TextWrapping=TextWrapping.Wrap, MaxLines=2, TextTrimming=TextTrimming.CharacterEllipsis };
    private readonly TextBlock status = Note("正在读取本地模式与配置。");
    private readonly ContentControl page = new() { HorizontalContentAlignment=HorizontalAlignment.Stretch };
    private readonly WrapPanel tabs = new();
    private readonly StackPanel strategyPanel = new() { Spacing=10 };
    private readonly TextBlock weightsTitle = new() { Text="自定义权重", FontSize=20, IsVisible=false };
    private readonly TextBlock weightsHelp = Note("选择要调整的培养阶段，保存配置后用于下次开局。正在运行的局沿用原设置。");
    private readonly StackPanel advancedFlowPanel = new() { Name="WorkflowAdvancedFlowPage", Spacing=8 };
    private readonly ComboBox strategySteps = new() { Name="WorkflowStrategyStep", Height=34, HorizontalAlignment=HorizontalAlignment.Stretch };
    private readonly Control strategyStepField;
    private readonly TextBlock strategySummary = Note("");
    private readonly Dictionary<string,string> strategySelections = new();
    private readonly Dictionary<string,string> ordinarySelections = new();
    private JObject? newPolicyDefaultsByMode;
    private Func<bool>? commitOrdinary;
    private ContentControl? overviewSettings;
    private bool committingOrdinary;
    private bool loadingStrategySteps;
    private readonly TextBox profileName = new() { Name="WorkflowConfigurationName", Watermark="配置名称" };
    private readonly TextBox saveAsName = new() { Name="WorkflowSaveAsName", Watermark="留空自动生成副本名" };
    private readonly TextBox modeName = new() { Name="WorkflowModeName", Watermark="模式名称" };
    private readonly NumericUpDown careerBatchCount = new() { Name="WorkflowCareerBatchCount", Increment=1, FormatString="0", Width=120, MinWidth=120 };
    private readonly StackPanel careerBatchSection = new() { Name="WorkflowCareerBatchSection", Spacing=4, IsVisible=false };
    private readonly TextBlock careerBatchHint = Note("");
    private readonly Control careerBatchField;
    private readonly Button resetCareerBatch;
    private readonly ContentControl configurationEditor = new() { Name="WorkflowConfigurationEditor", HorizontalContentAlignment=HorizontalAlignment.Stretch };
    private readonly TextBlock configurationStatus = Note("");
    private readonly List<Button> actions = new();
    private readonly Dictionary<string, JObject> drafts = new();
    private readonly Dictionary<string, string> profileNames = new();
    private readonly HashSet<string> dirty = new();
    private readonly Dictionary<string, JObject> buildDrafts = new();
    private readonly Dictionary<string, string> buildNames = new();
    private readonly HashSet<string> dirtyBuilds = new();
    private readonly Dictionary<string, JObject> purityUndoBuilds = new();
    private bool isV2;
    private string? buildId;
    private string? pacerRoot;
    private JObject? builtinTemplates;
    private bool v2BuiltinMode => isV2 && UmaWorkflowLibraryModel.IsBuiltinMode(modeId);
    private readonly List<(ContentControl Host,string Section)> settingsPages = new();
    private readonly Button save;
    private readonly Button discardChanges;
    private readonly Button saveOnConfigurationPage;
    private readonly Button createBlank;
    private readonly Button deleteProfile;
    private readonly CheckBox saveAsPurify = new() { Name="WorkflowSaveAsPurify", Content="另存副本时恢复官方纯净权重（清除自定义倍率和高级评分）", IsChecked=false };
    private readonly PacerPurityBadge purityBadge = new();
    private readonly Dictionary<string, JObject> purityUndo = new();
    private readonly Border saveStateBadge = new()
    {
        Name = "WorkflowSaveStateBadge",
        CornerRadius = new CornerRadius(12),
        BorderThickness = new Thickness(1),
        Padding = new Thickness(9, 4),
        VerticalAlignment = VerticalAlignment.Center
    };
    private readonly TextBlock saveStateBadgeText = new()
    {
        Text = "✓ 已保存",
        FontSize = 11,
        FontWeight = FontWeight.SemiBold
    };
    private readonly WrapPanel multiStepBar = new()
    {
        Name = "WorkflowMultiStepBar",
        Orientation = Orientation.Horizontal,
        VerticalAlignment = VerticalAlignment.Center,
        IsVisible = false
    };
    private readonly Dictionary<string, Func<bool>> activeSectionCommits = new();
    private PacerUiProvenanceStore? provenanceStore;
    private bool saveAsPurifyTouched;
    private bool suppressDirty;
    private bool hostedMode;
    private readonly Button showEquipmentButton;
    private JObject library = new();
    private JObject savedLibrary = new();
    private (int Minimum,int Maximum)? careerBatchLimits;
    private string? modeId, profileId;
    private bool loading, busy, initialized, customWeightsPage;
    private string selectedPage = "plan";
    private string? lastInitError;
    private DateTime lastInitAttemptUtc = DateTime.MinValue;
    private int autoRetryCount;
    private readonly Button retryInitButton;
    public bool LibraryReady => initialized;
    public Control SelectorBar { get; }
    public Control ConfigurationPage { get; }
    public event Action? SelectionChanged;
    public event Action? SkillLearningRequested;
    public event Action? RaceScheduleRequested;
    public event Action? OrdinarySettingsRequested;
    public event Action? ConfigurationRequested;
    public event Action? CustomWeightsRequested;
    public event Action<JObject?>? SavedEventPreferences;
    public event Action<string, IReadOnlyList<PurityReport>>? PurityDrawerRequested;
    public event Action<IReadOnlyList<PurityReport>>? PurityReportsChanged;
    public event Action<string, bool, string>? ToastRequested;
    public JObject SelectedDocument => ReadSelectedDocument();
    public string SelectedModeLabel => v2BuiltinMode ? UmaWorkflowLibraryModel.BuiltinModeName(modeId) : ((string?)Mode()?["name"] ?? "育成模式");
    public string SelectedConfigurationLabel => v2BuiltinMode ? ((string?)ActiveBuild()?["name"] ?? "培养方案") : ((string?)Profile()?["name"] ?? "运行配置");
    public string SelectedPrimaryMode => ResolvePrimaryMode(ReadSelectedDocument(), modeId, SelectedModeLabel);
    public string SelectionKey => v2BuiltinMode ? (buildId ?? "") + "@" + (modeId ?? "") : Key;
    public string? SelectedModeId => modeId;
    public string? SelectedProfileId => v2BuiltinMode ? buildId : profileId;
    public string? SelectedBuildId => v2BuiltinMode ? buildId : profileId;
    public void RefreshPurityStatus() => UpdateSummary();
    public (string? StepId, string? Revision) PrimaryStepContext
    {
        get
        {
            var doc = ReadSelectedDocument();
            var node = (doc["run_graph"]?["nodes"] as JArray ?? new()).OfType<JObject>()
                .FirstOrDefault(n => (string?)n["kind"] is "career" or "cut");
            if (node == null) return (null, null);
            var stepId = (string?)node["id"];
            var policy = doc["policies"]?[(string?)node["policy"] ?? "default"] as JObject;
            var optKey = (string?)node["kind"] == "cut" ? "cut_options" : "career_options";
            var rev = policy?[optKey]?["larc_policy"]?["revision"];
            return (stepId, rev?.Type == JTokenType.String ? (string?)rev : null);
        }
    }
    internal static string ResolvePrimaryMode(JObject? document, string? selectedModeId = null, string? selectedModeName = null)
    {
        var graph = document?["run_graph"] as JObject;
        var nodes = (graph?["nodes"] as JArray)?.OfType<JObject>().ToArray() ?? Array.Empty<JObject>();
        var edges = (graph?["edges"] as JArray)?.OfType<JObject>().ToArray() ?? Array.Empty<JObject>();
        var templateId = (string?)document?["template_id"] ?? selectedModeId ?? "";
        if (templateId is "ss_sieve_cycle" or "ace_career_cycle"
            || nodes.Any(n => n.Property("ss_sieve") != null || n.Property("ace_cycle") != null))
            return "cut";
        if (nodes.Length > 0)
        {
            var byId = new Dictionary<string, JObject>(StringComparer.Ordinal);
            foreach (var node in nodes)
                if ((string?)node["id"] is { Length: > 0 } id && !byId.ContainsKey(id))
                    byId[id] = node;
            var currentId = (string?)graph?["entry"];
            var visited = new HashSet<string>(StringComparer.Ordinal);
            while (currentId != null && byId.TryGetValue(currentId, out var step) && visited.Add(currentId))
            {
                var kind = (string?)step["kind"];
                if (kind is "career" or "cut") return kind;
                if (kind is not ("entry" or "continue_current")) break;
                currentId = edges.FirstOrDefault(e =>
                    (string?)e["from"] == currentId && (string?)e["outcome"] == "next")?["to"]?.Value<string>();
            }
            if (nodes.Any(n => (string?)n["kind"] is "cut" or "restart")) return "cut";
            var firstExec = nodes.FirstOrDefault(n => (string?)n["kind"] is "career" or "cut");
            if ((string?)firstExec?["kind"] is ("career" or "cut") and var firstKind) return firstKind;
        }
        if (templateId is "cut_preserve" or "cut_then_career" || templateId.StartsWith("cut", StringComparison.OrdinalIgnoreCase))
            return "cut";
        if (selectedModeName?.Contains("刷切", StringComparison.Ordinal) == true)
            return "cut";
        return "career";
    }
    private static JObject PrimaryOptions(JObject document)
    {
        var node=(document["run_graph"]?["nodes"] as JArray??new()).OfType<JObject>().FirstOrDefault(n=>(string?)n["kind"] is "career" or "cut")
            ?? throw new InvalidOperationException("当前流程没有可编辑的育成步骤。");
        var policy=document["policies"]?[(string?)node["policy"]??"default"] as JObject
            ?? throw new InvalidOperationException("当前步骤的策略尚未读完整。");
        var key=(string?)node["kind"]=="cut"?"cut_options":"career_options";
        if(policy[key] is not JObject)policy[key]=new JObject();var options=(JObject)policy[key]!;
        if(key=="cut_options"){if(options["cut"] is not JObject)options["cut"]=new JObject();options=(JObject)options["cut"]!;}
        return options;
    }
    public JObject PrimaryDecisionPreferences => (JObject)(PrimaryOptions(ReadSelectedDocument())["decision_preferences"]?.DeepClone()??new JObject());
    public JObject PrimaryScoringProfile => preferences.ProfileFor(PrimaryDecisionPreferences);
    public void AttachProvenance(PacerUiProvenanceStore store)
    {
        provenanceStore=store;
        UpdateSummary();
    }
    public void AttachPacerRoot(string root)
    {
        if(string.IsNullOrWhiteSpace(root))return;
        pacerRoot=Path.GetFullPath(root);
        StrategyPackCatalog.RegisterPackRoot(Path.Combine(pacerRoot,"strategy_pack"),reloadIfAdded:true);
    }
    private string ResolvePacerRoot()=>
        !string.IsNullOrWhiteSpace(pacerRoot)?pacerRoot!:Path.Combine(AppContext.BaseDirectory,"pacer");
    private static JObject? SecondaryCareerOptions(JObject document)
    {
        var nodes=(document["run_graph"]?["nodes"] as JArray??new()).OfType<JObject>().ToArray();
        var primary=nodes.FirstOrDefault(n=>(string?)n["kind"] is "career" or "cut");
        if((string?)primary?["kind"]!="cut")return null;
        var careerNode=nodes.FirstOrDefault(n=>(string?)n["kind"]=="career");
        if(careerNode==null)return null;
        var policy=document["policies"]?[(string?)careerNode["policy"]??"default"] as JObject;
        if(policy==null)return null;
        if(policy["career_options"] is not JObject)policy["career_options"]=new JObject();
        return (JObject)policy["career_options"]!;
    }
    public bool PrimarySupportsMeiGamble
    {
        get
        {
            var doc=ReadSelectedDocument();
            if(SelectedPrimaryMode=="career")return true;
            if(SelectedPrimaryMode!="cut")return false;
            var nodes=(doc["run_graph"]?["nodes"] as JArray??new()).OfType<JObject>();
            return !nodes.Any(n=>(string?)n["kind"]=="cut"&&(bool?)n["screening"]?["enabled"]==true);
        }
    }
    public JObject? ReadPrimaryEventPreferences()
    {
        var doc=ReadSelectedDocument();
        var node=(doc["run_graph"]?["nodes"] as JArray??new()).OfType<JObject>().FirstOrDefault(n=>(string?)n["kind"] is "career" or "cut");
        if(node==null)return null;
        var policy=doc["policies"]?[(string?)node["policy"]??"default"] as JObject;
        if((string?)node["kind"]=="cut")
            return (policy?["cut_options"]?["cut"]?["event_preferences"] as JObject ?? policy?["cut_options"]?["event_preferences"] as JObject)?.DeepClone() as JObject;
        return (policy?["career_options"]?["event_preferences"] as JObject)?.DeepClone() as JObject;
    }
    private static bool ShouldMirrorSecondary(JToken? secPrev, JToken? primPrev) =>
        secPrev==null || secPrev.Type==JTokenType.Null
        || (primPrev!=null && JToken.DeepEquals(secPrev,primPrev))
        || (secPrev is JObject secObj && secObj.Count==0);
    public void ApplyPrimaryEventPreferences(JObject? value)
    {
        if(!initialized||!HasValidSelection())return;
        var document=ReadSelectedDocument();
        var options=PrimaryOptions(document);
        var primPrev=options["event_preferences"]?.DeepClone();
        var secondary=SecondaryCareerOptions(document);
        var secPrev=secondary?["event_preferences"]?.DeepClone();
        var changed=false;
        if(value==null||value.Count==0) {
            if(options.Property("event_preferences")!=null) { options.Remove("event_preferences"); changed=true; }
        } else if(!JToken.DeepEquals(options["event_preferences"],value)) {
            options["event_preferences"]=value.DeepClone();
            changed=true;
        }
        if(secondary!=null && ShouldMirrorSecondary(secPrev,primPrev)) {
            if(value==null||value.Count==0) {
                if(secondary.Property("event_preferences")!=null) { secondary.Remove("event_preferences"); changed=true; }
            } else if(!JToken.DeepEquals(secondary["event_preferences"],value)) {
                secondary["event_preferences"]=value.DeepClone();
                changed=true;
            }
        }
        if(!changed)return;
        if(v2BuiltinMode) {
            var db=EnsureBuildDraft(buildId!);
            UmaWorkflowLibraryModel.CaptureV2(db,modeId!,document);
            document=UmaWorkflowLibraryModel.CompileV2(db,modeId!,builtinTemplates);
        } else {
            drafts[Key]=document;
        }
        var previous=loading;loading=true;
        try{editor.LoadDocument(document);}finally{loading=previous;}
        MarkDirty(fromPendingInput:false,fromEventInput:polishEventEditor?.PolishOwnsDraft==true&&polishEventEditor.PolishSaving==false);
    }
    public void ApplyPrimaryDecisionPreferences(JObject value)
    {
        if(!initialized||!HasValidSelection())return;
        var document=ReadSelectedDocument();
        var options=PrimaryOptions(document);
        var primPrev=options["decision_preferences"]?.DeepClone();
        var secondary=SecondaryCareerOptions(document);
        var secPrev=secondary?["decision_preferences"]?.DeepClone();
        options["decision_preferences"]=value.DeepClone();
        if(secondary!=null && ShouldMirrorSecondary(secPrev,primPrev))
            secondary["decision_preferences"]=value.DeepClone();
        if(v2BuiltinMode) {
            var db=EnsureBuildDraft(buildId!);
            UmaWorkflowLibraryModel.CaptureV2(db,modeId!,document);
            document=UmaWorkflowLibraryModel.CompileV2(db,modeId!,builtinTemplates);
        } else {
            drafts[Key]=document;
        }
        var previous=loading;loading=true;
        try{editor.LoadDocument(document);}finally{loading=previous;}
        MarkDirty();
    }

    public UmaWorkflowLibraryView(Func<JObject,Task<JObject>> bridge, Action<JObject> onStarted,
        Func<Task<JObject>>? initialPolicies=null, UmaDecisionPreferences? strategy=null)
    {
        Name="UmaWorkflowLibraryView"; Spacing=12; request=bridge; started=onStarted; seedPolicies=initialPolicies;
        preferences=strategy ?? new UmaDecisionPreferences();
        editor=new UmaCareerWorkflowEditor(request,()=>Task.FromResult((JObject)(ReadSelectedDocument()["policies"]?.DeepClone() ?? new JObject())),
            started,preferences,preferences.Read,value=>preferences.Load(value)) { EmbeddedLibraryMode=true };
        editor.Changed+=()=> { if(loading)return; CaptureEditor(); MarkDirty(); if(selectedPage=="strategy")RefreshStrategySummary(); };
        editor.PlanReturnRequested+=()=>ShowPage("plan");
        strategySummary.Name="WorkflowSelectedStrategySummary";
        strategyStepField=Field("权重适用阶段",strategySteps);strategyStepField.Name="WorkflowStrategyStepField";
        strategyPanel.Children.Add(weightsTitle);
        weightsHelp.IsVisible=false;strategyPanel.Children.Add(weightsHelp);
        strategyPanel.Children.Add(strategyStepField);
        strategyPanel.Children.Add(strategySummary);
        strategySteps.SelectionChanged+=(_,_)=> {
            if(loadingStrategySteps||loading||busy||strategySteps.SelectedItem is not LibraryChoice choice)return;
            if(editor.SelectPolicy(choice.Id,showReturn:!customWeightsPage)){strategySelections[Key]=choice.Id;RefreshStrategySummary();}
        };
        var leftPicks = new WrapPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        Control CompactField(string label, Control input)
        {
            var cap = new TextBlock { Text = label, FontSize = 12, VerticalAlignment = VerticalAlignment.Center };
            cap.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
            return new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 6,
                Margin = new Thickness(0, 2, 10, 2),
                VerticalAlignment = VerticalAlignment.Center,
                Children = { cap, input }
            };
        }
        profiles.Width = 176; profiles.MinWidth = 176; profiles.Height = 32; profiles.MinHeight = 0;
        modes.Width = 198; modes.MinWidth = 198; modes.Height = 32; modes.MinHeight = 0;
        leftPicks.Children.Add(CompactField("模式", modes));
        var configPick = new StackPanel { Orientation=Orientation.Horizontal, Spacing=5, VerticalAlignment=VerticalAlignment.Center, Children={CompactField("配置",profiles), polishDirtyDot} };
        leftPicks.Children.Add(configPick);
        var manageBtn = ActionButton("WorkflowManageConfigurations", "管理配置…", () => { _ = OpenProfileManagerModalAsync(); });
        manageBtn.Height = 32; manageBtn.Padding = new Thickness(11, 0); manageBtn.Margin = new Thickness(0, 2, 6, 2);
        leftPicks.Children.Add(manageBtn);

        saveStateBadge.Child = saveStateBadgeText;
        saveStateBadge.Margin = new Thickness(0, 2, 6, 2);
        purityBadge.Margin = new Thickness(0, 2, 6, 2);
        save = ActionButton("WorkflowSaveConfiguration", "保存 (Ctrl+S)", SaveFromPolishBarAsync);
        save.Height = 32; save.Padding = new Thickness(12, 0); save.Margin = new Thickness(0, 2, 0, 2);
        discardChanges = ActionButton("WorkflowDiscardChanges", "放弃修改", DiscardPolishChanges);
        discardChanges.Height = 32; discardChanges.Padding = new Thickness(10, 0); discardChanges.Margin = new Thickness(0, 2, 6, 2);
        discardChanges.IsVisible = false;

        retryInitButton = new Button { Name = "WorkflowSelectorRetryInit", Content = "↻ 重试读取", Height = 32, Padding = new Thickness(10, 0), Margin = new Thickness(0, 2, 6, 2), IsVisible = false };
        retryInitButton.Click += async (_, _) => { if (busy) return; autoRetryCount = 0; await InitializeAsync(); };

        var rightPicks = new WrapPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        rightPicks.Children.Add(retryInitButton);
        rightPicks.Children.Add(purityBadge);
        InitializePolishSaveBar();

        var topRowGrid = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 10, RowSpacing = 6 };
        topRowGrid.Children.Add(leftPicks);
        Grid.SetColumn(rightPicks, 1);
        topRowGrid.Children.Add(rightPicks);
        bool? lastTopNarrow = null;
        topRowGrid.SizeChanged += (_, _) =>
        {
            var w = topRowGrid.Bounds.Width;
            if (w <= 0) return;
            var narrow = PacerLayoutGuard.NextNarrow(w, 920, lastTopNarrow, 28);
            if (lastTopNarrow == narrow) return;
            lastTopNarrow = narrow;
            topRowGrid.ColumnDefinitions = new(narrow ? "*" : "*,Auto");
            topRowGrid.RowDefinitions = new(narrow ? "Auto,Auto" : "Auto");
            Grid.SetColumn(rightPicks, narrow ? 0 : 1);
            Grid.SetRow(rightPicks, narrow ? 1 : 0);
        };

        summary.FontSize = 12;
        summary.FontWeight = FontWeight.Normal;
        summary.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        var bottomRowGrid = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 10, RowSpacing = 4 };
        bottomRowGrid.Children.Add(summary);
        Grid.SetColumn(multiStepBar, 1);
        bottomRowGrid.Children.Add(multiStepBar);

        var barStack = new StackPanel
        {
            Spacing = 6,
            Children = { topRowGrid, bottomRowGrid }
        };
        SelectorBar = new GlassCard
        {
            Name = "WorkflowLibrarySelectorBar",
            Padding = new Thickness(14, 10),
            CornerRadius = new CornerRadius(12),
            IsAnimated = false,
            IsOpaque = true,
            Content = barStack
        };
        UmaCutPanel.PacerPolishTheme.Secondary(manageBtn);
        purityBadge.RestoreRequested += () => PurifyCurrentDraft(PurityLayer.All, recordUndo: true);
        purityBadge.UndoRequested += UndoPurifyDraft;
        purityBadge.DetailsRequested += () => { if (CustomWeightsRequested != null) CustomWeightsRequested.Invoke(); else OpenStrategy(); };
        purityBadge.DrawerRequested += () => RequestPurityDrawer();
        barStack.Loaded += async (_, _) => { if (!initialized && !busy) await InitializeAsync(); };
        tabs.Children.Add(ActionButton("WorkflowShowFlow","育成方案",()=>ShowPage("plan")));
        showEquipmentButton=ActionButton("WorkflowShowEquipment","常用设置",()=>ShowPage("equipment"));
        tabs.Children.Add(showEquipmentButton);
        tabs.Children.Add(ActionButton("WorkflowShowStrategy","分段策略",OpenStrategy));
        tabs.Children.Add(ActionButton("WorkflowShowAdvancedFlow","高级流程编辑",()=>ShowPage("advanced")));
        Children.Add(tabs);
        var advancedModeTools=new WrapPanel();
        advancedModeTools.Children.Add(ActionButton("WorkflowApplyCurrentMode","应用到当前模式（待保存）",SaveMode));
        advancedModeTools.Children.Add(ActionButton("WorkflowCopyAdvancedMode","另存为新模式",CopyMode));
        advancedModeTools.Children.Add(ActionButton("WorkflowRenameMode","修改模式名称（待保存）",()=> {
            if(Mode() is JObject m&&!string.IsNullOrWhiteSpace(modeName.Text)){m["name"]=modeName.Text.Trim();RefreshPickers();MarkDirty();}
        }));
        advancedFlowPanel.Children.Add(Field("工作流模式名称",modeName));
        advancedFlowPanel.Children.Add(advancedModeTools);
        advancedFlowPanel.Children.Add(Note("这里安排培养、条件与后续分支。应用或另存只更新模式草稿，最后请点底部保存条。"));
        saveOnConfigurationPage=ActionButton("WorkflowSaveFromConfigurationPage","保存当前配置",SaveAsync);
        var copy=ActionButton("WorkflowSaveAsConfiguration","另存为新配置",SaveAsAsync);
        copy.FontWeight=FontWeight.SemiBold;
        copy.Classes.Add("Accent");
        createBlank=ActionButton("WorkflowCreateBlankConfiguration","+ 新建空白纯净配置",CreateBlankConfigurationAsync);
        deleteProfile=ActionButton("WorkflowDeleteConfiguration","🗑 删除当前配置",DeleteSelectedProfileAsync);
        saveAsPurify.IsCheckedChanged+=(_,_)=>{if(!loading)saveAsPurifyTouched=true;};
        configurationStatus.Name="WorkflowConfigurationStatus";
        configurationStatus.Text=status.Text;
        status.PropertyChanged+=(_,change)=> {if(change.Property==TextBlock.TextProperty)configurationStatus.Text=status.Text;};
        // 名称、另存为、删除和新配置入口统一移到管理配置弹窗。
        var batchLabel=PacerPolishTheme.TextBlock("连续育成局数",15);
        PacerPolishTheme.Bind(careerBatchHint,TextBlock.ForegroundProperty,PacerPolishTheme.Mute);
        careerBatchHint.FontSize=13;careerBatchHint.MaxLines=1;careerBatchHint.TextTrimming=TextTrimming.CharacterEllipsis;
        var batchText=new StackPanel{Spacing=3,VerticalAlignment=VerticalAlignment.Center,Children={batchLabel,careerBatchHint}};
        var batchRow=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=14};
        batchRow.Children.Add(batchText);Grid.SetColumn(careerBatchCount,1);batchRow.Children.Add(careerBatchCount);
        careerBatchCount.HorizontalAlignment=HorizontalAlignment.Right;
        careerBatchField=batchRow;
        resetCareerBatch=ActionButton("WorkflowResetCareerBatch","恢复单局育成",()=> {
            ApplyCareerBatchCount(1);RefreshCareerBatch(ReadSelectedDocument());
        });
        careerBatchSection.Children.Add(careerBatchField);

        careerBatchSection.Children.Add(resetCareerBatch);
        ToolTip.SetTip(careerBatchField,"此模式下后续各局沿用当前勾选配置的基本设置。");
        careerBatchCount.ValueChanged+=(_,_)=> {
            if(loading||!careerBatchSection.IsVisible||!careerBatchField.IsVisible)return;
            if(TryReadCareerBatchCount(out var count))ApplyCareerBatchCount(count);
            else MarkDirty();
        };
        ConfigurationPage=new StackPanel {Name="WorkflowConfigurationPage",Spacing=10,Children={
            configurationStatus,careerBatchSection,configurationEditor}};
        ConfigurationPage.Loaded+=async(_,_)=> {
            if(!initialized&&!busy)await InitializeAsync();
            else if(initialized&&!busy&&CommitOrdinary())RefreshConfigurationEditor();
        };
        profileName.PropertyChanged+=(_,change)=> {
            if(change.Property!=TextBox.TextProperty||loading||!initialized||!HasValidSelection())return;
            if(v2BuiltinMode) buildNames[buildId!]=profileName.Text??"";
            else profileNames[Key]=profileName.Text??"";
            MarkDirty();
        };
        Children.Add(page);status.Name="WorkflowLibraryStatus";Children.Add(status);Children.Add(polishSaveBar);
        modes.SelectionChanged+=async(_,_)=> {
            if(loading||busy||polishSwitching||modes.SelectedItem is not LibraryChoice c)return;
            if(c.Id==modeId||(c.Id=="cut_preserve"&&modeId=="cut_then_career"))return;
            if(!await ConfirmSelectionChangeAsync())return;
            modeId=c.Id;
            library["selected_mode_id"]=modeId;
            if(isV2) {
                if(!UmaWorkflowLibraryModel.IsBuiltinMode(modeId))
                    profileId=(string?)Mode()?["selected_profile_id"]??(string?)(Mode()?["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault()?["id"];
            } else {
                profileId=(string?)Mode()?["selected_profile_id"];
            }
            LoadSelection();
        };
        profiles.SelectionChanged+=async(_,_)=> {
            if(loading||busy||polishSwitching||profiles.SelectedItem is not LibraryChoice c)return;
            if(v2BuiltinMode) {
                if(c.Id==buildId)return;
                if(!await ConfirmSelectionChangeAsync())return;
                buildId=c.Id;
                library["selected_build_id"]=buildId;
                LoadSelection();
                return;
            }
            if(c.Id==profileId)return;
            if(!await ConfirmSelectionChangeAsync())return;
            profileId=c.Id;
            if(Mode() is JObject m)m["selected_profile_id"]=profileId;
            LoadSelection();
        };
        Loaded+=async(_,_)=> {if(!initialized&&!busy)await InitializeAsync();};
    }

    private sealed record LibraryChoice(string Id,string Label) { public override string ToString()=>Label; }
    private static TextBlock Note(string text)=>new(){Text=text,TextWrapping=TextWrapping.Wrap,FontSize=12};
    private static Control Field(string label,Control input)=>new StackPanel {Spacing=5,MinWidth=190,Margin=new Thickness(0,0,12,8),Children={Note(label),input}};
    private Button ActionButton(string name,string label,Action action)
    { var b=new Button{Name=name,Content=label,Height=34,Padding=new Thickness(12,6),Margin=new Thickness(0,0,8,6)};b.Click+=(_,_)=> {try {if(!busy)action();}catch(Exception e){status.Text=e.Message;}};actions.Add(b);return b; }
    private Button ActionButton(string name,string label,Func<Task> action)
    {var b=new Button{Name=name,Content=label,Height=34,Padding=new Thickness(12,6),Margin=new Thickness(0,0,8,6)};b.Click+=async(_,_)=> {if(busy)return;try{await action();}catch(Exception e){status.Text=e.Message;}};actions.Add(b);return b;}
    private IEnumerable<JObject> Modes => ((isV2 ? library["custom_modes"] : library["modes"]) as JArray ?? new()).OfType<JObject>();
    private JObject? Mode() => Modes.FirstOrDefault(m => (string?)m["id"] == modeId);
    private JObject? Profile() => (Mode()?["profiles"] as JArray ?? new()).OfType<JObject>().FirstOrDefault(p => (string?)p["id"] == profileId);
    private IEnumerable<JObject> Builds => (library["builds"] as JArray ?? new()).OfType<JObject>();
    private JObject? Build(string? id = null) => Builds.FirstOrDefault(b => string.Equals((string?)b["id"], id ?? buildId, StringComparison.Ordinal));
    private JObject? SavedBuild(string? id = null) => (savedLibrary["builds"] as JArray ?? new()).OfType<JObject>().FirstOrDefault(b => string.Equals((string?)b["id"], id ?? buildId, StringComparison.Ordinal));
    private JObject? ActiveBuild(string? id = null)
    {
        var target = id ?? buildId;
        if (string.IsNullOrEmpty(target)) return null;
        return buildDrafts.TryGetValue(target, out var d) ? d : Build(target);
    }
    private JObject EnsureBuildDraft(string id)
    {
        if (buildDrafts.TryGetValue(id, out var existing)) return existing;
        var src = Build(id) ?? throw new InvalidOperationException("培养方案不存在：" + id);
        var clone = (JObject)src.DeepClone();
        buildDrafts[id] = clone;
        return clone;
    }
    private bool HasValidSelection() => v2BuiltinMode ? ActiveBuild() != null : Profile() != null;
    private bool HasLegacyGrowOverrides() =>
        v2BuiltinMode && modeId == "cut_then_career"
        && (ActiveBuild()?["mode_settings"]?["cut_then_career"]?["grow_overrides"] as JObject)?.Count > 0;
    private string Key => modeId + "/" + profileId;

    private JObject ResolveCurrentDocument()
    {
        if (v2BuiltinMode)
        {
            var b = ActiveBuild();
            return b != null ? UmaWorkflowLibraryModel.CompileV2(b, modeId!, builtinTemplates) : new JObject();
        }
        if (drafts.TryGetValue(Key, out var draft)) return (JObject)draft.DeepClone();
        return Mode() is JObject m && Profile() is JObject p ? UmaWorkflowLibraryModel.Resolve(m, p) : new JObject();
    }

    private void InitSelectionFromLoadedLibrary()
    {
        UmaWorkflowLibraryModel.MigrateLegacySsSieveIntoAce(library);
        isV2 = UmaWorkflowLibraryModel.IsV2(library);
        buildDrafts.Clear(); buildNames.Clear(); dirtyBuilds.Clear(); purityUndoBuilds.Clear();
        drafts.Clear(); profileNames.Clear(); dirty.Clear(); purityUndo.Clear();
        polishTransientDirtySelections.Clear();
        if (isV2)
        {
            buildId = (string?)library["selected_build_id"] ?? (string?)Builds.FirstOrDefault()?["id"];
            var savedModeId = (string?)library["selected_mode_id"];
            var canUseSaved = !string.IsNullOrWhiteSpace(savedModeId) && (
                StrategyPackCatalog.IsWorkflowModeUnlocked(savedModeId)
                || (StrategyPackCatalog.AllowCustomWorkflowModes
                    && !UmaWorkflowLibraryModel.IsBuiltinMode(savedModeId)
                    && Modes.Any(m => string.Equals((string?)m["id"], savedModeId, StringComparison.Ordinal))));
            modeId = canUseSaved ? savedModeId! : "direct_career";
            library["selected_mode_id"] = modeId;
            if (!UmaWorkflowLibraryModel.IsBuiltinMode(modeId))
                profileId = (string?)Mode()?["selected_profile_id"] ?? (string?)(Mode()?["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault()?["id"];
            else
                profileId = buildId;
        }
        else
        {
            var visibleV1 = Modes.Where(m =>
            {
                var id = (string?)m["id"];
                return StrategyPackCatalog.IsWorkflowModeUnlocked(id)
                    || (StrategyPackCatalog.AllowCustomWorkflowModes && !UmaWorkflowLibraryModel.IsBuiltinMode(id));
            }).ToList();
            if (visibleV1.Count == 0) visibleV1 = Modes.ToList();
            var savedModeId = (string?)library["selected_mode_id"];
            var selectedMode = visibleV1.FirstOrDefault(m => string.Equals((string?)m["id"], savedModeId, StringComparison.Ordinal))
                ?? visibleV1.FirstOrDefault(m => string.Equals((string?)m["id"], "direct_career", StringComparison.Ordinal))
                ?? visibleV1.FirstOrDefault();
            modeId = (string?)selectedMode?["id"];
            profileId = (string?)Mode()?["selected_profile_id"] ?? (string?)(Mode()?["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault()?["id"];
            buildId = null;
        }
    }

    public async Task InitializeAsync()
    {
        if(busy)return;
        lastInitAttemptUtc = DateTime.UtcNow;
        retryInitButton.IsVisible = false;
        SetBusy(true);
        try {
            var schema=await request(new JObject{["action"]="workflow_schema"});ConfigureSchema(schema);
            var useV2=(bool?)schema["v2_supported"]==true;
            var payload=new JObject{["action"]=useV2?"workflow_library_v2":"workflow_library"};
            JObject? seeded = null;
            if(seedPolicies!=null)
            {
                try { seeded = await seedPolicies(); }
                catch { seeded = null; }
            }
            if(seeded!=null)payload["initial_policies"]=seeded;
            JObject response;
            try
            {
                response=await request(payload);
            }
            catch when (seeded != null)
            {
                payload.Remove("initial_policies");
                response=await request(payload);
            }
            library=(JObject)(response["library"] as JObject??throw new InvalidOperationException("模式库未读完整，原配置未覆盖。")).DeepClone();
            if(response["builtin_templates"] is JObject btpls) builtinTemplates=(JObject)btpls.DeepClone();
            savedLibrary=(JObject)library.DeepClone();
            InitSelectionFromLoadedLibrary();
            try {
                var scoring=await request(new JObject{["action"]="decision_preferences_schema"});
                if(scoring["tuning_schema"] is JObject tuning)preferences.Configure(tuning,
                    value=>request(new JObject{["action"]="validate_decision_preferences",["profile"]=value}),
                    value=>request(new JObject{["action"]="preview_decision_preferences",["profile"]=value["profile"],["scenario"]=value["scenario"]}));
            }catch(Exception){status.Text="配置已读入；高级评分服务暂未连接。";}
            lastInitError = null;
            autoRetryCount = 0;
            retryInitButton.IsVisible = false;
            initialized=true;LoadSelection();
            if(response["warnings"] is JArray warnArr)
            {
                var warns = warnArr.Select(x => x?.ToString()).Where(s => !string.IsNullOrWhiteSpace(s)).ToArray();
                if(warns.Length > 0)
                {
                    var warnText = string.Join(" ", warns!);
                    status.Text = warnText;
                    ToastRequested?.Invoke(warnText, false, "warn");
                }
                else
                {
                    status.Text=isV2?"培养方案保管马娘、配卡与策略，切育成模式只切换对应要求与预算；旧配置文件已保留。":"模式决定流程，配置保存战马、配卡与分段策略。旧配置文件保留。";
                }
            }
            else
            {
                status.Text=isV2?"培养方案保管马娘、配卡与策略，切育成模式只切换对应要求与预算；旧配置文件已保留。":"模式决定流程，配置保存战马、配卡与分段策略。旧配置文件保留。";
            }
        }catch(Exception e){
            lastInitError = e.Message;
            status.Text="本地配置尚未就绪："+e.Message;
            summary.Text="本地配置尚未就绪："+e.Message;
            ToolTip.SetTip(summary, summary.Text);
            retryInitButton.IsVisible = true;
            foreach(var item in settingsPages) RefreshSettingsPage(item.Host, item.Section);
            SelectionChanged?.Invoke();
        }
        finally{
            SetBusy(false);
            retryInitButton.IsEnabled = !busy;
            retryInitButton.IsVisible = !initialized && !busy && !string.IsNullOrWhiteSpace(lastInitError);
        }
    }

    public void LoadLibrary(JObject value,JObject schema)
    {
        library=(JObject)value.DeepClone();
        savedLibrary=(JObject)library.DeepClone();
        ConfigureSchema(schema);
        InitSelectionFromLoadedLibrary();
        initialized=true;LoadSelection();
    }
    private void ConfigureSchema(JObject schema)
    {
        newPolicyDefaultsByMode=schema["new_larc_policy_defaults"] as JObject;
        if(schema["builtin_templates"] is JObject btpls)builtinTemplates=(JObject)btpls.DeepClone();
        careerBatchLimits=(bool?)schema["career_batch"]?["available"]==true
            && schema["career_batch"]?["max_careers"] is JArray {Count:2} limits
            && (int?)limits[0] is int minimum && (int?)limits[1] is int maximum && minimum<=maximum
            ?(minimum,maximum):null;
        editor.ConfigureSchema(schema);
    }
    private void RefreshPickers()
    {
        var previous=loading;loading=true;
        try {
            if(isV2) {
                var visibleBuiltins = UmaWorkflowLibraryModel.VisibleModes().Select(m => new LibraryChoice(m.Id, m.Name));
                var modeChoices = (StrategyPackCatalog.AllowCustomWorkflowModes
                    ? visibleBuiltins.Concat(Modes.Select(m => new LibraryChoice((string)m["id"]!, (string?)m["name"] ?? "自定义流程")))
                    : visibleBuiltins).ToArray();
                modes.ItemsSource=modeChoices;
                var pickerModeId=modeId=="cut_then_career"?"cut_preserve":modeId;
                modes.SelectedItem=modeChoices.FirstOrDefault(x=>x.Id==pickerModeId) ?? modeChoices.FirstOrDefault();
                if(v2BuiltinMode) {
                    var bs=Builds.Select(b=>new LibraryChoice((string)b["id"]!,(string?)b["name"]??"方案")).ToArray();
                    profiles.ItemsSource=bs;
                    profiles.SelectedItem=bs.FirstOrDefault(x=>x.Id==buildId);
                    profileName.Text=buildId!=null&&buildNames.TryGetValue(buildId,out var pendingBuild)?pendingBuild:(string?)ActiveBuild()?["name"];
                    modeName.Text=UmaWorkflowLibraryModel.BuiltinModeName(modeId);
                } else {
                    var ps=(Mode()?["profiles"] as JArray??new()).OfType<JObject>().Select(p=>new LibraryChoice((string)p["id"]!,(string?)p["name"]??"配置")).ToArray();
                    profiles.ItemsSource=ps;
                    profiles.SelectedItem=ps.FirstOrDefault(x=>x.Id==profileId);
                    profileName.Text=profileNames.TryGetValue(Key,out var pendingName)?pendingName:(string?)Profile()?["name"];
                    modeName.Text=(string?)Mode()?["name"];
                }
            } else {
                var visibleV1 = Modes.Where(m =>
                {
                    var id = (string?)m["id"];
                    return StrategyPackCatalog.IsWorkflowModeUnlocked(id)
                        || (StrategyPackCatalog.AllowCustomWorkflowModes && !UmaWorkflowLibraryModel.IsBuiltinMode(id));
                }).ToList();
                if(visibleV1.Count==0)visibleV1=Modes.ToList();
                var ms=visibleV1.Select(m=>new LibraryChoice((string)m["id"]!,(string?)m["name"]??"模式")).ToArray();modes.ItemsSource=ms;modes.SelectedItem=ms.FirstOrDefault(x=>x.Id==modeId)??ms.FirstOrDefault();
                var ps=(Mode()?["profiles"] as JArray??new()).OfType<JObject>().Select(p=>new LibraryChoice((string)p["id"]!,(string?)p["name"]??"配置")).ToArray();profiles.ItemsSource=ps;profiles.SelectedItem=ps.FirstOrDefault(x=>x.Id==profileId);
                profileName.Text=profileNames.TryGetValue(Key,out var pendingName)?pendingName:(string?)Profile()?["name"];
                modeName.Text=(string?)Mode()?["name"];
            }
        }finally{loading=previous;}
        UpdateSummary();
    }
    private void LoadSelection()
    {
        if(v2BuiltinMode) {
            if(ActiveBuild()==null)buildId=(string?)Builds.FirstOrDefault()?["id"];
            if(ActiveBuild()==null)return;
            library["selected_build_id"]=buildId;
            library["selected_mode_id"]=modeId;
        } else {
            var m=Mode();if(m==null)return;
            if(Profile()==null)profileId=(string?)(m["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault()?["id"];
            var p=Profile();if(p==null)return;m["selected_profile_id"]=profileId;
        }
        saveAsPurifyTouched=false;
        suppressDirty=true;
        var previous=loading;loading=true;
        try {
            RefreshPickers();
            var value=ResolveCurrentDocument();
            editor.LoadDocument(value);
        }
        finally{loading=previous;}
        try {
            commitOrdinary=null;
            activeSectionCommits.Clear();polishPendingReaders.Clear();
            ShowPage(selectedPage,commitPending:false);
            RefreshConfigurationEditor();
            foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
            UpdateSummary();
        }
        finally{suppressDirty=false;}
        SelectionChanged?.Invoke();
    }
    private void CaptureEditor()
    {
        if(!initialized||loading||suppressDirty||!HasValidSelection())return;
        var edited=editor.ReadDocument();
        if(v2BuiltinMode) {
            var curBuild=ActiveBuild()!;
            var baseline=UmaWorkflowLibraryModel.CompileV2(curBuild,modeId!,builtinTemplates);
            if(JToken.DeepEquals(baseline,edited))return;
            var draftBuild=EnsureBuildDraft(buildId!);
            UmaWorkflowLibraryModel.CaptureV2(draftBuild,modeId!,edited);
            return;
        }
        drafts[Key]=edited;
    }
    private bool IsActuallyDirty(string key)
    {
        if(v2BuiltinMode) {
            var targetId=buildId??"";
            var saved=SavedBuild(targetId);
            if(saved==null)return true;
            if(buildNames.TryGetValue(targetId,out var pendingBuildName)) {
                var savedName=(string?)saved["name"]??"";
                if(!string.Equals(pendingBuildName.Trim(),savedName.Trim(),StringComparison.Ordinal))
                    return true;
            }
            if(!buildDrafts.TryGetValue(targetId,out var draftBuild))return false;
            return !JToken.DeepEquals(draftBuild,saved);
        }
        if(profileNames.TryGetValue(key,out var pendingName))
        {
            var curName=(string?)Profile()?.GetValue("name")??"";
            if(!string.Equals(pendingName.Trim(),curName.Trim(),StringComparison.Ordinal))
                return true;
        }
        if(!drafts.TryGetValue(key,out var draft))return false;
        var parts=key.Split('/',2);
        var sm=((isV2?savedLibrary["custom_modes"]:savedLibrary["modes"]) as JArray??new()).OfType<JObject>().FirstOrDefault(x=>(string?)x["id"]==parts[0]);
        var sp=(sm?["profiles"] as JArray??new()).OfType<JObject>().FirstOrDefault(x=>(string?)x["id"]==(parts.Length>1?parts[1]:""));
        if(sm==null||sp==null)return true;
        var savedDoc=UmaWorkflowLibraryModel.Resolve(sm,sp);
        return !JToken.DeepEquals(draft,savedDoc);
    }
    private void MarkDirty()=>MarkDirty(fromPendingInput:false);
    private void MarkDirty(bool fromPendingInput,bool fromEventInput=false)
    {
        if(loading||suppressDirty)return;
        var selection=v2BuiltinMode?buildId:Key;
        if(string.IsNullOrEmpty(selection))return;
        var marked=v2BuiltinMode?dirtyBuilds:dirty;
        var origin=(v2BuiltinMode?"build:":"profile:")+selection;
        var pending=polishPendingReaders.Values.Any(read=>read().Count>0)
            ||polishEventEditor?.HasPolishUnsavedChanges==true;
        if(fromPendingInput||fromEventInput)
        {
            if(pending)
            {
                if(!marked.Contains(selection))polishTransientDirtySelections.Add(origin);
                marked.Add(selection);
            }
            else if(polishTransientDirtySelections.Remove(origin))
            {
                // Input was restored before commit. Only remove a marker we
                // introduced for that transient input; leave all preexisting
                // committed or unclassified draft edits alone.
                marked.Remove(selection);
            }
        }
        else
        {
            polishTransientDirtySelections.Remove(origin);
            if(IsActuallyDirty(selection))marked.Add(selection);
            else if(pending) { marked.Add(selection);polishTransientDirtySelections.Add(origin); }
            else marked.Remove(selection);
        }
        UpdateSummary();
    }
    public (string ModeProfile, string EquipmentBatch, PurityState State, string PuritySummary, string TargetsText) ReadOverviewSummary()
    {
        if (!initialized && !string.IsNullOrWhiteSpace(lastInitError))
            return ("配置暂未就绪", "请点击顶栏「↻ 重试读取」或稍候自动恢复", PurityState.Unknown, "⚠ 配置待读取", "—");
        var doc=ResolveCurrentDocument();
        var node=(doc["run_graph"]?["nodes"] as JArray)?.OfType<JObject>().FirstOrDefault(row=>(string?)row["kind"] is "career" or "cut");
        var policy=doc["policies"]?[(string?)node?["policy"]??"default"];
        var cut=(string?)node?["kind"]=="cut";
        var optObj=(cut?policy?["cut_options"]:policy?["career_options"]) as JObject;
        var settings=(cut?optObj?["cut"]:optObj?["setup"]) as JObject;
        var eq=EquipmentText(settings);
        if(cut&&settings?["max_attempts"] is JValue attempts)eq+=$" · 最多 {attempts} 局";
        else if(careerBatchLimits!=null&&CanRepeatCareer(doc))eq+=$" · 连续 {CareerCount(doc)} 局";
        var reports=EvaluateCurrentPurity(doc);
        var (state,badgeText,_)=PacerPurity.SummarizeDocument(reports);
        var tObj=optObj?["targets"] as JObject;
        int T(string k,int def)=>(int?)tObj?[k]??def;
        var targetsStr=$"{T("speed",1550)} / {T("stamina",1200)} / {T("power",1200)} / {T("guts",1000)} / {T("wisdom",1200)}";
        return ($"{SelectedModeLabel} · {SelectedConfigurationLabel}", eq, state, badgeText, targetsStr);
    }
    private void UpdateSummary()
    {
        var doc=ResolveCurrentDocument();
        var node=(doc["run_graph"]?["nodes"] as JArray)?.OfType<JObject>()
            .FirstOrDefault(row=>(string?)row["kind"] is "career" or "cut");
        var policy=doc["policies"]?[(string?)node?["policy"]??"default"];
        var cut=(string?)node?["kind"]=="cut";
        var optObj=(cut?policy?["cut_options"]:policy?["career_options"]) as JObject;
        var settings=(cut?optObj?["cut"]:optObj?["setup"]) as JObject;
        var reports=EvaluateCurrentPurity(doc);
        var hasUndo=v2BuiltinMode?(buildId!=null&&purityUndoBuilds.ContainsKey(buildId)):purityUndo.ContainsKey(Key);
        purityBadge.Update(reports,hasUndo);
        PurityReportsChanged?.Invoke(reports);
        multiStepBar.Children.Clear();
        var hideStepPills=v2BuiltinMode&&!HasLegacyGrowOverrides();
        if(!hideStepPills&&reports.Count>1)
        {
            multiStepBar.IsVisible=true;
            multiStepBar.Children.Add(new TextBlock{Text="步骤：",FontSize=11,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(0,0,4,0),Opacity=0.72});
            var activeStep=ordinarySelections.TryGetValue(Key,out var sid)?sid:reports[0].StepId;
            foreach(var sr in reports)
            {
                var stepCopy=sr;
                var isCur=string.Equals(sr.StepId,activeStep,StringComparison.Ordinal);
                var stepBtn=new Button{
                    Content=$"{sr.Emoji} {sr.StepLabel}",
                    Height=24,
                    MinHeight=0,
                    Padding=new Thickness(8,0),
                    Margin=new Thickness(0,0,4,0),
                    FontSize=11,
                    VerticalContentAlignment=VerticalAlignment.Center
                };
                if(isCur)stepBtn.Classes.Add("Accent");
                stepBtn.Click+=(_,_)=>{
                    ordinarySelections[Key]=stepCopy.StepId;
                    strategySelections[Key]=stepCopy.StepId;
                    suppressDirty=true;
                    try{
                        RefreshConfigurationEditor();
                        foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
                        if(selectedPage=="strategy")OpenStrategy(commitPending:false);
                        UpdateSummary();
                    }
                    finally{suppressDirty=false;}
                };
                multiStepBar.Children.Add(stepBtn);
            }
        }
        else multiStepBar.IsVisible=false;

        if(!saveAsPurifyTouched) {
            var priorLoading=loading;loading=true;
            try{saveAsPurify.IsChecked=reports.Any(r=>r.State==PurityState.Stale||r.HasLayer(PurityLayer.L3Tuning)||r.HasLayer(PurityLayer.L4Workflow));}
            finally{loading=priorLoading;}
        }
        summary.Text=node==null?"下次开局 · 请选择运行配置"
            :v2BuiltinMode?$"下次开局 · 方案「{SelectedConfigurationLabel}」· 模式「{SelectedModeLabel}」· "+EquipmentText(settings)
            :"下次开局 · "+EquipmentText(settings);
        if(cut&&settings?["max_attempts"] is JValue attempts)summary.Text+=$" · 最多 {attempts} 局";
        if(careerBatchLimits!=null&&CanRepeatCareer(doc))summary.Text+=$" · 连续 {CareerCount(doc)} 局";
        var larcPolicy=optObj?["larc_policy"] as JObject;
        var rev=larcPolicy?["revision"]?.Type==JTokenType.String?(string?)larcPolicy["revision"]:null;
        var firstReport=reports.FirstOrDefault();
        var purityTag=firstReport==null?"":firstReport.IsPure?"纯净":firstReport.State==PurityState.Stale?"需关注":"自定义权重";
        if(!string.IsNullOrEmpty(rev))summary.Text+=$" · 策略 {rev} ({purityTag})";
        if(optObj?["targets"] is JObject tObj&&tObj.Count>0) {
            int T(string k,int def)=>(int?)tObj[k]??def;
            summary.Text+=$" · 目标 {T("speed",1550)}/{T("stamina",1200)}/{T("power",1200)}/{T("guts",1200)}/{T("wisdom",1200)}";
        }
        ToolTip.SetTip(summary,summary.Text);
        var isDirty=v2BuiltinMode?(buildId!=null&&dirtyBuilds.Contains(buildId)):dirty.Contains(Key);
        save.Content="保存（Ctrl+S）";
        if(isDirty){if(!save.Classes.Contains("Accent"))save.Classes.Add("Accent");save.FontWeight=FontWeight.SemiBold;}
        else{save.Classes.Remove("Accent");save.FontWeight=FontWeight.Normal;}
        saveStateBadgeText.Text=isDirty?"● 未保存修改":"✓ 已保存";
        saveStateBadge.Background=new SolidColorBrush(isDirty?Color.Parse("#FEF3C7"):Color.Parse("#ECFDF5"));
        saveStateBadge.BorderBrush=new SolidColorBrush(isDirty?Color.Parse("#FCD34D"):Color.Parse("#A7F3D0"));
        saveStateBadgeText.Foreground=new SolidColorBrush(isDirty?Color.Parse("#92400E"):Color.Parse("#065F46"));
        saveOnConfigurationPage.Content=isDirty?"保存当前配置 · 有修改":"保存当前配置";
        discardChanges.IsVisible=isDirty;
        RefreshPolishSaveBar();
        deleteProfile.IsEnabled=!busy&&(v2BuiltinMode?Builds.Count()>1:((Mode()?["profiles"] as JArray)?.Count??0)>1);
    }
    internal static string EquipmentText(JObject? settings,IReadOnlyList<UmaTraineeChoice>? choices=null)
    {
        var id=(string?)settings?["character_id"];
        var name=(string?)settings?["character_name"];
        if(string.IsNullOrWhiteSpace(name))name=(string?)settings?["validation_character_name"];
        if(string.IsNullOrWhiteSpace(name))name=choices?.FirstOrDefault(choice=>choice.CardId==id)?.Label;
        if(string.IsNullOrWhiteSpace(name))name=id is null or "" or "current"?"沿用当前角色":$"角色编号 {id}";
        var deck=(string?)settings?["support_deck"];
        return name+" · "+(string.IsNullOrWhiteSpace(deck)||deck=="0"?"沿用当前卡组":$"卡组 {deck}");
    }
    internal void SetHostedMode(bool hosted) { hostedMode = hosted; showEquipmentButton.IsVisible = !hosted; if (hosted) { tabs.IsVisible = false; Children.Remove(polishSaveBar); } }
    private void ShowPage(string id,bool commitPending=true)
    {
        if(customWeightsPage){OpenStrategy(commitPending:false);return;}
        if(commitPending&&!CommitOrdinary())return;
        CaptureEditor();
        if(id=="equipment"&&(ConfigurationRequested!=null||OrdinarySettingsRequested!=null)){OpenConfiguration();return;}
        selectedPage=id;page.Content=null;strategyPanel.Children.Remove(editor);advancedFlowPanel.Children.Remove(editor);
        if(id=="equipment")page.Content=ConfigurationPage;
        else if(id=="strategy")OpenStrategy(commitPending);
        else if(id=="advanced") {advancedFlowPanel.Children.Add(editor);page.Content=advancedFlowPanel;editor.ShowAdvancedFlow();}
        else {selectedPage="plan";page.Content=editor;editor.ShowPlan(OpenStrategyAt,()=>ShowPage("equipment"));}
    }
    public JObject ReadSelectedDocument()
    {CaptureEditor();return ResolveCurrentDocument();}
    public JObject ReadLibraryDraft()
    {
        CaptureEditor();var copy=(JObject)library.DeepClone();
        if(isV2) {
            if(copy["builds"] is JArray bs) {
                for(var i=0;i<bs.Count;i++)
                    if(bs[i] is JObject bo&&(string?)bo["id"] is string bid&&buildDrafts.TryGetValue(bid,out var db))
                        bs[i]=db.DeepClone();
            }
            foreach(var m in (copy["custom_modes"] as JArray??new()).OfType<JObject>())foreach(var p in (m["profiles"] as JArray??new()).OfType<JObject>())
                if(drafts.TryGetValue((string?)m["id"]+"/"+(string?)p["id"],out var draft))UmaWorkflowLibraryModel.Capture(m,p,draft);
            return copy;
        }
        foreach(var m in (copy["modes"] as JArray??new()).OfType<JObject>())foreach(var p in (m["profiles"] as JArray??new()).OfType<JObject>())
            if(drafts.TryGetValue((string?)m["id"]+"/"+(string?)p["id"],out var draft))UmaWorkflowLibraryModel.Capture(m,p,draft);
        return copy;
    }
    public async Task StartSelectedAsync()
    {
        if (!CommitOrdinary())
            throw new InvalidOperationException(string.IsNullOrWhiteSpace(status.Text)
                ? "当前育成配置存在未通过校验的输入，请切到「育成配置」检查并保存后再启动。"
                : status.Text);
        var document = ReadSelectedDocument();
        var validation = await request(new JObject { ["action"] = "validate_workflow_start", ["document"] = document });
        if (validation["ok"]?.Type == JTokenType.Boolean && !(bool)validation["ok"]!)
        {
            var errors = (validation["errors"] as JArray)?.Select(x => x?.ToString()).Where(s => !string.IsNullOrWhiteSpace(s)).ToArray();
            var reason = errors is { Length: > 0 } ? string.Join("；", errors) : "当前配置未通过启动前校验。";
            status.Text = reason;
            throw new InvalidOperationException(reason);
        }
        SavedEventPreferences?.Invoke(ReadPrimaryEventPreferences());
        var response = await request(new JObject { ["action"] = "start_workflow", ["document"] = document });
        started(response);
    }
    public void UpdateRuntime(JObject value)
    {
        editor.UpdateRuntime(value);
        if (!initialized && !busy && value != null && autoRetryCount < 6
            && (DateTime.UtcNow - lastInitAttemptUtc).TotalSeconds >= 5)
        {
            autoRetryCount++;
            _ = InitializeAsync();
        }
    }
    private void SetBusy(bool value)
    {
        busy=value;foreach(var action in actions)action.IsEnabled=!value;
        retryInitButton.IsEnabled=!value;
        if(initialized)retryInitButton.IsVisible=false;
        modes.IsEnabled=profiles.IsEnabled=profileName.IsEnabled=saveAsName.IsEnabled=saveAsPurify.IsEnabled=configurationEditor.IsEnabled=careerBatchCount.IsEnabled=!value;
        deleteProfile.IsEnabled=!value&&(v2BuiltinMode?Builds.Count()>1:((Mode()?["profiles"] as JArray)?.Count??0)>1);
        strategySteps.IsEnabled=!value&&strategySteps.ItemCount>1;
        RefreshPolishSaveBar();
    }
}
