using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    private bool onSetupPage;
    internal void ShowReviewPanel(bool visible)
    {
        onSetupPage=visible;
        summary.IsVisible=!visible || StartBlockReason!=null || MissingStrategy!=null;
    }
    internal sealed record PlanLine(string Title,string Value,int Section,string[]? Details=null);
    internal sealed record ReviewData(string Title,string Name,string Detail,string Cost,bool Warn,PlanLine[] Plan,PlanLine[] Resources);
    internal ReviewData ReviewPlan()
    {
        if(!initialized || !HasValidSelection() || needsPurpose)
            return new("等待选择方案",ScenarioName,StartBlockReason??"正在读取方案…","暂不可启动",true,[],[]);
        var doc=ResolveCurrentDocument();
        var dirty=HasPolishUnsavedChanges;
        var name=$"{SelectedConfigurationLabel}〔{TypeLabel(modeId)}〕";
        var title=dirty?"草稿 · 尚未保存":"下次启动";
        var detail=IsUaf?"开局前可核对本局的马娘、卡组、赛程与收尾方式。":dirty?"下列为草稿预览，启动前需确认。":"新开一轮时使用，续跑沿用原局。";
        if(!string.IsNullOrWhiteSpace(MissingStrategy)){
            title="策略暂不可用";detail="请切换策略或复制为基础方案。";
        }
        var items=new List<PlanLine>();
        var cost=new List<PlanLine>();
        if(doc.SelectToken("run_graph.nodes") is not JArray nodes ||
           !nodes.OfType<JObject>().Any(n=>n.Str("kind") is "cut" or "career"))
            return new(title,name,detail,"请检查流程",true,[],[]);
        var opt=PrimaryPhaseOptions(doc,out var cut);
        var setup=opt.Obj(cut?"cut":"setup");
        if(IsUaf){
            bool parent=modeId==ParentPlan;
            items.Add(new("策略",UafRunOptions.StrategyTitle(parent,opt),1,[UafRunOptions.StrategyId(parent,opt)]));
            items.Add(new("目标属性",string.Join("\u2009/\u2009",UafRunOptions.TargetValues(opt,parent)),1));
            var defRisk=UafRunOptions.DefaultRisk(parent,UafRunOptions.StrategyId(parent,opt)).ToString();
            var lastBet=parent ? UafLastBet.EnabledCaption(opt) : null;
            items.Add(new(lastBet==null?"训练失败率":"平时失败率",((string?)opt["failure_limit"]??defRisk)+"% 以内",2));
            if(lastBet!=null)items.Add(new("末练冒险",lastBet+" · 最高 50%",2));
            if(!parent)
            {
                var ptParts=new List<string>();
                if(opt["pt_weight"]?.Type is JTokenType.Float or JTokenType.Integer && (double)opt["pt_weight"]!>0.0)
                    ptParts.Add($"权重 {Math.Round((double)opt["pt_weight"]!,1):0.0}");
                if(opt["pt_target"]?.Type==JTokenType.Integer && (int)opt["pt_target"]!>=1000)
                    ptParts.Add($"目标 {(int)opt["pt_target"]!}");
                if(opt["extra_races"]?.Type==JTokenType.Boolean && (bool)opt["extra_races"]!)
                    ptParts.Add("烂回合加赛");
                if(ptParts.Count>0)items.Add(new("Pt 优先度",string.Join(" · ",ptParts),2));
            }
        }
        var eq=EquipmentText(setup);
        var pos=eq.LastIndexOf(" · ",StringComparison.Ordinal);
        items.Add(new("育成马娘",pos<0?eq:eq[..pos],0));
        items.Add(new("支援卡组",pos<0?"沿用当前卡组":eq[(pos+3)..],0));
        var parents=setup.Obj("parent_selection");
        string ParentName(string side){
            var row=parents.Obj(side);
            return row.Str("character_name")??row.Str("name")??(row?["entry_id"]!=null?"已指定":"沿用游戏");
        }
        items.Add(new("种马",IsUaf?"沿用游戏内自有种马":ParentName("left")+" / "+ParentName("right"),0));
        var career=(doc.SelectToken("policies.default.career_options") as JObject)??opt;
        if(modeId!="cut_preserve")AddRaceReview(items,career,setup.Str("character_id"));
        var timing=opt.Obj("mid_skill_learning");
        var dates=timing.Arr("dates")?.Count??0;
        var mid=timing.Bool("enabled")==true && dates>0 ? $"指定 {dates} 个日期":"未指定日期";
        if(polishPendingReaders.TryGetValue("mid_skills",out var readMid) && readMid().Any(k=>k.Contains("dates")))
            mid="日期待完善";
        if(IsUaf){
            int stops=(opt.SelectToken("manual_handoff.dates") as JArray)?.OfType<JObject>().Count(v=>(bool?)v["enabled"]!=false)??0;
            items.Add(new("人工交接",stops>0?$"{stops} 个日期":"未设置",2));
            items.Add(new("条件监控",opt.SelectToken("continuation.enabled")?.Value<bool>()==true?"开启":"关闭",2));
        }
        items.Add(new("中途学技",mid,4));
        if(modeId!="cut_preserve"){
            var auto=(bool?)career["terminal_skills"]!=false;
            var end=career.SelectToken("shared_skill_lists.terminal.name")?.ToString();
            var rule=career.Obj("arc_policy");
            var learn=rule.Bool("enabled")==true && (rule.Str("mode")=="tiered_ladder" ||
                (rule.Str("mode")==null && !string.IsNullOrWhiteSpace(rule.Str("ladder_preset_id"))))
                && (string?)rule?.SelectToken("stage_policy.terminal.mode")!="skip";
            items.Add(new("育成结束",!auto?"手动收尾":!learn?"仅自动收尾":end??"按清单学习",4));
        }

        var advanced=modeId is "ss_sieve_cycle" or "ace_career_cycle" or "cut_preserve" or "cut_then_career";
        if(advanced){
            var limits=doc.SelectToken("policies.default.cut_options.cut") as JObject;
            items.Add(new("整批尝试",$"最多 {limits?["max_attempts"]??1} 局",2));
            cost.Add(new("整批补给",$"TP 药 {limits?["max_tp_items"]??0} 瓶 · 萝卜 {limits?["max_carrots"]??0}",2));
        }else items.Add(new("连续育成",$"{CareerCount(doc)} 局",2));
        if(modeId==ParentPlan){
            var plan=FactorPlanPicker.EffectiveCareerPlan(career);
            var label=plan.Obj("factor_profile").Str("name")??"保留初次";
            items.Add(new("因子方案",label,4));
            cost.Add(new("因子重抽",RerollSummary(career),4));
        }
        if(IsUaf){
            cost.Insert(0,new("开局 TP","每局最多 30",2));
            cost.Insert(1,new("整轮补给",CareerRunSettings.RefillSummary(career),2));
            cost.Insert(2,new("重赛闹钟",CareerRunSettings.ClockSummary(career),5));
            return new(title,name,detail,$"UAF · 连续 {CareerCount(doc)} 局 · "+(modeId==ParentPlan?RerollSummary(career):"保留初次因子"),
                dirty,items.ToArray(),cost.ToArray());
        }
        var retry=opt.Obj("race_retry");
        var clock=retry==null?(!cut?"沿用原设置 · 已开":setup.Bool("debut_clock_retry")==true?"出道重赛":"关闭"):
            CareerRunSettings.ClockSummary(opt);
        cost.Add(new("重赛闹钟",clock,cut?2:5));
        return new(title,name,detail,string.Join("　",cost.Select(c=>c.Title+" "+c.Value)),dirty||MissingStrategy!=null,items.ToArray(),cost.ToArray());
    }

    private void AddRaceReview(List<PlanLine> items,JObject career,string? cardId)
    {
        var races=IsUaf?UmaCustomRaceCalendarEditor.UafProjection(cardId,career):UmaCustomRaceCalendarEditor.LarcProjection(career);
        if(races==null)
        {
            var reason=string.IsNullOrWhiteSpace(cardId)||cardId=="current"?"请先选择马娘":"暂无该衣装数据";
            items.Add(new("个人目标",$"待确认 · {reason}",0));
            return;
        }
        int section=5;
        items.Add(new("预计重赏",$"{races.Races.Length} 场 · G1 {races.G1} 场",section));
        items.Add(new("重赏构成",IsUaf?$"目标 {races.Target} 场 · 加赛 {races.Custom} 场":$"目标 {races.Target} 场 · 自选 {races.Custom} 场",section));
        if(races.Races.Length>0)
        {
            items.Add(new("场地",races.SurfaceText,section));
            items.Add(new("距离",races.DistanceText,section));
        }
        var extras=new List<string>();
        if(races.Debut>0)extras.Add($"出道战 {races.Debut} 场");
        if(races.Other>0)extras.Add($"非重赏 {races.Other} 场");
        if(extras.Count>0)items.Add(new("另计",string.Join(" · ",extras),section));
        if(IsUaf)
            items.Add(new("个人目标明细",races.Pending?"部分待确认":"仅供预览",-1,races.Details));
    }

    internal static string RerollSummary(JObject options, bool forceAutoFinish=false)
    {
        if(!forceAutoFinish && options.Bool("terminal_skills")==false)return "手动收尾";
        if(FactorPlanPicker.EffectiveCareerPlan(options,forceAutoFinish:forceAutoFinish) is not JObject plan)return "保留初次";
        if(FactorPlanPicker.EffectiveAttempts(plan)==0)return "不重抽";
        var flags=plan.Obj("reroll_sources");
        var parts=new List<string>();
        if(flags==null||flags.Bool("free")==true)parts.Add("免费");
        if((int?)plan["tp_budget"] is >0 && (flags==null||flags.Bool("tp")==true))parts.Add($"体力 ≤ {plan["tp_budget"]}");
        if((int?)plan["jewel_budget"] is >0 && (flags==null||flags.Bool("jewel")==true))parts.Add($"萝卜 ≤ {plan["jewel_budget"]}");
        return parts.Count==0?"仅评分":string.Join(" / ",parts);
    }
}
