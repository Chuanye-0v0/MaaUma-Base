using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public sealed partial class EventPreferenceEditor:Expander
{
    private readonly IUmaPacerBridge bridge;
    private readonly StackPanel sharedStatus=new() {Name="EventPreferencesSaveArea",Spacing=7};
    private readonly TextBlock saveState=new() {Name="EventPreferencesSaveState",TextWrapping=TextWrapping.Wrap,FontSize=12};
    private StackPanel choicesBody=null!,automaticBody=null!;
    private Expander automaticSection=null!;
    private bool sectionsSeparated;
    private Action? reloadBoundAction;
    private Action<bool,string?>? setMeiContextAction;
    private Func<JObject?>? readProfilePrefs;
    private Action<JObject>? writeProfileDraft;
    private Func<string>? getProfileLabel;
    private Func<Task>? saveProfileCallback;
    private Func<(string ScopeLabel, int ManualCount, string WithSummary)>? readSummaryFunc;
    public event Action? PreferencesChanged;
    private Func<Task>? polishSaveAction;
    private Func<IReadOnlyList<string>>? polishDirtyReader;
    private Action<bool>? polishSaveVisibility;
    private bool polishSharedSave, polishSaving;
    public bool PolishOwnsDraft { get; private set; }
    public bool PolishSaving => polishSaving;
    public bool HasSaveFeedbackError { get; private set; }
    public IReadOnlyList<string> PolishDirtyFields => polishDirtyReader?.Invoke() ?? Array.Empty<string>();
    public bool HasPolishUnsavedChanges => PolishDirtyFields.Count>0;
    public Task SaveFromPolishBarAsync()=>polishSaveAction?.Invoke()??Task.CompletedTask;
    public void SetPolishSharedSave(bool value){polishSharedSave=value;polishSaveVisibility?.Invoke(value);}
    public string PacerRoot { get; }
    public (string ScopeLabel, int ManualCount, string WithSummary) ReadPreflightSummary() =>
        readSummaryFunc?.Invoke() ?? ("全局事件库", 0, "自动选择");

    /// <summary>Detach the existing controls once; their draft and shared save closure remain intact.</summary>
    public (Control Choices,Control Automatic,Control Actions) SeparateSections()
    {
        if(sectionsSeparated)throw new InvalidOperationException("事件设置分区已经挂载。");
        sectionsSeparated=true;
        choicesBody.Children.Remove(sharedStatus);
        choicesBody.Children.Remove(automaticSection);
        automaticSection.Content=null;
        Content=null;
        return (choicesBody,automaticBody,sharedStatus);
    }

    public EventPreferenceEditor(string root,IUmaPacerBridge bridge,Action<string> message,bool collapseAfterSave=true)
    {
        PacerRoot=Path.GetFullPath(root);
        Margin=new Thickness(12,0,12,8);
        this.bridge = bridge;
        this.collapseAfterSave = collapseAfterSave;
        outerMessage=message;
        // Unified save bar already carries the draft state. Keep the old
        // standalone feedback, but show only actual errors in the shared page.
        this.message=text=>{if(!polishSharedSave){HasSaveFeedbackError=false;saveState.Text=text;saveState.IsVisible=true;outerMessage(text);}};
        saveState.Bind(TextBlock.ForegroundProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("SukiLowText"));
        path=Path.Combine(PacerRoot,"portable_config.json");
        saved=ReadPortablePreferences();
        rules=saved.Obj("manual_choices")?.DeepClone() as JObject ?? new JObject();
        knownEvents=new Dictionary<string,JObject>(StringComparer.Ordinal);
        localCardNames=new Dictionary<string,string>(StringComparer.Ordinal);
        LoadLocalCardNames();
        inFlightKeys=new HashSet<string>(StringComparer.Ordinal);
        unresolvableKeys=new HashSet<string>(StringComparer.Ordinal);
        query=new TextBox {Name="EventSearch",Watermark="搜索事件、角色或支援卡，例如：根城 第二段"};
        var search=new Button {Name="SearchEvents",Content="搜索",Margin=new Thickness(6,0,0,0)};
        PacerPolishTheme.Secondary(search);
        configured=new CheckBox {Name="ConfiguredEventsOnly",Content="只看已指定"};
        results=new StackPanel {Name="EventSearchResults",Spacing=4};
        counter=PacerPolishTheme.TextBlock("输入关键词后搜索，只列出有选项的事件。",13,PacerPolishTheme.Sub);
        counter.Name="EventSearchCounter";
        var queryRow=new DockPanel();DockPanel.SetDock(search,Dock.Right);
        queryRow.Children.Add(search);queryRow.Children.Add(query);
        searchRows=Array.Empty<EventRow>();
        searchedQuery="";
        searching=false;
        foundCount=0;
        searchError=null;
        save=new Button {Name="SaveEventPreferences",Content="立即验证并保存事件设置"};
        var clear=new Button {Name="ClearEventOverrides",Content="清空事件指定"};
        var skillCatalog=EventSkillPicker.LoadCatalog(root,out var skillCatalogError);
        targets=new EventSkillPicker("EventTargetSkills",skillCatalog,EventSkillPickerMode.PriorityList);
        ignored=new EventSkillPicker("EventIgnoredSkills",skillCatalog,EventSkillPickerMode.ExcludeChips);
        conserve=new CheckBox {Name="EventConserveEnergy",Content="事件里优先节约额外体力",IsChecked=(bool?)saved?["conserve_energy"] ?? true};
        preserve=new CheckBox {Name="EventPreserveTargets",Content="优先保留目标技能路线",IsChecked=(bool?)saved?["prioritize_target_routes"] ?? true};
        breakChainOptions=new (string Key,string Label)[]{
            ("senior_4_second","资深级 4 月下起（第三年，推荐）"),
            ("off","关闭（按原规则等后续阶段）"),
            ("senior_1_first","资深级 1 月上起（第三年初）"),
            ("senior_6_first","资深级 6 月上起（二远征前）"),
            ("classic_10_second","经典级 10 月下起（首凯后）"),
            ("always","任意时间（碰到即断事件保底）")
        };
        breakChainCombo=new ComboBox {
            Name="EventTargetBreakChainFrom",
            ItemsSource=breakChainOptions.Select(x=>x.Label).ToArray(),
            HorizontalAlignment=HorizontalAlignment.Stretch,
            Height=32,MinHeight=0,
            IsEnabled=preserve.IsChecked==true
        };
        customBreakChainValue=null;
        LoadBreakChain(saved);
        var breakChainRow=new StackPanel {Spacing=4};
        breakChainRow.Children.Add(new TextBlock {Text="目标技能防沉底断事件起始时间",FontSize=12});
        breakChainRow.Children.Add(breakChainCombo);
        var preset=new Button {Name="EventMilePreset",Content="套用预设 ▾"};
        PacerPolishTheme.Secondary(preset);
        preset.FontSize=13;
        preset.MinHeight=32;
        preset.Padding=new Thickness(12,4);
        var meiPolicy=saved?["mei_unlock_policy"] as JObject;
        meiGamble=new ToggleSwitch {Name="MeiUnlockGamble",OnContent="",OffContent="",
            IsChecked=(string?)meiPolicy?["mode"]=="gamble_when_low",VerticalAlignment=VerticalAlignment.Center};
        ToolTip.SetTip(meiGamble,"黄帽解锁时低体力选第2项，确认失败后才重开；关闭时默认稳妥选第1项。");
        meiThreshold=new NumericUpDown {Name="MeiUnlockThreshold",Minimum=0,Maximum=100,Increment=5,
            FormatString="0.#",Value=(decimal?)meiPolicy?["below_vitality_percent"] ?? 50,Width=120,MinHeight=34,
            IsEnabled=meiGamble.IsChecked==true};
        meiThresholdRow=new StackPanel {Name="MeiUnlockThresholdChild",Orientation=Orientation.Horizontal,Spacing=6,
            Margin=new Thickness(16,2,0,4),IsEnabled=meiGamble.IsChecked==true};
        meiThresholdRow.Children.Add(PacerPolishTheme.TextBlock("体力低于",13,PacerPolishTheme.Sub));
        meiThresholdRow.Children.Add(meiThreshold);
        meiThresholdRow.Children.Add(PacerPolishTheme.TextBlock("% 时冒险",13,PacerPolishTheme.Sub));
        ToolTip.SetTip(meiThresholdRow,"仅在黄帽解锁低体力时冒险开启且模式支持时可修改；关闭时仍保留阈值。");
        var meiScopeNote=new TextBlock {Name="MeiUnlockScopeNote",FontSize=11.5,TextWrapping=TextWrapping.Wrap,IsVisible=false};
        meiScopeNote.Bind(TextBlock.ForegroundProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("SukiLowText"));

        // Inline With priority list (no modal needed for routine reordering)
        withChars=new[]{"神鹰","里见光钻","佐岳鸣","天狼星象征","曼城茶座","中山庆典","黄金船"};
        withPriorityList=new List<string>();
        LoadWithList(saved);
        withListPanel=new StackPanel {Name="InlineWithPriorityList",Spacing=4};
        withClearBtn=new Button {Name="InlineWithClear",Content="恢复自动",Height=28,Padding=new Thickness(10,0),FontSize=12};
        withAddCombo=new ComboBox {Name="InlineWithAddCombo",Height=32,MinHeight=0,MinWidth=130};
        withCustomInput=new TextBox {Name="InlineWithCustomName",Watermark="其他角色名",Width=110,Height=32,MinHeight=0};
        var withAddBtn=new Button {Name="InlineWithAddBtn",Content="+ 添加",Height=32,Padding=new Thickness(10,0)};
        withStatus=new TextBlock {Name="WithPrioritySummary",FontSize=12,TextWrapping=TextWrapping.Wrap};
        withStatus.Bind(TextBlock.ForegroundProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("SukiLowText"));

        // Inline Acupuncture mode selector + optional rules window trigger
        inlineAcupuncture=AcupuncturePolicyWindow.PolicyFromPreferences(saved);
        needleCombo=new ComboBox {
            Name="InlineAcupunctureMode",
            ItemsSource=new[]{
                "默认拒绝（第5项 · 稳妥推荐）",
                "固定选 1 · 成为强大的优俊少女",
                "固定选 2 · 赢下比赛",
                "固定选 3 · 健康有活力",
                "固定选 4 · 提升魅力",
                "按条件规则选择（详见规则明细）"
            },
            HorizontalAlignment=HorizontalAlignment.Stretch,
            Height=34,MinHeight=0
        };
        needleCombo.SelectedIndex=NeedleComboIndex(inlineAcupuncture);
        needle=new HyperlinkButton {Name="AcupunctureSettings",Content="条件规则明细…",Padding=new Thickness(0,2),FontSize=13,
            VerticalAlignment=VerticalAlignment.Center};
        PacerPolishTheme.Bind(needle,Button.ForegroundProperty,PacerPolishTheme.Accent);
        RefreshNeedleTip();

        var withHeaderGrid=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=8};
        var withHeading=PacerPolishTheme.TextBlock("同行角色优先级",15);withHeading.FontWeight=FontWeight.SemiBold;
        withHeaderGrid.Children.Add(new StackPanel {Spacing=2,Children={withHeading,withStatus}});
        ToolTip.SetTip(withHeaderGrid,"凯旋门多人同行时按这里的角色顺位选择；恢复自动后沿用原评价策略。");
        PacerPolishTheme.Secondary(withClearBtn);withClearBtn.FontSize=13;
        Grid.SetColumn(withClearBtn,1);withHeaderGrid.Children.Add(withClearBtn);
        var withAddRow=new WrapPanel {Orientation=Orientation.Horizontal};
        withAddCombo.Margin=new Thickness(0,0,6,4);withCustomInput.Margin=new Thickness(0,0,6,4);withAddBtn.Margin=new Thickness(0,0,0,4);
        withAddRow.Children.Add(withAddCombo);withAddRow.Children.Add(withCustomInput);withAddRow.Children.Add(withAddBtn);
        var withCard=new StackPanel {Name="EventInlineWithCard",Spacing=6,Children={withHeaderGrid,withListPanel,withAddRow}};
        PacerPolishTheme.Secondary(withAddBtn);withAddBtn.FontSize=13;
        TextBlock SectionHeading(string title) {
            var block=PacerPolishTheme.TextBlock(title,PacerPolishTheme.SectionSize);block.FontWeight=FontWeight.SemiBold;return block;
        }
        Control SettingRow(string title,Control edit,string? tip=null) {
            var label=PacerPolishTheme.TextBlock(title,15);label.FontWeight=FontWeight.SemiBold;
            var row=new Grid {ColumnDefinitions=new("Auto,*"),ColumnSpacing=12,Margin=new Thickness(0,4,0,4)};
            row.Children.Add(label);Grid.SetColumn(edit,1);row.Children.Add(edit);
            if(!string.IsNullOrWhiteSpace(tip))ToolTip.SetTip(row,tip);
            return row;
        }
        var needleControls=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=8};
        needleControls.Children.Add(needleCombo);Grid.SetColumn(needle,1);needleControls.Children.Add(needle);
        var needleRow=SettingRow("庸医扎针",needleControls,"安心针灸的选项；如需组合条件，可打开规则明细。");
        needle.HorizontalAlignment=HorizontalAlignment.Right;
        meiGamble.HorizontalAlignment=HorizontalAlignment.Right;
        var meiRow=SettingRow("黄帽解锁",meiGamble,"低体力时选第2项，确认失败后重开。");
        var guardCard=PacerPolishTheme.Card(new StackPanel {Spacing=9,Children={SectionHeading("特殊事件"),needleRow,
            Divider(),withCard,Divider(),meiRow,meiThresholdRow,meiScopeNote,Divider(),SectionHeading("自动取舍"),conserve,preserve,breakChainRow}},14);
        guardCard.Name="EventInlineGuardsCard";guardCard.VerticalAlignment=VerticalAlignment.Top;

        var tips=PacerPolishTheme.TextBlock("你的事件指定优先于自动策略 ⓘ",13,PacerPolishTheme.Sub);
        ToolTip.SetTip(tips,"选“自动选择”可取消该事件的指定；选项收益仅供参考，保存后对后续事件生效。");
        PacerPolishTheme.Secondary(clear);clear.FontSize=13;
        var eventListHeader=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=8};
        eventListHeader.Children.Add(SectionHeading("事件选择"));Grid.SetColumn(clear,1);eventListHeader.Children.Add(clear);
        var eventListCard=PacerPolishTheme.Card(new StackPanel {Spacing=8,Children={eventListHeader,queryRow,configured,tips,counter,
            new ScrollViewer {Name="EventResultRowsScroll",Content=results,MaxHeight=470,
                HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto}}},14);
        eventListCard.Name="EventListCard";eventListCard.VerticalAlignment=VerticalAlignment.Top;
        var inlineRulesGrid=new Grid {Name="EventInlineRulesGrid",ColumnDefinitions=new("1.3*,*"),ColumnSpacing=12,RowSpacing=12};
        var eventColumn = new StackPanel { Spacing = 12, Children = { eventListCard } };
        inlineRulesGrid.Children.Add(eventColumn);
        Grid.SetColumn(guardCard,1);inlineRulesGrid.Children.Add(guardCard);
        bool? lastInlineNarrow=null;
        inlineRulesGrid.SizeChanged+=(_,_)=>{
            var w=inlineRulesGrid.Bounds.Width;
            if(w<=0)return;
            var narrow=PacerLayoutGuard.NextNarrow(w,790,lastInlineNarrow,24);
            if(lastInlineNarrow==narrow)return;
            lastInlineNarrow=narrow;
            inlineRulesGrid.ColumnDefinitions=new(narrow?"*":"1.3*,*");
            inlineRulesGrid.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
            Grid.SetColumn(guardCard,narrow?0:1);Grid.SetRow(guardCard,narrow?1:0);
        };

        targets.SetValues(saved?["target_skills"]);ignored.SetValues(saved?["ignored_skills"]);

        priorityCount=PacerPolishTheme.TextBlock($"{targets.Count} 个技能",13,PacerPolishTheme.Sub);
        priorityCount.Name="PrioritySkillsCount";
        priorityCount.VerticalAlignment=VerticalAlignment.Center;
        var priorityRight=new StackPanel {
            Orientation=Orientation.Horizontal,
            Spacing=10,
            VerticalAlignment=VerticalAlignment.Center,
            Children={priorityCount,preset}
        };
        var priorityHeader=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=10};
        priorityHeader.Children.Add(SectionHeading("优先获取"));
        Grid.SetColumn(priorityRight,1);priorityHeader.Children.Add(priorityRight);

        (priorityConflictBanner,priorityConflictText)=CreateConflictBanner("PriorityConflictNotice");
        var priorityCardStack=new StackPanel {Spacing=10,Children={priorityHeader,priorityConflictBanner,targets}};
        if(skillCatalogError!=null)
            priorityCardStack.Children.Add(PacerPolishTheme.TextBlock(skillCatalogError,12.5,PacerPolishTheme.Warn));
        var priorityCard=PacerPolishTheme.Card(priorityCardStack,16);
        priorityCard.Name="EventPrioritySkillsCard";

        ignoredCount=PacerPolishTheme.TextBlock($"{ignored.Count} 个技能",13,PacerPolishTheme.Sub);
        ignoredCount.Name="IgnoredSkillsCount";
        ignoredCount.VerticalAlignment=VerticalAlignment.Center;
        ignoredCount.IsVisible=ignored.Count>0;
        var ignoredHeader=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=10};
        ignoredHeader.Children.Add(SectionHeading("本次不需要"));
        Grid.SetColumn(ignoredCount,1);ignoredHeader.Children.Add(ignoredCount);

        (ignoredConflictBanner,ignoredConflictText)=CreateConflictBanner("IgnoredConflictNotice");
        var ignoredCardStack=new StackPanel {Spacing=10,Children={ignoredHeader,ignoredConflictBanner,ignored}};
        var ignoredCard=PacerPolishTheme.Card(ignoredCardStack,16);
        ignoredCard.Name="EventIgnoredSkillsCard";
        automaticBody=BuildHintSettings(eventColumn,priorityCard,ignoredCard);
        automaticSection=new Expander {Name="EventAutomaticPreferences",Header="未指定事件时的自动取舍（可选）",Content=automaticBody};
        buttons=new WrapPanel {Orientation=Orientation.Horizontal};save.Margin=new Thickness(0,0,8,4);buttons.Children.Add(save);
        polishSaveVisibility=value=>{save.IsVisible=buttons.IsVisible=!value;saveState.IsVisible=!value||HasSaveFeedbackError;};
        sharedStatus.Children.Add(buttons);sharedStatus.Children.Add(saveState);
        var body=choicesBody=new StackPanel {Name="EventChoicesBody",Spacing=12};
        PacerPolishTheme.Install(body);PacerPolishTheme.Install(automaticBody);
        body.Children.Add(inlineRulesGrid);
        body.Children.Add(sharedStatus);body.Children.Add(automaticSection);Content=body;
        meiSupported = true;
        savedForm=CaptureForm();
        polishDirtyReader=()=>{var form=CaptureForm();return form.Properties().Where(prop=>!JToken.DeepEquals(prop.Value,savedForm[prop.Name])).Select(prop=>prop.Name).ToArray();};
        readSummaryFunc=()=> {
            var scopeLbl=getProfileLabel!=null ? $"配置「{getProfileLabel()}」独立覆盖" : "全局共用事件库";
            var withStr=withPriorityList.Count==0 ? "自动选择" : string.Join(" → ", withPriorityList);
            return (scopeLbl, rules.Count, withStr);
        };
        BindAutomaticPolicies(withAddBtn);
        BindSearch(search);
        BindSkillLists();
        conserve.IsCheckedChanged+=(_,_)=>Changed();
        preserve.IsCheckedChanged+=(_,_)=>{breakChainCombo.IsEnabled=preserve.IsChecked==true;Changed();};
        breakChainCombo.SelectionChanged+=(_,_)=>{if(!updating){customBreakChainValue=null;Changed();}};
        meiGamble.IsCheckedChanged+=(_,_)=>{
            RefreshMeiThreshold();
            if(!meiSupported)meiGamble.IsEnabled=meiGamble.IsChecked==true;
            Changed();
        };meiThreshold.ValueChanged+=(_,_)=>Changed();
        clear.Click+=(_,_)=>{rules.RemoveAll();Changed();this.message("事件指定已清空，点击保存生效。");};
        BindSkillPreset(preset);
        polishSaveAction=SaveEventPreferencesAsync;
        save.Click+=async(_,_)=>await SaveEventPreferencesAsync();
        reloadBoundAction = ReloadPreferences;
        RefreshWithList();
        RefreshActiveOverrides();
        HeaderText();
        choicesBody.Loaded+=(_,_)=>{
            if(rules.Properties().Any(p=>!knownEvents.ContainsKey(p.Name)&&!unresolvableKeys.Contains(p.Name)))
                RefreshActiveOverrides();
        };
        setMeiContextAction=(supported,reason)=>{
            meiSupported=supported;
            // Permit clearing an old preset that would otherwise block public starts.
            meiGamble.IsEnabled=supported||meiGamble.IsChecked==true;
            meiRow.IsVisible=supported||meiGamble.IsChecked==true;
            meiThresholdRow.IsVisible=supported;
            RefreshMeiThreshold();
            meiScopeNote.Text=reason ?? "";
            meiScopeNote.IsVisible=meiRow.IsVisible&&!string.IsNullOrWhiteSpace(reason);
        };
    }

    private static Border Divider()
    {
        var line = new Border { Height = 1 };
        PacerPolishTheme.Bind(line, Border.BackgroundProperty, PacerPolishTheme.Line);
        return line;
    }

    public void SetMeiGambleContext(bool supported,string? reason=null) => setMeiContextAction?.Invoke(supported,reason);

    public void BindWorkflowProfile(Func<JObject?> readFromProfile,Action<JObject> writeToDraft,Func<string> profileLabel,Func<Task>? saveProfileAsync=null)
    {
        readProfilePrefs=readFromProfile;
        writeProfileDraft=writeToDraft;
        getProfileLabel=profileLabel;
        saveProfileCallback=saveProfileAsync;
        reloadBoundAction?.Invoke();
    }

    public void ReloadFromBoundProfile() => reloadBoundAction?.Invoke();
}
