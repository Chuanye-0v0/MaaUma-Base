using System.IO;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.LogicalTree;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Edit the same option fields accepted by the existing career/cut owners, retaining all others.</summary>
public sealed partial class UmaWorkflowRunConfigurationEditor : StackPanel
{
    private readonly JObject document;
    private readonly JObject originalDocument;
    // Presentation-only comparison snapshot. Never used by the draft writer.
    private readonly JObject visualBaseline;
    private readonly Action<JObject> changed;
    private readonly Func<JObject,Task<JObject>>? bridge;
    private readonly string? section;
    private readonly JObject? newPolicyDefaults;
    private readonly string? boundStepId;
    private readonly Action? onOpenPurityDrawer;
    private readonly Action? onPurifyCurrent;
    private readonly Func<IReadOnlyList<PurityReport>>? readPurity;
    private readonly Control? extraCycleControl;
    private readonly bool postCutContinueCareer;
    private UmaKnowledgeToolsClient? toolboxClient;
    private long toolboxEditEpoch;
    private bool building;
    private Action<JObject?>? applyScreeningTrainingFailure;
    private UmaTraineeChoice[] characters=Array.Empty<UmaTraineeChoice>();
    private UmaSupportChoice[] supports=Array.Empty<UmaSupportChoice>();
    private readonly List<UmaAttributeGoalEditor> attributeEditors=new();
    private readonly List<UmaSupportDeckInputEditor> supportDeckEditors=new();
    private readonly List<Func<bool>> handoffCommits=new();
    private readonly List<Func<IEnumerable<string>>> polishPendingReaders=new();
    private readonly List<Action> clearSupportPending=new();
    private readonly List<Action> refreshSummaries=new();
    private readonly List<string[]> readScaffolds=new();
    public event Action? PendingChanged;
    public event Action? SkillLearningRequested;
    public event Action? RaceScheduleRequested;
    public event Action? DeckEventsRequested;
    internal event Action? AdvancedWeightsRequested;
    public event Action<string,string?,string>? RevisionSwitchedWithOverrides;
    public event Action<string>? RevisionSwitchPurified;
    public event Action<bool>? CutPostActionChanged;
    public bool TryCommitPending(){foreach(var editor in attributeEditors)if(!editor.TryCommitPending())return false;foreach(var editor in supportDeckEditors)if(!editor.TryCommitPending())return false;foreach(var clear in clearSupportPending)clear();foreach(var commit in handoffCommits)if(!commit())return false;return true;}
    // Only reads pending text/flags. The shared save bar can describe an edit
    // before focus is lost, without invoking any draft commit or save handler.
    public IReadOnlyList<string> ReadPolishPendingFields()=>attributeEditors.SelectMany(editor=>editor.ReadPolishPendingFields())
        .Concat(polishPendingReaders.SelectMany(read=>read())).Distinct(StringComparer.Ordinal).ToArray();

    public UmaWorkflowRunConfigurationEditor(JObject value,Action<JObject> onChanged,Func<JObject,Task<JObject>>? bridge=null,string? section=null,string? stepId=null,JObject? newPolicyDefaults=null,UmaKnowledgeToolsClient? toolboxClient=null,Action? onOpenPurityDrawer=null,Action? onPurifyCurrent=null,Func<IReadOnlyList<PurityReport>>? readPurity=null,Control? extraCycleControl=null,bool postCutContinueCareer=false,JObject? visualBaseline=null)
    {
        Name="WorkflowRunConfigurationEditor";Spacing=12;document=(JObject)value.DeepClone();originalDocument=(JObject)value.DeepClone();changed=onChanged;this.bridge=bridge;this.section=section;this.newPolicyDefaults=newPolicyDefaults==null?null:(JObject)newPolicyDefaults.DeepClone();boundStepId=stepId;this.toolboxClient=toolboxClient;
        this.onOpenPurityDrawer=onOpenPurityDrawer;this.onPurifyCurrent=onPurifyCurrent;this.readPurity=readPurity;this.extraCycleControl=extraCycleControl;this.postCutContinueCareer=postCutContinueCareer;
        this.visualBaseline=(JObject)(visualBaseline??value).DeepClone();
        PendingChanged+=()=>{toolboxEditEpoch++;RefreshDirtyIndicators();};
        // A rebuilt configuration owns a new editor. A response for the removed
        // editor must not be replayed into the same named configuration later.
        DetachedFromVisualTree+=(_,_)=>toolboxEditEpoch++;
        if(section is null or "ordinary" or "deck" or "equipment")
        {
            try {
                (characters,supports)=LoadRoster(AppContext.BaseDirectory,(string?)document["scenario_id"]=="uaf");
            }
            catch(Exception failure){
                LoggerHelper.Warning($"Could not load career choices: {failure.Message}");
            }
        }
        BuildEditors();
    }
    // Only cache immutable catalog projections. Inventory, presets, draft
    // values, user settings and controls are never shared across scenarios.
    private static readonly Dictionary<bool,(string Root,long Stamp,UmaTraineeChoice[] Trainees,UmaSupportChoice[] Supports)> LastRoster=new();
    private static (UmaTraineeChoice[],UmaSupportChoice[]) LoadRoster(string root,bool uaf)
    {
        var repo=File.Exists(Path.Combine(root,"local_backend.json"))?
            (string?)MaaUmaPortableCatalogConfig.Config(root)["repo"]:null;
        var backend=repo??Path.Combine(root,"backend");
        var stamp=new HashCode();
        stamp.Add(backend);
        void Include(string path){
            var info=new FileInfo(path);
            stamp.Add(info.Exists?info.LastWriteTimeUtc.Ticks:0);
            stamp.Add(info.Exists?info.Length:-1L);
        }
        Include(Path.Combine(root,"interface.json"));
        Include(Path.Combine(backend,"core","autonomous_training","plant_roster.json"));
        Include(Path.Combine(backend,"runs","support-card-library","catalog.json"));
        if(uaf)foreach(var dir in new[]{"pacer/backend","backend"})
            foreach(var file in new[]{"roster.json","supports.json"})
                Include(Path.Combine(root,dir,"data","cn_uaf_end",file));
        var revision=stamp.ToHashCode();
        lock(LastRoster){
            if(LastRoster.TryGetValue(uaf,out var cached)&&cached.Root==root&&cached.Stamp==revision)
                return (cached.Trainees,cached.Supports);
            var trainees=(uaf?UmaTraineePicker.LoadUafPreview(root):UmaTraineePicker.Load(root)).ToArray();
            var cards=(uaf?UmaSupportPicker.LoadUafPreview(root):UmaSupportPicker.Load(root)).ToArray();
            LastRoster[uaf]=(root,revision,trainees,cards);
            return (trainees,cards);
        }
    }

    private void BuildEditors()
    {
        building=true;
        try {
            Children.Clear();attributeEditors.Clear();supportDeckEditors.Clear();handoffCommits.Clear();polishPendingReaders.Clear();clearSupportPending.Clear();refreshSummaries.Clear();refreshDirtyIndicators.Clear();dirtyFieldDots.Clear();applyScreeningTrainingFailure=null;
            var nodes=(document.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>()
                .Where(n=>(string?)n["kind"] is "career" or "cut")
                .Where(n=>boundStepId==null||(string?)n["id"]==boundStepId)
                .GroupBy(n=>((string?)n["policy"]??"default")+"/"+(string?)n["kind"]).Select(g=>g.First()).ToArray();
            var compactCustomRaces=section=="custom_races";
            if(compactCustomRaces)Spacing=4;
            if(section is "ai" or "continuation")
                Children.Add(new TextBlock {Text=section switch {"ai"=>"当前配置 · AI 决策","continuation"=>"当前配置 · 续养条件",_=>"普通设置"},FontSize=20});
            // The shared configuration page owns the single save/effect hint.
            var singleCustomRacesNode=compactCustomRaces&&nodes.Length==1;
            var attachedExtraCycle=false;
            foreach(var node in nodes)
            {
                BuildOptions(node,singleCustomRacesNode,useExtraCycle:!attachedExtraCycle);
                attachedExtraCycle=true;
            }
        }
        finally { building=false; }
        RefreshDirtyIndicators();
    }
    private Control TpRefillControls(JObject options,string prefix)
    {
        var initial=options["tp_refill"] as JObject;
        var stored=CareerRunSettings.RefillSettings(options);
        var panel=new StackPanel { Name=prefix+"TpRefill",Spacing=10 };
        panel.Children.Add(Heading("开局 TP 补给"));
        panel.Children.Add(Note("只在开局缺 TP 时使用。先用 30 TP 药，再按授权使用萝卜。上限按整轮累计，继续本轮不会重置。"));
        var hint=Note("");
        void Update()
        {
            if(building)return;
            if(initial==null && JToken.DeepEquals(stored,CareerRunSettings.RefillSettings(new JObject())))
                options.Remove("tp_refill");
            else options["tp_refill"]=stored.DeepClone();
            hint.Text=CareerRunSettings.RefillSummary(options);
            Emit();
        }
        void Add(string key,string label,string unit,int maximum)
        {
            var enabled=new CheckBox {Name=prefix+key+"_enabled",Content=label,IsChecked=(bool)stored[key+"_enabled"]!};
            var cap=new NumericUpDown {Name=prefix+"max_"+key,Minimum=0,Maximum=maximum,Increment=1,
                FormatString="0",Width=106,Value=(int)stored["max_"+key]!,IsEnabled=enabled.IsChecked==true};
            enabled.IsCheckedChanged+=(_,_)=>{
                cap.IsEnabled=enabled.IsChecked==true;
                stored[key+"_enabled"]=cap.IsEnabled;
                Update();
            };
            cap.ValueChanged+=(_,_)=>{
                var value=cap.Value??0;
                stored["max_"+key]=value==decimal.Truncate(value)?(int)value:0;
                Update();
            };
            var row=new Grid {ColumnDefinitions=new("*,Auto,Auto,Auto"),ColumnSpacing=10};
            row.Children.Add(enabled);
            var title=Note("本轮最多");title.VerticalAlignment=VerticalAlignment.Center;
            var suffix=Note(unit);suffix.VerticalAlignment=VerticalAlignment.Center;
            Grid.SetColumn(title,1);Grid.SetColumn(cap,2);Grid.SetColumn(suffix,3);
            row.Children.Add(title);row.Children.Add(cap);row.Children.Add(suffix);
            panel.Children.Add(row);
        }
        Add("tp_items","自动使用 TP 药","瓶",1000);
        Add("carrots","允许消耗萝卜补体","个",9999);
        hint.Text=CareerRunSettings.RefillSummary(options);
        panel.Children.Add(hint);
        return PacerPolishTheme.Card(panel,14);
    }

    private void Emit(){if(building)return;toolboxEditEpoch++;foreach(var editor in attributeEditors)editor.RefreshContext();foreach(var refresh in refreshSummaries)refresh();RefreshDirtyIndicators();var value=(JObject)document.DeepClone();RestoreReadScaffolds(value);changed(value);}
    private void RestoreReadScaffolds(JObject value)
    {
        foreach(var path in readScaffolds.AsEnumerable().Reverse()) {
            JObject? parent=value;JObject? prior=originalDocument;
            foreach(var key in path.Take(path.Length-1)){parent=parent?[key] as JObject;prior=prior?[key] as JObject;}
            var last=path[^1];if(parent?[last] is not JObject empty||empty.Count!=0)continue;
            if(prior?.Property(last)!=null)parent[last]=prior[last]!.DeepClone();else parent.Remove(last);
        }
    }
    private JObject ReadObject(JObject root,string key)
    {
        if(root[key] is JObject found)return found;
        var parts=new Stack<string>();parts.Push(key);JToken? current=root;
        while(current!=document&&current?.Parent is JProperty property){parts.Push(property.Name);current=property.Parent;}
        if(current==document)readScaffolds.Add(parts.ToArray());
        return Object(root,key);
    }
    private static JObject Object(JObject root,string key)
    {if(root[key] is not JObject)root[key]=new JObject();return (JObject)root[key]!;}
    private void BuildOptions(JObject node,bool singleCustomRacesNode=false,bool useExtraCycle=true)
    {
        var kind=(string)node["kind"]!;var id=(string?)node["policy"]??"default";
        var hasAceCycle=node["ace_cycle"] is JObject;
        var policies=ReadObject(document,"policies");var policy=ReadObject(policies,id);
        var options=ReadObject(policy,kind=="cut"?"cut_options":"career_options");
        var settings=kind=="cut"?ReadObject(options,"cut"):ReadObject(options,"setup");
        var body=new StackPanel{Spacing=12};
        var prefix="WorkflowConfig_"+id+"_"+kind+"_";
        var docNodes=(document.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>().ToArray();
        var downstreamCareer=docNodes.FirstOrDefault(n=>(string?)n["kind"]=="career");
        var hasCutStep=docNodes.Any(n=>(string?)n["kind"] is "cut" or "restart");
        var requiresConcreteCharacter=kind=="cut"||node["ss_sieve"] is JObject||hasAceCycle||((int?)document.Obj("career_batch").Val("max_careers")??1)>1;
        if(section is "deck")
        {
            var (toolboxButtons,toolboxMessage)=ToolboxActions(options,kind,id,(string?)node["id"]??"",prefix);
            BuildVisualDeck(options,settings,kind,prefix,requiresConcreteCharacter,
                kind=="career"&&hasCutStep,toolboxButtons,toolboxMessage);
            return;
        }
        if(section is "strategy_targets")
        {
            if((string?)document["scenario_id"]=="uaf")
            {
                var parent=(string?)document["purpose_id"]=="parent_career";
                var choices=UafRunOptions.PlanStrategies(parent,options);
                var currentId=UafRunOptions.StrategyId(parent,options);
                var strategyCombo=new ComboBox{
                    Name=prefix+"UafStrategyCombo",
                    ItemsSource=choices.Select(c=>c.Label).ToArray(),
                    SelectedIndex=Math.Max(0,Array.FindIndex(choices,c=>c.Id==currentId)),
                    HorizontalAlignment=HorizontalAlignment.Stretch,
                    MinHeight=34
                };
                var strategyNote=Note(parent ? "" : "常规育成   ·   "+currentId+"   ·   随方案类型切换");
                strategyNote.IsVisible=!parent;
                var updateNote=Note(UafRunOptions.StrategyUpdateHint(parent,currentId));
                updateNote.Name=prefix+"UafNewStrategyNote";
                updateNote.IsVisible=!string.IsNullOrEmpty(updateNote.Text);
                strategyCombo.SelectionChanged+=(_,_)=>{
                    if(strategyCombo.SelectedIndex<0||strategyCombo.SelectedIndex>=choices.Length)return;
                    var picked=choices[strategyCombo.SelectedIndex];
                    updateNote.Text=UafRunOptions.StrategyUpdateHint(parent,picked.Id);
                    updateNote.IsVisible=!string.IsNullOrEmpty(updateNote.Text);
                    options["uaf_strategy_id"]=picked.Id;
                    strategyNote.IsVisible=true;
                    strategyNote.Text=(parent?"":"常规育成   ·   "+picked.Id+"   ·   ")+"保存后下次开局生效";
                    Emit();
                };
                var goalsBody=new StackPanel{Spacing=10,Children={AttributeGoals(options,settings,kind,prefix,compactCards:true)}};
                if(!parent && kind=="career")
                {
                    var ptWeightVal=0.0;
                    if(options["pt_weight"]?.Type is JTokenType.Float or JTokenType.Integer)
                        ptWeightVal=Math.Clamp((double)options["pt_weight"]!,0.0,2.0);
                    string PtTierLabel(double w)=>w switch{
                        <=0.0=>"原版默认",
                        <=0.6=>"轻度",
                        <=1.2=>"标准推荐",
                        <=1.7=>"强偏",
                        _=>"极致",
                    };
                    var ptSlider=new Slider{
                        Name=prefix+"UafPtWeight",
                        Minimum=0.0,Maximum=2.0,TickFrequency=0.1,
                        IsSnapToTickEnabled=true,
                        Value=Math.Round(ptWeightVal,1),
                        HorizontalAlignment=HorizontalAlignment.Stretch
                    };
                    var ptValueLabel=PacerPolishTheme.TextBlock($"{ptSlider.Value:0.0} · {PtTierLabel(ptSlider.Value)}",PacerPolishTheme.HintSize,PacerPolishTheme.Sub);
                    ptValueLabel.Name=prefix+"UafPtWeightLabel";
                    ptValueLabel.VerticalAlignment=VerticalAlignment.Center;
                    ptSlider.PropertyChanged+=(_,change)=>{
                        if(change.Property!=Avalonia.Controls.Primitives.RangeBase.ValueProperty)return;
                        var v=Math.Round(Math.Clamp(ptSlider.Value,0.0,2.0),1);
                        ptValueLabel.Text=$"{v:0.0} · {PtTierLabel(v)}";
                        if(v<=0.0)options.Remove("pt_weight");
                        else options["pt_weight"]=v;
                        Emit();
                    };
                    var ptHeader=new Grid{ColumnDefinitions=new("Auto,*"),ColumnSpacing=10};
                    ptHeader.Children.Add(new TextBlock{Text="Pt 优先度",FontSize=13,FontWeight=FontWeight.SemiBold,VerticalAlignment=VerticalAlignment.Center});
                    Grid.SetColumn(ptValueLabel,1);ptHeader.Children.Add(ptValueLabel);

                    var ptTargetBox=new TextBox{
                        Name=prefix+"UafPtTarget",
                        Watermark="留空按优先度，填如 3650/3800 达标后自动收手",
                        Text=options["pt_target"]?.Type==JTokenType.Integer && (int)options["pt_target"]!>=1000 ? ((int)options["pt_target"]!).ToString() : "",
                        Height=34,MinHeight=0,
                        HorizontalAlignment=HorizontalAlignment.Stretch,
                        VerticalContentAlignment=VerticalAlignment.Center
                    };
                    var ptTargetErr=Note("");
                    ptTargetErr.IsVisible=false;
                    PacerPolishTheme.Bind(ptTargetErr,TextBlock.ForegroundProperty,PacerPolishTheme.Bad);
                    ptTargetBox.PropertyChanged+=(_,change)=>{
                        if(change.Property!=TextBox.TextProperty)return;
                        var raw=(ptTargetBox.Text??"").Trim();
                        if(raw.Length==0||raw=="0")
                        {
                            ptTargetErr.IsVisible=false;
                            ptTargetBox.ClearValue(Border.BorderBrushProperty);
                            options.Remove("pt_target");
                            Emit();
                            return;
                        }
                        if(int.TryParse(raw,out var t)&&t>=1000&&t<=6000)
                        {
                            ptTargetErr.IsVisible=false;
                            ptTargetBox.ClearValue(Border.BorderBrushProperty);
                            options["pt_target"]=t;
                            Emit();
                        }
                        else
                        {
                            ptTargetErr.Text="目标 Pt 请留空，或填写 1000—6000 的整数。";
                            ptTargetErr.IsVisible=true;
                            ptTargetBox.BorderBrush=Brushes.IndianRed;
                        }
                    };
                    var ptTargetRow=new Grid{ColumnDefinitions=new("Auto,*"),ColumnSpacing=10};
                    ptTargetRow.Children.Add(new TextBlock{Text="目标 Pt",FontSize=13,FontWeight=FontWeight.SemiBold,VerticalAlignment=VerticalAlignment.Center});
                    Grid.SetColumn(ptTargetBox,1);ptTargetRow.Children.Add(ptTargetBox);

                    var extraRaceBox=new CheckBox{
                        Name=prefix+"UafExtraRaces",
                        Content="烂回合自主加赛刷 Pt",
                        IsChecked=options["extra_races"]?.Type==JTokenType.Boolean && (bool)options["extra_races"]!
                    };
                    extraRaceBox.IsCheckedChanged+=(_,_)=>{
                        if(extraRaceBox.IsChecked==true)options["extra_races"]=true;
                        else options.Remove("extra_races");
                        Emit();
                    };
                    var ptSection=new Border{
                        Name=prefix+"UafPtLayerSection",
                        BorderThickness=new Thickness(0,1,0,0),
                        Padding=new Thickness(0,10,0,0),
                        Child=new StackPanel{
                            Spacing=6,
                            Children={
                                ptHeader,
                                ptSlider,
                                ptTargetRow,
                                ptTargetErr,
                                extraRaceBox,
                                Note("无彩圈烂回合补跑 G1/G2/G3，短英可拉 1.5~2.0，中长距建议 1.0 或设目标 Pt")
                            }
                        }
                    };
                    PacerPolishTheme.Bind(ptSection,Border.BorderBrushProperty,PacerPolishTheme.Line);
                    goalsBody.Children.Add(ptSection);
                }
                Children.Add(SettingsCard(prefix+"GoalsCard",goalsBody));
                Children.Add(SettingsCard(prefix+"TargetCourseCard",TargetCourse(options,prefix)));
                Children.Add(SettingsCard(prefix+"StrategyCard",new StackPanel{Spacing=8,Children={
                    Heading("基础策略"),
                    strategyCombo,
                    updateNote,
                    strategyNote
                }}));
                if(parent && kind=="career")
                {
                    Children.Add(SettingsCard(prefix+"LastBetCard",new UafLastBet(options,prefix,value=>{
                        options[UafLastBet.Key]=value;
                        Emit();
                    })));
                    var chase=new CheckBox {
                        Name=prefix+"UafParentUeFinish",
                        Content="种马终局冲 UE",
                        IsChecked=options["uaf_parent_ue_finish"]?.Type==JTokenType.Boolean
                            && (bool)options["uaf_parent_ue_finish"]!
                    };
                    chase.IsCheckedChanged+=(_,_)=>{
                        if(chase.IsChecked==true)options["uaf_parent_ue_finish"]=true;
                        else options.Remove("uaf_parent_ue_finish");
                        Emit();
                    };
                    Children.Add(SettingsCard(prefix+"UafParentUeCard",new StackPanel{Spacing=6,Children={
                        chase,
                        Note("仅限清单补学。保留必学、优先与进化技能，预计有机会到 UE 时调整备选升级及补分技能。已达标或无法估分时沿用原方案。")
                    }}));
                }
                return;
            }
            var strategyCardBody=new StackPanel{Spacing=12};
            var stepReport=PacerPurity.EvaluateStep((string?)node["id"]??"",(string?)node["label"]??id,kind,options);
            var isPure=stepReport.IsPure&&stepReport.State!=PurityState.EquivalentPure;
            var statusBtn=new Button{
                Name=prefix+"StrategyPurityBtn",
                Content=$"{stepReport.Emoji} {(stepReport.IsPure?(stepReport.State==PurityState.EquivalentPure?"等效纯净 · 含空壳":"官方纯净"):"已自定义 "+stepReport.EffectiveCount+" 项")} · 查看明细",
                Height=30,
                Padding=new Thickness(10,0),
                FontSize=12,
                VerticalContentAlignment=VerticalAlignment.Center
            };
            PacerPolishTheme.Secondary(statusBtn);
            statusBtn.Height=36;statusBtn.Padding=new Thickness(10,5);statusBtn.FontSize=PacerPolishTheme.HintSize;
            void PaintPurity(PurityReport report)=>PacerPolishTheme.Bind(statusBtn,Button.ForegroundProperty,
                report.State==PurityState.Stale?PacerPolishTheme.Bad:report.State==PurityState.Custom?PacerPolishTheme.Sub:report.IsPure?PacerPolishTheme.Ok:PacerPolishTheme.Mute);
            PaintPurity(stepReport);
            statusBtn.Click+=(_,_)=>onOpenPurityDrawer?.Invoke();

            var purifyBtn=new Button{
                Name=prefix+"StrategyPurifyBtn",
                Content=isPure?"✓ 当前已是官方纯净策略":stepReport.State==PurityState.EquivalentPure?"✦ 清理空壳恢复纯正":(string.IsNullOrWhiteSpace(stepReport.Revision)?"✦ 恢复官方策略":$"✦ 恢复 {stepReport.Revision} 官方策略"),
                IsEnabled=!isPure,
                Height=30,
                Padding=new Thickness(12,0),
                FontSize=12,
                FontWeight=FontWeight.SemiBold,
                VerticalContentAlignment=VerticalAlignment.Center
            };
            PacerPolishTheme.Secondary(purifyBtn);
            purifyBtn.Height=36;purifyBtn.Padding=new Thickness(10,5);purifyBtn.FontSize=PacerPolishTheme.HintSize;
            purifyBtn.Click+=(_,_)=>onPurifyCurrent?.Invoke();

            refreshSummaries.Add(()=>{
                var latestReport=PacerPurity.EvaluateStep((string?)node["id"]??"",(string?)node["label"]??id,kind,options);
                var latestPure=latestReport.IsPure&&latestReport.State!=PurityState.EquivalentPure;
                statusBtn.Content=$"{latestReport.Emoji} {(latestReport.IsPure?(latestReport.State==PurityState.EquivalentPure?"等效纯净 · 含空壳":"官方纯净"):"已自定义 "+latestReport.EffectiveCount+" 项")} · 查看明细";
                PaintPurity(latestReport);
                purifyBtn.Content=latestPure?"✓ 当前已是官方纯净策略":latestReport.State==PurityState.EquivalentPure?"✦ 清理空壳恢复纯正":(string.IsNullOrWhiteSpace(latestReport.Revision)?"✦ 恢复官方策略":$"✦ 恢复 {latestReport.Revision} 官方策略");
                purifyBtn.IsEnabled=!latestPure;
            });

            var topHead=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=12};
            topHead.Children.Add(new StackPanel{Spacing=2,Children={
                Heading("基础策略"),Note("选择策略版本，查看当前步骤的自定义项。")
            }});
            var topActions=new WrapPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
            statusBtn.Margin=new Thickness(0,0,8,4);purifyBtn.Margin=new Thickness(0,0,0,4);
            var weights=new Button{Name="PacerOpenAdvancedWeights",Content="进阶权重  ›"};
            PacerPolishTheme.Secondary(weights);
            weights.Height=36;weights.Padding=new Thickness(10,5);weights.FontSize=PacerPolishTheme.HintSize;
            weights.Margin=new Thickness(8,0,0,4);
            ToolTip.SetTip(weights,"在高级工具中调整当前步骤的评分倍率和分年策略，保留本页草稿。");
            weights.Click+=(_,_)=>AdvancedWeightsRequested?.Invoke();
            topActions.Children.Add(statusBtn);topActions.Children.Add(purifyBtn);topActions.Children.Add(weights);
            Grid.SetColumn(topActions,1);topHead.Children.Add(topActions);
            bool? lastHeadNarrow=null;
            topHead.SizeChanged+=(_,_)=>{
                var w=topHead.Bounds.Width;
                if(w<=0)return;
                var narrow=PacerLayoutGuard.NextNarrow(w,805,lastHeadNarrow,24);
                if(lastHeadNarrow==narrow)return;
                lastHeadNarrow=narrow;
                topHead.ColumnDefinitions=new(narrow?"*":"*,Auto");
                topHead.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
                Grid.SetColumn(topActions,narrow?0:1);Grid.SetRow(topActions,narrow?1:0);
            };
            strategyCardBody.Children.Add(topHead);
            strategyCardBody.Children.Add(CommonGroup(prefix+"StrategyGroup","策略版本",()=>StrategySummary(options),StrategyRevision(options,kind,prefix,splitLayout:true),"选择当前培养步骤的策略",dirtyCount:DirtyOptionCount(options,"larc_policy"),exactCount:false));
            Children.Add(SettingsCard(prefix+"GoalsCard",AttributeGoals(options,settings,kind,prefix,compactCards:true)));
            if(kind=="career" && !hasCutStep)
                Children.Add(SettingsCard(prefix+"TargetCourseCard",TargetCourse(options,prefix)));
            Children.Add(SettingsCard(prefix+"StrategyCard",strategyCardBody));
            return;
        }
        if(section is "cycle")
        {
            var cycleStack=new StackPanel{Spacing=12};
            cycleStack.Children.Add(Heading("本轮安排"));
            var Uaf=(string?)document["scenario_id"]=="uaf";
            var modeGuideText = node["ss_sieve"] is JObject
                ? "当前模式「SS筛局循环（旧版）」：第1年末未达指定五人SS次数自动放弃重开。"
                : hasAceCycle
                    ? "当前模式「筛选后养」：统一支持首年SS前筛、训练失败重开、多节点杀马线与终局属性/适性验货；门槛与预算仅对本培养方案生效。"
                    : kind == "cut" && (postCutContinueCareer || downstreamCareer != null)
                        ? "当前模式「刷切 · 出切后同局养完」：确认出切后自动停机；点确认继续即沿用同一套培养方案自动养完。"
                        : kind == "cut"
                            ? "当前模式「刷切 · 出切停机保留」：按下方刷切条件与预算重开；确认出切后直接停机并保留该局。"
                            : "当前模式「自动育成」：接管已有凯旋门育成或按当前培养方案开新局并养完（支持多节点胡度/条件监控，未达标仅暂停保留）。";
            var modeGuide=Note("设置本模式的育成次数、续养条件与人工停点。");
            modeGuide.Name=prefix+"ModeGuideBanner";
            if(Uaf)modeGuide.Text="优先使用现有 TP 和自有种马。未确认结算或触发暂停时不会继续开局。";
            ToolTip.SetTip(modeGuide,Uaf?"补体按本轮预算执行。重赛按本局的闹钟设置执行。":modeGuideText+"\n恢复官方策略不会改动连开局数、停点计划与预算设置。");
            cycleStack.Children.Add(modeGuide);
            if(useExtraCycle&&extraCycleControl!=null)
            {
                if(extraCycleControl.Parent is Panel prevPanel)prevPanel.Children.Remove(extraCycleControl);
                else if(extraCycleControl.Parent is ContentControl prevContent)prevContent.Content=null;
                else if(extraCycleControl.Parent is Decorator prevDec)prevDec.Child=null;
                cycleStack.Children.Add(extraCycleControl);
            }
            if(Uaf&&kind=="career")cycleStack.Children.Add(TpRefillControls(options,prefix));
            if(node["ss_sieve"] is JObject cycleSieve)cycleStack.Children.Add(SsSieve(cycleSieve,policy,prefix));
            if(node["ace_cycle"] is JObject cycleAce)cycleStack.Children.Add(AceCycle(cycleAce,policy,prefix));
            if(kind=="cut") {
                var screenSetup=new StackPanel{Spacing=10};
                screenSetup.Children.Add(Heading("出切后行为与预算"));
                var postCutPicker=new ComboBox{
                    Name=prefix+"CutPostAction",
                    ItemsSource=new[]{"出切停机保留（保留当前这匹）","出切先停，确认后同局养完"},
                    SelectedIndex=(postCutContinueCareer||downstreamCareer!=null)?1:0,
                    HorizontalAlignment=HorizontalAlignment.Stretch
                };
                postCutPicker.SelectionChanged+=(_,_)=> {
                    if(building||postCutPicker.SelectedIndex<0)return;
                    CutPostActionChanged?.Invoke(postCutPicker.SelectedIndex==1);
                };
                screenSetup.Children.Add(SettingRow("出切后行为","确认出切后如何接续当前局",postCutPicker));
                var budgets=new StackPanel{Spacing=0};
                foreach(var item in new[]{("max_attempts","最多尝试局数"),("max_tp_items","TP药最多用几瓶"),("max_carrots","萝卜最多消耗")})
                    budgets.Children.Add(Text(settings,item.Item1,item.Item2,prefix,settingRow:true));
                screenSetup.Children.Add(budgets);
                screenSetup.Children.Add(Check(settings,"setup_confirmed","确认后续重开使用本配置的角色和配卡",prefix));
                var extra=new StackPanel{Spacing=10};
                extra.Children.Add(Check(settings,"restart_after_character_cut_miss","专属小切事件确认未获得后重开",prefix));
                extra.Children.Add(Check(settings,"restart_after_training_failure","明确训练失败后重开",prefix));
                extra.Children.Add(Text(settings,"fallback_interval_turns","每几回合补查",prefix));
                screenSetup.Children.Add(SettingsExpander(prefix+"CutAdvanced","刷切判定与重开偏好",extra,expanded:true,gutter:true));
                cycleStack.Children.Add(SettingsCard(prefix+"CutScreenRequirements",screenSetup));
            }
            if(kind=="career")cycleStack.Children.Add(ManualHandoff(options,prefix));
            else if(downstreamCareer!=null)
            {
                var careerPid=(string?)downstreamCareer["policy"]??"default";
                var careerOpts=ReadObject(ReadObject(policies,careerPid),"career_options");
                cycleStack.Children.Add(ManualHandoff(careerOpts,prefix));
            }
            else cycleStack.Children.Add(CommonGroup(prefix+"ManualHandoff","人工交接",()=>"出切即停机保留",Note("此模式为刷切保留（出切即停机），无需设置后期人工交接。")));
            // Cut-only plans have no race tab. In two-step plans this is the
            // screening step's budget, separate from the career calendar.
            if(kind=="cut")cycleStack.Children.Add(RaceRetry(options,settings,kind,prefix));
            if(Uaf && kind=="career")
            {
                var restart=new CheckBox {
                    Name=prefix+"UafRestartOnStall", Content="画面卡死时重启游戏",
                    IsChecked=UafRunOptions.RestartOnStallEnabled(options)
                };
                restart.IsCheckedChanged+=(_,_)=>{
                    if(restart.IsChecked==true)options[UafRunOptions.RestartOnStallKey]=true;
                    else options.Remove(UafRunOptions.RestartOnStallKey);
                    Emit();
                };
                cycleStack.Children.Add(new StackPanel { Spacing=4, Children={
                    WithDirtyDot(restart,BoolDirty(UafRunOptions.RestartOnStallEnabled(BaselineFor(options) as JObject),restart)),
                    Note("默认关闭。仅在局内执行非消费操作后，画面连续 30 秒完全静止，才会在原模拟器中重启游戏并尝试接回本局。每局最多一次。涉及账号、扣费或操作结果未确认时仍会暂停。")
                }});
            }
            if(kind=="cut")cycleStack.Children.Add(ContinuationSettings(settings,true,prefix,ordinary:true));
            else if(hasAceCycle)cycleStack.Children.Add(ContinuationSettings(options,true,prefix,ordinary:true,aceCycle:true));
            else if(kind=="career")cycleStack.Children.Add(ContinuationSettings(options,false,prefix,ordinary:true,aceCycle:false));
            if(kind=="career") {
                var thresholdStart=dirtyFieldDots.Count;
                var limits=new WrapPanel{Children={
                    Text(options,"failure_limit","最高训练失败率（%）",prefix,
                        description:"允许自动点击训练的最大失败率阈值；留空跟随所选策略，切换策略版本时可能自动调整",width:110,watermark:"默认（随策略）"),
                    Text(options,"max_actions","最多推进回合",prefix,
                        description:"单局防死循环的最大推进回合上限；留空使用默认 72 回合",width:110,watermark:"默认 72")
                }};
                if(Uaf){
                    limits.Children.RemoveAt(1);
                    var field=limits.GetLogicalDescendants().OfType<TextBox>().FirstOrDefault(x=>x.Name==prefix+"failure_limit");
                    var parent=(string?)document["purpose_id"]=="parent_career";
                    if(field!=null)field.Watermark="默认 "+UafRunOptions.DefaultRisk(parent,UafRunOptions.StrategyId(parent,options));
                    cycleStack.Children.Add(limits);
                }
                else cycleStack.Children.Add(CommonGroup(prefix+"RunThresholds","单局保护阈值",()=>{
                    var failure=options["failure_limit"]?.ToString();
                    var actions=options["max_actions"]?.ToString();
                    return "失败率上限 "+(string.IsNullOrWhiteSpace(failure)?"随策略":failure+"%")+
                        " · 推进上限 "+(string.IsNullOrWhiteSpace(actions)?"默认72":actions+" 回合");
                },limits,"训练失败率上限与单局最多推进回合",DirtyCountSince(thresholdStart)));
            }
            Children.Add(SettingsCard(prefix+"CycleCard",cycleStack));
            return;
        }
        if(section!=null&&section!="ordinary") {
            BuildRunEditors(body,options,settings,kind,prefix,hasAceCycle);
            if(singleCustomRacesNode||section=="mid_skills")
                Children.Add(new Border{Name=prefix+"Options",Child=body});
            else
                Children.Add(SettingsExpander(prefix+"Options",(kind=="cut"?"前期刷切配置":"自动育成配置")+" · "+id,body,true));
            return;
        }
        body.Name=prefix+"CommonSettings";
        var arrange=new StackPanel{Spacing=6,Children={Heading("本轮安排")}};
        if(node["ss_sieve"] is JObject sieve)arrange.Children.Add(SsSieve(sieve,policy,prefix));
        if(node["ace_cycle"] is JObject aceCycle)arrange.Children.Add(AceCycle(aceCycle,policy,prefix));
        arrange.Children.Add(RaceRetry(options,settings,kind,prefix));
        if(kind=="cut")arrange.Children.Add(ContinuationSettings(settings,true,prefix,ordinary:true));
        else if(hasAceCycle)arrange.Children.Add(ContinuationSettings(options,true,prefix,ordinary:true,aceCycle:true));
        else if(kind=="career")arrange.Children.Add(ContinuationSettings(options,false,prefix,ordinary:true,aceCycle:false));
        body.Children.Add(SettingsCard(prefix+"ArrangementCard",arrange));
        body.Children.Add(SettingsCard(prefix+"GoalsCard",AttributeGoals(options,settings,kind,prefix,compactCards:true)));
        var strategy=new StackPanel{Spacing=6,Children={Heading("策略与交接")}};
        strategy.Children.Add(CommonGroup(prefix+"StrategyGroup","策略版本",()=>StrategySummary(options),StrategyRevision(options,kind,prefix),"选择当前培养步骤的策略",dirtyCount:DirtyOptionCount(options,"larc_policy"),exactCount:false));
        if(kind=="career")strategy.Children.Add(ManualHandoff(options,prefix));
        else if(downstreamCareer!=null)
        {
            var careerPid=(string?)downstreamCareer["policy"]??"default";
            var careerOpts=ReadObject(ReadObject(policies,careerPid),"career_options");
            strategy.Children.Add(ManualHandoff(careerOpts,prefix));
        }
        else strategy.Children.Add(CommonGroup(prefix+"ManualHandoff","人工交接",()=>"出切即停机保留",Note("此模式为刷切保留（出切即停机），无需设置后期人工交接。")));
        strategy.Children.Add(RaceScheduleLink(options,kind,prefix));
        strategy.Children.Add(SkillLearningLink(options,kind,prefix));
        var equipmentStart=dirtyFieldDots.Count;
        var equipment=new StackPanel{Spacing=10};
        if(!(kind=="career"&&hasCutStep))
        {
            var cards=new StackPanel{Spacing=0};
            cards.Children.Add(Character(settings,kind,prefix,allowCurrent:!requiresConcreteCharacter));
            cards.Children.Add(Pick(settings,"support_deck","使用卡组",Enumerable.Range(0,11).Select(i=>i==0?"沿用当前卡组":"卡组 "+i).ToArray(),prefix));
            cards.Children.Add(Borrow(settings,prefix));equipment.Children.Add(cards);
            var requirements=new StackPanel{Spacing=0};
            requirements.Children.Add(Text(settings,"borrow_min_level","借卡最低等级",prefix,settingRow:true));
            requirements.Children.Add(Pick(settings,"borrow_min_break","借卡最低突破",new[]{"0破","1破","2破","3破","满破"},prefix));equipment.Children.Add(requirements);
            equipment.Children.Add(ParentSelection(settings,prefix));
        }
        else
        {
            equipment.Children.Add(Note("出切确认后将沿用「前期培养」同一匹马与支援卡组继续养成，请在前期培养步骤调整马娘与卡组。"));
        }
        var declaredDeck=SupportProfileEditor(options,prefix,out var equipmentDeckDirtyCount);
        equipment.Children.Add(CommonGroup(prefix+"ActualDeck","本局实际卡组",()=>declaredDeck.ApplyOwned?"按面板配卡":"沿用游戏卡组",declaredDeck,"设置新开局配卡方式和支援卡阵容",dirtyCount:equipmentDeckDirtyCount,exactCount:false));
        var (legacyToolboxButtons,legacyToolboxMsg)=ToolboxActions(options,kind,id,(string?)node["id"]??"",prefix);
        equipment.Children.Add(new StackPanel{Spacing=5,Children={legacyToolboxButtons,legacyToolboxMsg}});
        var advanced=new StackPanel{Spacing=9};
        if(kind=="career") {
            var limits=new WrapPanel();limits.Children.Add(Text(options,"failure_limit","最高训练失败率（%）",prefix));limits.Children.Add(Text(options,"max_actions","最多推进回合",prefix));advanced.Children.Add(limits);
        } else {
            var budgets=new WrapPanel();foreach(var item in new[]{("max_attempts","最多尝试局数"),("max_tp_items","TP药最多用几瓶"),("max_carrots","萝卜最多消耗")})budgets.Children.Add(Text(settings,item.Item1,item.Item2,prefix));advanced.Children.Add(budgets);
            advanced.Children.Add(Check(settings,"setup_confirmed","确认后续重开使用本配置的角色和配卡",prefix));
            var extra=new StackPanel{Spacing=10};extra.Children.Add(Check(settings,"restart_after_character_cut_miss","专属小切事件确认未获得后重开",prefix));extra.Children.Add(Check(settings,"restart_after_training_failure","明确训练失败后重开",prefix));
            extra.Children.Add(Text(settings,"fallback_interval_turns","每几回合补查",prefix));
            advanced.Children.Add(SettingsExpander(prefix+"CutAdvanced","刷切判定与重开偏好",extra,gutter:true));
        }
        equipment.Children.Add(Section(prefix+"AdvancedRunSettings","更多运行参数",advanced,gutter:true));
        var equipmentFieldsDirty=DirtyCountSince(equipmentStart);
        strategy.Children.Add(CommonGroup(prefix+"Equipment","角色与卡组",()=>EquipmentSummary(options,settings),equipment,"战马、支援卡与借卡条件",
            dirtyCount:()=>equipmentFieldsDirty()+equipmentDeckDirtyCount()));
        body.Children.Add(SettingsCard(prefix+"StrategyCard",strategy));
        Children.Add(new Border{Name=prefix+"Options",Child=body});
    }
}
