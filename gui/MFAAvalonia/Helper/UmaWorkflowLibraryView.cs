using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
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
    internal string? InitializationError => lastInitError;
    internal string? MissingStrategy { get; private set; }
    private readonly HashSet<string> unavailableRevisions = new(StringComparer.Ordinal);
    private readonly Button copyWithStandardStrategy;
    public Control SelectorBar { get; }
    public Control ConfigurationPage { get; }
    public event Action? SelectionChanged;
    public event Action? SkillLearningRequested;
    public event Action? RaceScheduleRequested;
    public event Action? DeckEventsRequested;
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

    public UmaWorkflowLibraryView(Func<JObject,Task<JObject>> bridge, Action<JObject> onStarted,
        Func<Task<JObject>>? initialPolicies=null, UmaDecisionPreferences? strategy=null)
    {
        Name="UmaWorkflowLibraryView"; Spacing=12; request=bridge; started=onStarted; seedPolicies=initialPolicies;
        preferences=strategy ?? new UmaDecisionPreferences();
        editor=new UmaCareerWorkflowEditor(request,()=>Task.FromResult((JObject)(ReadSelectedDocument().Obj("policies")?.DeepClone() ?? new JObject())),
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
        profiles.Width = 254; profiles.MinWidth = 156; profiles.MaxDropDownHeight=420; profiles.Height = 32; profiles.MinHeight = 0;
        modes.Width = 119; modes.MinWidth = 119; modes.Height = 32; modes.MinHeight = 0;
        leftPicks.Children.Add(CompactField("资料档案",new UmaPacerProfileButton { BeforeSwitch=ConfirmSelectionChangeAsync }));
        leftPicks.Children.Add(CompactField("剧本", scenarios));
        legacyModeField=CompactField("旧模式",modes);
        legacyModeField.IsVisible=false;
        leftPicks.Children.Add(legacyModeField);
        scenarios.SelectionChanged += async (_,_) =>
        {
            if(loading||busy||polishSwitching||!isV2||scenarios.SelectedItem is not LibraryChoice c)return;
            if(c.Id == ScenarioId || !await ConfirmSelectionChangeAsync())return;
            SwitchScenario(c.Id);
        };
        // Only the dot disappears. Reserve its width so "管理方案" stays put while typing.
        var dirtySlot = new Border { Width=8, Height=8, VerticalAlignment=VerticalAlignment.Center,
            Margin=new Thickness(-8,0,6,0), Child=polishDirtyDot };
        var configPick = new StackPanel { Orientation=Orientation.Horizontal, Spacing=5, VerticalAlignment=VerticalAlignment.Center, Children={CompactField("方案",profiles), dirtySlot} };
        leftPicks.Children.Add(configPick);
        var manageBtn = ActionButton("WorkflowManageConfigurations", "管理方案…", () => { _ = OpenProfileManagerModalAsync(); });
        manageBtn.Height = 32; manageBtn.Padding = new Thickness(11, 0); manageBtn.Margin = new Thickness(0, 2, 6, 2);
        leftPicks.Children.Add(manageBtn);

        saveStateBadge.Child = saveStateBadgeText;
        saveStateBadge.Margin = new Thickness(0, 2, 6, 2);
        purityBadge.Margin = new Thickness(0, 2, 6, 2);
        save = ActionButton("WorkflowSaveConfiguration", "保存（Ctrl+S）", SaveFromPolishBarAsync);
        save.Height = 32; save.Padding = new Thickness(12, 0); save.Margin = new Thickness(0, 2, 0, 2);
        discardChanges = ActionButton("WorkflowDiscardChanges", "放弃修改", DiscardPolishChanges);
        discardChanges.Height = 32; discardChanges.Padding = new Thickness(10, 0); discardChanges.Margin = new Thickness(0, 2, 6, 2);
        discardChanges.IsVisible = false;

        retryInitButton = new Button { Name = "WorkflowSelectorRetryInit", Content = "↻ 重试读取", Height = 32, Padding = new Thickness(10, 0), Margin = new Thickness(0, 2, 6, 2), IsVisible = false };
        retryInitButton.Click += async (_, _) => { if (busy) return; autoRetryCount = 0; await InitializeAsync(); };

        var rightPicks = new WrapPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        rightPicks.Children.Add(retryInitButton);
        copyWithStandardStrategy=ActionButton("WorkflowCopyToStandard","复制并改用 2.3",()=>SaveAsCoreAsync(true));
        copyWithStandardStrategy.IsVisible=false;
        ToolTip.SetTip(copyWithStandardStrategy,"仅替换副本中无法使用的策略版本。保留原方案、配卡、权重和补给设置。");
        rightPicks.Children.Add(copyWithStandardStrategy);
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
            profiles.Width=Math.Clamp(w-(w<976?488:700),158,268);
            var narrow = PacerLayoutGuard.NextNarrow(w, 940, lastTopNarrow, 28);
            if (lastTopNarrow == narrow) return;
            lastTopNarrow = narrow;
            purityBadge.IsVisible=!narrow;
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
            Spacing = 4,
            Children = { topRowGrid, bottomRowGrid }
        };
        SelectorBar = new GlassCard
        {
            Name = "WorkflowLibrarySelectorBar",
            Padding = new Thickness(14, 7),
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
        advancedFlowButton=ActionButton("WorkflowShowAdvancedFlow","高级流程编辑",()=>ShowPage("advanced"));
        advancedFlowButton.IsVisible=false;
        if(PersonalPanel)tabs.Children.Add(advancedFlowButton);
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
        var batchLabel=PacerPolishTheme.TextBlock("连续育成局数",PacerPolishTheme.BodySize);
        batchLabel.VerticalAlignment=VerticalAlignment.Center;
        PacerPolishTheme.Bind(careerBatchHint,TextBlock.ForegroundProperty,PacerPolishTheme.Mute);
        careerBatchHint.FontSize=PacerPolishTheme.HintSize;careerBatchHint.TextWrapping=TextWrapping.Wrap;
        careerBatchHint.VerticalAlignment=VerticalAlignment.Center;
        careerBatchCount.Height=36;careerBatchCount.MinHeight=36;
        careerBatchCount.VerticalAlignment=VerticalAlignment.Center;
        careerBatchCount.HorizontalAlignment=HorizontalAlignment.Right;
        PacerPolishTheme.Bind(careerBatchCount,Avalonia.Controls.Primitives.TemplatedControl.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(careerBatchCount,Avalonia.Controls.Primitives.TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(careerBatchCount,Avalonia.Controls.Primitives.TemplatedControl.BorderBrushProperty,PacerPolishTheme.Line);
        var batchRow=new Grid{ColumnDefinitions=new("165,*,Auto"),ColumnSpacing=12,RowSpacing=4,MinHeight=36};
        batchRow.Children.Add(batchLabel);
        Grid.SetColumn(careerBatchHint,1);batchRow.Children.Add(careerBatchHint);
        Grid.SetColumn(careerBatchCount,2);batchRow.Children.Add(careerBatchCount);
        bool? batchWasNarrow=null;
        batchRow.SizeChanged+=(_,_)=>{
            var w=batchRow.Bounds.Width;if(w<=0)return;
            var narrow=PacerLayoutGuard.NextNarrow(w,650,batchWasNarrow,24);
            if(batchWasNarrow==narrow)return;batchWasNarrow=narrow;
            batchRow.ColumnDefinitions=new(narrow?"*,Auto":"165,*,Auto");
            batchRow.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
            Grid.SetColumn(careerBatchHint,narrow?0:1);Grid.SetRow(careerBatchHint,narrow?1:0);
            Grid.SetColumn(careerBatchCount,narrow?1:2);Grid.SetRowSpan(careerBatchCount,narrow?2:1);
        };
        var batchDivider=new Border{BorderThickness=new Thickness(0,0,0,1),Padding=new Thickness(3,10,3,10),Child=batchRow};
        PacerPolishTheme.Bind(batchDivider,Border.BorderBrushProperty,PacerPolishTheme.Line);
        careerBatchField=batchDivider;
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
            if(c.Id==modeId && !needsPurpose)return;
            if(!await ConfirmSelectionChangeAsync())return;
            needsPurpose=false;
            modeId=c.Id;
            library["selected_mode_id"]=modeId;
            if(isV2) {
                if(!UmaWorkflowLibraryModel.IsBuiltinMode(modeId))
                    profileId=(string?)Mode()?["selected_profile_id"]??(string?)(Mode()?["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault()?["id"];
                else profileId=buildId;
            } else {
                profileId=(string?)Mode()?["selected_profile_id"];
            }
            LoadSelection();
        };
        profiles.SelectionChanged+=async(_,_)=> {
            if(loading||busy||polishSwitching||profiles.SelectedItem is not LibraryChoice c)return;
            if(isV2) {
                if(c.Id==buildId && v2BuiltinMode && !needsPurpose)return;
                if(!ConfirmPlanIsVisible(c.Id))return;
                if(!await ConfirmSelectionChangeAsync())return;
                ChoosePlan(c.Id);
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
}
