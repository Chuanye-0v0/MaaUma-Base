using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public static partial class UmaWorkflowLibraryModel
{
    private static JToken? StripPhaseHorizon(JToken? larcPolicy, string phase)
    {
        if (larcPolicy is not JObject obj) return larcPolicy?.DeepClone();
        var cleaned = (JObject)obj.DeepClone();
        var defHorizon = phase == "cut" ? "junior_cutoff_discard" : "full_career";
        if (string.Equals((string?)cleaned["ss_planning_horizon"], defHorizon, StringComparison.Ordinal))
            cleaned.Remove("ss_planning_horizon");
        return cleaned;
    }

    private static JObject CleanCycleBudget(JObject? rawCut, JObject defaultsBudget)
    {
        var budget = new JObject();
        if (rawCut != null)
        {
            foreach (var key in new[] { "max_attempts", "max_tp_items", "max_carrots", "refill_operation_limit" })
            {
                if (rawCut.Property(key) == null) continue;
                var val = rawCut[key]!;
                if (key == "max_carrots" && val.Type == JTokenType.Null)
                    budget[key] = 0;
                else
                    budget[key] = val.DeepClone();
            }
        }
        foreach (var prop in defaultsBudget.Properties())
            if (budget.Property(prop.Name) == null)
                budget[prop.Name] = prop.Value.DeepClone();
        return budget;
    }

    private static JObject CompileCareerOptionsV2(JObject recipe, JObject setting, JObject? overrides = null)
    {
        var options = new JObject();
        if (recipe["setup"] is JObject setup)
            options["setup"] = setup.DeepClone();
        foreach (var key in RecipeTopKeys)
        {
            if (recipe.Property(key) == null) continue;
            options[key] = key == "larc_policy"
                ? (StripPhaseHorizon(recipe[key], "career") ?? JValue.CreateNull())
                : recipe[key]!.DeepClone();
        }
        if (recipe["extra_options"] is JObject extra)
        {
            foreach (var p in extra.Properties())
                if (options.Property(p.Name) == null && !CareerModeOnlyKeys.Contains(p.Name))
                    options[p.Name] = p.Value.DeepClone();
        }
        if (setting.Property("manual_handoff") != null)
            options["manual_handoff"] = setting["manual_handoff"]!.DeepClone();
        if (setting.Property("manual_pause_dates") != null)
            options["manual_pause_dates"] = setting["manual_pause_dates"]!.DeepClone();
        if (setting.Property("continuation") != null)
            options["continuation"] = setting["continuation"]!.DeepClone();
        if (overrides != null)
        {
            foreach (var p in overrides.Properties())
                options[p.Name] = p.Name == "larc_policy"
                    ? (StripPhaseHorizon(p.Value, "career") ?? JValue.CreateNull())
                    : p.Value.DeepClone();
        }
        if (options.Property("larc_policy") == null)
            options["larc_policy"] = JValue.CreateNull();
        return options;
    }

    private static JObject CompileCutOptionsV2(JObject recipe, JObject setting)
    {
        var options = new JObject();
        foreach (var key in RecipeTopKeys)
        {
            if (key is "decision_preferences" or "event_preferences" or "ai_options") continue;
            if (CareerPhaseOnlyKeys.Contains(key) && !SharedSkillUse.CutUsesTiming(recipe,key)) continue;
            if (recipe.Property(key) == null) continue;
            options[key] = key == "larc_policy"
                ? (StripPhaseHorizon(recipe[key], "cut") ?? JValue.CreateNull())
                : recipe[key]!.DeepClone();
        }
        if (recipe["extra_options"] is JObject extra)
        {
            foreach (var p in extra.Properties())
                if (options.Property(p.Name) == null && !CareerPhaseOnlyKeys.Contains(p.Name) && !CareerModeOnlyKeys.Contains(p.Name) && p.Name != "cut")
                    options[p.Name] = p.Value.DeepClone();
        }
        if (options.Property("larc_policy") == null)
            options["larc_policy"] = JValue.CreateNull();

        var cutInner = new JObject();
        if (recipe["setup"] is JObject setup)
        {
            foreach (var k in SetupKeys)
                if (setup.Property(k) != null)
                    cutInner[k] = setup[k]!.DeepClone();
        }
        if (setting["cut_params"] is JObject cutParams)
        {
            foreach (var p in cutParams.Properties())
                if (!CutInnerSharedKeys.Contains(p.Name) && p.Name != "continuation")
                    cutInner[p.Name] = p.Value.DeepClone();
        }
        foreach (var shared in new[] { "decision_preferences", "event_preferences", "ai_options" })
        {
            if (recipe[shared] is { Type: not JTokenType.Null } tok)
                cutInner[shared] = tok.DeepClone();
        }
        if (setting["continuation"] is { Type: not JTokenType.Null } cont)
            cutInner["continuation"] = cont.DeepClone();
        options["cut"] = cutInner;
        return options;
    }

    public static JObject CompileV2(JObject build, string modeId, JObject? builtinTemplates = null)
    {
        if (!IsBuiltinMode(modeId))
            throw new InvalidOperationException("未知内置育成模式：" + modeId);
        var templateId = modeId == "parent_career" ? "direct_career" : modeId;
        var tpl = (builtinTemplates?[templateId] as JObject)?.DeepClone() as JObject ?? DefaultBuiltinTemplate(templateId);
        var recipe = build["recipe"] as JObject ?? new JObject();
        var defAll = DefaultModeSettings();
        var setting = ((build.Obj("mode_settings").Obj(modeId)) ?? (defAll[modeId] as JObject))?.DeepClone() as JObject ?? new JObject();

        if (setting["doc_extensions"] is JObject ext)
        {
            foreach (var p in ext.Properties())
                if (!DocReservedKeys.Contains(p.Name))
                    tpl[p.Name] = p.Value.DeepClone();
        }

        var nodes = (tpl.Obj("run_graph").Arr("nodes") ?? new JArray()).OfType<JObject>().ToArray();
        var policies = tpl["policies"] as JObject ?? (JObject)(tpl["policies"] = new JObject());
        var defPolicy = policies["default"] as JObject ?? (JObject)(policies["default"] = EmptyPolicy());

        tpl["scenario_id"] = (string?)build["scenario_id"] ?? "larc";
        tpl["purpose_id"] = modeId;
        if (IsPublicPurpose(modeId))
        {
            defPolicy["career_options"] = CompileCareerOptionsV2(recipe, setting);
            if (modeId == "parent_career")
            {
                tpl["id"] = modeId;
                tpl["label"] = "历战种马";
                tpl["template_id"] = "direct_career";
                var opts = (JObject)defPolicy["career_options"]!;
                opts.Remove("factor_plan");
                opts.Remove("factor_plan_disabled");
                if (build.Str("purpose_id")=="parent_career" && setting["factor_plan"] is JObject plan) opts["factor_plan"] = plan.DeepClone();
                if (build.Str("purpose_id")=="parent_career" && (bool?)setting["factor_plan_disabled"]==true) opts["factor_plan_disabled"] = true;
            }
            defPolicy["cut_options"] = new JObject();
            if (setting["career_batch"] is JObject batch)
            {
                var maxC = (int?)batch["max_careers"] ?? 1;
                if (maxC != 1 || batch.Count > 1)
                    tpl["career_batch"] = batch.DeepClone();
            }
        }
        else if (modeId == "cut_preserve")
        {
            defPolicy["cut_options"] = CompileCutOptionsV2(recipe, setting);
            defPolicy["career_options"] = new JObject();
            var screen = nodes.FirstOrDefault(n => (string?)n["id"] == "screen") ?? nodes.FirstOrDefault(n => (string?)n["kind"] == "cut");
            if (screen != null)
            {
                if (setting.Property("screening") != null) screen["screening"] = setting["screening"]!.DeepClone();
                if (setting.Property("check_at") != null) screen["check_at"] = setting["check_at"]!.DeepClone();
            }
        }
        else if (modeId == "cut_then_career")
        {
            defPolicy["cut_options"] = CompileCutOptionsV2(recipe, setting);
            defPolicy["career_options"] = CompileCareerOptionsV2(recipe, setting, setting["grow_overrides"] as JObject);
            var screen = nodes.FirstOrDefault(n => (string?)n["id"] == "screen") ?? nodes.FirstOrDefault(n => (string?)n["kind"] == "cut");
            if (screen != null)
            {
                if (setting.Property("screening") != null) screen["screening"] = setting["screening"]!.DeepClone();
                if (setting.Property("check_at") != null) screen["check_at"] = setting["check_at"]!.DeepClone();
            }
        }
        else if (modeId == "ss_sieve_cycle")
        {
            defPolicy["career_options"] = CompileCareerOptionsV2(recipe, setting);
            var budget = CleanCycleBudget(setting["cycle_budget"] as JObject, (JObject)defAll["ss_sieve_cycle"]!["cycle_budget"]!);
            defPolicy["cut_options"] = new JObject { ["cut"] = budget };
            var grow = nodes.FirstOrDefault(n => (string?)n["id"] == "grow") ?? nodes.FirstOrDefault(n => n.Property("ss_sieve") != null);
            if (grow != null)
                grow["ss_sieve"] = (setting["ss_sieve"] as JObject ?? (JObject)defAll["ss_sieve_cycle"]!["ss_sieve"]!).DeepClone();
        }
        else if (modeId == "ace_career_cycle")
        {
            defPolicy["career_options"] = CompileCareerOptionsV2(recipe, setting);
            var budget = CleanCycleBudget(setting["cycle_budget"] as JObject, (JObject)defAll["ace_career_cycle"]!["cycle_budget"]!);
            defPolicy["cut_options"] = new JObject { ["cut"] = budget };
            var grow = nodes.FirstOrDefault(n => (string?)n["id"] == "grow") ?? nodes.FirstOrDefault(n => n.Property("ace_cycle") != null);
            if (grow != null)
                grow["ace_cycle"] = (setting["ace_cycle"] as JObject ?? (JObject)defAll["ace_career_cycle"]!["ace_cycle"]!).DeepClone();
        }

        // Also isolate previously imported recipes that bypassed SetPlanType.
        if(tpl.Str("scenario_id")!="uaf")
            foreach(var policy in policies.Properties().Select(p=>p.Value).OfType<JObject>())
            {
                (policy["career_options"] as JObject)?.Remove(UafRunOptions.RestartOnStallKey);
                (policy["cut_options"] as JObject)?.Remove(UafRunOptions.RestartOnStallKey);
            }
        if(modeId!="parent_career")
            foreach(var policy in policies.Properties().Select(p=>p.Value).OfType<JObject>())
            {
                (policy["career_options"] as JObject)?.Remove("factor_plan");
                (policy["career_options"] as JObject)?.Remove("factor_plan_disabled");
            }
        return tpl;
    }

    private static void CaptureRecipeFromCareerOptions(JObject careerOpts, JObject recipe)
    {
        if (careerOpts["setup"] is JObject setup)
            recipe["setup"] = setup.DeepClone();
        foreach (var key in RecipeTopKeys)
        {
            if (careerOpts.Property(key) == null)
                recipe.Remove(key);
            else
                recipe[key] = key == "larc_policy"
                    ? (StripPhaseHorizon(careerOpts[key], "career") ?? JValue.CreateNull())
                    : careerOpts[key]!.DeepClone();
        }
        var known = new HashSet<string>(RecipeTopKeys, StringComparer.Ordinal);
        foreach (var k in CareerModeOnlyKeys) known.Add(k);
        var extras = new JObject();
        foreach (var p in careerOpts.Properties())
            if (!known.Contains(p.Name))
                extras[p.Name] = p.Value.DeepClone();
        if (extras.Count > 0) recipe["extra_options"] = extras;
        else recipe.Remove("extra_options");
    }

    private static void CaptureGrowOptions(JObject careerOpts, JObject recipe, JObject setting,
        JObject previousGrow, string? editedKind)
    {
        var overrides = setting["grow_overrides"] as JObject;
        var split = overrides is { Count: > 0 };
        foreach (var key in RecipeTopKeys)
        {
            var wasOverridden = overrides?.Property(key) != null;
            if (!wasOverridden && (CareerPhaseOnlyKeys.Contains(key)
                || (!split && key is "running_style" or "race_running_styles")))
            {
                if (careerOpts.Property(key) == null) recipe.Remove(key);
                else recipe[key] = careerOpts[key]!.DeepClone();
                continue;
            }
            // Only persist edits belonging to the grow step. An untouched
            // projected field must not become an override on a normal save.
            var changed = !JToken.DeepEquals(previousGrow[key], careerOpts[key]);
            var keepIndependent = split && editedKind == "cut" && !wasOverridden
                && previousGrow.Property(key) != null && !JToken.DeepEquals(previousGrow[key], recipe[key]);
            if (!changed && !keepIndependent) continue;
            var value = careerOpts[key];
            if (value == null)
            {
                overrides?.Remove(key);
                continue;
            }
            overrides ??= (JObject)(setting["grow_overrides"] = new JObject());
            overrides[key] = key == "larc_policy"
                ? (StripPhaseHorizon(value, "career") ?? JValue.CreateNull())
                : value.DeepClone();
        }
        if (overrides is { Count: 0 }) setting.Remove("grow_overrides");
    }

    private static void CaptureRecipeFromCutOptions(JObject cutOpts, JObject recipe)
    {
        var cutInner = cutOpts["cut"] as JObject ?? new JObject();
        var setup = new JObject();
        foreach (var k in SetupKeys)
            if (cutInner.Property(k) != null)
                setup[k] = cutInner[k]!.DeepClone();
        recipe["setup"] = setup;

        foreach (var key in RecipeTopKeys)
        {
            if (key is "decision_preferences" or "event_preferences" or "ai_options")
            {
                var tok = cutOpts[key] ?? cutInner[key];
                if (tok == null) recipe.Remove(key);
                else recipe[key] = tok.DeepClone();
                continue;
            }
            if (CareerPhaseOnlyKeys.Contains(key) && !SharedSkillUse.CutUsesTiming(cutOpts,key))
                continue; // Never drop career-only keys (custom_races, arc_policy, mid_skill_learning, etc.) when editing a cut node.
            if (cutOpts.Property(key) == null) recipe.Remove(key);
            else recipe[key] = key == "larc_policy"
                ? (StripPhaseHorizon(cutOpts[key], "cut") ?? JValue.CreateNull())
                : cutOpts[key]!.DeepClone();
        }
    }

    public static void CaptureV2(JObject build, string modeId, JObject editedDoc, string? editedKind = null)
    {
        if (!IsBuiltinMode(modeId))
            throw new InvalidOperationException("未知内置育成模式：" + modeId);
        var recipe = build["recipe"] as JObject ?? (JObject)(build["recipe"] = new JObject { ["setup"] = new JObject() });
        var ms = build["mode_settings"] as JObject ?? (JObject)(build["mode_settings"] = DefaultModeSettings());
        var defAll = DefaultModeSettings();
        var setting = ms[modeId] as JObject ?? (JObject)(ms[modeId] = defAll[modeId]!.DeepClone());

        var defPolicy = editedDoc.Obj("policies").Obj("default") ?? new JObject();
        var careerOpts = defPolicy["career_options"] as JObject ?? new JObject();
        var cutOpts = defPolicy["cut_options"] as JObject ?? new JObject();
        var cutInner = cutOpts["cut"] as JObject ?? new JObject();
        var nodes = (editedDoc.Obj("run_graph").Arr("nodes") ?? new JArray()).OfType<JObject>().ToArray();

        if (IsPublicPurpose(modeId))
        {

            CaptureRecipeFromCareerOptions(careerOpts, recipe);
            recipe.Remove("factor_plan");
            recipe.Remove("factor_plan_disabled");
            if (modeId == "parent_career")
            {
                if (careerOpts["factor_plan"] is JObject plan) setting["factor_plan"] = plan.DeepClone();
                else setting.Remove("factor_plan");
                if ((bool?)careerOpts["factor_plan_disabled"] == true) setting["factor_plan_disabled"] = true;
                else setting.Remove("factor_plan_disabled");
            }
            if (editedDoc["career_batch"] is JObject batch)
                setting["career_batch"] = batch.DeepClone();
            else
                setting["career_batch"] = new JObject { ["max_careers"] = 1 };
            if (careerOpts.Property("manual_handoff") != null) setting["manual_handoff"] = careerOpts["manual_handoff"]!.DeepClone();
            else setting.Remove("manual_handoff");
            if (careerOpts.Property("manual_pause_dates") != null) setting["manual_pause_dates"] = careerOpts["manual_pause_dates"]!.DeepClone();
            else setting.Remove("manual_pause_dates");
            if (careerOpts.Property("continuation") != null) setting["continuation"] = careerOpts["continuation"]!.DeepClone();
            else setting.Remove("continuation");
        }
        else if (modeId == "ss_sieve_cycle")
        {
            CaptureRecipeFromCareerOptions(careerOpts, recipe);
            var grow = nodes.FirstOrDefault(n => (string?)n["id"] == "grow") ?? nodes.FirstOrDefault(n => n.Property("ss_sieve") != null);
            if (grow?["ss_sieve"] is JObject ss) setting["ss_sieve"] = ss.DeepClone();
            setting["cycle_budget"] = CleanCycleBudget(cutInner, (JObject)defAll["ss_sieve_cycle"]!["cycle_budget"]!);
            if (careerOpts.Property("manual_handoff") != null) setting["manual_handoff"] = careerOpts["manual_handoff"]!.DeepClone();
            else setting.Remove("manual_handoff");
            if (careerOpts.Property("manual_pause_dates") != null) setting["manual_pause_dates"] = careerOpts["manual_pause_dates"]!.DeepClone();
            else setting.Remove("manual_pause_dates");
            if (careerOpts.Property("continuation") != null) setting["continuation"] = careerOpts["continuation"]!.DeepClone();
            else setting.Remove("continuation");
        }
        else if (modeId == "ace_career_cycle")
        {
            CaptureRecipeFromCareerOptions(careerOpts, recipe);
            var grow = nodes.FirstOrDefault(n => (string?)n["id"] == "grow") ?? nodes.FirstOrDefault(n => n.Property("ace_cycle") != null);
            if (grow?["ace_cycle"] is JObject ace) setting["ace_cycle"] = ace.DeepClone();
            setting["cycle_budget"] = CleanCycleBudget(cutInner, (JObject)defAll["ace_career_cycle"]!["cycle_budget"]!);
            if (careerOpts.Property("manual_handoff") != null) setting["manual_handoff"] = careerOpts["manual_handoff"]!.DeepClone();
            else setting.Remove("manual_handoff");
            if (careerOpts.Property("manual_pause_dates") != null) setting["manual_pause_dates"] = careerOpts["manual_pause_dates"]!.DeepClone();
            else setting.Remove("manual_pause_dates");
            if (careerOpts.Property("continuation") != null) setting["continuation"] = careerOpts["continuation"]!.DeepClone();
            else setting.Remove("continuation");
        }
        else if (modeId == "cut_preserve")
        {
            CaptureRecipeFromCutOptions(cutOpts, recipe);
            var cutParams = new JObject();
            foreach (var p in cutInner.Properties())
                if (!CutInnerSharedKeys.Contains(p.Name) && p.Name != "continuation")
                    cutParams[p.Name] = p.Value.DeepClone();
            setting["cut_params"] = cutParams;
            if (cutInner.Property("continuation") != null) setting["continuation"] = cutInner["continuation"]!.DeepClone();
            else setting.Remove("continuation");
            var screen = nodes.FirstOrDefault(n => (string?)n["id"] == "screen") ?? nodes.FirstOrDefault(n => (string?)n["kind"] == "cut");
            if (screen?.Property("screening") != null) setting["screening"] = screen["screening"]!.DeepClone();
            else setting.Remove("screening");
            if (screen?["check_at"] is JToken cat && (string?)cat != "cut_checkpoint") setting["check_at"] = cat.DeepClone();
            else setting.Remove("check_at");
        }
        else if (modeId == "cut_then_career")
        {
            var previousGrow = CompileCareerOptionsV2(recipe, setting, setting["grow_overrides"] as JObject);
            if (editedKind == "career")
            {
                CaptureGrowOptions(careerOpts, recipe, setting, previousGrow, editedKind);
                if (careerOpts.Property("manual_handoff") != null) setting["manual_handoff"] = careerOpts["manual_handoff"]!.DeepClone();
                else setting.Remove("manual_handoff");
                if (careerOpts.Property("manual_pause_dates") != null) setting["manual_pause_dates"] = careerOpts["manual_pause_dates"]!.DeepClone();
                else setting.Remove("manual_pause_dates");
            }
            else
            {
                CaptureRecipeFromCutOptions(cutOpts, recipe);
                CaptureGrowOptions(careerOpts, recipe, setting, previousGrow, editedKind);
                var cutParams = new JObject();
                foreach (var p in cutInner.Properties())
                    if (!CutInnerSharedKeys.Contains(p.Name) && p.Name != "continuation")
                        cutParams[p.Name] = p.Value.DeepClone();
                setting["cut_params"] = cutParams;
                if (cutInner.Property("continuation") != null) setting["continuation"] = cutInner["continuation"]!.DeepClone();
                else setting.Remove("continuation");
                if (careerOpts.Property("manual_handoff") != null) setting["manual_handoff"] = careerOpts["manual_handoff"]!.DeepClone();
                else setting.Remove("manual_handoff");
                if (careerOpts.Property("manual_pause_dates") != null) setting["manual_pause_dates"] = careerOpts["manual_pause_dates"]!.DeepClone();
                else setting.Remove("manual_pause_dates");
                var screen = nodes.FirstOrDefault(n => (string?)n["id"] == "screen") ?? nodes.FirstOrDefault(n => (string?)n["kind"] == "cut");
                if (screen?.Property("screening") != null) setting["screening"] = screen["screening"]!.DeepClone();
                else setting.Remove("screening");
                if (screen?["check_at"] is JToken cat && (string?)cat != "cut_checkpoint") setting["check_at"] = cat.DeepClone();
                else setting.Remove("check_at");
            }
        }
    }
}
