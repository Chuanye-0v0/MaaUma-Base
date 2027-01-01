using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private static string RuntimeText(string? value,bool step=false)
    {
        if(string.IsNullOrWhiteSpace(value))return step ? "" : "等待本局运行记录";
        value=value.Trim();
        if(RuntimeSteps.TryGetValue(value,out var operation))return operation;
        if(RuntimeReasons.TryGetValue(value,out var reason))return reason;
        if(value.Contains("No such file or directory",StringComparison.OrdinalIgnoreCase) || value.Contains("[Errno 2]"))
            return "缺少运行所需文件，请在详细记录中查看具体路径。";
        if(value.Any(c=>c is >= '\u3400' and <= '\u9fff')) {
            var separator=value.IndexOfAny(new[]{':','：'});
            if(separator>0) {
                var detail=value[(separator+1)..].Trim();
                var code=value[..separator].Trim();
                if(RuntimeReasons.TryGetValue(code,out var prefix))return prefix+"："+detail;
                if(code.All(c=>char.IsAsciiLetterOrDigit(c) || c is '_' or '-' or '.'))return detail;
            }
            return value;
        }
        var parts=value.Split(new[]{':','：'},StringSplitOptions.RemoveEmptyEntries);
        var known=parts.Select(part=>part.Trim()).Where(RuntimeReasons.ContainsKey).ToArray();
        var specific=known.Where(part=>part is not ("execution_exception" or "ValueError" or "RuntimeError")).ToArray();
        if(specific.Length>0)known=specific;
        if(known.Length>0)return string.Join("；",known.Select(part=>RuntimeReasons[part]).Distinct());
        return step ? "" : "请展开下方的详细记录查看运行信息。";
    }

    private static string? WorkflowStage(JObject? workflow, string? nodeId, bool active, bool running)
    {
        var status=workflow.Obj("state").Str("status");
        if(status=="completed")return "本轮已完成";
        if(status=="preserved")return "本局已保留";
        if(status=="waiting")return "等待继续育成";
        if(!active || string.IsNullOrWhiteSpace(nodeId) || workflow.Obj("document").Obj("run_graph").Arr("nodes") is not JArray nodes)
            return null;
        var node=nodes.OfType<JObject>().FirstOrDefault(item=>(string?)item["id"]==nodeId);
        return (string?)node?["kind"] switch {
            "entry"=>"准备开始",
            "career" when workflow?["ace_cycle_counts"] is JObject=>running ? "正在连养大赛成品马" : "成品马连养阶段",
            "career" when workflow?["ss_sieve_counts"] is JObject=>running ? "正在筛选群星赛" : "群星赛筛选阶段",
            "career"=>running ? "正在育成" : "育成阶段",
            "cut"=>running ? "正在历史模式（只读）" : "历史模式（只读）阶段",
            "condition"=>"检查育成条件", "continue_current"=>"继续本局",
            "restart"=>"准备重开", "hold"=>"保留本局", "finish"=>"收尾阶段",
            _=>null
        };
    }

    private static string Duration(JToken? value)
    {
        // An explicit JSON null is a JValue, not a C# null reference.
        if(value?.Type is not (JTokenType.Integer or JTokenType.Float))return "—";
        var seconds=value.Value<double>();
        if(!double.IsFinite(seconds) || seconds>=TimeSpan.MaxValue.TotalSeconds)return "—";
        return TimeSpan.FromSeconds(Math.Max(0,seconds)).ToString(@"hh\:mm\:ss");
    }
    private static string Period(JToken? value)
    {
        if(value is not JObject period)return value?.Type == JTokenType.Null ? "—" : value?.ToString() ?? "—";
        period=period.Obj("value") ?? period;
        var year=(int?)period["year_index"];
        var label=year switch { 1=>"初级", 2=>"经典", 3=>"高级", _=>"" };
        if((bool?)period["pre_debut"]==true)return label+" · 出道前";
        return period["month"]==null ? "—" : $"{label} {period["month"]}月{((string?)period["half"]=="first" ? "上" : "下")}";
    }
    private void RenderContinuation(JObject? saved)
    {
        continuationStatus.IsVisible=continuationAvailable || saved!=null;
        continuationResults.IsVisible=saved!=null;
        if(saved==null) {continuationStatus.Text="续养节点：尚无本局记录";continuationDetails.Text="";return;}
        static string State(string? key)=>key switch {
            "passed"=>"已通过", "observed"=>"仅记录", "failed"=>"未通过", "unknown"=>"信息不足",
            "handoff"=>"等待号主接管", "user_continued"=>"人工放行", "historical_not_observed"=>"接管前节点未记录",
            _=>"尚未到达" };
        var lines=new List<string>();
        var nodes=saved["nodes"] as JObject ?? new();
        foreach(var pair in new[] {("junior","初级12月下"),("inheritance","第2年经典4月"),("pre_expedition","经典6月下"),("classic_arc","经典10月上"),("inheritance2","第3年高级4月"),("handoff","首次远征前")}) {
            var node=nodes[pair.Item1] as JObject;
            var result=node?["result"] as JObject;
            var status=(string?)(node?["flow_status"] ?? result?["status"]);
            lines.Add(pair.Item2+"："+State(status)+(node?["action"]?.ToString()=="user_continued" ? "（人工继续，保留原判断）":""));
        }
        continuationStatus.Text=string.Join("\n",lines);
        lines.Clear();
        foreach(var pair in new[] {("junior","初级12月下"),("inheritance","第2年经典4月"),("pre_expedition","经典6月下"),("classic_arc","经典10月上"),("inheritance2","第3年高级4月"),("handoff","远征前交接")}) {
            if(nodes[pair.Item1] is not JObject node)continue;
            var facts=node["facts"] as JObject ?? new();
            var result=node["result"] as JObject ?? new();
            lines.Add(pair.Item2+" · "+Period(node["period"]));
            if(pair.Item1=="classic_arc") {
                var ar=result["actual_rank"];
                var actualLabel=(ar!=null && ar.Type==JTokenType.Integer) ? $"第 {ar} 名" : "未知";
                lines.Add($"首次凯旋门名次：{actualLabel} / 要求 ≤ 第 {result["max_rank"] ?? 1} 名");
            }
            lines.Add($"适应性 Pt {facts["adaptation_points"] ?? "未知"} · 协助者积分 {facts["supporter_points"] ?? "未知"}");
            if(facts["stats"] is JObject values)lines.Add(string.Join(" · ",new[] {("speed","速"),("stamina","耐"),("power","力"),("guts","毅"),("wisdom","智")}.Select(p=>$"{p.Item2} {values[p.Item1] ?? "未知"}")));
            foreach(var row in (result["conditions"] as JArray ?? new()).OfType<JObject>()) {
                var condition=row["condition"] as JObject ?? new();
                var label=(string?)condition["kind"] switch {
                    "stat_sum_min"=>"五维总和", "stat_min"=>"单项属性", "adaptation_points_min"=>"适应性 Pt",
                    "supporter_points_min"=>"协助者积分", "bond_ready_min"=>"羁绊达线张数", "bond_card_min"=>"指定卡羁绊",
                    "friend_outing_unlocked"=>"友人外出", "chain_stage_min"=>"事件段数", "chain_complete"=>"事件完走",
                    "cut_event_completed"=>"切事件完走", "cut_present"=>"才能出众", "realtime_luck_min"=>"实时运气分", _=>"条件" };
                var actual=row["actual"];
                var text=actual==null || actual.Type==JTokenType.Null ? "未知" : actual.ToString(Newtonsoft.Json.Formatting.None);
                lines.Add($"{label} {condition["card_id"] ?? ""}：{((bool?)row["passed"] is bool pass ? pass ? "达标" : "未达标" : "未知")} · 当前 {text}"+(condition["minimum"]!=null ? $" / 最低 {condition["minimum"]}":""));
            }
            if(result["skill_matches"] is JArray matched)lines.Add("技能命中："+(matched.Count==0 ? "无已确认命中":string.Join("、",matched.Values<string>())));
            foreach(var row in (result["distances"] as JArray ?? new()).OfType<JObject>()) {
                var distName=(string?)row["distance"] switch {
                    "short"=>"短距离", "mile"=>"英里", "medium"=>"中距离", "middle"=>"中距离", "long"=>"长距离",
                    var raw=>raw ?? "距离"
                };
                lines.Add($"距离 {distName}：{row["actual"] ?? "未知"} / 要求 {row["required"]}");
            }
            foreach(var row in (facts["cut_events"] as JArray ?? new()).OfType<JObject>())
                lines.Add($"切事件 {row["kind"] ?? "未分类"}：{row["title"] ?? row["event_id"]} · {((bool?)row["completed"]==true ? "已走完":"结果未确认")}");
            lines.Add("");
        }
        continuationDetails.Text=string.Join("\n",lines);
    }

    private static string FormatContinuationNote(JObject? note)
    {
        if(note==null)return "";
        var kind=(string?)note["kind"];
        if(kind!="continuation_gate" && kind!="continuation_handoff")return "";
        var nodeLabel=(string?)note["node"] switch {
            "junior"=>"初级12月下", "inheritance"=>"第2年经典4月", "pre_expedition"=>"经典6月下",
            "classic_arc"=>"经典10月上", "inheritance2"=>"第3年高级4月", "handoff"=>"首次远征前",
            var raw=>raw ?? "续养检查点"
        };
        if(kind=="continuation_handoff")return $"已到达 {nodeLabel}，等待号主手动接管；确认继续后可点击恢复。";
        var result=note["result"] as JObject;
        if((string?)result?["status"]=="unknown")
            return $"在 {nodeLabel} 暂停：适性或面板信息读取不足（请在详情页确认后继续）";
        var summary=new List<string>();
        foreach(var row in (result?["conditions"] as JArray ?? new()).OfType<JObject>())
            if((bool?)row["passed"]==false)
                summary.Add(row.Obj("condition").Str("kind") switch {
                    "stat_sum_min"=>"五维总和", "stat_min"=>"单项属性", "adaptation_points_min"=>"适应性 Pt",
                    "supporter_points_min"=>"协助者积分", "bond_ready_min"=>"羁绊达线张数", "bond_card_min"=>"指定卡羁绊",
                    "friend_outing_unlocked"=>"友人外出", "chain_stage_min"=>"事件段数", "chain_complete"=>"事件完走",
                    "cut_event_completed"=>"切事件完走", "cut_present"=>"才能出众", "realtime_luck_min"=>"实时运气分",
                    var raw=>raw ?? "条件未达标"
                });
        foreach(var row in (result?["distances"] as JArray ?? new()).OfType<JObject>())
            if((bool?)row["passed"]==false) {
                var dist=(string?)row["distance"] switch {
                    "short"=>"短距离", "mile"=>"英里", "medium"=>"中距离", "middle"=>"中距离", "long"=>"长距离",
                    var raw=>raw ?? "距离"
                };
                summary.Add($"{dist} {row["actual"] ?? "未知"}/{row["required"]}");
            }
        var tail=summary.Count>0 ? $"（{string.Join("、",summary.Take(3))}）" : "";
        return $"在 {nodeLabel} 门禁暂停{tail}，请确认是否继续。";
    }

    private void Render(UmaPacerContext current)
    {
        if (!IsUafScenario) { pause.IsVisible=true;stop.IsVisible=true;manualUafFinish.IsVisible=false;afterHome.IsVisible=endUaf.IsVisible=false; }
        if (!IsUafScenario && stop.Tag is UafArchiveTarget)
        {
            stop.Tag = null;
            stop.Content = "停止脚本";
            stop.IsEnabled = false;
            ToolTip.SetTip(stop,"停止脚本会保留当前育成。");
        }
        if(pacerCenter && !IsUafScenario)RenderRealtimeLuck(snapshot);
        if(pacerCenter && !IsUafScenario)RenderCaptureLatency(current, snapshot);
        if (snapshot == null) {
            if(pacerCenter && !IsUafScenario) UpdateOverviewStatus(current,"idle",false,false,false,false);
            if(IsUafScenario) ApplyUafOverviewRender(current);else if(pacerCenter)RenderOtherDashboard();
            return;
        }
        var learning=snapshot["mid_skill_learning_status"] as JObject
            ??(snapshot["record"] as JObject)?["mid_skill_learning_status"] as JObject;
        var learningMessage=(string?)learning?["message"];
        midSkillRuntimeStatus.IsVisible=!string.IsNullOrWhiteSpace(learningMessage);
        midSkillRuntimeStatus.Text=midSkillRuntimeStatus.IsVisible
            ? ((string?)learning?["mode"]=="legacy_speed_startup"&&(string?)learning?["status"]!="disabled"
                ? "中途学习（本局沿用旧速度专项）：" : "中途学习：")+learningMessage
            : "";
        var arcMessage=(string?)(snapshot["record"] as JObject)?["arc_skill_status"]?["message"];
        if(!string.IsNullOrWhiteSpace(arcMessage)) {
            midSkillRuntimeStatus.Text+=(midSkillRuntimeStatus.IsVisible?Environment.NewLine:"")+arcMessage;
            midSkillRuntimeStatus.IsVisible=true;
        }
        if(snapshot["record"]?["factor_summary"] is JObject factor)
        {
            var goal=(bool?)factor["target_met"] switch {true=>"已达标",false=>"未达标",_=> (bool?)factor["has_requirements"]==true?"达标情况未知":"只评分"};
            var score=(double?)factor["score"] is double points?$"{points:0.##} 分":"分数未知";
            midSkillRuntimeStatus.Text+=(midSkillRuntimeStatus.IsVisible?Environment.NewLine:"")+
                $"因子 · {factor["name"]} · {goal} · {score} · 重抽 {factor["rolls"]} 次 · 消耗 {factor["tp_spent"]} TP / {factor["jewel_spent"]} 萝卜";
            midSkillRuntimeStatus.IsVisible=true;
        }
        workflowLibrary?.UpdateRuntime(snapshot);
        var flowSnapshot = snapshot["workflow"] as JObject;
        var sieveCounts=flowSnapshot?["ss_sieve_counts"] as JObject;
        var aceCounts=flowSnapshot?["ace_cycle_counts"] as JObject;
        ssSieveRuntime.IsVisible=sieveCounts!=null||aceCounts!=null;
        ssSieveRuntime.Text=aceCounts!=null
            ? $"成品连养 · 毕业 {aceCounts["graduated"] ?? 0} · 未达标 {aceCounts["unqualified"] ?? 0} · 中途淘汰 {aceCounts["screened_out"] ?? 0} · 失败 {aceCounts["failed"] ?? 0}"
            : sieveCounts==null?"":$"历史规则 · 淘汰 {sieveCounts["screened_out"] ?? 0} · 失败 {sieveCounts["failed"] ?? 0} · 成品 {sieveCounts["completed"] ?? 0}";
        var control=snapshot.Obj("control");
        var workflowState=flowSnapshot.Obj("state");
        workflowRoot = workflowState!=null && control!=null ? flowSnapshot.Str("root") : null;
        var workflowStatus=workflowState.Str("status");
        aiStatus.Render(snapshot["ai_status"] as JObject);
        aiStatus.SetSelectedMode((string?)aiOptions.Read()["mode"]);
        var state=control.Str("state") ?? "idle";
        var active=Active.Contains(state); var occupant=snapshot["device_owner"] as JObject;
        if(active && snapshot["mode"] is JValue actual && (string?)actual is "career" or "cut") {
            var wasApplying=applying; applying=true;
            try { mode.SelectedIndex=(string?)actual=="cut" ? 1 : 0; displayedModeIndex=mode.SelectedIndex; }
            finally { applying=wasApplying; }
            ApplyModePresentation();
        }
        else if(!active) {
            ApplyIdleModeFromWorkflowLibrary();
        }
        // A mode refresh can run before the next snapshot arrives. Only the
        // rendered snapshot owns the choice between cut and cycle statistics.
        var showCutRuntime=IsCut&&sieveCounts==null&&aceCounts==null;
        cutRuntime.IsVisible=showCutRuntime;
        var busy=occupant != null && (!active || (string?)occupant["owner"] != "pacer");
        var pending=(bool?)snapshot["daily_pending"] == true;
        device.Text=fixedMode == null
            ? $"共用设备：{snapshot["endpoint"] ?? current.Endpoint} · {(current.Connected ? "连接检查通过" : "开始时检查连接")}"
            : $"固定设备：{current.Endpoint} · 独立测试后台（开始时检查连接）";
        owner.Text="占用：" + ((string?)occupant?["owner"] switch { "pacer"=>"育成助手", "umaa_daily"=>"日活任务", null=>"空闲", _=>"其他任务" });
        account.Text=snapshot.Obj("account").Str("label") ?? "账号：未确认";
        stateText.Text=States.GetValueOrDefault(state,"状态待确认");
        var editable=!active && !submitting && !presetBusy;
        configuration.IsEnabled=presetRow.IsEnabled=editable;
        if(WorkflowConfigurationPage is Control workflowConfiguration)workflowConfiguration.IsEnabled=editable;
        if(WorkflowCustomRacesPage is Control workflowCustomRaces)workflowCustomRaces.IsEnabled=editable;
        if(workflowDeckPage is Control wd)wd.IsEnabled=editable;
        if(workflowStrategyTargetsPage is Control ws)ws.IsEnabled=editable;
        if(workflowCyclePage is Control wc)wc.IsEnabled=editable;
        midSkillSection.IsEnabled=editable;
        mode.IsEnabled=fixedMode==null&&editable;
        var selected=records.SelectedItem as Choice;
        var selectedBatch=!standaloneCutProfiles && IsCut && !string.IsNullOrEmpty(selected?.Path);
        var newCutBatch=!standaloneCutProfiles && IsCut && !active && !selectedBatch;
        cutOptions.IsEnabled=!selectedBatch;
        continuationSection.IsEnabled=decisionPreferencesSection.IsEnabled=editable && !selectedBatch;
        // Runtime AI status is read-only; only next-run options keep the lock.
        aiSection.IsEnabled=true;
        aiOptions.IsEnabled=editable && !selectedBatch;
        if(IsCut && !standaloneCutProfiles)recordNote.Text=selectedBatch ? "续跑沿用原批次参数；要更换角色或资源额度，请选择新建批次。" : "新建批次从当前第一回合接管；已有中断批次可选择后续跑。";
        var cut=snapshot["cut"] as JObject;
        if(newCutBatch)cut=null;
        if(IsCut && !active && selectedBatch && selected!.Path!=(string?)snapshot["run_root"])cut=selected.Cut;
        var freshSelectedBatch=selectedBatch && selected!.Path==(string?)snapshot["run_root"];
        var canResume=(freshSelectedBatch ? (bool?)cut?["can_resume"] : null) ?? selected?.CanResume ?? true;
        var ready=workflowLibrary!=null?(workflowLibrary.LibraryReady && workflowLibrary.MissingStrategy==null && workflowLibrary.StartBlockReason==null):(IsCut ? (standaloneCutProfiles ? CutCharacter!=null && (CutCharacter.Manual!=true || !string.IsNullOrWhiteSpace(cutName.Text)) : selectedBatch ? canResume : cutConfirmed.IsChecked==true)
            : CareerCharacter?.Manual!=true || !string.IsNullOrWhiteSpace(careerCharacterName.Text));
        // The shared snapshot may be idle while the UAF worker is running.
        // Never publish a transient L'Arc action bar before rendering UAF.
        if(!IsUafScenario)
        {
            var workflowCanResumeToken = flowSnapshot?["can_resume"];
            var sameWorkflowCutBatch = workflowRoot != null && string.Equals(workflowRoot, (string?)snapshot["run_root"], StringComparison.OrdinalIgnoreCase);
            var workflowCanResume = workflowRoot != null
                && workflowStatus is not ("completed" or "preserved")
                && (workflowCanResumeToken?.Type == JTokenType.Boolean
                    ? (bool)workflowCanResumeToken
                    : !sameWorkflowCutBatch || (bool?)cut?["can_resume"] != false);
            var legacyCareerCanResume = workflowRoot == null && !IsCut && currentRecord?["path"]?.Type == JTokenType.String
                && (bool?)currentRecord?["can_resume"] == true;
            if(workflowLibrary!=null) {
                resumeRecord.IsVisible=false;
                var canUnifiedResume=!active&&!ManualHandoffWaiting&&!ManualHandoffTerminal&&(workflowCanResume||legacyCareerCanResume);
                resumeUsesLegacyRecord=!workflowCanResume&&legacyCareerCanResume;
                resumeWorkflowSnapshot.IsVisible=canUnifiedResume;
                var flowExecMode=(string?)flowSnapshot?["execution_mode"];
                var isCycleResume=workflowCanResume&&(sieveCounts!=null||aceCounts!=null||flowExecMode=="cut");
                resumeWorkflowSnapshot.Content=isCycleResume?"继续本轮":"继续原局";
                resumeWorkflowSnapshot.IsEnabled=canUnifiedResume&&editable&&!busy&&!pending&&!NewCareerSelected(current);
                ToolTip.SetTip(resumeWorkflowSnapshot,resumeUsesLegacyRecord
                    ? (string?)currentRecord?["resume_reason"]??"续跑已保存的原局，不使用当前表单覆盖原设置。"
                    : (string?)flowSnapshot?["resume_reason"]??(isCycleResume
                        ? "沿用上次停机前的本轮配置、计数与资源额度继续运行。"
                        : "沿用上次停机前的原局配置继续运行，不新开局。"));
            } else {
                resumeUsesLegacyRecord=false;
                resumeWorkflowSnapshot.IsVisible=workflowCanResume&&!active&&!ManualHandoffWaiting&&!ManualHandoffTerminal;
                resumeWorkflowSnapshot.Content="继续原工作流";
                resumeWorkflowSnapshot.IsEnabled=resumeWorkflowSnapshot.IsVisible&&editable&&!busy&&!pending&&!NewCareerSelected(current);
                ToolTip.SetTip(resumeWorkflowSnapshot,(string?)flowSnapshot?["resume_reason"]??"沿用原工作流配置、次数和资源额度继续运行。");
                resumeRecord.IsVisible=pacerCenter&&!IsCut&&!active&&currentRecord?["path"]?.Type==JTokenType.String;
                resumeRecord.IsEnabled=editable&&!busy&&!pending&&!ManualHandoffWaiting&&!ManualHandoffTerminal&&(bool?)currentRecord?["can_resume"]==true;
                ToolTip.SetTip(resumeRecord,(string?)currentRecord?["resume_reason"]??"续跑已保存的原局，不使用当前表单覆盖原设置。");
            }
            continueFound.IsVisible=pacerCenter&&IsCut&&!active&&
                ((bool?)snapshot["can_continue_as_career"]??(bool?)currentRecord?["can_continue_as_career"]??false);
            continueFound.IsEnabled=editable&&!busy&&!pending;
            ToolTip.SetTip(continueFound,(string?)snapshot["career_handoff_reason"]??(string?)currentRecord?["career_handoff_reason"]??
                "沿用当前已找到切的原局与设置继续育成，不新开局。");
            var dateHandoff=(string?)ManualHandoff?["stage"]=="date";
            var handoffManualSkills=(bool?)(ManualHandoff?["intent"] as JObject)?["first_arc_manual_skills"]
                ??(string?)ManualHandoff?["stage"]=="first_arc";
            resumeManualHandoff.IsVisible=ManualHandoffWaiting&&((string?)ManualHandoff?["stage"] is "first_arc" or "date")&&!ManualHandoffTerminal;
            resumeManualHandoff.Content=handoffManualSkills?"技能已学完，继续本局":"已处理完，继续本局";
            resumeManualHandoff.IsEnabled=CanResumeManualHandoff(current);
            if(!HasHandoffChoice
                ||newCareerHandoffPoint!=HandoffPoint
                ||!string.Equals(newCareerHandoffRun,HandoffCareerRoot,StringComparison.OrdinalIgnoreCase)
                ||!string.Equals(newCareerHandoffEndpoint,current.Endpoint,StringComparison.OrdinalIgnoreCase)) {
                var wasApplying=applying;applying=true;
                try {newCareerAfterHandoff.IsChecked=false;newCareerHandoffRun=null;newCareerHandoffEndpoint=null;newCareerHandoffPoint=default;}
                finally {applying=wasApplying;}
            }
            newCareerAfterHandoff.IsVisible=HasHandoffChoice;
            newCareerAfterHandoff.IsEnabled=CanChooseNewCareer(current);
            manualHandoffStatus.IsVisible=ManualHandoffWaiting||ManualHandoffTerminal;
            var handoffStopped=(state is "idle" or "stopped") && (bool?)control?["tap_in_flight"]!=true;
            manualHandoffStatus.Text=ManualHandoffTerminal ? handoffStopped
                ? "末次凯旋门前已交还操作，本局脚本已结束，不会自动恢复。"
                : "末次凯旋门交接：等待后台确认停止，确认后再手动操作。" :
                resumeManualHandoff.IsEnabled ? handoffManualSkills?"首次凯旋门技能交接已停下。请在游戏中手动学技能，完成后点击“技能已学完，继续本局”。":"已到达日期停点。手动操作完成后，点击“已处理完，继续本局”。" :
                (string?)ManualHandoff?["stage"]=="final_arc" ? "末次凯旋门交接：等待后台确认停止。" :
                dateHandoff?"日期停点：等待后台确认安全暂停。":"首次凯旋门交接：等待后台确认安全暂停。";
            if(NewCareerSelected(current))manualHandoffStatus.Text="已选择新一轮；开始时先结束旧局脚本，确认连接释放后再按当前配置新建，不续跑旧局。";
            pause.Content=IsCut ? "暂停查看" : "暂停";
            stop.Content=IsCut ? "停止并保留" : "停止脚本";
            var freshCareer=NewCareerSelected(current);
            start.Content=freshCareer ? "开始新育成" :
                state=="paused" ? (standaloneCutProfiles ? (IsCut?"继续本轮":"继续当前局") : (IsCut?"继续识别":"继续育成")) :
                workflowLibrary?.LibraryReady==true ? (pacerCenter?"开始新一轮":"按所选配置开始新一轮") :
                standaloneCutProfiles ? (IsCut?"开始新一轮":"按当前配置开始") :
                IsCut ? (selectedBatch?"续跑本批次":"开始历史归档") : "开始育成";
            start.IsEnabled=endpointAllowed(current.Endpoint) && !submitting && !presetBusy && !busy && !pending
                &&(!(ManualHandoffWaiting||ManualHandoffTerminal)||freshCareer)
                &&(freshCareer?ready&&!current.DailyRunning:state=="paused" || (ready && !current.DailyRunning && state is "idle" or "stopped"));
            if(!pacerCenter) {
                if(start.IsEnabled){if(!start.Classes.Contains("Accent"))start.Classes.Add("Accent");start.FontWeight=FontWeight.SemiBold;}
                else{start.Classes.Remove("Accent");start.FontWeight=FontWeight.Normal;}
            }
            pause.IsEnabled=!submitting && state=="running";
            stop.IsEnabled=!submitting && active && state!="stop_requested";
            PrimaryRunStateChanged?.Invoke(start.Content?.ToString()??"开始运行",start.IsEnabled,active);
        }
        RenderManualPlan(current);
        runRoot=(string?)snapshot["run_root"];
        if(pacerCenter)RenderOverviewTop(cut,sieveCounts,aceCounts,workflowState.Obj("career_batch"),active,workflowStatus);
        var viewingOldBatch=!standaloneCutProfiles && IsCut && !active && selectedBatch && selected!.Path!=(string?)snapshot["run_root"];
        var record=viewingOldBatch || newCutBatch ? null : snapshot.Obj("record");
        var currentStopContext=viewingOldBatch||newCutBatch?null:snapshot["current_stop_context"] as JObject;
        var lastSegment=viewingOldBatch||newCutBatch?null:snapshot["last_segment_result"] as JObject;
        var stopPresentation=MaaUmaPacerStopReason.Resolve(cut,record,
            viewingOldBatch||newCutBatch?null:control,IsCut,active,currentStopContext,lastSegment);
        RenderContinuation(record.Obj("continuation"));
        var runtime=viewingOldBatch || newCutBatch ? null : control.Obj("runtime");
        var activeNode=workflowState.Str("active_node");
        var stage=WorkflowStage(flowSnapshot,activeNode,active,state=="running");
        career.IsVisible=!pacerCenter || stage!=null;
        career.Text=stage ?? (IsCut ? "历史归档 · 凯旋门" : runRoot == null ? "等待读取当前育成" : "当前局 · 凯旋门");
        var before=record.Obj("last_turn").Obj("before");
        date.Text=$"已推进 {record?["actions_completed"] ?? "—"} 步 · 当前回合 {runtime?["turn"] ?? record?["next_turn"] ?? "—"} · {Period(before?["period"])}";
        var currentStats=before.Obj("current_stats");
        stats.Text=string.Join("    ",new[] { ("speed","速度"), ("stamina","耐力"), ("power","力量"), ("guts","毅力"), ("wisdom","智力") }.Select(pair=>$"{pair.Item2} {currentStats?[pair.Item1] ?? "—"}"));
        if(pacerCenter) UpdateOverviewProgressBars(record, runtime, currentStats);
        action.Text=control.Str("last_error") ?? control.Obj("last_result").Str("reason")
            ?? (string?)record?["stop_reason"] ?? (state=="running" ? "当前任务正在运行。" : "等待本局运行记录");
        if(newCutBatch)action.Text="新批次待开始";
        var continuationPauseNote=FormatContinuationNote(runtime?["note"] as JObject);
        ObserveRuntimeClock(current,runtime);
        if(showCutRuntime) {
            var status=(string?)cut?["status"] ?? "ready";
            cutProgress.Text=$"第 {cut?["attempts"] ?? 0} / {cut?["max_attempts"] ?? cutAttempts.Text} 局 · 已完成 {cut?["completed_attempts"] ?? 0} 局";
            cutTiming.Text=$"已完成局平均 {Duration(cut?["avg_attempt_seconds"])} · 最近一局 {Duration(cut?["last_attempt_seconds"])}";
            cutCheck.Text=$"查切 {cut?["checks"] ?? 0} 次 · 最近结果：{cut?["last_check_result"] ?? "待检查"}";
            cutResources.Text=$"本批次用量（含未确认预留）：TP 药 {cut?["tp_items_reserved"] ?? 0} 瓶 / {cut?["max_tp_items"] ?? cutItems.Text} · 萝卜 {cut?["carrots_reserved"] ?? 0} / {cut?["max_carrots"] ?? cutCarrots.Text}";
            if(standaloneCutProfiles)cutResources.Text=cutResources.Text.Replace("本批次用量","本轮用量");
            cutNotification.Text=$"通知：{cut?["notification"] ?? "未发送"}";
            if(!active)stateText.Text=status=="unknown" && freshSelectedBatch && canResume
                ? "状态待重新检查 · 本局已保留" : CutStates.GetValueOrDefault(status,"状态待确认");
            if(standaloneCutProfiles && !active)stateText.Text=status=="route_failed" ? "本轮中断 · 再开始会重新计数" : stateText.Text?.Replace("本批次","本轮");
            if(runtime?["note"] is JValue note && !string.IsNullOrEmpty((string?)note))action.Text=(string)note!;
            else if(continuationPauseNote.Length>0)action.Text=continuationPauseNote;
            else if(!active && cut?["stop_reason"] is JValue why)action.Text=(string?)why ?? action.Text;
        }
        if(stopPresentation.CurrentFlow)action.Text=stopPresentation.Message.Length>0?stopPresentation.Message:stopPresentation.Reason;
        else if(!active && continuationPauseNote.Length>0)action.Text=continuationPauseNote;
        var previousText=MaaUmaPacerStopReason.PreviousText(stopPresentation);
        if(stopPresentation.PreviousReason.Length>0&&previousText=="上一育成段结果："+stopPresentation.PreviousReason) {
            var previousSummary=RuntimeText(stopPresentation.PreviousReason,step:true);
            lastSegmentText.Text=previousSummary.Length>0 ? "上一育成段结果："+previousSummary : "";
        }
        else lastSegmentText.Text=previousText;
        lastSegmentText.IsVisible=lastSegmentText.Text.Length>0;
        lastSegmentText.Bind(TextBlock.ForegroundProperty,new DynamicResourceExtension("SukiLowText"));
        if(!stopPresentation.CurrentFlow && record?["error"] is JValue detail && !string.IsNullOrWhiteSpace((string?)detail))
            action.Text=$"{record?["stop_reason"]}：{detail}";
        if(!stopPresentation.CurrentFlow && standaloneCutProfiles && (string?)record?["stop_reason"]=="new_cycle_current_scene_unverified")
            action.Text="尚未识别到可接手的育成画面，本局已保留；请保持育成主页面稳定，无弹窗时可提交报告。";
        if(!stopPresentation.CurrentFlow && standaloneCutProfiles && (string?)record?["stop_reason"]=="cut_character_mismatch")
            action.Text="游戏当前角色与配置不一致，已保留当前育成。请核对角色后再开始。";
        if(commandError!=null)action.Text=commandError;
        hint.Text=bridge.CloseError ?? commandError ?? (busy || pending || current.DailyRunning && !active ? "同设备仍有日活或未完成记录，已阻止新启动。" :
            IsCut ? state=="pause_requested" ? "等显示“已暂停”后再查看游戏；继续时会重新识别当前页面。" :
                selectedBatch && !canResume ? (freshSelectedBatch ? (string?)cut?["resume_reason"] : selected?.ResumeReason) ?? "这份记录不能续跑；已保留游戏现场。" :
                cutDiscardFound.IsChecked==true ? "耐久测试已开启：有切通知受理后停止继续；手动停止仍保留当前局。" :
                "平时不保留截图；异常停机保留现场供复盘。有切或手动停止均保留当前局。" : "已有育成就继续；无育成按配置开局。暂停与停止由后台确认。");
        var originalAction=action.Text;
        var contextStep=StopReportField(currentStopContext,"step",120);
        var originalStep=viewingOldBatch || newCutBatch ? null : contextStep.Length>0?contextStep:control.Str("step") ?? (string?)runtime?["step"];
        var stepText=RuntimeText(originalStep,step:true);
        currentStep.IsVisible=stepText.Length>0;
        currentStep.Text=currentStep.IsVisible ? (active ? "当前步骤：" : "最后步骤：")+stepText : "";
        action.Text=RuntimeText(originalAction);
        log.Text=$"局号：{(runRoot==null ? "未开始" : System.IO.Path.GetFileName(runRoot))}\n{currentStep.Text}\n说明：{action.Text}\n"+
            $"原始流程节点：{activeNode ?? "—"}\n原始步骤：{originalStep ?? "—"}\n原始停止原因：{(stopPresentation.Reason.Length>0?stopPresentation.Reason:"—")}\n"+
            $"记录状态：{(stopPresentation.CurrentFlow?cut?["status"]:record?["summary_status"]) ?? "—"}\n原始信息：{originalAction ?? "—"}";

        var reportEntry=stopPresentation.CurrentFlow&&!stopPresentation.CurrentSegmentDiagnostics?null:record?["entry_diagnostics"] as JObject;
        if(reportEntry!=null)log.Text+="\n接手识别："+StopReportField(reportEntry,"safe_reason")+
            "\n比赛识别："+StopReportField(reportEntry,"race_reason");
        var reportStop=stopPresentation.CurrentFlow&&!stopPresentation.CurrentSegmentDiagnostics?null:record?["stop_diagnostics"] as JObject;
        if(StopReportFlag(reportStop,"not_recorded")) {
            action.Text+=" 该次停止未保存完整读数。";
            log.Text+="\n停止诊断：该次停止未保存完整读数。";
        }
        if(reportStop?["larc_adaptation"] is JObject reportAdaptation) {
            var priorTurn=StopReportFlag(reportStop,"source_is_prior_turn");
            var uncertain=priorTurn || StopReportFlag(reportStop,"not_recorded");
            log.Text+=uncertain ? "\n最近保存适应性细分（未确认等同停机现场）：" : "\n本次适应性细分：";
            log.Text+=StopReportArray(reportAdaptation["errors"],6,80);
        }
        stopReportAvailable=pacerCenter && !viewingOldBatch && !newCutBatch &&
            (stopPresentation.Reason.Length>0 || stopPresentation.PreviousReason.Length>0 || StopReportField(record,"error").Length>0 ||
             StopReportField(control,"last_error").Length>0);
        log.Text+="\n当前说明来源："+stopPresentation.Source+"\n当前异常："+(stopPresentation.ReportableFailure?"是":"否");
        if(stopPresentation.PreviousReason.Length>0)log.Text+="\n"+MaaUmaPacerStopReason.PreviousText(stopPresentation)+"\n上一育成段原始结果："+stopPresentation.PreviousReason;
        submitStopReport.IsEnabled=stopReportAvailable&&!stopReportBusy;
        exportStopDiagnostics.RefreshAvailability();
        if(pacerCenter && !IsUafScenario) UpdateOverviewStatus(current,state,active,busy,pending,ready);
        if(IsUafScenario) ApplyUafOverviewRender(current);else if(pacerCenter)RenderOtherDashboard();
    }

    private void RenderOverviewTop(JObject? cut,JObject? sieveCounts,JObject? aceCounts,JObject? careerBatch,bool active,string? workflowStatus)
    {
        if(!IsCut && careerBatch?["max_careers"] is JValue {Type:JTokenType.Integer} batchLimit && (int)batchLimit>1) {
            var started=(int?)careerBatch["started"]??0;
            var completed=(int?)careerBatch["completed"]??0;
            var position=started>0?$"第 {started} / {batchLimit} 局":$"计划 {batchLimit} 局";
            overviewProgress.Text=$"普通育成 · {position} · 已完成 {completed} 局";
        }
        else if(IsCut&&cut?["attempts"] is JValue attempts&&cut["max_attempts"] is JValue maximum) {
            var result=aceCounts!=null?$"已毕业 {aceCounts["graduated"] ?? 0} 只":sieveCounts==null?$"已完成 {cut["completed_attempts"] ?? 0} 局":$"成品 {sieveCounts["completed"] ?? 0} 局";
            overviewProgress.Text=$"本轮第 {attempts} / {maximum} 局 · {result}";
        }
        else if(runRoot==null)overviewProgress.Text=active?"本轮 · 等待读取局数":"本轮 · 尚未开始";
        else if(IsCut)overviewProgress.Text="本轮 · 等待读取局数";
        else overviewProgress.Text=workflowStatus=="completed"?"普通育成 · 已完成本局":"普通育成 · 本轮 1 局";

        var settings=runRoot!=null&&string.Equals((string?)currentRecord?["path"],runRoot,StringComparison.OrdinalIgnoreCase)
            ? currentRecord?["settings"] as JObject : null;
        if(IsCut)settings=settings?["cut"] as JObject;
        overviewEquipment.IsVisible=settings!=null;
        if(settings!=null)overviewEquipment.Text="本局记录 · "+UmaWorkflowLibraryView.EquipmentText(settings,careerCharacters);
    }
}
