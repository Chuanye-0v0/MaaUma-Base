using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Avalonia.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class ParentLocalRouteView
{
    private void OnExternalPoolChanged()=>autoPairPanel.MarkPoolChanged();
    private Task OnAutoPairPoolMutated()=>externalPanel.RefreshPoolSilent();
    private string DescribeLockedSlots()
    {
        var tags=slots.Where(s=>s.IsLockedCandidate).Select(s=>s.ShortLockLabel()).ToArray();
        return tags.Length==0?"当前无已填槽位":"已锁："+string.Join("、",tags);
    }

    private sealed class AutoPairPanel : Expander
    {
        private readonly Func<JObject,Task<JObject>> request;
        private readonly Func<JObject> context;
        private readonly Action<JObject,JObject> apply;
        private readonly Func<Task> poolMutated;
        private readonly Func<string> lockedSlotSummary;
        private readonly CheckBox includePool=new(){Name="AutoPairIncludeMaliPool",Content="纳入本地吗哩候选池",IsChecked=true,VerticalAlignment=VerticalAlignment.Center};
        private readonly CheckBox respectLocks=new(){Name="AutoPairRespectLocks",Content="锁定当前草稿已填槽位（当前无已填槽位）",IsChecked=true,VerticalAlignment=VerticalAlignment.Center};
        private readonly CheckBox preferWhiteSkills=new(){Name="AutoPairPreferWhiteSkills",Content="祖辈优先白技能（不强求高相性角色）",IsChecked=false,VerticalAlignment=VerticalAlignment.Center};
        private readonly TextBox whiteSkillsInput=new(){Name="AutoPairWhiteSkills",Watermark="祖辈/借马白技能偏好（可选，逗号分隔，如 地固、弯道加速、川崎赛场、逆时针）"};
        private readonly Button runButton=new(){Name="AutoPairRunButton",Content="一键推演三档方案"};
        private readonly Button openMaliTool=new(){Name="AutoPairOpenMaliTool",Content="🌐 内嵌吗哩查借马"};
        private readonly Button sendToDeckButton=new(){Name="AutoPairSendWhiteSkillsToDeck",Content="→ 按白因子去反推种马卡"};
        private readonly Func<string[],Task>? sendWhiteSkillsToDeck;
        private readonly TextBox quickPoolInput=new(){Name="AutoPairQuickPoolInput",Watermark="粘贴吗哩吗哩种马卡片文字或官方搜索结果 JSON，存入后即可参与全局自动配对",AcceptsReturn=true,TextWrapping=TextWrapping.Wrap,MaxLength=262144,MinHeight=60,MaxHeight=150};
        private readonly Button quickSave=new(){Name="AutoPairQuickPoolSave",Content="存入吗哩候选池",FontSize=12};
        private readonly Button quickRefresh=new(){Name="AutoPairQuickPoolRefresh",Content="刷新池数量",FontSize=12};
        private readonly Button quickClear=new(){Name="AutoPairQuickPoolClear",Content="清空候选池",FontSize=12};
        private readonly TextBlock quickPoolStatus=Note("尚未读取本地吗哩候选池（点“刷新池数量”或直接粘贴存入）。");
        private readonly Expander quickPoolExpander;
        private readonly TextBlock status=Note("按上方培育目标、十格适性与 🔒 防污染锁，结合本账号种马库与本地吗哩候选池推演 0 代直出 / 1 代现养 / 2 代精养染色方案。");
        private readonly StackPanel tiersHost=new(){Name="AutoPairTiersHost",Spacing=10};
        private int generation;
        private bool busy;
        private bool poolBusy;
        private bool suppressNextContextClear;
        private bool hadWhiteInput;
        private bool syncingWhiteInput;
        private string? renderedSpecKey;

        public AutoPairPanel(Func<JObject,Task<JObject>> request,Func<JObject> context,Action<JObject,JObject> apply,Func<Task> poolMutated,Func<string> lockedSlotSummary,Func<string[],Task>? sendWhiteSkillsToDeck=null)
        {
            this.request=request;this.context=context;this.apply=apply;this.poolMutated=poolMutated;this.lockedSlotSummary=lockedSlotSummary;this.sendWhiteSkillsToDeck=sendWhiteSkillsToDeck;
            Name="ParentAutoPairPanel";
            PacerPolishTheme.Install(this);
            PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Panel);
            PacerPolishTheme.Bind(this,ForegroundProperty,PacerPolishTheme.Text);
            PacerPolishTheme.Primary(runButton);
            PacerPolishTheme.Secondary(openMaliTool);
            PacerPolishTheme.Secondary(sendToDeckButton);
            sendToDeckButton.IsVisible=sendWhiteSkillsToDeck!=null;
            foreach(var button in new[]{quickSave,quickRefresh,quickClear})CompactSecondary(button);
            Header="全局自动配对与多代拆解（0代直出 / 1代现养 / 2代精养）";
            IsExpanded=true;

            var topControls=new WrapPanel();
            includePool.Margin=new Thickness(0,0,12,4);
            respectLocks.Margin=new Thickness(0,0,12,4);
            preferWhiteSkills.Margin=new Thickness(0,0,12,4);
            runButton.Margin=new Thickness(0,0,8,4);
            openMaliTool.Margin=new Thickness(0,0,8,4);
            sendToDeckButton.Margin=new Thickness(0,0,8,4);
            topControls.Children.Add(includePool);
            topControls.Children.Add(respectLocks);
            topControls.Children.Add(preferWhiteSkills);
            topControls.Children.Add(runButton);
            topControls.Children.Add(openMaliTool);
            topControls.Children.Add(sendToDeckButton);

            var quickActions=new WrapPanel();
            foreach(var btn in new[]{quickSave,quickRefresh,quickClear})
            {
                btn.Margin=new Thickness(0,0,8,4);
                quickActions.Children.Add(btn);
            }
            quickPoolExpander=new Expander
            {
                Name="AutoPairQuickPoolExpander",
                Header="本地吗哩候选池快捷录入 / 清理",
                IsExpanded=false,
                Content=new StackPanel{Spacing=6,Children={quickPoolInput,quickActions,quickPoolStatus}},
            };

            Content=new StackPanel
            {
                Spacing=8,
                Children={topControls,whiteSkillsInput,quickPoolExpander,status,tiersHost},
            };

            RefreshLockLabel();
            respectLocks.IsCheckedChanged+=(_,_)=>{RefreshLockLabel();ContextChanged();};
            preferWhiteSkills.IsCheckedChanged+=(_,_)=>ContextChanged();
            whiteSkillsInput.TextChanged+=(_,_)=>
            {
                if(syncingWhiteInput)return;
                var nonEmpty=!string.IsNullOrWhiteSpace(whiteSkillsInput.Text);
                if(nonEmpty&&!hadWhiteInput&&preferWhiteSkills.IsChecked!=true)
                    preferWhiteSkills.IsChecked=true;
                hadWhiteInput=nonEmpty;
                ContextChanged();
            };
            runButton.Click+=async(_,_)=>await RunAutoPair();
            sendToDeckButton.Click+=async(_,_)=>await SendWhiteSkillsAsync();
            openMaliTool.Click+=(_,_)=>MaliSeedSearchBridge.OpenOrActivate(
                TopLevel.GetTopLevel(this) as Window,
                request,
                ContextWithWhiteTargets,
                ()=>{MarkPoolChanged();_=poolMutated();},
                text=>
                {
                    syncingWhiteInput=true;
                    try
                    {
                        whiteSkillsInput.Text=text;
                        var nonEmpty=!string.IsNullOrWhiteSpace(text);
                        if(nonEmpty&&!hadWhiteInput&&preferWhiteSkills.IsChecked!=true)
                            preferWhiteSkills.IsChecked=true;
                        hadWhiteInput=nonEmpty;
                    }
                    finally{syncingWhiteInput=false;}
                });
            quickSave.Click+=async(_,_)=>await PoolOp("pool_save");
            quickRefresh.Click+=async(_,_)=>await PoolOp("pool_list");
            quickClear.Click+=async(_,_)=>await PoolOp("pool_clear");
        }

        public void RefreshLockLabel()
        {
            var summary=lockedSlotSummary();
            respectLocks.Content=$"锁定当前草稿已填槽位（{summary}）";
        }

        private JObject ContextWithWhiteTargets()
        {
            var snapshot=(JObject)context().DeepClone();
            var terms=MaliSeedSearchBridge.ParseTerms(whiteSkillsInput.Text);
            if(terms.Length>0)
            {
                var rawTargets=snapshot["raw_targets"] as JArray??new JArray();
                var seen=new HashSet<string>(
                    rawTargets.OfType<JObject>().Select(x=>Str(x["name"]).Trim()).Where(x=>x.Length>0),
                    StringComparer.OrdinalIgnoreCase);
                foreach(var term in terms)
                {
                    if(!seen.Add(term))continue;
                    rawTargets.Add(new JObject
                    {
                        ["name"]=term,
                        ["min_stars"]=1,
                        ["priority"]=4,
                    });
                }
                snapshot["raw_targets"]=rawTargets;
            }
            return snapshot;
        }

        private static string SpecKey(JObject snapshot,bool withLocks,bool preferWhite,string whiteText)
        {
            var draft=snapshot["local_route"] as JObject;
            var keyObj=new JObject
            {
                ["target_character_id"]=snapshot["target_character_id"]?.DeepClone()??JValue.CreateNull(),
                ["library_id"]=snapshot["library_id"]?.DeepClone()??JValue.CreateNull(),
                ["account_id"]=snapshot["account_id"]?.DeepClone()??JValue.CreateNull(),
                ["include_unassigned"]=snapshot["include_unassigned"]?.DeepClone()??JValue.CreateNull(),
                ["target_variant_id"]=draft?["target_variant_id"]?.DeepClone()??JValue.CreateNull(),
                ["aptitude_goals"]=draft?["aptitude_goals"]?.DeepClone()??new JArray(),
                ["avoid_a_factors"]=draft?["avoid_a_factors"]?.DeepClone()??new JArray(),
                ["chase_s_factors"]=draft?["chase_s_factors"]?.DeepClone()??new JArray(),
                ["ancestor_red_budgets"]=draft?["ancestor_red_budgets"]?.DeepClone()??new JObject(),
                ["targets"]=snapshot["targets"]?.DeepClone()??new JArray(),
                ["raw_targets"]=snapshot["raw_targets"]?.DeepClone()??new JArray(),
                ["prefer_white_skills"]=preferWhite,
                ["white_skills_text"]=whiteText.Trim(),
            };
            if(withLocks)keyObj["nodes"]=draft?["nodes"]?.DeepClone()??new JArray();
            return keyObj.ToString(Newtonsoft.Json.Formatting.None);
        }

        public void ContextChanged()
        {
            RefreshLockLabel();
            if(suppressNextContextClear)
            {
                suppressNextContextClear=false;
                return;
            }
            if(renderedSpecKey!=null&&renderedSpecKey==SpecKey(ContextWithWhiteTargets(),respectLocks.IsChecked==true,preferWhiteSkills.IsChecked==true,whiteSkillsInput.Text??""))
                return;
            generation++;
            renderedSpecKey=null;
            tiersHost.Children.Clear();
            status.Text="目标、适性、白技能或草稿已更新；点击“一键推演三档方案”重新计算。";
        }

        public void MarkPoolChanged()
        {
            generation++;
            renderedSpecKey=null;
            tiersHost.Children.Clear();
            status.Text="本地吗哩候选池已更新；点击“一键推演三档方案”以纳入最新候选。";
        }

        private JObject PoolCommand(string mode)
        {
            var ctx=context();
            var cmd=new JObject{["action"]="parent_planning_external_compare",["mode"]=mode};
            if(ctx["library_id"] is JToken lib&&lib.Type!=JTokenType.Null)cmd["library_id"]=lib.DeepClone();
            if(ctx["account_id"] is JToken acc&&acc.Type!=JTokenType.Null)cmd["account_id"]=acc.DeepClone();
            return cmd;
        }

        private async Task PoolOp(string mode)
        {
            if(busy||poolBusy)return;
            if(mode=="pool_save"&&string.IsNullOrWhiteSpace(quickPoolInput.Text))
            {
                quickPoolStatus.Text="请先粘贴要存入本地吗哩候选池的卡片文字或 JSON。";
                return;
            }
            poolBusy=true;
            quickSave.IsEnabled=quickRefresh.IsEnabled=quickClear.IsEnabled=false;
            try
            {
                var cmd=PoolCommand(mode);
                if(mode=="pool_save")cmd["candidates"]=quickPoolInput.Text;
                var reply=await request(cmd);
                var count=Number(reply["pool_count"])??0;
                quickPoolExpander.Header=$"本地吗哩候选池快捷录入 / 清理（{count} 匹）";
                quickPoolStatus.Text=mode switch
                {
                    "pool_save"=>$"已存入本地吗哩候选池（新增 {Number(reply["added_count"])??0} 匹，池内共 {count} 匹）。",
                    "pool_clear"=>"已清空本地吗哩候选池。",
                    _=>$"本地吗哩候选池当前共有 {count} 匹候选。"
                };
                if(mode is "pool_save" or "pool_clear")
                {
                    MarkPoolChanged();
                    await poolMutated();
                }
            }
            catch(InvalidOperationException err){quickPoolStatus.Text=err.Message;}
            catch{quickPoolStatus.Text="本地吗哩候选池操作未完成，请稍后重试。";}
            finally
            {
                poolBusy=false;
                quickSave.IsEnabled=quickRefresh.IsEnabled=quickClear.IsEnabled=true;
            }
        }

        private async Task RunAutoPair()
        {
            if(busy||poolBusy)return;
            var snapshot=ContextWithWhiteTargets();
            if(snapshot["target_character_id"]?.Type!=JTokenType.Integer)
            {
                status.Text="请先在上方选择育成目标马娘，再进行一键三档推演。";
                return;
            }
            var version=generation;
            var withLocks=respectLocks.IsChecked==true;
            var preferWhite=preferWhiteSkills.IsChecked==true;
            var whiteText=whiteSkillsInput.Text??"";
            var command=(JObject)snapshot.DeepClone();
            command["action"]="parent_planning_route_evaluate";
            command["mode"]="auto_pair";
            command["include_mali_pool"]=includePool.IsChecked==true;
            command["respect_locked_slots"]=withLocks;
            command["prefer_white_skills"]=preferWhite;
            command["limit"]=3;

            busy=true;
            runButton.IsEnabled=false;
            status.Text=preferWhite
                ?"正在全局检索自有库与吗哩候选池（祖辈优先白技能模式），并拆解三档方案…"
                :"正在全局检索自有库与吗哩候选池，并拆解三档方案…";
            tiersHost.Children.Clear();
            try
            {
                var reply=await request(command);
                if(version!=generation||!JToken.DeepEquals(snapshot,ContextWithWhiteTargets()))return;
                renderedSpecKey=SpecKey(snapshot,withLocks,preferWhite,whiteText);
                RenderResult(reply,snapshot,version,withLocks,preferWhite,whiteText);
            }
            catch(InvalidOperationException err){if(version==generation)status.Text=err.Message;}
            catch{if(version==generation)status.Text="自动配对推演未完成，请检查目标与网络/本地资料后重试。";}
            finally{busy=false;runButton.IsEnabled=true;}
        }

        private void RenderResult(JObject reply,JObject snapshot,int version,bool withLocks,bool preferWhite,string whiteText)
        {
            var inv=reply["inventory_summary"] as JObject??new();
            var owned=Number(inv["owned_count"])??0;
            var borrowed=Number(inv["borrowed_count"])??0;
            var refCount=Number(inv["reference_count"])??0;
            var poolCount=Number(inv["mali_pool_count"])??0;
            quickPoolExpander.Header=$"本地吗哩候选池快捷录入 / 清理（{poolCount} 匹）";
            var refPart=refCount>0?$" · 参考 {refCount} 匹":"";
            var whiteModeTag=(bool?)inv["prefer_white_skills"]==true?" · 🎯祖辈优先白技能":"";
            status.Text=$"已按当前目标完成全局推演（自有 {owned} 匹 · 可借 {borrowed} 匹{refPart} · 本地吗哩池 {poolCount} 匹{whiteModeTag}）。";

            tiersHost.Children.Clear();
            foreach(var key in new[]{"tier0_direct","tier1_one_gen","tier2_two_gen"})
            {
                if(reply[key] is not JObject tierObj)continue;
                tiersHost.Children.Add(BuildTierSection(tierObj,snapshot,version,withLocks,preferWhite,whiteText));
            }
        }

        private Control BuildTierSection(JObject tierObj,JObject snapshot,int version,bool withLocks,bool preferWhite,string whiteText)
        {
            var title=Str(tierObj["title"]);
            var note=Str(tierObj["note"]);
            var rows=(tierObj["suggestions"] as JArray??new()).OfType<JObject>().ToArray();
            var content=new StackPanel{Spacing=8};
            if(note.Length>0)content.Children.Add(Note(note));
            if(rows.Length==0)
            {
                content.Children.Add(Note("当前条件下暂无符合要求的候选方案。"));
            }
            else
            {
                foreach(var row in rows)
                    content.Children.Add(BuildSuggestionCard(row,snapshot,version,withLocks,preferWhite,whiteText));
            }
            return new Expander
            {
                Header=$"{title}（{rows.Length} 个推荐）",
                IsExpanded=rows.Length>0,
                Content=content,
            };
        }

        private Control BuildSuggestionCard(JObject row,JObject snapshot,int version,bool withLocks,bool preferWhite,string whiteText)
        {
            var route=row["local_route"] as JObject;
            var localReview=row["local_review"] as JObject;
            var condReview=row["conditional_review"] as JObject;
            var body=new StackPanel{Spacing=4};

            var head=new TextBlock
            {
                Text=$"[{Str(row["tier_label"])}] {Str(row["label"])}",
                FontWeight=FontWeight.SemiBold,
                TextWrapping=TextWrapping.Wrap,
            };
            body.Children.Add(head);

            var summary=Str(row["summary"]);
            if(summary.Length>0)body.Children.Add(Note(summary));

            var apt=row["aptitude_summary"] as JObject??new();
            var knownStars=Number(apt["known_goal_stars"])??0;
            var plannedStars=Number(apt["planned_red_stars"])??0;
            var reqStars=Number(apt["required_goal_stars"])??0;
            var remGap=Number(apt["remaining_gap"])??0;
            var hasS=(bool?)apt["has_s_target"]==true;
            var sStars=Number(apt["s_goal_stars"])??0;
            var aptBadge=hasS
                ?((bool?)apt["satisfied_now"]==true
                    ?$"开局 A 达标（{knownStars}/{reqStars}★ · S 目标红星 {sStars}★）"
                    :(bool?)apt["satisfied_with_plan"]==true
                        ?$"S 冲刺规划（开局 {knownStars}+{plannedStars}/{reqStars}★ · S 目标红星 {sStars}★）"
                        :$"仍缺 {remGap}★（开局 {knownStars}+{plannedStars}/{reqStars}★ · S 红星 {sStars}★）")
                :((bool?)apt["satisfied_now"]==true
                    ?$"适性已满（已确认 {knownStars}/{reqStars}★）"
                    :(bool?)apt["satisfied_with_plan"]==true
                        ?$"规划达标（现有 {knownStars}★ + 计划 {plannedStars}★ / 目标 {reqStars}★）"
                        :$"仍缺 {remGap}★（现有 {knownStars}★ + 计划 {plannedStars}★ / 目标 {reqStars}★）");

            var anti=row["anti_a_summary"] as JObject??new();
            var violated=(anti["violated_labels"] as JArray??new()).Select(Str).Where(x=>x.Length>0).ToArray();
            var antiBadge=(bool?)anti["polluted"]==true
                ?"⚠ 污染：" + (violated.Length>0?string.Join("、",violated):Str(anti["status"]))
                :Str(anti["status"])=="inactive"?"未设防污染锁":"🔒 防污染安全";

            var comp=row["compatibility"] as JObject??new();
            var compTotal=Number(comp["total"]);
            var compSub=Number(comp["known_subtotal"]);
            var compGrade=Str(comp["grade"]);
            var raceAff=comp["race_affinity"] as JObject;
            var raceBonus=Number(raceAff?["bonus_points"])??0;
            string compBadge;
            if(raceAff!=null&&raceBonus>0)
            {
                var totalWithBonus=Number(raceAff["total_with_race_bonus"])??((compTotal??compSub??0)+raceBonus);
                var gradeSym=GradeSymbol(Str(raceAff["grade_with_race_bonus"]) is {Length:>0} gb?gb:compGrade);
                var basePart=compTotal is int ct?ct.ToString():$"已知{compSub??0}";
                compBadge=$"相性 {totalWithBonus} {gradeSym}（基础{basePart}+G1胜鞍{raceBonus}）";
            }
            else
            {
                compBadge=compTotal is int ct
                    ?$"基础相性 {ct}"+(compGrade.Length>0?$"（{compGrade}）":"")
                    :$"已知相性 {compSub??0}";
            }

            var badges=new List<string>{aptBadge,antiBadge,compBadge};
            var fac=row["factor_summary"] as JObject;
            if(fac!=null&&(Number(fac["total_targets"])??0)>0)
            {
                badges.Add($"目标因子 {Number(fac["satisfied_count"])??0}/{Number(fac["total_targets"])??0} 达标 · 确认 {Number(fac["confirmed_stars"])??0}★");
            }
            body.Children.Add(Note(string.Join(" · ",badges)));

            var hitWhite=(fac?["checks"] as JArray??new()).OfType<JObject>()
                .Where(c=>(bool?)c["satisfied"]==true||(Number(c["known_stars"])??0)>0)
                .Select(c=>$"{Str(c["name"]).Replace("原文：","")}{(Number(c["known_stars"]) is int ks&&ks>0?ks+"★":"")}")
                .Where(s=>s.Length>0)
                .ToArray();
            if(hitWhite.Length>0)
                body.Children.Add(Note("🎯 命中目标白技能："+string.Join(" · ",hitWhite)));

            foreach(var step in (row["breeding_steps"] as JArray??new()).Select(Str).Where(x=>x.Length>0))
                body.Children.Add(Note("• "+step));

            var issues=(condReview?["selection_issues"] as JArray??new()).Select(Str).Where(x=>x.Length>0).Distinct().ToArray();
            foreach(var issue in issues)
                body.Children.Add(Note("⚠ "+issue));

            var actionRow=new WrapPanel{Margin=new Thickness(0,4,0,0)};
            var applyBtn=new Button
            {
                Content="应用此方案到六槽草稿",
                IsEnabled=route!=null&&(localReview??condReview)!=null,
                Margin=new Thickness(0,0,6,2),
            };
            PacerPolishTheme.Primary(applyBtn);
            applyBtn.Click+=(_,_)=>
            {
                if(version!=generation||SpecKey(snapshot,withLocks,preferWhite,whiteText)!=SpecKey(ContextWithWhiteTargets(),withLocks,preferWhiteSkills.IsChecked==true,whiteSkillsInput.Text??""))
                {
                    status.Text="草稿、目标、白技能或候选池已变化，请重新点击“一键推演三档方案”。";
                    return;
                }
                if(route==null||(localReview??condReview) is not JObject review)return;
                suppressNextContextClear=true;
                apply((JObject)route.DeepClone(),(JObject)review.DeepClone());
                suppressNextContextClear=false;
                if(withLocks)renderedSpecKey=SpecKey(ContextWithWhiteTargets(),true,preferWhiteSkills.IsChecked==true,whiteSkillsInput.Text??"");
                status.Text=$"已将「{Str(row["label"])}」填入上方六槽草稿；也可继续从下方切换其他推荐。";
            };
            actionRow.Children.Add(applyBtn);
            foreach(var cTask in (condReview?["tasks"] as JArray??new()).OfType<JObject>())
            {
                if(cTask["recommended_schedule"] is not JObject cSched||cSched["pacer_preset"] is not JObject cPreset)continue;
                var cRawNode=Str(cTask["node"]).Length>0?Str(cTask["node"]):Str(cTask["node_key"]);
                var cSlotIdx=Number(cTask["slot_index"])??Array.IndexOf(Keys,cRawNode);
                var slotName=SlotShortName(cSlotIdx>=0?cSlotIdx:0);
                var cCount=Number(cSched["race_count"])??0;
                var copySchedBtn=new Button
                {
                    Content=$"📋 复制{slotName} Pacer赛程({cCount}场G1)",
                    FontSize=12,
                    Margin=new Thickness(0,0,6,2),
                };
                CompactSecondary(copySchedBtn);
                copySchedBtn.Click+=async(_,_)=>await CopySchedulePresetAsync(this,status,slotName,cPreset,cCount);
                actionRow.Children.Add(copySchedBtn);
            }
            body.Children.Add(actionRow);

            var card=PacerPolishTheme.Card(body,12);
            if((bool?)anti["polluted"]==true||issues.Length>0)
                PacerPolishTheme.Bind(card,Border.BorderBrushProperty,PacerPolishTheme.Warn);
            return card;
        }

        private async Task SendWhiteSkillsAsync()
        {
            if(sendWhiteSkillsToDeck==null)return;
            var collected=new List<string>();
            void AddSkillName(string? raw)
            {
                var trimmed=(raw??"").Trim();
                if(trimmed.Length>0&&!collected.Contains(trimmed,StringComparer.Ordinal))
                    collected.Add(trimmed);
            }
            foreach(var token in (whiteSkillsInput.Text??"").Split([',','，','、','\n','\r'],StringSplitOptions.RemoveEmptyEntries))
                AddSkillName(token);
            var ctx=context();
            foreach(var key in new[]{"targets","raw_targets"})
            {
                foreach(var row in (ctx[key] as JArray??new()).OfType<JObject>())
                {
                    var name=Str(row["display_name"]).Length>0?Str(row["display_name"]):Str(row["name"]);
                    if(name.Length==0)name=Str(row["target_id"]);
                    if(name.StartsWith("skill:",StringComparison.Ordinal))name=name["skill:".Length..];
                    AddSkillName(name);
                }
            }
            if(collected.Count==0)
            {
                status.Text="请先在下方白技能框输入目标白因子/技能（逗号分隔），再送入反推种马卡。";
                return;
            }
            sendToDeckButton.IsEnabled=false;
            try
            {
                await sendWhiteSkillsToDeck(collected.ToArray());
                status.Text=$"已将 {collected.Count} 项白因子/技能送入「配卡反推 / SP 预算」。";
            }
            catch(Exception error)
            {
                status.Text="送入配卡反推未完成："+error.Message;
            }
            finally
            {
                sendToDeckButton.IsEnabled=true;
            }
        }
    }
}
