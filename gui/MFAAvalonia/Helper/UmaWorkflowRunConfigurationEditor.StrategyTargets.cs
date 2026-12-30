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

public sealed partial class UmaWorkflowRunConfigurationEditor
{
    private Control TargetCourse(JObject options, string prefix)
    {
        var original = options["arc_policy"]?.DeepClone() as JObject;
        var course = new UmaCourseTargetEditor(original, prefix);
        course.Changed += () =>
        {
            var policy = options["arc_policy"] as JObject ?? new JObject();
            if (course.Modified)
                course.Write(policy);
            else
                foreach (var key in new[] { "preset_id", "final_target" })
                {
                    if (original?[key] is JToken value) policy[key] = value.DeepClone();
                    else policy.Remove(key);
                }
            if (!policy.HasValues && original == null) options.Remove("arc_policy");
            else if (!ReferenceEquals(options["arc_policy"],policy)) options["arc_policy"] = policy;
            Emit();
        };
        return course;
    }

    private JObject? DisplayStrategyPolicy(JToken? policy)
        => policy?.Type == JTokenType.Null ? newPolicyDefaults : policy as JObject;

    private string StrategySummary(JObject options)
    {
        var policy=DisplayStrategyPolicy(options["larc_policy"]);
        return policy?["revision"]?.ToString() is string revision&&revision.Length>0?"当前版本 "+revision:"沿用原策略";
    }
    private Control RaceScheduleLink(JObject options,string kind,string prefix)
    {
        var summary=Note("");summary.Name=prefix+"RaceScheduleLinkSummary";
        void Refresh(){summary.Text=UmaCustomRaceCalendarEditor.FormatSummary(options,kind);}
        refreshSummaries.Add(Refresh);Refresh();
        var labels=new StackPanel{Spacing=3,Children={new TextBlock{Text="比赛跑法与赛程",FontSize=14,FontWeight=FontWeight.SemiBold},summary}};
        var open=new Button{Name=prefix+"OpenRaceSchedule",Content="前往「赛程与跑法」设置",Height=34,Padding=new Thickness(12,5),VerticalAlignment=VerticalAlignment.Center};
        open.Click+=(_,_)=>RaceScheduleRequested?.Invoke();
        var row=new Grid{Name=prefix+"RaceScheduleEntry",ColumnDefinitions=new("*,Auto"),ColumnSpacing=16,Margin=new Thickness(16,6)};
        row.Children.Add(labels);Grid.SetColumn(open,1);row.Children.Add(open);return row;
    }
    private static string EquipmentSummary(JObject options,JObject settings)
    {
        var name=(settings["character_name"]??settings["validation_character_name"]??settings["character_id"])?.ToString();
        if(string.IsNullOrWhiteSpace(name)||name=="current")name="沿用当前角色";
        var deck=settings["support_deck"]?.ToString();deck=string.IsNullOrEmpty(deck)||deck=="0"?"沿用当前卡组":"卡组 "+deck;
        return name+" · "+deck+(options["targets"] is JObject target?" · 速度目标 "+(target["speed"]?.ToString()??"未填"):" · 沿用原目标");
    }
    private Control SkillLearningLink(JObject options,string kind,string prefix)
    {
        var summary=Note("");summary.Name=prefix+"SkillListSummary";
        void Refresh(){
            var mid=options["mid_skill_learning"] as JObject;
            summary.Text=(bool?)mid?["enabled"]==true?$"中途学习 · {(mid["dates"] as JArray)?.Count??0} 个日期":"中途学习未启用";
            if(kind=="cut")return;
            var arc=options["arc_policy"] as JObject;
            if((bool?)options["terminal_skills"]==false){summary.Text+=" · 手动收尾";return;}
            summary.Text+=(bool?)arc?["enabled"]==true && (string?)arc["stage_policy"]?["terminal"]?["mode"]!="skip"
                ?" · 终局按清单学技":" · 终局直接收尾";
            if(FactorPlanPicker.EffectiveCareerPlan(options)?["factor_profile"]?["name"] is JValue title)summary.Text+=" · 因子 "+title;
        }
        refreshSummaries.Add(Refresh);Refresh();
        var labels=new StackPanel{Spacing=3,Children={new TextBlock{Text="技能清单",FontSize=14,FontWeight=FontWeight.SemiBold},summary}};
        var open=new Button{Name=prefix+"OpenSkillLearning",Content=kind=="cut"?"中途学技":"选择或导入清单 ›",Height=34,Padding=new Thickness(12,5),VerticalAlignment=VerticalAlignment.Center};open.Click+=(_,_)=>SkillLearningRequested?.Invoke();
        var row=new Grid{Name=prefix+"SkillListEntry",ColumnDefinitions=new("*,Auto"),ColumnSpacing=16,Margin=new Thickness(16,6)};row.Children.Add(labels);Grid.SetColumn(open,1);row.Children.Add(open);return row;
    }
    private (Control Buttons, TextBlock Message) ToolboxActions(JObject options,string kind,string policyId,string stepId,string prefix)
    {
        var buttons=new WrapPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
        var message=Note("");
        message.IsVisible=false;
        message.PropertyChanged+=(_,change)=>{if(change.Property==TextBlock.TextProperty)message.IsVisible=!string.IsNullOrEmpty(message.Text);};
        var send=new Button{Name=prefix+"ToolboxExport",Content="发送到配卡工具箱",Margin=new Thickness(0,0,8,0)};
        var take=new Button{Name=prefix+"ToolboxImport",Content="从工具箱取回"};
        foreach(var b in new[]{send,take}){
            PacerPolishTheme.Secondary(b);
            b.Height=32;
            b.MinHeight=32;
            b.FontSize=PacerPolishTheme.HintSize;
            b.Padding=new Thickness(10,4);
        }
        ToolTip.SetTip(send,"将当前步骤的「五维目标 / 本局实际卡组 / 技能名单」发送到配卡工具箱分析，不会修改当前配置。");
        ToolTip.SetTip(take,"从配卡工具箱取回已保存的草稿，将覆盖当前步骤的「五维目标」「本局实际卡组」与「技能名单」字段；仅形成草稿，需点底部保存生效。");
        string? contextId=null;JObject? captured=null;long capturedEpoch=0;
        send.Click+=async(_,_)=>{
            if(!TryCommitPending()){message.Text="请先修正当前输入；未带出旧值。";return;}send.IsEnabled=false;
            var snapshot=(JObject)options.DeepClone();var at=toolboxEditEpoch;
            try {
                toolboxClient??=new();var id=await toolboxClient.ImportAsync(UmaKnowledgeToolsContext.Run(snapshot,kind,policyId,stepId));
                if(at!=toolboxEditEpoch||!JToken.DeepEquals(snapshot,options)){message.Text="配置在等待期间已修改，请重新带入；当前输入保留。";return;}
                contextId=id;captured=snapshot;capturedEpoch=at;await toolboxClient.OpenAsync(id);message.Text="本配置已发送到配卡工具箱；未提供的等级、技能和卡位保持未知。";
            } catch(Exception error){message.Text="带入未完成："+error.Message;}finally{send.IsEnabled=true;}
        };
        take.Click+=async(_,_)=>{
            if(contextId==null||captured==null){message.Text="请先点击「发送到配卡工具箱」，在工具箱保存草稿后再取回。";return;}
            if(capturedEpoch!=toolboxEditEpoch||!JToken.DeepEquals(captured,options)){message.Text="带入后本配置已有修改；请重新发送后再取回，当前输入保留。";return;}
            take.IsEnabled=false;var requestId=contextId;
            try {
                toolboxClient??=new();var draft=await toolboxClient.DraftAsync(requestId);
                if(contextId!=requestId||capturedEpoch!=toolboxEditEpoch||!JToken.DeepEquals(captured,options)){message.Text="等待期间配置已变化，未采用旧草稿。";return;}
                if(draft==null){message.Text="工具箱尚未保存本次草稿；请先保存供面板取回。";return;}
                var catalog=EventSkillPicker.LoadCatalog(AppContext.BaseDirectory,out _);
                var next=UmaKnowledgeToolsContext.PatchRun(options,draft,catalog.Select(c=>(c.Id,c.Name,c.DbId)),out var notice);
                if(JToken.DeepEquals(next,options)){message.Text="没有需要采用的配置改动。"+notice;return;}
                options.RemoveAll();foreach(var property in next.Properties())options.Add(property.Name,property.Value.DeepClone());
                Emit();BuildEditors();
                Children.Add(Note("已取回当前步骤的目标／卡组／技能名单草稿，请检查后保存配置。"+notice));
            } catch(Exception error){message.Text="草稿未采用："+error.Message;}finally{take.IsEnabled=true;}
        };
        buttons.Children.Add(send);buttons.Children.Add(take);
        return (buttons,message);
    }
    private UmaSupportDeckInputEditor SupportProfileEditor(JObject options,string prefix,out Func<int> dirtyCount)
    {
        var pending=false;
        var editor=new UmaSupportDeckInputEditor(options["support_profile"],value=>{
            pending=false;
            options["support_profile"]=value?.DeepClone()??JValue.CreateNull();Emit();
        },UmaSupportDeckInputEditor.FromChoices(supports),prefix+"SupportProfile");
        var saved=(BaselineFor(options) as JObject)?["support_profile"] as JObject;
        var comparison=OptionDirty(options,"support_profile");
        // The deck editor commits its fields as a batch. Read its existing
        // named inputs so the group also reflects unsaved typing and reversions.
        var slots=(saved?["cards"] as JArray??new JArray()).OfType<JObject>()
            .Where(card=>card["slot"]?.Type==JTokenType.Integer)
            .GroupBy(card=>(int)card["slot"]!).ToDictionary(g=>g.Key,g=>g.First());
        var controls=Descendants(editor).Where(c=>c.Name!=null)
            .GroupBy(c=>c.Name!).ToDictionary(g=>g.Key,g=>g.First());
        var types=new[]{"","speed","stamina","power","guts","wisdom","friend","group"};
        var applyBefore=saved?["apply_owned_cards"]?.Type==JTokenType.Boolean && (bool)saved["apply_owned_cards"]!;
        var checks=new List<Func<bool>> { ()=>editor.ApplyOwned!=applyBefore };
        for(var i=0;i<6;i++){
            var card=slots.GetValueOrDefault(i);
            var key=prefix+"SupportProfileSlot"+i;
            if(controls.GetValueOrDefault(key+"Type") is ComboBox type){
                var savedType=Math.Max(0,Array.IndexOf(types,(string?)card?["type"]));
                checks.Add(()=>Math.Clamp(type.SelectedIndex,0,types.Length-1)!=savedType);
            }
            if(controls.GetValueOrDefault(key+"Card") is ComboBox picker)
                checks.Add(()=>((picker.SelectedItem as UmaSupportDeckCardChoice)?.CardId??"")!=(card?["card_id"]?.ToString()??""));
            foreach(var (suffix,field) in new[]{("Level","level"),("Breaks","limit_breaks")})
                if(controls.GetValueOrDefault(key+suffix) is TextBox text)
                    checks.Add(TextDirty(card?[field],text,integer:true).IsDirty);
        }
        var pendingVisualChange=false;
        editor.PendingChanged+=()=>{
            if(building)return;
            pending=true;
            pendingVisualChange=checks.Any(check=>check());
            PendingChanged?.Invoke();
        };
        dirtyCount=()=>comparison.IsDirty()||pending&&pendingVisualChange?1:0;
        supportDeckEditors.Add(editor);
        polishPendingReaders.Add(()=>pending?new[]{"support_profile"}:Array.Empty<string>());
        clearSupportPending.Add(()=>{pending=false;RefreshDirtyIndicators();});
        return editor;
    }
    private Control AttributeGoals(JObject options,JObject settings,string kind,string prefix,bool compactCards=false)
    {
        var baselinePolicyId=((options.Parent as JProperty)?.Parent?.Parent as JProperty)?.Name;
        var baselineTargets=baselinePolicyId==null?null:visualBaseline.Obj("policies").Obj(baselinePolicyId).Obj(kind=="cut"?"cut_options":"career_options").Obj("targets");
        var uaf=(string?)document["scenario_id"]=="uaf";
        var parent=(string?)document["purpose_id"]=="parent_career";
        var defaults=UafRunOptions.DefaultGoals(parent);
        var editor=new UmaAttributeGoalEditor(()=>options["targets"] as JObject,()=>options["larc_policy"] as JObject,(targets,weights)=> {
            var policyForWeights=weights.Count>0?PolicyForAttributeEdit(options):null;
            if(targets.Count>0) {
                var values=Object(options,"targets");
                // The workflow target contract requires all five entries. Materialize
                // the displayed defaults only on an explicit target edit.
                int Default(string key)=>uaf?(int)defaults[key]!:(key=="speed"?1550:1200);
                foreach(var key in UafRunOptions.StatKeys)
                    if(values[key]==null||values[key]!.Type==JTokenType.Null)values[key]=Default(key);
                foreach(var property in targets.Properties())
                    values[property.Name]=property.Value.Type==JTokenType.Null?Default(property.Name):property.Value.DeepClone();
            }
            if(weights.Count>0) {
                var values=Object(policyForWeights!,"attribute_weights");
                foreach(var property in weights.Properties())if(property.Value.Type==JTokenType.Null)values.Remove(property.Name);else values[property.Name]=property.Value.DeepClone();
            }
            Emit();
        },value=>{var policy=PolicyForAttributeEdit(options);if(value==null)policy.Remove("after_target_credit");else policy["after_target_credit"]=value.DeepClone();Emit();},prefix,()=>uaf?(parent?"W2-Parent 会兼顾因子门槛和这里填写的目标。":"W2 按目标缺口评估训练。留空恢复该项的策略默认值。")
            :AttributePriorityNotice(options,settings,kind),compactCards,baselineTargets??new JObject(),uaf?defaults:null);
        editor.PendingChanged+=()=>{if(!building)PendingChanged?.Invoke();};attributeEditors.Add(editor);return editor;
    }
    private JObject PolicyForAttributeEdit(JObject options)
    {
        if(options["larc_policy"] is JObject existing)return existing;
        if(options.Property("larc_policy")==null)
            throw new InvalidOperationException("当前步骤沿用原局或前一步的策略。请先在更多运行设置中明确基础策略版本，再应用属性偏好；输入已保留，目标仍可单独调整。");
        if(options["larc_policy"]!.Type!=JTokenType.Null)
            throw new InvalidOperationException("原策略格式已保留。请先在更多运行设置中明确策略版本，再应用属性偏好。");
        if(newPolicyDefaults==null)
            throw new InvalidOperationException("尚未读取后台的新建策略默认值，属性偏好未写入。请刷新面板或明确策略版本；输入已保留。");
        var value=(JObject)newPolicyDefaults.DeepClone();options["larc_policy"]=value;return value;
    }
    private static bool Enabled(JToken? value,bool fallback=false)=>value?.Type==JTokenType.Boolean?(bool)value:fallback;
    private static string? AttributePriorityNotice(JObject options,JObject settings,string kind)
    {
        var policy=options["larc_policy"] as JObject;
        if(UmaDecisionPreferences.UsesBFamilyPreferences((string?)policy?["revision"]))
            return "首年由统一估值 B 比较行动；数值、羁绊、充电和在场额外分各作用一次。高级细调、公式和分段策略已保存，供后续继承阶段及旧策略使用。";
        if(options.Property("larc_policy")==null)return "本步骤沿用原局或前一步策略；目标可单独调整。应用属性偏好前请在上方策略版本中明确选择。";
        if(policy!=null&&(policy["variant"]==null||string.Equals((string?)policy["variant"],"alpha",StringComparison.OrdinalIgnoreCase)))
            return "当前为旧 alpha 分支，基础属性偏好在该分支不生效；可在上方策略版本中主动切换。";
        var preferences=(kind=="cut"?settings:options)["decision_preferences"] as JObject;
        var workflow=preferences?["workflow"] as JObject;
        if(workflow!=null&&Enabled(workflow["enabled"])) {
            if(workflow["stages"] is not JArray&&workflow["editor_graph"] is JObject graph)try{workflow=UmaWeightGraphModel.Compile(graph);}catch(Exception){return null;}
            var overridden=(workflow["stages"] as JArray??new()).OfType<JObject>().Where(stage=>Enabled(stage["enabled"],true))
                .SelectMany(stage=>(stage["rules"] as JArray??new()).OfType<JObject>()).Any(rule=> {
                    if(!Enabled(rule["enabled"],true)||rule["effects"] is not JObject effects)return false;
                    return effects["attribute_weights"] is JObject weights&&weights.Count>0||effects["after_target_credit"] is JToken credit&&credit.Type!=JTokenType.Null;
                });
            return overridden?"已启用分段属性设置：匹配时逐项覆盖基础偏好／共用达标折扣，未覆盖项沿用基础值。":null;
        }
        return (string?)(preferences?["tuning"] as JObject)?["mode"]=="formula"?"已启用自写评分：最终选择受公式影响，本表仍保存基础属性偏好。":null;
    }
    private Control StrategyRevision(JObject options,string kind,string prefix,bool splitLayout=false)
    {
        var revisions=UmaPacerView.StrategyRevisions;
        var originalPolicy=options["larc_policy"]?.DeepClone();
        var hadOriginalPolicy=options.Property("larc_policy")!=null;
        var originalStrategy=options["strategy"]?.DeepClone();
        var saved=DisplayStrategyPolicy(originalPolicy);
        var revision=saved?["revision"]?.Type==JTokenType.String?(string?)saved["revision"]:null;
        var selected=(string?)saved?["variant"]=="baseline"?Array.IndexOf(revisions,revision):-1;
        var picker=new ComboBox{Name=prefix+"StrategyRevision",HorizontalAlignment=HorizontalAlignment.Stretch,
            HorizontalContentAlignment=HorizontalAlignment.Stretch,
            Width=320,MaxDropDownHeight=410,
            SelectionBoxItemTemplate=new FuncDataTemplate<string>((item,_)=>new TextBlock{
                Text=item, MaxLines=1,TextTrimming=TextTrimming.CharacterEllipsis,VerticalAlignment=VerticalAlignment.Center}),
            ItemTemplate=new FuncDataTemplate<string>((item,_)=>{
                // Fixed measure keeps the popup anchored as virtualized long labels scroll into view.
                var label=new TextBlock{Text=item,Width=274,TextWrapping=TextWrapping.Wrap,FontSize=14,
                    VerticalAlignment=VerticalAlignment.Center};
                ToolTip.SetTip(label,item);
                return label;
            }),
            ItemsSource=UmaPacerView.StrategyItems("沿用原设置（不修改版本）"),
            SelectedIndex=selected+1};
        var note=Note(StrategyRevisionNote(revision));note.Name=prefix+"StrategyRevisionNotice";
        var guardText=Note("");guardText.Name=prefix+"VersionSwitchGuardText";
        var purifyOnSwitch=new Button{Name=prefix+"PurifyOnSwitch",Content="✦ 一并恢复官方纯净（推荐）",FontWeight=FontWeight.SemiBold,Height=30,Padding=new Thickness(10,4),Margin=new Thickness(0,0,8,4)};
        var keepCustomOnSwitch=new Button{Name=prefix+"KeepCustomOnSwitch",Content="保留我的自定义覆盖",Height=30,Padding=new Thickness(10,4),Margin=new Thickness(0,0,0,4)};
        var guard=new Border{
            Name=prefix+"VersionSwitchGuard",
            IsVisible=false,
            BorderThickness=new Thickness(1),
            CornerRadius=new CornerRadius(6),
            Padding=new Thickness(10),
            Margin=new Thickness(0,4,0,0),
            Child=new StackPanel{Spacing=6,Children={guardText,new WrapPanel{Orientation=Orientation.Horizontal,Children={purifyOnSwitch,keepCustomOnSwitch}}}}
        };
        PacerPolishTheme.Bind(guard,Border.BackgroundProperty,PacerPolishTheme.WarnSoft);
        PacerPolishTheme.Bind(guard,Border.BorderBrushProperty,PacerPolishTheme.Warn);
        string? switchedFrom=null;
        string? switchedTo=null;
        purifyOnSwitch.Click+=(_,_)=> {
            PacerPurity.PurifyStep(options,kind,PurityLayer.DecisionPreferences|PurityLayer.L1Attribute);
            guard.IsVisible=false;
            note.Text=$"已切至 {switchedTo ?? options.Obj("larc_policy").Str("revision") ?? "所选版本"}，并清除先前步骤覆盖，恢复官方纯净；请点底部“保存”。";
            RevisionSwitchPurified?.Invoke(kind);
            Emit();
        };
        keepCustomOnSwitch.Click+=(_,_)=> {
            guard.IsVisible=false;
            var crossFamily=!PacerPurity.SameFamily(switchedFrom,switchedTo);
            note.Text=crossFamily
                ?$"已保留先前的自定义覆盖并跨代切至 {switchedTo}（纯净度徽章将标红提醒）。"
                :$"已切至 {switchedTo}，并保留当前步骤的自定义覆盖。";
        };
        var previousSelection=picker.SelectedIndex;var adjustingPicker=false;
        picker.SelectionChanged+=(_,_)=> {
            if(adjustingPicker||picker.SelectedIndex<0)return;
            if(picker.SelectedIndex==0) {
                var current=options["larc_policy"] as JObject;
                var hasPreferences=current?["attribute_weights"] is JObject currentWeights&&currentWeights.Count>0||current?.Property("after_target_credit")!=null;
                if(!hadOriginalPolicy&&hasPreferences||originalPolicy?.Type==JTokenType.Null&&hasPreferences&&newPolicyDefaults==null) {
                    adjustingPicker=true;picker.SelectedIndex=previousSelection;adjustingPicker=false;
                    note.Text=!hadOriginalPolicy?"原配置是继承策略，本步新增偏好无法随继承表达。当前显式版本和偏好已保留；先恢复本步偏好及共用折扣默认后可回到继承，也可直接选择明确旧版回退。":"尚未读取原新建策略的真实默认值，当前版本和新偏好已保留。请刷新默认值后再恢复原设置。";
                    return;
                }
                var restored=originalPolicy is JObject prior?(JObject)prior.DeepClone():originalPolicy?.Type==JTokenType.Null&&hasPreferences?(JObject)newPolicyDefaults!.DeepClone():new JObject();
                foreach(var key in new[]{"attribute_weights","after_target_credit"}) {
                    var before=(originalPolicy as JObject)?[key];var latest=current?[key];
                    if(JToken.DeepEquals(before,latest))continue;
                    if(!hadOriginalPolicy&&latest is JObject empty&&empty.Count==0)continue;
                    if(current?.Property(key)!=null)restored[key]=latest!.DeepClone();else restored.Remove(key);
                }
                if(restored.Count>0||originalPolicy is JObject)options["larc_policy"]=restored;
                else if(originalPolicy==null)options.Remove("larc_policy");else options["larc_policy"]=originalPolicy.DeepClone();
                if(originalStrategy==null)options.Remove("strategy");else options["strategy"]=originalStrategy.DeepClone();
                previousSelection=0;
                if (originalPolicy?.Type == JTokenType.Null && selected >= 0)
                {
                    adjustingPicker=true;
                    picker.SelectedIndex=previousSelection=selected+1;
                    adjustingPicker=false;
                }
                guard.IsVisible=false;
                note.Text=StrategyRevisionNote(revision);Emit();return;
            }
            var chosen=revisions[picker.SelectedIndex-1];
            var policy=options["larc_policy"] as JObject;
            var oldRev=(string?)policy?["revision"];
            policy=PacerPurity.AdoptRevision(policy==null?new JObject():(JObject)policy.DeepClone(),oldRev,chosen);
            PacerPurity.StripLegacyMeiDefault(options,kind,oldRev,chosen);
            // Choosing a registered unified revision explicitly adopts its required
            // features for future runs, while retaining targets and user weights.
            foreach(var feature in new[]{"strategy_refinement","training_balance_v2","overseas_purchase_v2","overseas_purchase_v3","strategy_v4"})policy[feature]=true;
            options["strategy"]="baseline";options["larc_policy"]=policy;
            if(options["failure_limit"]?.ToString()?.Trim() is "25" or "28") {
                var nextLimit=UmaPacerView.DefaultFailureLimitForRevision(chosen);
                options["failure_limit"]=nextLimit;
                foreach(var tb in Descendants(this).OfType<TextBox>().Where(b=>b.Name==prefix+"failure_limit"))
                    tb.Text=nextLimit;
            }
            previousSelection=picker.SelectedIndex;note.Text=StrategyRevisionNote(chosen);
            var report=PacerPurity.EvaluateStep("",kind,kind,options);
            if(oldRev!=chosen&&report.EffectiveCount>0) {
                switchedFrom=oldRev;switchedTo=chosen;
                var crossFamily=!PacerPurity.SameFamily(oldRev,chosen);
                var previewItems=string.Join("、",report.Items.Where(i=>i.Effective).Take(4).Select(i=>$"{i.Label}={i.ActualText}"));
                guardText.Text=crossFamily
                    ?$"⚠ 检测到原先策略「{oldRev ?? "继承/未知"}」遗留了 {report.EffectiveCount} 项自定义覆盖（{previewItems}）。跨代切换至「{chosen}」时若继续保留，将与新版平衡冲突："
                    :$"检测到当前步骤带有 {report.EffectiveCount} 项自定义覆盖（{previewItems}）。切换至「{chosen}」时是否一并清除并恢复官方纯净？";
                guard.IsVisible=true;
                if(crossFamily)RevisionSwitchedWithOverrides?.Invoke(kind,oldRev,chosen);
            }
            else {
                guard.IsVisible=false;
            }
            Emit();
        };
        // Release-specific explanations live in a tooltip. Actual switch or
        // restore results remain visible, as do the existing choice guards.
        void UpdateRevisionNote()
        {
            ToolTip.SetTip(picker,note.Text);
            RefreshDirtyIndicators();
            note.IsVisible=(note.Text??"").StartsWith("已",StringComparison.Ordinal)||
                (note.Text??"").Contains("请先",StringComparison.Ordinal);
        }
        note.PropertyChanged+=(_,change)=>{if(change.Property==TextBlock.TextProperty)UpdateRevisionNote();};
        UpdateRevisionNote();
        return new StackPanel{Spacing=6,Children={SettingRow("基础策略版本","下次新开局采用所选策略",picker,OptionDirty(options,"larc_policy")),note,guard}};
    }
    private static string StrategyRevisionNote(string? revision)
    {
        string body;
        if (string.IsNullOrEmpty(revision))
            body = "沿用原配置语义；主动选择版本后才修改这一步的基础策略。";
        else if (StrategyPackCatalog.TryGetKnownNotice(revision, out var known))
            body = known;
        else
            body = $"当前保存策略 {revision}，原设置保留；主动选择下列版本后才替换。";
        return body + " 只作用于本执行步骤和当前配置；正在运行的局及自定义权重、画布开关不变。";
    }
    private Control Character(JObject settings,string kind,string prefix,bool allowCurrent=true,DeckInventory? inventory=null,OpeningAptitudes? opening=null)
    {
        if(characters.Length==0)return Text(settings,"character_id","角色编号（沿用已保存选择）",prefix,settingRow:true);
        var choices=allowCurrent ? new[]{new UmaTraineeChoice("current","","沿用游戏当前角色","↻","接管当前育成时保留角色；新开局时请选择具体角色和衣装。")}.Concat(characters).ToArray() : characters;
        if(inventory!=null)
            choices=choices.Select(c=>TraineeDisplay.Value[c.CardId] is JObject data ? c with {
                OutfitName=(string?)data["outfit"]??c.OutfitName,
                Label=c.CharacterName+" · "+((string?)data["outfit"]??c.OutfitName),
                Aliases=c.Aliases+" "+string.Join(" ",data["aliases"]?.Values<string>()??Array.Empty<string>())
            } : c).ToArray();
        var id=(string?)settings["character_id"];
        var current=choices.FirstOrDefault(c=>c.CardId==id);
        var nameKey=kind=="cut"?"validation_character_name":"character_name";
        var name=new TextBox{Name=prefix+nameKey,Text=(string?)settings[nameKey],Watermark="请输入当前角色的确切中文名"};
        var saved=BaselineFor(settings) as JObject;
        var nameField=SettingRow("手动角色名称","输入当前角色确切中文名称",name,
            TextDirty(saved?[nameKey],name,active:()=>current?.Manual==true));nameField.IsVisible=current?.Manual==true;
        var isCycleWithoutCut=kind=="career"&&!allowCurrent;
        bool NeedsConcrete(string? cid)=>!allowCurrent&&(string.IsNullOrWhiteSpace(cid)||cid=="current"||(isCycleWithoutCut&&cid=="validation"));
        var concreteHint=new TextBlock{
            Name=prefix+"ConcreteCharacterHint",
            Text="当前循环/筛局/成品模式不能沿用当前角色，请选择具体马娘与衣装。",
            FontSize=PacerPolishTheme.HintSize,
            TextWrapping=TextWrapping.Wrap,
            IsVisible=NeedsConcrete(id)
        };
        PacerPolishTheme.Bind(concreteHint,TextBlock.ForegroundProperty,PacerPolishTheme.Warn);
        void SelectCharacter(UmaTraineeChoice c)
        {
            if(c==current)return;
            if (kind=="career" && document.Str("scenario_id")=="uaf" && settings.Str("character_id")!=c.CardId
                && settings.Parent?.Parent is JObject options)
                UmaCustomRaceCalendarEditor.ClearUafGoalStyles(options);
            current=c;
            settings["character_id"]=c.CardId;
            if(kind=="cut")settings["validation_mode"]=!c.CutPreset;
            settings[nameKey]=c.Manual ? name.Text??"" : c.CharacterName;
            if(!c.Manual)name.Text=c.CharacterName;
            nameField.IsVisible=c.Manual;
            concreteHint.IsVisible=NeedsConcrete(c.CardId);
            Emit();
        }
        name.TextChanged+=(_,_)=> {if(current?.Manual!=true||JToken.DeepEquals(settings[nameKey],new JValue(name.Text??"")))return;settings[nameKey]=name.Text??"";Emit();};
        var comparison=ScalarDirty(NormalizeScalarDisplay(saved?["character_id"]),()=>NormalizeScalarDisplay(settings["character_id"]));
        if(inventory!=null && opening!=null)
            return VisualTrainee(current,choices,inventory,opening,nameField,concreteHint,prefix,comparison,SelectCharacter,
                allowManual:!isCycleWithoutCut);
        var picker=new ComboBox{Name=prefix+"character_id",MinWidth=220,Height=36,MinHeight=36,VerticalContentAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Stretch};
        UmaTraineePicker.Configure(picker,choices);
        picker.SelectedItem=current;
        picker.SelectionChanged+=(_,_)=>{if(picker.SelectedItem is UmaTraineeChoice c)SelectCharacter(c);};
        return new StackPanel{Spacing=3,Children={SettingRow("育成角色","选择具体马娘与衣装，或沿用当前角色",picker,comparison),nameField,concreteHint}};
    }

    private Control Borrow(JObject settings,string prefix,bool compact=false,UmaSupportDeckInputEditor? deck=null)
    {
        if(supports.Length==0)return Text(settings,"borrow_card_id","借卡编号（0沿用当前）",prefix,settingRow:true);
        var picker=new ComboBox{Name=prefix+"borrow_card_id",MinWidth=220,Height=36,MinHeight=36,VerticalContentAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Stretch};UmaTraineePicker.Configure(picker,supports);
        var id=(int?)settings["borrow_card_id"]??0;picker.SelectedItem=supports.FirstOrDefault(c=>c.CardId==id);
        bool fromCard=false;
        picker.SelectionChanged+=(_,_)=>{
            if(picker.SelectedItem is not UmaSupportChoice c || (int?)settings["borrow_card_id"]==c.CardId)return;
            settings["borrow_card_id"]=c.CardId;
            if(!fromCard)deck?.SyncBorrowedSelection(c.CardId);
            Emit();
        };
        if(deck!=null) deck.BorrowCardChosen+=cardId=>{
            var choice=supports.FirstOrDefault(c=>c.CardId==cardId);
            if(choice==null)return;
            fromCard=true;
            try {picker.SelectedItem=choice;}
            finally {fromCard=false;}
        };
        var saved=BaselineFor(settings) as JObject;
        if(compact){
            picker.MinWidth=178;picker.MaxWidth=320;picker.Width=258;
            return InlineChoice("指定借卡",picker,
                ScalarDirty(NumberDisplay((int?)saved?["borrow_card_id"]??0),()=>NumberDisplay((int?)settings["borrow_card_id"]??0)));
        }
        return SettingRow("指定借卡","选择第六支援卡的好友借卡",picker,
            ScalarDirty(NumberDisplay((int?)saved?["borrow_card_id"]??0),()=>NumberDisplay((int?)settings["borrow_card_id"]??0)));
    }
}
