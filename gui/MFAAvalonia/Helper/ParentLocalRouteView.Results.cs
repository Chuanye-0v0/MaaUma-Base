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
    private readonly StackPanel results=new(){Name="LocalRouteResults",Spacing=6};
    private readonly Button evaluate=new(){Name="LocalRouteEvaluate",Content="核对本地路线、胜场与缺星"};
    private readonly Dictionary<string,JObject> bindings=new();

    private static async Task CopySchedulePresetAsync(Control anchor,TextBlock statusTarget,string slotTitle,JObject pacerPreset,int raceCount)
    {
        var clipboard=TopLevel.GetTopLevel(anchor)?.Clipboard;
        if(clipboard==null){statusTarget.Text="当前窗口剪贴板不可用，请改用导出赛程 JSON。";return;}
        try
        {
            await clipboard.SetTextAsync(pacerPreset.ToString(Formatting.Indented));
            statusTarget.Text=$"已复制「{slotTitle}」Pacer 参赛预设（{raceCount} 场无冲突 G1 · 零三连战）；可到 Pacer 自定义赛程日历一键粘贴导入。";
        }
        catch{statusTarget.Text="复制 Pacer 预设失败，请尝试导出赛程 JSON 文件。";}
    }
    private static async Task ExportSchedulePresetAsync(Control anchor,TextBlock statusTarget,string slotKey,JObject pacerPreset)
    {
        var owner=TopLevel.GetTopLevel(anchor) as Window;
        if(owner?.StorageProvider==null){statusTarget.Text="当前窗口暂不支持文件保存框，请尝试复制到剪贴板。";return;}
        try
        {
            var safeKey=string.Concat(slotKey.Select(c=>Path.GetInvalidFileNameChars().Contains(c)?'_':c));
            if(safeKey.Length==0)safeKey="slot";
            var file=await owner.StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions
            {
                Title="导出 Pacer 历战赛程预设 JSON",
                SuggestedFileName=$"pacer_g1_schedule_{safeKey}.json",
                DefaultExtension="json",
                FileTypeChoices=new[]{new FilePickerFileType("JSON 赛程预设"){Patterns=new[]{"*.json"}}}
            });
            if(file==null)return;
            await using var stream=await file.OpenWriteAsync();stream.SetLength(0);
            await using var writer=new StreamWriter(stream,new UTF8Encoding(false));
            await writer.WriteAsync(pacerPreset.ToString(Formatting.Indented));
            statusTarget.Text=$"已导出 Pacer 历战赛程预设：{file.Name}";
        }
        catch{statusTarget.Text="导出赛程 JSON 未完成，请检查目录权限后重试。";}
    }
    public async Task Evaluate()
    {
        if(busy)return;var ctx=context();if(Number(ctx["target_character_id"])==null){status.Text="请先在上方选择育成目标。";return;}var at=generation;var draft=ReadDraft();busy=true;evaluate.IsEnabled=false;status.Text="正在核对本地路线…";
        try{var result=await request(new JObject{["action"]="parent_planning_route_evaluate",["target_character_id"]=ctx["target_character_id"]!.DeepClone(),["library_id"]=ctx["library_id"]?.DeepClone(),["account_id"]=ctx["account_id"]?.DeepClone(),["include_unassigned"]=(bool?)ctx["include_unassigned"]==true,["local_route"]=draft});if(at!=generation)return;Render(result);status.Text="已按当前账号、成品快照和已确认记录核对。";}
        catch(InvalidOperationException e){status.Text=e.Message;}catch{status.Text="路线核对未完成；草稿已保留，请检查资料后重试。";}finally{busy=false;evaluate.IsEnabled=true;}
    }
    private void Render(JObject value)
    {
        bindings.Clear();foreach(var row in (value["route_nodes"] as JArray??new()).OfType<JObject>()){var index=Number(row["index"])??Array.IndexOf(Keys,Str(row["key"]));if(index<0||index>=6)continue;slots[index].Evidence(row);if(row["record_binding"] is JObject binding)bindings[Keys[index]]=(JObject)binding.DeepClone();}
        targetCard.SetAptitudeGrid(value["target_aptitude_grid"] as JArray);
        targetCard.SetAffinityBadge(null);
        if(value["affinity_summary"] is JObject aff)
        {
            var tot=Number(aff["total_with_race"])??Number(aff["total_base"]);
            var knownSub=Number(aff["known_subtotal"]);
            var sym=GradeSymbol(Str(aff["grade"]));
            var totalText=tot is int t?$"总相性 {t}（{sym}）":knownSub is int k?$"已知相性下限 {k}":null;
            var pm=Number(aff["parents_mutual_total"]);
            var mutualText=pm is int p?$"父母互通 +{p}":(Number(aff["parents_mutual_race_bonus"]) is int pr&&pr>0?$"父母互胜 +{pr}":null);
            graph.SetAffinityHeader(totalText,mutualText);
        }
        else
        {
            graph.SetAffinityHeader(null,null);
        }
        var chaseSummaryArr=(value["chase_s_summary"] as JArray??new()).OfType<JObject>().ToArray();
        if(chaseSummaryArr.Length>0)
        {
            var chaseLines=chaseSummaryArr.Select(x=>
            {
                var pTot=(Number(x["parent_confirmed"])??0)+(Number(x["parent_planned"])??0);
                var gTot=(Number(x["gp_confirmed"])??0)+(Number(x["gp_planned"])??0);
                return $"{Str(x["label"])}S：共 {Number(x["total_stars"])??0}★（亲{pTot}+祖{gTot} · {Str(x["tier_label"])}）";
            }).ToArray();
            chaseSSummaryText.Text="局中追 S 星池（已核对）："+string.Join(" | ",chaseLines);
            var badges=chaseSummaryArr.Select(x=>Str(x["short_label"])+(Number(x["total_stars"])??0)+"★").ToArray();
            targetCard.SetSubBadge("追S "+string.Join("·",badges.Take(2))+(badges.Length>2?$" +{badges.Length-2}":""));
        }
        else
        {
            chaseSSummaryText.Text="局中追 S 目标（不占开局 6 槽名额；靠双亲+祖辈叠加红星在继承事件触发 S）。";
            targetCard.SetSubBadge(FormatUpgradeSubBadge(value["target_aptitude_grid"] as JArray));
        }
        var aptitudeResult=value["aptitude"] as JObject??new();
        var items=aptitudeResult["items"] as JArray;
        var aptLines=new List<string>();
        if(items!=null)
        {
            if(items.Count==0)
            {
                aptLines.Add("当前未设置开局改适性目标（不额外要求红因子星数）。");
            }
            else
            {
                var aggState=Str(aptitudeResult["status"]);
                var totKnown=Number(aptitudeResult["total_known_goal_stars"]);
                var totReq=Number(aptitudeResult["total_required_stars"]);
                var header=aggState switch
                {
                    "unreachable_at_start"=>"开局不可达：部分目标超出开局适性上限（仅 A 及以下可由开局红因子达成）。",
                    "unknown_baseline"=>"部分目标先天适性未知：请指定准确衣装或在十格表中手动填写。",
                    "slot_capacity_exceeded"=>"超出 6 槽物理容量：6 个继承位无法同时塞下全部红因子星数。",
                    "satisfied"=>$"多维适性已满足（{items.Count} 项） · 已确认目标红星 {totKnown?.ToString()??"0"}/{totReq?.ToString()??"0"}",
                    "missing"=>$"多维适性未齐（已满足 {Number(aptitudeResult["satisfied_count"])??0}/{items.Count} 项） · 仍缺 {Number(aptitudeResult["total_gap_from_confirmed"])?.ToString()??"?"} 星",
                    _=>$"多维适性待确认（已满足 {Number(aptitudeResult["satisfied_count"])??0}/{items.Count} 项）"
                };
                aptLines.Add(header);
                foreach(var it in items.OfType<JObject>())
                {
                    var b=it["baseline"] as JObject??new();var p=it["plan"] as JObject??new();
                    var bRank=Str(b["rank"]);if(bRank.Length==0)bRank=Str(b["status"])=="ambiguous_variant"?"多衣装冲突":"未知";
                    var known=Number(p["known_stars"]);var req=Number(p["required_stars"]);var gap=Number(p["gap_from_confirmed"]);
                    var unk=Number(p["unknown_nodes"])??0;
                    var itemState=Str(p["status"]) switch
                    {
                        "satisfied"=>"已满足",
                        "unreachable_at_start"=>"开局不可达（最高 "+Str(p["max_start_rank"])+"）",
                        "unknown_baseline"=>"基准未知",
                        "missing"=>$"差 {gap?.ToString()??"?"}★",
                        _=>$"差 {gap?.ToString()??"?"}★（未知槽 {unk}）"
                    };
                    aptLines.Add($"• {Str(it["label"])} {bRank}→{Str(it["target_rank"])}：{(known?.ToString()??"未知")}/{(req?.ToString()??"不可达")}★ · {itemState}");
                }
                if(aptitudeResult["slot_budget"] is JObject sb)
                {
                    aptLines.Add($"6槽物理占用：目标 {Number(sb["occupied_goal_slots"])??0} · 非目标 {Number(sb["occupied_non_goal_slots"])??0} · 可调 {Number(sb["open_slots"])??0}（缺口至少需 {Number(sb["minimum_additional_slots_needed"])??0} 槽）");
                }
            }
        }
        else
        {
            var plan=aptitudeResult["plan"] as JObject??new();var baselineResult=aptitudeResult["baseline"] as JObject??new();var state=Str(plan["status"]);var known=Number(plan["known_stars"]);var gap=Number(plan["additional_stars"]);var lowerGap=Number(plan["gap_from_confirmed"]);var unknown=Number(plan["unknown_nodes"])??(plan["unknown_nodes"] as JArray)?.Count??0;
            var singleLine=state switch{"unreachable_at_start"=>"开局不可达：当前目标超出开局适性上限，不显示普通缺星。","unknown_baseline"=>"基准适性未知：请指定准确衣装或手动基准等级。","satisfied"=>$"适性要求已满足 · 已确认红星 {known?.ToString()??"未知"}",_=>$"已确认红星 {known?.ToString()??"未知"} · "+(gap is int n?$"仍缺 {n} 星":"缺星尚不能确认")+(unknown>0?$" · 未确认节点 {unknown}":"")};
            if(unknown>0&&state is "satisfied" or "unknown_baseline" or "unreachable_at_start")singleLine+=$" · 未确认节点 {unknown}";
            aptLines.Add(singleLine);
            if(Str(baselineResult["status"])=="ambiguous_variant")aptLines.Add("同角色不同衣装的基准不一致，请选择准确衣装或手动填写。");
            else if(Str(baselineResult["rank"]).Length>0)aptLines.Add("基准："+(Str(baselineResult["status"])=="manual"?"手动提供 ":"资料参考 ")+Str(baselineResult["rank"]));
            if(gap==null&&lowerGap is int lower&&state!="unreachable_at_start"&&state!="unknown_baseline")aptLines.Add($"已确认部分距目标还差 {lower} 星；未知节点补齐前，不能当作最终缺星。");
        }
        AppendAntiALines(aptLines,aptitudeResult["anti_a"] as JObject);
        aptitude.Text=string.Join("\n",aptLines);
        ready.Text=(bool?)value["ready_to_start"]==true?"本地资料已满足当前路线检查；请在游戏开始前自行核对。":"当前为规划草稿，尚未满足开局资料要求。";var issues=(value["selection_issues"] as JArray??new()).Select(Str).Where(s=>s.Length>0).ToArray();if(issues.Length>0)ready.Text+="\n需要调整："+string.Join(" ",issues.Take(2));results.Children.Clear();
        foreach(var issue in issues)results.Children.Add(PacerPolishTheme.TextBlock("需要调整："+issue,PacerPolishTheme.HintSize,PacerPolishTheme.Text));
        var comp=value["compatibility"] as JObject;
        var raceAffinity=(value["race_affinity"] as JObject)??(comp?["race_affinity"] as JObject);
        if(comp!=null||raceAffinity!=null)
        {
            var compCardBody=new StackPanel{Spacing=4};
            compCardBody.Children.Add(Heading("相性与共同重赏 G1 加分"));
            if(comp!=null&&raceAffinity!=null)
            {
                var baseScoreText=Number(comp["total"]) is int ct?ct.ToString():(Number(comp["known_subtotal"]) is int ks?$"已知 {ks}":"待定");
                var bonus=Number(raceAffinity["bonus_points"])??0;
                var totalWithBonus=Number(raceAffinity["total_with_race_bonus"])??((Number(comp["total"])??Number(comp["known_subtotal"])??0)+bonus);
                var gradeWithBonus=GradeSymbol(Str(raceAffinity["grade_with_race_bonus"]) is {Length:>0} gb?gb:Str(comp["grade"]));
                var sharedCount=Number(raceAffinity["confirmed_shared_g1_count"])??0;
                var completeness=Bool(raceAffinity["complete"])?"完整精确":"已知下限";
                compCardBody.Children.Add(Note($"总相性（含共同 G1）：{totalWithBonus}（{gradeWithBonus}） · 基础角色相性 {baseScoreText} + 共同 G1 胜鞍 +{bonus}（已确认 {sharedCount} 场 · {completeness}）"));
            }
            else if(comp!=null)
            {
                var baseScoreText=Number(comp["total"]) is int ct?$"{ct}（{GradeSymbol(Str(comp["grade"]))}）":$"已知 {Number(comp["known_subtotal"])??0}";
                compCardBody.Children.Add(Note($"基础角色相性：{baseScoreText}"));
            }
            else if(raceAffinity!=null)
            {
                var bonus=Number(raceAffinity["bonus_points"])??0;
                var sharedCount=Number(raceAffinity["confirmed_shared_g1_count"])??0;
                var completeness=Bool(raceAffinity["complete"])?"完整精确":"已知下限";
                compCardBody.Children.Add(Note($"共同 G1 胜鞍加分：+{bonus} 相性（已确认 {sharedCount} 场 · {completeness}）"));
            }
            results.Children.Add(PacerPolishTheme.Card(compCardBody,12));
        }
        foreach(var link in (value["race_links"] as JArray??new()).OfType<JObject>())
        {
            var linkBonusText=Number(link["bonus_points"]) is int linkBonus?$" · 相性 +{linkBonus}":"";
            results.Children.Add(Note(NodeTitle(Str(link["left"]))+" × "+NodeTitle(Str(link["right"]))+"：已知共同 G1 "+(Number(link["known_common_count"])?.ToString()??"未知")+((bool?)link["complete"]==true?"（记录完整）":"（记录未齐，仅为已知下限）")+linkBonusText));
        }
        foreach(var task in (value["tasks"] as JArray??new()).OfType<JObject>())
        {
            var target=task["red_target"] as JObject;var red=target==null?"":" · 计划目标 "+Str(target["factor_key"]).Replace("red:","")+" "+Str(target["stars"])+" 星（尚未获得）";
            results.Children.Add(Note("待培养："+Str(task["label"])+red+" · "+Str(task["reason"])));
            if(task["recommended_schedule"] is JObject sched)results.Children.Add(BuildRecommendedScheduleCard(task,sched));
        }
        foreach(var note in (value["notes"] as JArray??new()).Select(Str).Where(x=>x.Length>0))results.Children.Add(Note(note));
    }
    private Control BuildRecommendedScheduleCard(JObject task,JObject sched)
    {
        var rawNode=Str(task["node"]).Length>0?Str(task["node"]):Str(task["node_key"]);
        var slotIdx=Number(task["slot_index"])??Array.IndexOf(Keys,rawNode);
        var slotKey=rawNode.Length>0?rawNode:(slotIdx>=0&&slotIdx<Keys.Length?Keys[slotIdx]:"planned");
        var slotTitle=Str(task["label"]).Length>0?Str(task["label"]):SlotShortName(slotIdx);
        var raceCount=Number(sched["race_count"])??0;
        var projBonus=Number(sched["projected_shared_g1_bonus"])??0;
        var styleCn=RunningStyleCn(Str(sched["recommended_running_style"]));
        var bonusSuffix=projBonus>0?$" · 预计共同 G1 +{projBonus} 相性":"";
        var cardBody=new StackPanel{Spacing=4};
        cardBody.Children.Add(new TextBlock{Text=$"📅 推荐凯旋门历战赛程（{slotTitle}）：{raceCount} 场无冲突 G1 · 零三连战 · 推荐跑法：{styleCn}{bonusSuffix}",FontWeight=FontWeight.SemiBold,TextWrapping=TextWrapping.Wrap,FontSize=12});
        var surfaces=string.Join(" / ",(sched["runnable_surfaces"] as JArray??new()).Select(x=>SurfaceCn(Str(x))).Where(s=>s.Length>0));
        var dists=string.Join(" / ",(sched["runnable_distances"] as JArray??new()).Select(x=>DistanceCn(Str(x))).Where(s=>s.Length>0));
        var dirtLabel=Str(sched["dirt_farming_label"]);
        var dirtSuffix=dirtLabel.Length>0?$" · {dirtLabel}":"";
        cardBody.Children.Add(Note($"可跑适性（含开局继承）：场地 {(surfaces.Length>0?surfaces:"待核")} · 距离 {(dists.Length>0?dists:"待核")}{dirtSuffix}"));
        var races=(sched["races"] as JArray??new()).OfType<JObject>().ToArray();
        if(races.Length==0)cardBody.Children.Add(Note("当前条件下未匹配到可选凯旋门 G1 赛程。"));
        else
        {
            foreach(var r in races)
            {
                var turnNum=Number(r["global_turn"])??((Number(r["larc_ordinal"])??0)+1);
                var rName=Str(r["display_name"]);if(rName.Length==0)rName=Str(r["race_id"]);
                var sharedArr=r["shared_with"] as JArray;
                var sharedTag=sharedArr!=null&&sharedArr.Count>0?" ★共享G1":"";
                cardBody.Children.Add(Note($"• T{turnNum} {Str(r["date_label"])} {rName}（{SurfaceCn(Str(r["surface"]))}{Str(r["distance_m"])}m）{sharedTag}"));
            }
        }
        if(sched["pacer_preset"] is JObject presetObj)
        {
            var actions=new WrapPanel{Margin=new Thickness(0,2,0,0)};
            var copyBtn=new Button{Name=$"LocalRouteCopySchedule_{slotKey}",Content="📋 复制 Pacer 参赛预设",FontSize=12,Margin=new Thickness(0,0,8,0)};
            var exportBtn=new Button{Name=$"LocalRouteExportSchedule_{slotKey}",Content="💾 导出赛程 JSON",FontSize=12};
            CompactSecondary(copyBtn);CompactSecondary(exportBtn);
            copyBtn.Click+=async(_,_)=>await CopySchedulePresetAsync(this,status,slotTitle,presetObj,raceCount);
            exportBtn.Click+=async(_,_)=>await ExportSchedulePresetAsync(this,status,slotKey,presetObj);
            actions.Children.Add(copyBtn);actions.Children.Add(exportBtn);
            cardBody.Children.Add(actions);
        }
        var card=PacerPolishTheme.Card(cardBody,12);
        PacerPolishTheme.Bind(card,Border.BorderBrushProperty,PacerPolishTheme.Accent);
        return card;
    }
    private static void AppendAntiALines(List<string> lines,JObject? antiA)
    {
        if(antiA==null)return;
        if(antiA["red_pool"] is JObject rp&&(bool?)rp["complete_profile"]==true)
        {
            var poolLine=$"开局 A 适性红池：先天 {Number(rp["baseline_a_count"])??0} 项 → 当前实锤 {Number(rp["confirmed_a_count"])??0} 项";
            var unintended=(rp["unintended_a_labels"] as JArray??new()).Select(Str).Where(x=>x.Length>0).ToArray();
            if(unintended.Length>0)poolLine+=$"（意外升 A：{string.Join("、",unintended)}）";
            lines.Add(poolLine);
        }
        if(antiA["items"] is not JArray antiItems||antiItems.Count==0)return;
        var antiHeader=Str(antiA["status"]) switch
        {
            "polluted"=>"⚠ 防污染锁告警：存在已触及升 A 阈值的红因子，开局会污染红池！",
            "planned_polluted"=>"⚠ 防污染锁告警：待培养计划红因子将触发升 A 污染！",
            "already_a_at_baseline"=>"⚠ 防污染锁提示：所选保护项中含先天已为 A 的适性。",
            "unknown_baseline"=>"防污染锁待核对：部分保护项先天等级未知。",
            "unconfirmed_risk"=>"防污染锁待确认：未知槽位满星下可能触发升 A。",
            _=>$"🔒 防污染锁安全（{antiItems.Count} 项均未触及升 A 阈值）"
        };
        lines.Add(antiHeader);
        foreach(var ai in antiItems.OfType<JObject>())
        {
            var b=ai["baseline"] as JObject??new();
            var bRank=Str(b["rank"]);if(bRank.Length==0)bRank=Str(b["status"])=="ambiguous_variant"?"多衣装冲突":"未知";
            var knownStars=Number(ai["known_stars"]);
            var plannedStars=Number(ai["planned_stars"])??0;
            var maxSafe=Number(ai["max_safe_stars"]);
            var thresh=Number(ai["a_threshold_stars"]);
            var unk=Number(ai["unknown_nodes"])??0;
            var rem=Number(ai["remaining_safe_stars"]);
            var stateText=Str(ai["status"]) switch
            {
                "polluted"=>thresh is int t?$"⚠ 已升 A 污染红池（实锤 ≥{t}★）！":"⚠ 已升 A 污染红池！",
                "planned_polluted"=>$"⚠ 计划叠加后 {(knownStars??0)+plannedStars}★ ≥{thresh?.ToString()??"?"}★ 将触发升 A 污染！",
                "already_a_at_baseline"=>"⚠ 先天已为 A",
                "unknown_baseline"=>"基准未知",
                "immune_at_start"=>"天然不升 A",
                "unconfirmed_risk"=>$"待确认（最多再容忍 {rem?.ToString()??"?"}★，未知槽 {unk}）",
                _=>maxSafe is int ms&&ms<18?$"安全（≤{ms}★）":"安全（天然不升 A）"
            };
            var planSuffix=plannedStars>0?$"（+计划 {plannedStars}★）":"";
            lines.Add($"  • 🔒 {Str(ai["label"])}（先天 {bRank}）：已确认 {knownStars?.ToString()??"未知"}★{planSuffix}"+(maxSafe is int cap&&cap>=0&&cap<18?$" / 安全上限 {cap}★":"")+$" · {stateText}");
        }
    }
    private static string NodeTitle(string key)=>Array.IndexOf(Keys,key) is int index&&index>=0?Titles[index]:"家系节点";
    private async Task EditRaces(int index)
    {
        if(!bindings.TryGetValue(Keys[index],out var binding))return;await EditRecordBinding(binding,Titles[index]);
    }
    public async Task EditRecordBinding(JObject binding,string title,Window? explicitOwner=null)
    {
        var owner=explicitOwner??TopLevel.GetTopLevel(this) as Window;if(owner==null)return;
        var entry=Str(binding["entry_id"]);var node=Str(binding["node"]);
        var libraryAccount=Str(context()["library_account_id"]);
        if(libraryAccount.Length==0){status.Text="请先刷新当前账号和种马库再编辑胜场。";return;}
        try{
            var data=await request(new JObject{["action"]="parent_planning_races_get",["entry_id"]=entry,["node"]=node,
                ["expected_library_account_id"]=libraryAccount});
            if(Str(data["library_account_id"])!=libraryAccount || Str(context()["library_account_id"])!=libraryAccount)
                throw new InvalidOperationException("种马库账号已切换，请重新读取。");
            var window=new ParentLocalRouteWinsWindow(title,data["race_records"] as JObject,Number(data["library_revision"])??throw new InvalidOperationException("胜场版本未返回，不能保存。"),
                async query=>await request(new JObject{["action"]="parent_planning_race_catalog",["query"]=query,["limit"]=80}),
                async (records,revision)=>await request(new JObject{["action"]="parent_planning_races_save",["entry_id"]=entry,["node"]=node,["race_records"]=records,["expected_revision"]=revision,["expected_library_account_id"]=libraryAccount}));
            if(await window.ShowDialog<bool>(owner)){await recordsSaved();await Evaluate();}
        }catch(InvalidOperationException e){status.Text=e.Message;}catch{status.Text="实际胜场暂不可读，未修改库记录。";}
    }

}
