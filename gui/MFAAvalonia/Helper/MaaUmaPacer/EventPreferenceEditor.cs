using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public sealed class EventPreferenceEditor:Expander
{
    private sealed record EventRow(JObject Data)
    {
        public string Key=>(string)Data["key"]!;
        public override string ToString()=>(string?)Data["label"] ?? Key;
    }
    private sealed record OptionRow(int Index,string Label) {public override string ToString()=>Label;}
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

    private static (Border Banner, TextBlock Text) CreateConflictBanner(string name)
    {
        var text=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Text);
        text.TextWrapping=TextWrapping.Wrap;
        var banner=new Border {
            Name=name,
            IsVisible=false,
            CornerRadius=new CornerRadius(8),
            BorderThickness=new Thickness(1),
            Padding=new Thickness(10,6),
            Child=text
        };
        PacerPolishTheme.Bind(banner,Border.BackgroundProperty,PacerPolishTheme.AccentSoft);
        PacerPolishTheme.Bind(banner,Border.BorderBrushProperty,PacerPolishTheme.Accent);
        return (banner,text);
    }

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
        var outerMessage=message;
        // Unified save bar already carries the draft state. Keep the old
        // standalone feedback, but show only actual errors in the shared page.
        message=text=>{if(!polishSharedSave){HasSaveFeedbackError=false;saveState.Text=text;saveState.IsVisible=true;outerMessage(text);}};
        saveState.Bind(TextBlock.ForegroundProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("SukiLowText"));
        void ClearSharedFeedback()
        {
            if(!polishSharedSave){HasSaveFeedbackError=false;return;}
            if(HasSaveFeedbackError)outerMessage("");
            HasSaveFeedbackError=false;saveState.Text="";saveState.IsVisible=false;
        }
        void ShowSaveError(string text)
        {
            HasSaveFeedbackError=true;saveState.Text=text;saveState.IsVisible=true;outerMessage(text);
        }
        var path=Path.Combine(PacerRoot,"portable_config.json");
        JObject? ReadPortablePreferences()
        {
            try { return File.Exists(path) ? JObject.Parse(File.ReadAllText(path))["event_preferences"] as JObject : null; }
            catch { return null; }
        }
        var saved=ReadPortablePreferences();
        var rules=(JObject?)saved?["manual_choices"]?.DeepClone() ?? new JObject();
        var knownEvents=new Dictionary<string,JObject>(StringComparer.Ordinal);
        var localCardNames=new Dictionary<string,string>(StringComparer.Ordinal);
        try {
            var catalogParent=Path.GetDirectoryName(PacerRoot) ?? PacerRoot;
            var supportCards=UmaSupportPicker.Load(catalogParent);
            if(supportCards.Count<=1)supportCards=UmaSupportPicker.Load(PacerRoot);
            foreach(var card in supportCards)
                if(card.CardId>0 && !string.IsNullOrWhiteSpace(card.Label))
                    localCardNames[card.CardId.ToString(System.Globalization.CultureInfo.InvariantCulture)]=card.Label;
        } catch { }
        var inFlightKeys=new HashSet<string>(StringComparer.Ordinal);
        var unresolvableKeys=new HashSet<string>(StringComparer.Ordinal);
        var query=new TextBox {Name="EventSearch",Watermark="搜索事件、角色或支援卡，例如：根城 第二段"};
        var search=new Button {Name="SearchEvents",Content="搜索",Margin=new Thickness(6,0,0,0)};
        PacerPolishTheme.Secondary(search);
        var configured=new CheckBox {Name="ConfiguredEventsOnly",Content="只看已指定"};
        var results=new StackPanel {Name="EventSearchResults",Spacing=4};
        var counter=PacerPolishTheme.TextBlock("输入关键词后搜索，只列出有选项的事件。",13,PacerPolishTheme.Sub);
        counter.Name="EventSearchCounter";
        var queryRow=new DockPanel();DockPanel.SetDock(search,Dock.Right);
        queryRow.Children.Add(search);queryRow.Children.Add(query);
        EventRow[] searchRows=Array.Empty<EventRow>();
        string searchedQuery="";
        var searching=false;
        var foundCount=0;
        string? searchError=null;
        var save=new Button {Name="SaveEventPreferences",Content="立即验证并保存事件设置"};
        var clear=new Button {Name="ClearEventOverrides",Content="清空事件指定"};
        var skillCatalog=EventSkillPicker.LoadCatalog(root,out var skillCatalogError);
        var targets=new EventSkillPicker("EventTargetSkills",skillCatalog,EventSkillPickerMode.PriorityList);
        var ignored=new EventSkillPicker("EventIgnoredSkills",skillCatalog,EventSkillPickerMode.ExcludeChips);
        var conserve=new CheckBox {Name="EventConserveEnergy",Content="事件里优先节约额外体力",IsChecked=(bool?)saved?["conserve_energy"] ?? true};
        var preserve=new CheckBox {Name="EventPreserveTargets",Content="优先保留目标技能路线",IsChecked=(bool?)saved?["prioritize_target_routes"] ?? true};
        var breakChainOptions=new (string Key,string Label)[]{
            ("senior_4_second","资深级 4 月下起（第三年，推荐）"),
            ("off","关闭（按原规则等后续阶段）"),
            ("senior_1_first","资深级 1 月上起（第三年初）"),
            ("senior_6_first","资深级 6 月上起（二远征前）"),
            ("classic_10_second","经典级 10 月下起（首凯后）"),
            ("always","任意时间（碰到即断事件保底）")
        };
        var breakChainCombo=new ComboBox {
            Name="EventTargetBreakChainFrom",
            ItemsSource=breakChainOptions.Select(x=>x.Label).ToArray(),
            HorizontalAlignment=HorizontalAlignment.Stretch,
            Height=32,MinHeight=0,
            IsEnabled=preserve.IsChecked==true
        };
        string? customBreakChainValue=null;
        void LoadBreakChain(JObject? src)
        {
            var raw=(string?)src?["target_skill_break_chain_from"];
            var key=string.IsNullOrWhiteSpace(raw) ? "senior_4_second" : raw.Trim().ToLowerInvariant();
            var idx=Array.FindIndex(breakChainOptions,x=>x.Key==key);
            if(idx>=0){customBreakChainValue=null;breakChainCombo.SelectedIndex=idx;}
            else{customBreakChainValue=key;breakChainCombo.SelectedIndex=-1;}
        }
        string SelectedBreakChainKey()=>breakChainCombo.SelectedIndex is >=0 and var i && i<breakChainOptions.Length
            ? breakChainOptions[i].Key : (customBreakChainValue ?? "senior_4_second");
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
        var meiGamble=new ToggleSwitch {Name="MeiUnlockGamble",OnContent="",OffContent="",
            IsChecked=(string?)meiPolicy?["mode"]=="gamble_when_low",VerticalAlignment=VerticalAlignment.Center};
        ToolTip.SetTip(meiGamble,"黄帽解锁时低体力选第2项，确认失败后才重开；关闭时默认稳妥选第1项。");
        var meiThreshold=new NumericUpDown {Name="MeiUnlockThreshold",Minimum=0,Maximum=100,Increment=5,
            FormatString="0.#",Value=(decimal?)meiPolicy?["below_vitality_percent"] ?? 50,Width=120,MinHeight=34,
            IsEnabled=meiGamble.IsChecked==true};
        var meiThresholdRow=new StackPanel {Name="MeiUnlockThresholdChild",Orientation=Orientation.Horizontal,Spacing=6,
            Margin=new Thickness(16,2,0,4),IsEnabled=meiGamble.IsChecked==true};
        meiThresholdRow.Children.Add(PacerPolishTheme.TextBlock("体力低于",13,PacerPolishTheme.Sub));
        meiThresholdRow.Children.Add(meiThreshold);
        meiThresholdRow.Children.Add(PacerPolishTheme.TextBlock("% 时冒险",13,PacerPolishTheme.Sub));
        ToolTip.SetTip(meiThresholdRow,"仅在黄帽解锁低体力时冒险开启且模式支持时可修改；关闭时仍保留阈值。");
        var meiScopeNote=new TextBlock {Name="MeiUnlockScopeNote",FontSize=11.5,TextWrapping=TextWrapping.Wrap,IsVisible=false};
        meiScopeNote.Bind(TextBlock.ForegroundProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("SukiLowText"));

        // Inline With priority list (no modal needed for routine reordering)
        var withChars=new[]{"神鹰","里见光钻","佐岳鸣","天狼星象征","曼城茶座","中山庆典","黄金船"};
        var withPriorityList=new List<string>();
        void LoadWithList(JObject? src)
        {
            withPriorityList.Clear();
            if(src?["with_priority"] is JArray arr)
                foreach(var v in arr)
                    if(v.Type==JTokenType.String&&!string.IsNullOrWhiteSpace((string?)v)&&!withPriorityList.Contains(((string)v!).Trim()))
                        withPriorityList.Add(((string)v!).Trim());
            else if(src?["with_target"] is JValue lv&&!string.IsNullOrWhiteSpace((string?)lv))
                withPriorityList.Add(((string)lv!).Trim());
        }
        LoadWithList(saved);
        var withListPanel=new StackPanel {Name="InlineWithPriorityList",Spacing=4};
        var withClearBtn=new Button {Name="InlineWithClear",Content="恢复自动",Height=28,Padding=new Thickness(10,0),FontSize=12};
        var withAddCombo=new ComboBox {Name="InlineWithAddCombo",Height=32,MinHeight=0,MinWidth=130};
        var withCustomInput=new TextBox {Name="InlineWithCustomName",Watermark="其他角色名",Width=110,Height=32,MinHeight=0};
        var withAddBtn=new Button {Name="InlineWithAddBtn",Content="+ 添加",Height=32,Padding=new Thickness(10,0)};
        var withStatus=new TextBlock {Name="WithPrioritySummary",FontSize=12,TextWrapping=TextWrapping.Wrap};
        withStatus.Bind(TextBlock.ForegroundProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("SukiLowText"));

        // Inline Acupuncture mode selector + optional rules window trigger
        var inlineAcupuncture=AcupuncturePolicyWindow.PolicyFromPreferences(saved);
        var needleCombo=new ComboBox {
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
        int NeedleComboIndex(JObject pol)
        {
            var m=(string?)pol["mode"];
            if(m=="rules")return 5;
            if(m=="fixed")return Math.Clamp((int?)pol["fixed_choice"]??5,1,5) switch {1=>1,2=>2,3=>3,4=>4,_=>0};
            return 0;
        }
        needleCombo.SelectedIndex=NeedleComboIndex(inlineAcupuncture);
        var needle=new HyperlinkButton {Name="AcupunctureSettings",Content="条件规则明细…",Padding=new Thickness(0,2),FontSize=13,
            VerticalAlignment=VerticalAlignment.Center};
        PacerPolishTheme.Bind(needle,Button.ForegroundProperty,PacerPolishTheme.Accent);
        void RefreshNeedleTip()=>ToolTip.SetTip(needle,"针灸："+AcupuncturePolicyWindow.Summary(new JObject { ["acupuncture_policy"]=inlineAcupuncture }));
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
        Border Divider(){var line=new Border{Height=1};PacerPolishTheme.Bind(line,Border.BackgroundProperty,PacerPolishTheme.Line);return line;}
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
        inlineRulesGrid.Children.Add(eventListCard);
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

        var priorityCount=PacerPolishTheme.TextBlock($"{targets.Count} 个技能",13,PacerPolishTheme.Sub);
        priorityCount.Name="PrioritySkillsCount";
        priorityCount.VerticalAlignment=VerticalAlignment.Center;
        var priorityRight=new StackPanel {
            Orientation=Orientation.Horizontal,
            Spacing=10,
            VerticalAlignment=VerticalAlignment.Center,
            Children={priorityCount,preset}
        };
        var priorityHeader=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=10};
        priorityHeader.Children.Add(SectionHeading("优先学习"));
        Grid.SetColumn(priorityRight,1);priorityHeader.Children.Add(priorityRight);

        var (priorityConflictBanner,priorityConflictText)=CreateConflictBanner("PriorityConflictNotice");
        var priorityCardStack=new StackPanel {Spacing=10,Children={priorityHeader,priorityConflictBanner,targets}};
        if(skillCatalogError!=null)
            priorityCardStack.Children.Add(PacerPolishTheme.TextBlock(skillCatalogError,12.5,PacerPolishTheme.Warn));
        var priorityCard=PacerPolishTheme.Card(priorityCardStack,16);
        priorityCard.Name="EventPrioritySkillsCard";

        var ignoredCount=PacerPolishTheme.TextBlock($"{ignored.Count} 个技能",13,PacerPolishTheme.Sub);
        ignoredCount.Name="IgnoredSkillsCount";
        ignoredCount.VerticalAlignment=VerticalAlignment.Center;
        ignoredCount.IsVisible=ignored.Count>0;
        var ignoredHeader=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=10};
        ignoredHeader.Children.Add(SectionHeading("不学习的技能"));
        Grid.SetColumn(ignoredCount,1);ignoredHeader.Children.Add(ignoredCount);

        var (ignoredConflictBanner,ignoredConflictText)=CreateConflictBanner("IgnoredConflictNotice");
        var ignoredCardStack=new StackPanel {Spacing=10,Children={ignoredHeader,ignoredConflictBanner,ignored}};
        var ignoredCard=PacerPolishTheme.Card(ignoredCardStack,16);
        ignoredCard.Name="EventIgnoredSkillsCard";

        void RefreshSkillCounts()
        {
            priorityCount.Text=$"{targets.Count} 个技能";
            ignoredCount.Text=$"{ignored.Count} 个技能";
            ignoredCount.IsVisible=ignored.Count>0;
        }
        void ClearConflictNotices()
        {
            priorityConflictBanner.IsVisible=false;
            priorityConflictText.Text="";
            ignoredConflictBanner.IsVisible=false;
            ignoredConflictText.Text="";
        }

        automaticBody=new StackPanel {Name="EventAutomaticBody",Spacing=14,Children={priorityCard,ignoredCard}};
        automaticSection=new Expander {Name="EventAutomaticPreferences",Header="未指定事件时的自动取舍（可选）",Content=automaticBody};
        var buttons=new WrapPanel {Orientation=Orientation.Horizontal};save.Margin=new Thickness(0,0,8,4);buttons.Children.Add(save);
        polishSaveVisibility=value=>{save.IsVisible=buttons.IsVisible=!value;saveState.IsVisible=!value||HasSaveFeedbackError;};
        sharedStatus.Children.Add(buttons);sharedStatus.Children.Add(saveState);
        var body=choicesBody=new StackPanel {Name="EventChoicesBody",Spacing=12};
        PacerPolishTheme.Install(body);PacerPolishTheme.Install(automaticBody);
        body.Children.Add(inlineRulesGrid);
        body.Children.Add(sharedStatus);body.Children.Add(automaticSection);Content=body;
        var updating=false;var searchRevision=0;var dirty=false;var meiSupported=true;
        JObject CaptureForm()=>new() {
            ["target_skills"]=targets.Values,["ignored_skills"]=ignored.Values,
            ["conserve_energy"]=conserve.IsChecked==true,["prioritize_target_routes"]=preserve.IsChecked==true,
            ["target_skill_break_chain_from"]=SelectedBreakChainKey(),
            ["manual_choices"]=rules.DeepClone(),["mei_gamble"]=meiGamble.IsChecked==true,
            ["mei_threshold"]=meiThreshold.Value ?? 50,
            ["with_priority"]=new JArray(withPriorityList),
            ["acupuncture_policy"]=inlineAcupuncture.DeepClone()};
        var savedForm=CaptureForm();
        polishDirtyReader=()=>{var form=CaptureForm();return form.Properties().Where(prop=>!JToken.DeepEquals(prop.Value,savedForm[prop.Name])).Select(prop=>prop.Name).ToArray();};
        JObject BuildCurrentPayload()
        {
            var preferences=(JObject?)saved?.DeepClone() ?? new JObject();
            preferences["target_skills"]=targets.Values;
            preferences["ignored_skills"]=ignored.Values;
            preferences["conserve_energy"]=conserve.IsChecked==true;
            preferences["prioritize_target_routes"]=preserve.IsChecked==true;
            preferences["target_skill_break_chain_from"]=SelectedBreakChainKey();
            preferences["manual_choices"]=rules.DeepClone();
            preferences["with_priority"]=new JArray(withPriorityList);
            preferences.Remove("with_target");
            preferences["acupuncture_policy"]=inlineAcupuncture.DeepClone();
            preferences.Remove("acupuncture_choice");
            preferences["mei_unlock_policy"]=new JObject {
                ["mode"]=meiGamble.IsChecked==true ? "gamble_when_low" : "safe",
                ["below_vitality_percent"]=meiThreshold.Value ?? 50
            };
            return preferences;
        }
        readSummaryFunc=()=> {
            var scopeLbl=getProfileLabel!=null ? $"配置「{getProfileLabel()}」独立覆盖" : "全局共用事件库";
            var withStr=withPriorityList.Count==0 ? "自动选择" : string.Join(" → ", withPriorityList);
            return (scopeLbl, rules.Count, withStr);
        };
        async Task ResolveMissingEventTitlesAsync(string[] missingKeys)
        {
            var resolvedOk=false;
            try {
                var resp=await bridge.Request(new JObject {["action"]="search_events",["query"]="",["limit"]=Math.Max(40,missingKeys.Length),["keys"]=new JArray(missingKeys)});
                if(resp["events"] is JArray evArr)
                {
                    resolvedOk=true;
                    var returned=new HashSet<string>(StringComparer.Ordinal);
                    foreach(var row in evArr.OfType<JObject>())
                    {
                        if((string?)row["key"] is string k && !string.IsNullOrEmpty(k))
                        {
                            knownEvents[k]=(JObject)row.DeepClone();
                            returned.Add(k);
                            unresolvableKeys.Remove(k);
                        }
                    }
                    foreach(var reqKey in missingKeys)
                        if(!returned.Contains(reqKey))unresolvableKeys.Add(reqKey);
                }
            } catch {
                /* Transient/startup errors leave keys retryable once the host/bridge is ready. */
            } finally {
                foreach(var reqKey in missingKeys)inFlightKeys.Remove(reqKey);
                if(resolvedOk)
                {
                    void Redraw()
                    {
                        try { RefreshActiveOverrides(); } catch { }
                    }
                    if(Avalonia.Threading.Dispatcher.UIThread.CheckAccess())Redraw();
                    else Avalonia.Threading.Dispatcher.UIThread.Post(Redraw);
                }
            }
        }
        string DescribeUnresolvedKey(string rawKey, bool exhausted)
        {
            var parts=rawKey.Split(':');
            if(parts.Length>=2 && parts[0]=="support")
            {
                var cardId=parts[1];
                var cardLabel=localCardNames.TryGetValue(cardId,out var foundCard) ? foundCard : $"支援卡 #{cardId}";
                var storyId=parts.Length>=4 && parts[2]=="story" ? parts[3] : rawKey;
                return exhausted ? $"{cardLabel} · 支援卡事件（编号 {storyId}）" : $"{cardLabel} · 支援卡剧情事件（正在读取事件标题…）";
            }
            return exhausted ? $"已指定事件（编号 {rawKey}）" : "已指定事件（正在读取事件标题…）";
        }
        Control EventListRow(string key,JObject? meta)
        {
            var selected=(int?)rules[key] ?? 0;
            string Short(string value,int max=25)=>value.Length>max?value[..max]+"…":value;
            var title=(string?)meta?["title"] ?? (string?)meta?["label"]
                ?? DescribeUnresolvedKey(key,unresolvableKeys.Contains(key));
            var owner=(string?)meta?["owner"] ?? (meta==null?"已指定事件":"事件");
            var stage=(int?)meta?["stage"];
            var stageText=stage switch {1=>"第一段",2=>"第二段",3=>"第三段",4=>"第四段",5=>"第五段",_=>null};
            if(stageText!=null&&!title.Contains(stageText,StringComparison.Ordinal))title+=$"（{stageText}）";
            var options=((JArray?)meta?["options"] ?? new()).OfType<JObject>().Where(o=>(int?)o["index"] is >0).ToArray();
            var selectable=meta!=null&&(bool?)meta["selectable"]!=false;
            var choices=new List<OptionRow>{new(0,"自动选择")};
            if(selectable)foreach(var option in options) {
                var i=(int)option["index"]!;
                var desc=(string?)option["effects"];
                if(string.IsNullOrWhiteSpace(desc))desc=(string?)option["text"];
                if(string.IsNullOrWhiteSpace(desc))desc=(string?)option["position"] ?? "";
                choices.Add(new OptionRow(i,$"选项 {i}"+(desc.Length>0?"："+Short(desc,16):"")));
            }
            // Preserve an old, unresolved rule until the user explicitly selects
            // automatic. A missing/non-selectable catalog row cannot introduce
            // a new choice but the user can still remove the saved override.
            if(selected>0&&choices.All(c=>c.Index!=selected))choices.Add(new OptionRow(selected,$"固定选第 {selected} 项"));
            var picker=new ComboBox {Name="EventRowPreferredOption",Tag=key,Width=188,MinHeight=34,
                HorizontalAlignment=HorizontalAlignment.Right,VerticalAlignment=VerticalAlignment.Center,
                ItemsSource=choices,IsEnabled=selectable||selected>0};
            picker.SelectedItem=choices.FirstOrDefault(choice=>choice.Index==selected) ?? choices[0];
            PacerPolishTheme.Bind(picker,ComboBox.ForegroundProperty,selected>0?PacerPolishTheme.Accent:PacerPolishTheme.Text);
            picker.SelectionChanged+=(_,_)=>{
                if(updating||picker.SelectedItem is not OptionRow choice||choice.Index==((int?)rules[key]??0))return;
                if(choice.Index==0)rules.Remove(key);
                else if(selectable)rules[key]=choice.Index;
                else return;
                Changed();
            };
            var who=PacerPolishTheme.TextBlock(owner,13,PacerPolishTheme.Sub);who.TextTrimming=TextTrimming.CharacterEllipsis;who.MaxLines=1;
            var name=PacerPolishTheme.TextBlock(title,15);name.TextWrapping=TextWrapping.Wrap;
            var identity=new StackPanel{Spacing=2,VerticalAlignment=VerticalAlignment.Center,Children={who,name}};
            var row=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=8,Margin=new Thickness(0,5,0,5)};
            row.Children.Add(identity);Grid.SetColumn(picker,1);row.Children.Add(picker);
            var fullDetails=$"{owner} · {title}\n{meta?["scope_label"]}\n"+
                string.Join("\n\n",options.Select(option=>$"第{option["index"]}项：{option["text"]}\n{option["effects"]}"));
            if(!selectable)fullDetails+="\n此事件身份尚未关联或资料未读取，仅可查看参考或清除已有指定。";
            ToolTip.SetTip(row,fullDetails);ToolTip.SetTip(picker,fullDetails);
            return new StackPanel {Spacing=2,Children={row,Divider()}};
        }
        void RefreshActiveOverrides()
        {
            results.Children.Clear();
            var missing=new List<string>();
            foreach(var prop in rules.Properties())
                if(!knownEvents.ContainsKey(prop.Name)&&!unresolvableKeys.Contains(prop.Name)&&inFlightKeys.Add(prop.Name))missing.Add(prop.Name);
            void ListHeading(string text) {var h=PacerPolishTheme.TextBlock(text,13,PacerPolishTheme.Sub);h.FontWeight=FontWeight.SemiBold;h.Margin=new Thickness(0,7,0,1);results.Children.Add(h);}
            void Empty(string text)=>results.Children.Add(PacerPolishTheme.TextBlock(text,13,PacerPolishTheme.Sub));
            var q=query.Text?.Trim()??"";
            if(q.Length==0) {
                counter.Text=$"已指定 {rules.Count} 项 · 可通过关键词搜索其他事件。";
                if(configured.IsChecked!=true) {
                    ListHeading("最近遇到");
                    // The catalog search endpoint has no encounter-history field.
                    // Do not pass arbitrary catalog hits off as recent encounters.
                    Empty("暂无可展示的近期遇到记录。");
                }
                ListHeading("常用 · 已指定");
                if(!rules.HasValues)Empty("尚未指定事件；搜索后即可在每行选择选项。");
                foreach(var prop in rules.Properties()) {
                    knownEvents.TryGetValue(prop.Name,out var meta);
                    results.Children.Add(EventListRow(prop.Name,meta));
                }
            } else if(searching)counter.Text="正在搜索事件…";
            else if(searchedQuery!=q)counter.Text="点击搜索，查看匹配的事件与选项。";
            else if(searchError!=null)counter.Text=searchError;
            else {
                var shown=searchRows.Where(row=>configured.IsChecked!=true||rules.ContainsKey(row.Key)).ToArray();
                counter.Text=$"找到 {foundCount} 项，显示 {shown.Length} 项。";
                if(shown.Length==0)Empty("没有匹配的事件。");
                foreach(var row in shown)results.Children.Add(EventListRow(row.Key,row.Data));
            }
            if(missing.Count>0)_=ResolveMissingEventTitlesAsync(missing.ToArray());
        }
        void RefreshWithList()
        {
            withListPanel.Children.Clear();
            withClearBtn.IsEnabled=withPriorityList.Count>0;
            withStatus.Text=withPriorityList.Count==0
                ? "当前：自动选择（按卡组与金技适配评分）"
                : "当前顺位："+string.Join(" → ",withPriorityList);
            if(withPriorityList.Count==0)
            {
                withListPanel.Children.Add(PacerPolishTheme.TextBlock("可在下方添加偏好的同行角色。",13,PacerPolishTheme.Sub));
            }
            else
            {
                for(var i=0;i<withPriorityList.Count;i++)
                {
                    var idx=i;
                    var charName=withPriorityList[i];
                    var rowDock=new DockPanel {Margin=new Thickness(0,1)};
                    var upBtn=new Button {Content="↑",Width=26,Height=24,Padding=new Thickness(0),FontSize=11,IsEnabled=idx>0,Margin=new Thickness(4,0,0,0)};
                    var dnBtn=new Button {Content="↓",Width=26,Height=24,Padding=new Thickness(0),FontSize=11,IsEnabled=idx<withPriorityList.Count-1,Margin=new Thickness(4,0,0,0)};
                    var delBtn=new Button {Content="✕",Width=26,Height=24,Padding=new Thickness(0),FontSize=11,Margin=new Thickness(4,0,0,0)};
                    upBtn.Click+=(_,_)=>{
                        if(idx<=0)return;
                        (withPriorityList[idx-1],withPriorityList[idx])=(withPriorityList[idx],withPriorityList[idx-1]);
                        RefreshWithList();Changed();
                    };
                    dnBtn.Click+=(_,_)=>{
                        if(idx>=withPriorityList.Count-1)return;
                        (withPriorityList[idx],withPriorityList[idx+1])=(withPriorityList[idx+1],withPriorityList[idx]);
                        RefreshWithList();Changed();
                    };
                    delBtn.Click+=(_,_)=>{
                        withPriorityList.RemoveAt(idx);
                        RefreshWithList();Changed();
                    };
                    var btnStrip=new StackPanel {Orientation=Orientation.Horizontal,Children={upBtn,dnBtn,delBtn}};
                    DockPanel.SetDock(btnStrip,Dock.Right);
                    rowDock.Children.Add(btnStrip);
                    rowDock.Children.Add(new TextBlock {
                        Text=$"#{idx+1}  {charName}",
                        FontSize=12,
                        FontWeight=FontWeight.SemiBold,
                        VerticalAlignment=VerticalAlignment.Center
                    });
                    var itemBox=new Border {
                        CornerRadius=new CornerRadius(6),
                        BorderThickness=new Thickness(1),
                        Padding=new Thickness(8,4),
                        Child=rowDock
                    };
                    itemBox.Bind(Border.BorderBrushProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("SukiControlBorderBrush"));
                    withListPanel.Children.Add(itemBox);
                }
            }
            var remaining=withChars.Where(c=>!withPriorityList.Contains(c)).ToArray();
            withAddCombo.ItemsSource=remaining.Length>0?remaining:new[]{"均已添加"};
            withAddCombo.SelectedIndex=0;
            withAddCombo.IsEnabled=remaining.Length>0;
        }
        withAddBtn.Click+=(_,_)=>{
            var custom=withCustomInput.Text?.Trim();
            var name=!string.IsNullOrEmpty(custom)?custom:(withAddCombo.SelectedItem as string);
            if(string.IsNullOrWhiteSpace(name)||name=="均已添加")return;
            if(withPriorityList.Contains(name))return;
            withPriorityList.Add(name);
            withCustomInput.Text="";
            RefreshWithList();Changed();
        };
        withClearBtn.Click+=(_,_)=>{
            if(withPriorityList.Count==0)return;
            withPriorityList.Clear();
            RefreshWithList();Changed();
        };
        needleCombo.SelectionChanged+=(_,_)=>{
            if(updating||needleCombo.SelectedIndex<0)return;
            var sel=needleCombo.SelectedIndex;
            if(sel==0){inlineAcupuncture["mode"]="decline";inlineAcupuncture["fixed_choice"]=5;}
            else if(sel is >=1 and <=4){inlineAcupuncture["mode"]="fixed";inlineAcupuncture["fixed_choice"]=sel;}
            else inlineAcupuncture["mode"]="rules";
            RefreshNeedleTip();
            Changed();
        };
        needle.Click+=async(_,_)=> {
            if(TopLevel.GetTopLevel(choicesBody) is not Window parent)return;
            needle.IsEnabled=false;
            try {
                var seed=BuildCurrentPayload();
                var window=new AcupuncturePolicyWindow(seed,async policy=> {
                    var checkedValue=await bridge.Request(new JObject {["action"]="validate_event_preferences",["preferences"]=new JObject {["acupuncture_policy"]=policy}});
                    var normalized=checkedValue["preferences"]?["acupuncture_policy"] as JObject??throw new InvalidOperationException("后台没有确认针灸设置，尚未保存。");
                    inlineAcupuncture=(JObject)normalized.DeepClone();
                    updating=true;
                    needleCombo.SelectedIndex=NeedleComboIndex(inlineAcupuncture);
                    RefreshNeedleTip();
                    updating=false;
                    if(writeProfileDraft!=null) { Changed(); }
                    else PersistPortableFallback(BuildCurrentPayload());
                    message(writeProfileDraft!=null?"针灸条件规则已写入当前配置草稿；请使用保存条提交。":"针灸设置已保存，对后续针灸事件生效。");
                    PreferencesChanged?.Invoke();
                });
                await window.ShowDialog<bool>(parent);
            } finally {needle.IsEnabled=true;}
        };
        void HeaderText() {
            var scopeTag=getProfileLabel!=null ? $"当前配置「{getProfileLabel()}」事件设置" : "共用事件设置";
            Header=$"事件选项设置 · 已指定 {rules.Count} 项"+(dirty ? " · 未保存" : "");
            if(!polishSharedSave){saveState.Text=$"{scopeTag} · 已指定 {rules.Count} 项"+(dirty?" · 有未保存修改":" · 当前没有未保存修改");saveState.IsVisible=true;}
        }
        void Changed()
        {
            if(updating)return;
            ClearSharedFeedback();
            RefreshActiveOverrides();
            var wasDirty=dirty;dirty=!JToken.DeepEquals(CaptureForm(),savedForm);HeaderText();
            if(writeProfileDraft!=null) { PolishOwnsDraft=true;writeProfileDraft(BuildCurrentPayload()); }
            if(dirty!=wasDirty)message(dirty
                ? (writeProfileDraft!=null ? (polishSharedSave?"已写入当前配置草稿，使用保存条提交。":"已写入当前配置草稿；点击保存事件设置提交。") : "事件设置已修改，点击“保存事件设置”后对后续事件生效。")
                : "当前事件设置没有未保存的修改。");
            PreferencesChanged?.Invoke();
        }
        async Task Search()
        {
            var revision=++searchRevision;
            var requestedQuery=query.Text?.Trim()??"";
            if(requestedQuery.Length==0) {
                searching=false;searchRows=Array.Empty<EventRow>();searchedQuery="";searchError=null;
                RefreshActiveOverrides();return;
            }
            searchedQuery=requestedQuery;searching=true;searchError=null;searchRows=Array.Empty<EventRow>();
            RefreshActiveOverrides();
            try {
                var response=await bridge.Request(new JObject {["action"]="search_events",["query"]=requestedQuery,["limit"]=40,
                    ["keys"]=configured.IsChecked==true ? new JArray(rules.Properties().Select(p=>p.Name)) : null});
                if(revision!=searchRevision)return;
                searchRows=((JArray?)response["events"] ?? new()).OfType<JObject>().Where(row=>!string.IsNullOrEmpty((string?)row["key"])).Select(row=>{
                    knownEvents[(string)row["key"]!]=(JObject)row.DeepClone();
                    return new EventRow(row);
                }).ToArray();
                foundCount=(int?)response["total"]??0;
            } catch(Exception error){if(revision==searchRevision)searchError=error.Message;}
            finally {if(revision==searchRevision){searching=false;RefreshActiveOverrides();}}
        }
        search.Click+=async(_,_)=>await Search();
        query.KeyDown+=async(_,e)=>{if(e.Key==Key.Enter){e.Handled=true;await Search();}};
        query.TextChanged+=(_,_)=>{
            // Avalonia may dispatch TextChanged after the search button has
            // already read the very same text. Do not invalidate that search.
            if(string.Equals(query.Text?.Trim()??"",searchedQuery,StringComparison.Ordinal))return;
            ++searchRevision;searching=false;searchRows=Array.Empty<EventRow>();searchedQuery="";searchError=null;
            RefreshActiveOverrides();
        };
        configured.IsCheckedChanged+=async(_,_)=>await Search();
        var resolvingConflict=false;
        targets.SkillAdded+=(raw,display)=>{
            if(updating||resolvingConflict)return;
            resolvingConflict=true;
            try {
                if(ignored.RemoveMatching(raw,out _)) {
                    priorityConflictText.Text=$"「{display}」已在「不学习的技能」中，已自动从「不学习的技能」移除并加入「优先学习」。";
                    priorityConflictBanner.IsVisible=true;
                } else {
                    priorityConflictBanner.IsVisible=false;
                }
                ignoredConflictBanner.IsVisible=false;
                RefreshSkillCounts();
            } finally { resolvingConflict=false; }
        };
        ignored.SkillAdded+=(raw,display)=>{
            if(updating||resolvingConflict)return;
            resolvingConflict=true;
            try {
                if(targets.RemoveMatching(raw,out _)) {
                    ignoredConflictText.Text=$"「{display}」已在「优先学习」中，已自动从「优先学习」移除并加入「不学习的技能」。";
                    ignoredConflictBanner.IsVisible=true;
                } else {
                    ignoredConflictBanner.IsVisible=false;
                }
                priorityConflictBanner.IsVisible=false;
                RefreshSkillCounts();
            } finally { resolvingConflict=false; }
        };
        targets.Changed+=()=>{RefreshSkillCounts();Changed();};
        ignored.Changed+=()=>{RefreshSkillCounts();Changed();};
        conserve.IsCheckedChanged+=(_,_)=>Changed();
        preserve.IsCheckedChanged+=(_,_)=>{breakChainCombo.IsEnabled=preserve.IsChecked==true;Changed();};
        breakChainCombo.SelectionChanged+=(_,_)=>{if(!updating){customBreakChainValue=null;Changed();}};
        void RefreshMeiThreshold() {
            meiThreshold.IsEnabled=meiThresholdRow.IsEnabled=meiSupported&&meiGamble.IsChecked==true;
        }
        meiGamble.IsCheckedChanged+=(_,_)=>{RefreshMeiThreshold();Changed();};meiThreshold.ValueChanged+=(_,_)=>Changed();
        clear.Click+=(_,_)=>{rules.RemoveAll();Changed();message("事件指定已清空，点击保存生效。");};
        void ApplySkillPreset(string mode,string presetTitle,string[] presetTargets,string[] presetIgnored)
        {
            if(mode=="replace") {
                targets.SetValues(new JArray(presetTargets));
                ignored.SetValues(new JArray(presetIgnored));
                conserve.IsChecked=true;
                preserve.IsChecked=true;
                ClearConflictNotices();
                RefreshSkillCounts();
                Changed();
                message($"已用预设「{presetTitle}」替换当前技能列表；点击保存生效，事件指定仍然优先。");
            } else if(mode=="append") {
                var movedFromIgnored=new List<string>();
                var movedFromTargets=new List<string>();
                foreach(var t in presetTargets) {
                    if(ignored.RemoveMatching(t,out var removedName))
                        movedFromIgnored.Add(removedName ?? targets.FormatDisplay(t));
                    targets.AppendValue(t);
                }
                foreach(var ig in presetIgnored) {
                    if(targets.RemoveMatching(ig,out var removedName))
                        movedFromTargets.Add(removedName ?? ignored.FormatDisplay(ig));
                    ignored.AppendValue(ig);
                }
                conserve.IsChecked=true;
                preserve.IsChecked=true;
                ClearConflictNotices();
                if(movedFromIgnored.Count>0) {
                    priorityConflictText.Text=$"追加预设时已将 {string.Join("、",movedFromIgnored.Distinct())} 从「不学习的技能」移至「优先学习」。";
                    priorityConflictBanner.IsVisible=true;
                }
                if(movedFromTargets.Count>0) {
                    ignoredConflictText.Text=$"追加预设时已将 {string.Join("、",movedFromTargets.Distinct())} 从「优先学习」移至「不学习的技能」。";
                    ignoredConflictBanner.IsVisible=true;
                }
                RefreshSkillCounts();
                Changed();
                message($"已将预设「{presetTitle}」追加到当前列表末尾；点击保存生效。");
            }
        }
        async Task ApplySkillPresetWithConfirmAsync(string presetTitle,string summary,string[] presetTargets,string[] presetIgnored)
        {
            var owner=TopLevel.GetTopLevel(preset) as Window;
            if(owner==null) {
                ApplySkillPreset("replace",presetTitle,presetTargets,presetIgnored);
                return;
            }
            var dialog=new Window {
                Name="SkillPresetConfirmDialog",
                Title=$"套用预设 · {presetTitle}",
                Width=460,
                SizeToContent=SizeToContent.Height,
                MinHeight=180,
                CanResize=false,
                WindowStartupLocation=WindowStartupLocation.CenterOwner
            };
            PacerPolishTheme.Install(dialog);
            PacerPolishTheme.Bind(dialog,TemplatedControl.BackgroundProperty,PacerPolishTheme.Bg);
            PacerPolishTheme.Bind(dialog,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
            var title=PacerPolishTheme.TextBlock($"套用预设「{presetTitle}」",18);title.FontWeight=FontWeight.SemiBold;
            var info=PacerPolishTheme.TextBlock(summary,13.5,PacerPolishTheme.Sub);info.TextWrapping=TextWrapping.Wrap;
            var question=PacerPolishTheme.TextBlock("请选择要如何更新当前的技能列表：",14);
            var replaceBtn=new Button {Name="PresetConfirmReplace",Content="替换当前列表",IsDefault=true};PacerPolishTheme.Primary(replaceBtn);
            var appendBtn=new Button {Name="PresetConfirmAppend",Content="追加到末尾"};PacerPolishTheme.Secondary(appendBtn);
            var cancelBtn=new Button {Name="PresetConfirmCancel",Content="取消",IsCancel=true};PacerPolishTheme.Secondary(cancelBtn);
            replaceBtn.Click+=(_,_)=>dialog.Close("replace");
            appendBtn.Click+=(_,_)=>dialog.Close("append");
            cancelBtn.Click+=(_,_)=>dialog.Close("cancel");
            dialog.Content=new StackPanel {
                Margin=new Thickness(20),
                Spacing=12,
                Children={
                    title,
                    info,
                    question,
                    new StackPanel {
                        Orientation=Orientation.Horizontal,
                        HorizontalAlignment=HorizontalAlignment.Right,
                        Spacing=8,
                        Children={cancelBtn,appendBtn,replaceBtn}
                    }
                }
            };
            var answer=await dialog.ShowDialog<string?>(owner);
            if(answer is "replace" or "append")
                ApplySkillPreset(answer,presetTitle,presetTargets,presetIgnored);
        }
        var milePresetItem=new MenuItem {Name="PresetMenuItem_MileLoh",Header="英里 LOH 取向"};
        milePresetItem.Click+=async(_,_)=>await ApplySkillPresetWithConfirmAsync(
            "英里 LOH 取向",
            "将套用：优先学习「斗志高昂」；不学习的技能「777」「准备突围」；并开启「事件里优先节约额外体力」与「优先保留目标技能路线」。",
            new[]{"斗志高昂"},
            new[]{"777","准备突围"});
        preset.Flyout=new MenuFlyout {Items={milePresetItem}};
        async Task SaveEventPreferencesAsync() {
            if(polishSaving)return;
            ClearSharedFeedback();
            polishSaving=true;PolishOwnsDraft=false;save.IsEnabled=false;body.IsEnabled=automaticBody.IsEnabled=buttons.IsEnabled=false;
            PreferencesChanged?.Invoke();
            try {
                var preferences=BuildCurrentPayload();
                var response=await bridge.Request(new JObject {["action"]="validate_event_preferences",["preferences"]=preferences});
                preferences=(JObject)response["preferences"]!;
                PersistPortableFallback(preferences);
                saved=(JObject)preferences.DeepClone();
                updating=true;
                LoadBreakChain(saved);
                breakChainCombo.IsEnabled=preserve.IsChecked==true;
                LoadWithList(saved);
                RefreshWithList();
                inlineAcupuncture=AcupuncturePolicyWindow.PolicyFromPreferences(saved);
                needleCombo.SelectedIndex=NeedleComboIndex(inlineAcupuncture);
                RefreshNeedleTip();
                targets.SetValues(preferences["target_skills"]);ignored.SetValues(preferences["ignored_skills"]);
                ClearConflictNotices();RefreshSkillCounts();
                savedForm=CaptureForm();updating=false;dirty=false;HeaderText();RefreshActiveOverrides();
                if(writeProfileDraft!=null)writeProfileDraft(preferences);
                if(saveProfileCallback!=null)await saveProfileCallback();
                var activeTargets=targets.DisplayText.Replace("\n","、");
                message($"事件设置已保存：{rules.Count} 项指定；目标技能：{(activeTargets.Length==0 ? "未指定" : activeTargets)}。对后续事件生效。");if(collapseAfterSave)IsExpanded=false;
                PreferencesChanged?.Invoke();
            } catch(Exception error){ShowSaveError(error.Message);}
            finally {updating=false;polishSaving=false;body.IsEnabled=automaticBody.IsEnabled=buttons.IsEnabled=true;save.IsEnabled=true;PreferencesChanged?.Invoke();}
        }
        polishSaveAction=SaveEventPreferencesAsync;
        save.Click+=async(_,_)=>await SaveEventPreferencesAsync();
        reloadBoundAction=()=> {
            PolishOwnsDraft=false;
            ClearSharedFeedback();
            var fromProfile=readProfilePrefs?.Invoke();
            var source=fromProfile is { Count: > 0 } ? (JObject)fromProfile.DeepClone() : (ReadPortablePreferences() ?? new JObject());
            updating=true;
            try {
                saved=(JObject)source.DeepClone();
                rules.RemoveAll();
                if(source["manual_choices"] is JObject mc)
                    foreach(var p in mc.Properties()) rules[p.Name]=p.Value.DeepClone();
                conserve.IsChecked=(bool?)source["conserve_energy"] ?? true;
                preserve.IsChecked=(bool?)source["prioritize_target_routes"] ?? true;
                LoadBreakChain(source);
                breakChainCombo.IsEnabled=preserve.IsChecked==true;
                var mp=source["mei_unlock_policy"] as JObject;
                meiGamble.IsChecked=(string?)mp?["mode"]=="gamble_when_low";
                meiThreshold.Value=(decimal?)mp?["below_vitality_percent"] ?? 50;
                RefreshMeiThreshold();
                LoadWithList(source);
                RefreshWithList();
                inlineAcupuncture=AcupuncturePolicyWindow.PolicyFromPreferences(source);
                needleCombo.SelectedIndex=NeedleComboIndex(inlineAcupuncture);
                RefreshNeedleTip();
                targets.SetValues(source["target_skills"]);
                ignored.SetValues(source["ignored_skills"]);
                ClearConflictNotices();RefreshSkillCounts();
                savedForm=CaptureForm();
                dirty=false;
                RefreshActiveOverrides();
                HeaderText();
            } finally { updating=false; }
            PreferencesChanged?.Invoke();
        };
        RefreshWithList();
        RefreshActiveOverrides();
        HeaderText();
        choicesBody.Loaded+=(_,_)=>{
            if(rules.Properties().Any(p=>!knownEvents.ContainsKey(p.Name)&&!unresolvableKeys.Contains(p.Name)))
                RefreshActiveOverrides();
        };
        setMeiContextAction=(supported,reason)=>{
            meiSupported=supported;
            meiGamble.IsEnabled=supported;
            RefreshMeiThreshold();
            meiScopeNote.Text=reason ?? "";
            meiScopeNote.IsVisible=!string.IsNullOrWhiteSpace(reason);
        };
    }

    public void SetMeiGambleContext(bool supported,string? reason=null) => setMeiContextAction?.Invoke(supported,reason);

    public void PersistPortableFallback(JObject? preferences)
    {
        if(preferences==null)return;
        try {
            var configPath=Path.Combine(PacerRoot,"portable_config.json");
            var config=File.Exists(configPath) ? JObject.Parse(File.ReadAllText(configPath)) : new JObject();
            config["event_preferences"]=preferences.DeepClone();
            var temporary=configPath+".events.tmp";
            File.WriteAllText(temporary,config.ToString());
            File.Move(temporary,configPath,true);
        } catch { }
    }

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
