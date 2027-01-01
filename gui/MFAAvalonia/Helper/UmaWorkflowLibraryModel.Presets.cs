using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public static partial class UmaWorkflowLibraryModel
{
    public static JObject DefaultModeSettings() => new()
    {
        ["parent_career"] = new JObject
        {
            ["career_batch"] = new JObject { ["max_careers"] = 1 },
        },
        ["direct_career"] = new JObject
        {
            ["career_batch"] = new JObject { ["max_careers"] = 1 },
        },
        ["cut_preserve"] = new JObject
        {
            ["cut_params"] = new JObject { ["max_attempts"] = 20, ["max_tp_items"] = 0, ["max_carrots"] = 0 },
        },
        ["cut_then_career"] = new JObject
        {
            ["cut_params"] = new JObject { ["max_attempts"] = 20, ["max_tp_items"] = 0, ["max_carrots"] = 0 },
        },
        ["ss_sieve_cycle"] = new JObject
        {
            ["ss_sieve"] = new JObject { ["pre_debut"] = false, ["year1_min"] = 4, ["allow_ready_five"] = false },
            ["cycle_budget"] = new JObject { ["max_attempts"] = 20, ["max_tp_items"] = 0, ["max_carrots"] = 0 },
        },
        ["ace_career_cycle"] = new JObject
        {
            ["ace_cycle"] = new JObject
            {
                ["target_graduates"] = 1,
                ["graduation"] = new JObject
                {
                    ["enabled"] = false,
                    ["min_stats"] = new JObject(),
                    ["min_stat_sum"] = JValue.CreateNull(),
                    ["distances"] = new JObject(),
                    ["surfaces"] = new JObject(),
                },
                ["ss_sieve"] = JValue.CreateNull(),
                ["restart_after_training_failure"] = false,
                ["training_failure_ignore_wisdom"] = true,
                ["training_failure_stop_at_senior_expedition"] = true,
            },
            ["cycle_budget"] = new JObject { ["max_attempts"] = 10, ["max_tp_items"] = 10, ["max_carrots"] = 0 },
        },
    };

    public static JObject DefaultBuiltinTemplate(string modeId)
    {
        JObject Make(string id, string label, JArray nodes, JArray edges, string initialPhase) => new()
        {
            ["schema_version"] = "uma.career_workflow.v1",
            ["id"] = id,
            ["label"] = label,
            ["template_id"] = id,
            ["run_graph"] = new JObject
            {
                ["entry"] = "start",
                ["nodes"] = nodes,
                ["edges"] = edges,
            },
            ["policies"] = new JObject
            {
                ["default"] = new JObject
                {
                    ["career_options"] = initialPhase == "career" ? new JObject { ["larc_policy"] = JValue.CreateNull() } : new JObject(),
                    ["cut_options"] = initialPhase == "cut" ? new JObject { ["larc_policy"] = JValue.CreateNull() } : new JObject(),
                },
            },
            ["editor"] = new JObject { ["view"] = "standard", ["positions"] = new JObject() },
        };

        return modeId switch
        {
            "cut_preserve" => Make(
                "cut_preserve",
                "历史模式（已停用·只读）",
                new JArray
                {
                    new JObject { ["id"] = "start", ["kind"] = "entry" },
                    new JObject { ["id"] = "screen", ["kind"] = "cut", ["policy"] = "default", ["check_at"] = "cut_checkpoint" },
                    new JObject { ["id"] = "retry", ["kind"] = "restart" },
                    new JObject { ["id"] = "wait", ["kind"] = "hold" },
                },
                new JArray
                {
                    new JObject { ["from"] = "start", ["outcome"] = "next", ["to"] = "screen" },
                    new JObject { ["from"] = "screen", ["outcome"] = "not_matched", ["to"] = "retry" },
                    new JObject { ["from"] = "screen", ["outcome"] = "unknown", ["to"] = "wait" },
                    new JObject { ["from"] = "retry", ["outcome"] = "next", ["to"] = "screen" },
                    new JObject { ["from"] = "screen", ["outcome"] = "matched", ["to"] = "wait" },
                },
                "cut"),
            "cut_then_career" => Make(
                "cut_then_career",
                "出切先停，确认后同局养完",
                new JArray
                {
                    new JObject { ["id"] = "start", ["kind"] = "entry" },
                    new JObject { ["id"] = "screen", ["kind"] = "cut", ["policy"] = "default", ["check_at"] = "cut_checkpoint" },
                    new JObject { ["id"] = "retry", ["kind"] = "restart" },
                    new JObject { ["id"] = "wait", ["kind"] = "hold" },
                    new JObject { ["id"] = "same", ["kind"] = "continue_current" },
                    new JObject { ["id"] = "grow", ["kind"] = "career", ["policy"] = "default" },
                    new JObject { ["id"] = "done", ["kind"] = "finish" },
                },
                new JArray
                {
                    new JObject { ["from"] = "start", ["outcome"] = "next", ["to"] = "screen" },
                    new JObject { ["from"] = "screen", ["outcome"] = "not_matched", ["to"] = "retry" },
                    new JObject { ["from"] = "screen", ["outcome"] = "unknown", ["to"] = "wait" },
                    new JObject { ["from"] = "retry", ["outcome"] = "next", ["to"] = "screen" },
                    new JObject { ["from"] = "screen", ["outcome"] = "matched", ["to"] = "same" },
                    new JObject { ["from"] = "same", ["outcome"] = "next", ["to"] = "grow" },
                    new JObject { ["from"] = "grow", ["outcome"] = "completed", ["to"] = "done" },
                },
                "cut"),
            "ss_sieve_cycle" => Make(
                "ss_sieve_cycle",
                "历史模式（已停用·只读）",
                new JArray
                {
                    new JObject { ["id"] = "start", ["kind"] = "entry" },
                    new JObject
                    {
                        ["id"] = "grow",
                        ["kind"] = "career",
                        ["policy"] = "default",
                        ["ss_sieve"] = new JObject { ["pre_debut"] = false, ["year1_min"] = 4, ["allow_ready_five"] = false },
                    },
                    new JObject { ["id"] = "done", ["kind"] = "finish" },
                },
                new JArray
                {
                    new JObject { ["from"] = "start", ["outcome"] = "next", ["to"] = "grow" },
                    new JObject { ["from"] = "grow", ["outcome"] = "completed", ["to"] = "done" },
                },
                "career"),
            "ace_career_cycle" => Make(
                "ace_career_cycle",
                "大赛成品马连开循环",
                new JArray
                {
                    new JObject { ["id"] = "start", ["kind"] = "entry" },
                    new JObject
                    {
                        ["id"] = "grow",
                        ["kind"] = "career",
                        ["policy"] = "default",
                        ["ace_cycle"] = DefaultModeSettings()["ace_career_cycle"]!["ace_cycle"]!.DeepClone(),
                    },
                    new JObject { ["id"] = "done", ["kind"] = "finish" },
                },
                new JArray
                {
                    new JObject { ["from"] = "start", ["outcome"] = "next", ["to"] = "grow" },
                    new JObject { ["from"] = "grow", ["outcome"] = "completed", ["to"] = "done" },
                },
                "career"),
            _ => Make(
                "direct_career",
                "自动育成",
                new JArray
                {
                    new JObject { ["id"] = "start", ["kind"] = "entry" },
                    new JObject { ["id"] = "grow", ["kind"] = "career", ["policy"] = "default" },
                    new JObject { ["id"] = "done", ["kind"] = "finish" },
                },
                new JArray
                {
                    new JObject { ["from"] = "start", ["outcome"] = "next", ["to"] = "grow" },
                    new JObject { ["from"] = "grow", ["outcome"] = "completed", ["to"] = "done" },
                },
                "career"),
        };
    }

    public static JObject CreateBlankBuild(string name, JObject? newPolicyDefaultsByKind)
    {
        var defPolicy = newPolicyDefaultsByKind?["career"] as JObject ?? newPolicyDefaultsByKind?["cut"] as JObject;
        var recipe = new JObject
        {
            ["setup"] = new JObject(),
            ["larc_policy"] = defPolicy != null ? defPolicy.DeepClone() : JValue.CreateNull(),
        };
        if (defPolicy != null)
            recipe["strategy"] = "baseline";
        return new JObject
        {
            ["id"] = "build_" + Guid.NewGuid().ToString("N")[..12],
            ["name"] = name,
            ["recipe"] = recipe,
            ["mode_settings"] = DefaultModeSettings(),
        };
    }

    public static JObject CreateBuildFromTemplate(JObject templateBuild, string name, JToken? preserveSupportDeck = null)
    {
        var copy = (JObject)templateBuild.DeepClone();
        copy.Remove("legacy_slots");
        copy["id"] = "build_" + Guid.NewGuid().ToString("N")[..12];
        copy["name"] = name;

        if (copy["recipe"] is not JObject recipe)
        {
            recipe = new JObject();
            copy["recipe"] = recipe;
        }
        if (recipe["setup"] is not JObject setup)
        {
            setup = new JObject();
            recipe["setup"] = setup;
        }
        if (preserveSupportDeck != null && preserveSupportDeck.Type != JTokenType.Null)
            setup["support_deck"] = preserveSupportDeck.DeepClone();

        var defaults = DefaultModeSettings();
        if (copy["mode_settings"] is not JObject ms)
        {
            ms = new JObject();
            copy["mode_settings"] = ms;
        }
        foreach (var prop in defaults.Properties())
        {
            if (ms[prop.Name] is not JObject)
                ms[prop.Name] = prop.Value.DeepClone();
        }
        return copy;
    }

    public static JObject CopyBuild(JObject sourceBuild, string name, bool purify)
    {
        var copy = (JObject)sourceBuild.DeepClone();
        copy["id"] = "build_" + Guid.NewGuid().ToString("N")[..12];
        copy["name"] = name;
        if (purify)
        {
            if (copy["recipe"] is JObject recipe)
            {
                if (recipe["larc_policy"] is JObject lp)
                {
                    lp.Remove("attribute_weights");
                    lp.Remove("after_target_credit");
                    lp.Remove("decision_preferences");
                }
                recipe.Remove("decision_preferences");
            }
            if (copy["mode_settings"] is JObject ms && ms.Obj("cut_then_career").Obj("grow_overrides") is JObject go)
            {
                if (go["larc_policy"] is JObject glp)
                {
                    glp.Remove("attribute_weights");
                    glp.Remove("after_target_credit");
                    glp.Remove("decision_preferences");
                }
                go.Remove("decision_preferences");
            }
        }
        return copy;
    }

    public static bool RemoveBuild(JObject library, string buildId, out string? nextSelectedId)
    {
        nextSelectedId = null;
        if (library["builds"] is not JArray builds || builds.Count <= 1)
            return false;
        var list = builds.OfType<JObject>().ToList();
        var idx = list.FindIndex(b => string.Equals((string?)b["id"], buildId, StringComparison.Ordinal));
        if (idx < 0) return false;
        list.RemoveAt(idx);
        var nextIdx = Math.Min(idx, list.Count - 1);
        nextSelectedId = (string?)list[nextIdx]["id"];
        builds.Clear();
        foreach (var item in list) builds.Add(item);
        if (!string.IsNullOrEmpty(nextSelectedId))
            library["selected_build_id"] = nextSelectedId;
        return true;
    }
}
