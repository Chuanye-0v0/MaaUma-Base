using System;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Snapshot ordinary settings once, after committing the selected workflow.</summary>
internal static class CareerRunSettings
{
    internal static string ClockSummary(JObject config,bool defaultEnabled=false)
    {
        if(config["race_retry"] is not JObject clock)
            return defaultEnabled ? "沿用原重赛设置" : "关闭";
        var rescue=(bool?)clock["rescue_maiden"]==true?" · 补跑零胜战":"";
        if ((bool?)clock["enabled"]!=true)return "关闭"+rescue;
        var limit=(int?)clock["max_clock_uses"]??3;
        if(clock["rules"] is not JObject rules)return $"每局最多 {limit} 个"+rescue;
        var items=rules.Properties().Count(p=>(string?)p.Value=="clock");
        var free=rules.Properties().Count(p=>(string?)p.Value=="free");
        return (items>0?$"{items} 类可用 · 每局最多 {limit} 个":free>0?$"{free} 类仅免费":"未选择赛事")+rescue;
    }

    internal static JObject RefillSettings(JObject config)
    {
        var raw=config["tp_refill"] as JObject;
        int Limit(string key,int max,int fallback)
        {
            var token=raw?[key];
            if(token==null)return raw==null?fallback:0;
            return token.Type==JTokenType.Integer && int.TryParse(token.ToString(),out var n) && n>=0 && n<=max ? n : 0;
        }
        return new JObject {
            ["tp_items_enabled"]=raw?["tp_items_enabled"]?.Type==JTokenType.Boolean && (bool)raw["tp_items_enabled"]!,
            ["carrots_enabled"]=raw?["carrots_enabled"]?.Type==JTokenType.Boolean && (bool)raw["carrots_enabled"]!,
            ["max_tp_items"]=Limit("max_tp_items",1000,3), ["max_carrots"]=Limit("max_carrots",9999,0)
        };
    }

    internal static string RefillSummary(JObject config)
    {
        var r=RefillSettings(config);
        int bottles=(bool)r["tp_items_enabled"]!?(int)r["max_tp_items"]!:0;
        int carrots=(bool)r["carrots_enabled"]!?(int)r["max_carrots"]!:0;
        if(bottles+carrots==0)return "不自动补体，TP 不足时暂停";
        return $"TP 药 {bottles} 瓶 · 萝卜 {carrots} 个";
    }

    internal static int Count(JObject document)
    {
        int count=(int?)document.SelectToken("career_batch.max_careers")??1;
        return count is >=1 and <=1000?count:throw new InvalidDataException("连续育成局数须为 1 到 1000。");
    }

    internal static string Summary(JObject config,int careers,bool parent,bool manual,int tpLimit)
    {
        var timing=config["mid_skill_learning"] as JObject;
        bool midOn=(bool?)timing?["enabled"]==true;
        int dates=midOn?(timing?["dates"] as JArray)?.Count??0:0;
        var midExtras=new System.Collections.Generic.List<string>();
        if(midOn && (bool?)timing?["full_discount_trigger"]?["enabled"]==true)midExtras.Add("满折即学");
        if(midOn && (bool?)timing?["support_unique_trigger"]?["enabled"]==true)midExtras.Add("支援卡固有优先");
        string midLabel=midExtras.Count>0?$"中途学技 {dates} 个日期 · {string.Join(" · ",midExtras)}":$"中途学技 {dates} 个日期";
        var monitor=(bool?)config.SelectToken("continuation.enabled")==true?"开启":"关闭";
        string factor=!parent?"保留初次":manual?"手动收尾，不重抽":UmaWorkflowLibraryView.RerollSummary(config,forceAutoFinish:true);
        return $"本轮 {careers} 局    /    {midLabel}    /    条件监控 {monitor}"+Environment.NewLine
            +$"每局因子 · {factor}    /    每局开局最多 {tpLimit} TP · 整轮补给 {RefillSummary(config)} · 重赛 {ClockSummary(config)}";
    }

    internal static void Apply(JObject config,JObject request,int careers)
    {
        request.Remove("factor_plan");
        request.Remove("race_retry");
        if(config["race_retry"] is JObject retry)request["race_retry"]=retry.DeepClone();
        if(config["tp_refill"] is JObject)request["tp_refill"]=RefillSettings(config);
        request["career_batch"]=new JObject{["max_careers"]=careers};
        if(config["mid_skill_learning"] is JObject mid){
            request["mid_skill_learning"]=mid.DeepClone();
            if(config.SelectToken("shared_skill_lists.mid") is JObject common)
                request["mid_list"]=common.DeepClone();
            if(config["early_skill_allowlist"] is JArray allow)request["early_skill_allowlist"]=allow.DeepClone();
        }
        if(config["continuation"] is JObject continuation)request["continuation"]=continuation.DeepClone();
        if((string?)request["mode"]=="parent" && (string?)request["finish"]!="manual")
        {
            if(FactorPlanPicker.EffectiveCareerPlan(config,forceAutoFinish:true) is JObject factors)
                request["factor_plan"]=factors.DeepClone();
        }
        if(config["manual_handoff"] is JObject manual)request["manual_handoff"]=manual.DeepClone();
        request["conserve_energy"]=(bool?)config.SelectToken("event_preferences.conserve_energy")??true;
        // SharedSkillUse has already resolved the active mode and saved list
        // for this launch. Never copy special L'Arc policies or live list links.
        var preferences=config["event_preferences"] as JObject;
        if(preferences?["uaf_extra_practice"] is JValue {Type:JTokenType.Integer} practice && (int)practice is 1 or 2)
            request["uaf_extra_practice"]=(int)practice;
        if(preferences?["meal_gap"] is JValue {Type:JTokenType.Integer} mealGap && (int)mealGap is >=0 and <=120)
            request["meal_gap"]=(int)mealGap;
        if (preferences?["acupuncture_policy"] is JObject acupuncturePolicy)
            request["acupuncture_policy"] = acupuncturePolicy.DeepClone();
        else if (preferences?["acupuncture_choice"] is JValue { Type: JTokenType.Integer } acupunctureChoice)
            request["acupuncture_choice"] = acupunctureChoice.DeepClone();
        var mode=(string?)config.SelectToken("event_skill_hints.mode");
        var targets=preferences?["target_skills"] as JArray;
        var ignored=preferences?["ignored_skills"] as JArray;
        if (mode==null && (targets is { Count:>0 } || ignored is { Count:>0 })) mode="custom";
        if (mode!=null || preferences?["prioritize_target_routes"]!=null || preferences?["target_skill_break_chain_from"]!=null)
        {
            var hints=new JObject {
                ["mode"]=mode ?? "auto",
                ["prioritize_target_routes"]=(bool?)preferences?["prioritize_target_routes"] ?? true,
                ["target_skill_break_chain_from"]=(string?)preferences?["target_skill_break_chain_from"] ?? "senior_4_second"
            };
            // An intentionally empty list/custom selection must not inherit the terminal list.
            if (mode is "list" or "custom") {
                hints["target_skills"]=targets?.DeepClone() ?? new JArray();
                hints["ignored_skills"]=ignored?.DeepClone() ?? new JArray();
            }
            request["event_skill_preferences"]=hints;
        }
        if (preferences?["manual_choices"] is JObject choices)
            ApplyEventChoices(choices, request);
    }

    private static void ApplyEventChoices(JObject choices, JObject request)
    {
        var stories=new JObject();
        var personal=new JObject();
        var unsupported=0;
        foreach (var choice in choices.Properties())
        {
            if (choice.Value.Type!=JTokenType.Integer || !int.TryParse(choice.Value.ToString(),out var index)
                || index is <1 or >5)
            {
                unsupported++;
                continue;
            }
            // Character source IDs are opaque. Only the runner has the selected
            // outfit and the current event's option order to resolve them.
            if (Regex.IsMatch(choice.Name,@"\Aumaassistant:[0-9a-f]{16}\z"))
            {
                personal[choice.Name]=index;
                continue;
            }
            // Reviewed JP entries can have a different choice count in CN.
            // Do not infer story IDs from arbitrary numeric suffixes.
            var match=Regex.Match(choice.Name,@"\A(?:support:[0-9]+:story:)?([0-9]+)\z");
            if (!match.Success || !int.TryParse(match.Groups[1].Value,NumberStyles.None,CultureInfo.InvariantCulture,out var story))
            {
                unsupported++;
                continue;
            }
            var id=story.ToString(CultureInfo.InvariantCulture);
            if ((int?)stories[id] is int prior && prior!=index)
                throw new InvalidDataException($"事件 {id} 同时指定了第 {prior} 和第 {index} 项。请在「事件偏好」统一选项，或将重复项改为「自动选择」。");
            stories[id]=index;
        }
        request["event_choices"]=stories;
        if (personal.HasValues) request["personal_event_choices"]=personal;
        if (unsupported>0) request["unsupported_event_choice_count"]=unsupported;
    }
}
