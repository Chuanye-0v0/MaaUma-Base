using System;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public static partial class UmaWorkflowLibraryModel
{
    // New plans own a single workflow type. Old builds are split in the V2 store.
    internal static void SetPlanType(JObject build,string scenario,string purpose,bool resetSpend=true,bool newPlan=false)
    {
        if(!IsBuiltinMode(purpose) || (scenario!="larc" && (scenario!="uaf" || !IsPublicPurpose(purpose))))
            throw new InvalidOperationException("该剧本暂不支持此方案类型。");
        var settings=build["mode_settings"] as JObject;
        var recipe=build["recipe"] as JObject??new JObject();
        if(build["recipe"] is not JObject)build["recipe"]=recipe;
        var previous=build.Str("purpose_id");
        if(recipe["extra_options"] is JObject custom)
        {
            if(newPlan || scenario!="uaf" || build.Str("scenario_id")!="uaf")
                custom.Remove(UafAdvancedSettings.Key);
            else if(previous!=null && previous!=purpose)
                UafAdvancedSettings.DropRaceSwitch(custom);
            if(scenario=="uaf" && (newPlan || (previous!=null && previous!=purpose)))
                custom.Remove("extra_races");
        }
        if(newPlan || scenario!="uaf" || build.Str("scenario_id")!="uaf")
            (recipe["extra_options"] as JObject)?.Remove(UafRunOptions.RestartOnStallKey);
        // Never carry a training risk exception across purposes or scenarios.
        if(newPlan || scenario!="uaf" || purpose!="parent_career" ||
            (previous!=null && previous!=purpose) || (build.Str("scenario_id") is string prior && prior!=scenario))
            (recipe["extra_options"] as JObject)?.Remove(UafLastBet.Key);
        // New UAF parents opt in explicitly. Retain old same-purpose imports and copies, even without an ID.
        if(scenario=="uaf" && (newPlan || (previous!=null && previous!=purpose)))
        {
            if(purpose=="parent_career")
            {
                var extra=recipe["extra_options"] as JObject ?? new JObject();
                extra["uaf_strategy_id"]=UafRunOptions.StrategyChoices(true)[0].Id;
                recipe["extra_options"]=extra;
            }
            else (recipe["extra_options"] as JObject)?.Remove("uaf_strategy_id");
        }
        var setting=previous!=null && previous!=purpose ? null : settings?[purpose] as JObject;
        setting=(JObject)(setting??DefaultModeSettings()[purpose]!).DeepClone();
        if(purpose=="parent_career" && setting["factor_plan"] is not JObject && recipe["factor_plan"] is JObject old)
            setting["factor_plan"]=old.DeepClone();
        recipe.Remove("factor_plan");
        (recipe["extra_options"] as JObject)?.Remove("factor_plan");
        if(purpose!="parent_career")setting.Remove("factor_plan");
        build["purpose_id"]=purpose;
        build["scenario_id"]=scenario;
        build["mode_settings"]=new JObject{[purpose]=setting};
        if(!resetSpend)return;
        FactorPlanPicker.ClearTransferSpend(build);
        foreach(var p in setting.Descendants().OfType<JProperty>().Where(p=>p.Name is "max_tp_items" or "max_carrots").ToList())
            p.Value=0;
        if(setting["career_batch"] is JObject batch)batch["max_careers"]=1;
    }
    internal static string ImportedPurpose(JObject source)
    {
        if(source["purpose_id"] is JValue type && type.Type==JTokenType.String)return (string)type!;
        return source.SelectToken("recipe.factor_plan") is JObject ||
               source.SelectToken("mode_settings.parent_career.factor_plan") is JObject ? "parent_career":"direct_career";
    }
}
