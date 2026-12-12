using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Lossless library drafts. Flow topology belongs to the mode; values belong to a configuration.</summary>
public static partial class UmaWorkflowLibraryModel
{
    public static JObject Resolve(JObject mode, JObject profile)
    {
        var document = (JObject)(mode.Obj("document") ?? new JObject()).DeepClone();
        var legacy = profile["document"] as JObject ?? new JObject();
        Merge(document, new JObject(legacy.Properties().Where(p => p.Name is not ("run_graph" or "policies"))
            .Select(p => new JProperty(p.Name, p.Value.DeepClone()))));
        var parameters = profile["node_parameters"] == null ? new JObject() : profile["node_parameters"] as JObject
            ?? throw new InvalidOperationException("节点参数应按节点标识保存为对象。");
        var legacyNodes = new Dictionary<string, JObject>();
        foreach(var node in Nodes(legacy))if((string?)node["id"] is string id)legacyNodes[id] = node;
        foreach(var node in Nodes(document)) {
            var id = (string?)node["id"] ?? "";
            if(legacyNodes.TryGetValue(id, out var oldNode))Overlay(node, Parameters(oldNode));
            if(parameters[id] is not JToken values)continue;
            if(values is not JObject overrides || overrides.Properties().Any(p => Structural(p.Name)))
                throw new InvalidOperationException("配置只能覆盖节点参数，不能改变节点标识、类型或策略引用。");
            Overlay(node, overrides);
        }
        var policies = document["policies"] as JObject ?? throw new InvalidOperationException("工作流需要policies参数对象。");
        var legacyPolicies = legacy["policies"] == null ? new JObject() : legacy["policies"] as JObject
            ?? throw new InvalidOperationException("工作流需要policies参数对象。");
        // A policy ID is a complete snapshot. Recursive merging could revive
        // fields intentionally removed from a configuration, including budgets.
        Overlay(policies, legacyPolicies);
        Overlay(policies, profile["policies"] as JObject ?? throw new InvalidOperationException("命名配置需要policies参数快照。"));
        return document;
    }

    private static IEnumerable<JObject> Nodes(JObject document) =>
        (document.Obj("run_graph").Arr("nodes") ?? new()).OfType<JObject>();
    private static bool Structural(string name) => name is "id" or "kind" or "policy";
    private static JObject Parameters(JObject node) => new(node.Properties().Where(p => !Structural(p.Name))
        .Select(p => new JProperty(p.Name, p.Value.DeepClone())));
    private static void Overlay(JObject target, JObject values)
    { foreach(var value in values.Properties())target[value.Name] = value.Value.DeepClone(); }
    private static JObject EmptyPolicy() => new() { ["career_options"] = new JObject(), ["cut_options"] = new JObject() };

    public static void Merge(JObject target, JObject changes)
    {
        foreach(var property in changes.Properties()) {
            if(property.Value is JObject obj && target[property.Name] is JObject existing)Merge(existing, obj);
            else target[property.Name] = property.Value.DeepClone();
        }
    }

    public static void Capture(JObject mode, JObject profile, JObject draft)
    {
        profile["policies"] = draft["policies"]?.DeepClone() ?? new JObject();
        var extension = profile["document"] as JObject ?? new JObject();
        foreach(var property in draft.Properties().Where(p => p.Name is not ("run_graph" or "policies")))
            extension[property.Name] = property.Value.DeepClone();
        if(extension.Count > 0)profile["document"] = extension;
        var parameters = profile["node_parameters"] as JObject ?? new JObject();
        foreach(var node in Nodes(draft)) {
            var id = (string?)node["id"]; if(id == null)continue;
            parameters[id] = Parameters(node);
        }
        profile["node_parameters"] = parameters;
    }

    /// <summary>
    /// Apply shared topology without committing another configuration's draft.
    /// Saved policies map from saved values; returned drafts map from their own
    /// values. New policy IDs never inherit the editing configuration's budget.
    /// </summary>
    public static IReadOnlyDictionary<string, JObject> RebaseMode(JObject mode, JObject newDocument,
        IReadOnlyDictionary<string, JObject> drafts)
    {
        var original = (JObject)mode.DeepClone();
        var updated = (JObject)mode.DeepClone();
        var document = (JObject)(original.Obj("document") ?? new JObject()).DeepClone();
        var graph = document.Obj("run_graph")?.DeepClone() as JObject ?? new JObject();
        Merge(graph, newDocument["run_graph"] as JObject ?? throw new InvalidOperationException("模式需要执行图。"));
        document["run_graph"] = graph;
        // Only shared graph layout is promoted from the current document.
        // Unknown profile extensions stay in that profile's saved/draft copy.
        if(newDocument["editor"] is JObject layout) {
            var editor = document["editor"] as JObject ?? new JObject();
            foreach(var key in new[] { "view", "positions" })
                if(layout[key] is JToken value)editor[key] = value.DeepClone();
            document["editor"] = editor;
        }
        var defaults = document.Obj("policies") ?? new JObject();
        foreach(var policy in (newDocument["policies"] as JObject ?? new JObject()).Properties())
            if(defaults[policy.Name] == null)defaults[policy.Name] = EmptyPolicy();
        foreach(var node in Nodes(document).Where(UsesPolicy))
            if(defaults[PolicyId(node)] == null)defaults[PolicyId(node)] = EmptyPolicy();
        document["policies"] = defaults;
        updated["document"] = document;

        var modeId = (string?)mode["id"] ?? "";
        foreach(var profile in (updated["profiles"] as JArray ?? new()).OfType<JObject>()) {
            var rebased = RebaseDocument(Resolve(original, profile), document);
            Capture(updated, profile, rebased);
            ArchiveRemovedParameters(profile, document);
        }
        var result = new Dictionary<string, JObject>();
        foreach(var draft in drafts)
            result[draft.Key] = draft.Key.StartsWith(modeId + "/", StringComparison.Ordinal)
                ? RebaseDocument(draft.Value, document) : (JObject)draft.Value.DeepClone();

        // Build everything first so an ambiguous policy mapping leaves the
        // caller's mode and all drafts intact.
        mode.RemoveAll();
        Overlay(mode, updated);
        return result;
    }

    private static bool UsesPolicy(JObject node) => node["policy"] != null || (string?)node["kind"] is "career" or "cut" or "condition";
    private static string PolicyId(JObject node) => (string?)node["policy"] ?? "default";
    private static JObject RebaseDocument(JObject source, JObject modeDocument)
    {
        var document = (JObject)source.DeepClone();
        var graph = (JObject)(modeDocument.Obj("run_graph")?.DeepClone() ?? new JObject());
        if(source["run_graph"] is JObject oldGraph)
            Overlay(graph, new JObject(oldGraph.Properties().Where(p => p.Name is not ("entry" or "nodes" or "edges"))
                .Select(p => new JProperty(p.Name, p.Value.DeepClone()))));
        var sourceNodes = Nodes(source).ToArray();
        var archive = document["archived_node_parameters"] as JObject ?? new JObject();
        var newIds = (graph["nodes"] as JArray ?? new()).OfType<JObject>().Select(n => (string?)n["id"]).ToHashSet();
        foreach(var oldNode in sourceNodes.Where(n => !newIds.Contains((string?)n["id"])))
            if((string?)oldNode["id"] is string oldId)archive[oldId] = Parameters(oldNode);
        if(archive.Count > 0)document["archived_node_parameters"] = archive;
        document["run_graph"] = graph;
        foreach(var node in Nodes(document)) {
            var same = sourceNodes.FirstOrDefault(n => (string?)n["id"] == (string?)node["id"] && (string?)n["kind"] == (string?)node["kind"]);
            if(same != null)Overlay(node, Parameters(same));
        }
        var policies = source.Obj("policies")?.DeepClone() as JObject ?? new JObject();
        foreach(var group in Nodes(document).Where(UsesPolicy).GroupBy(PolicyId)) {
            if(policies[group.Key] is JObject)continue;
            var mapped = EmptyPolicy();
            var candidates = group.Select(node => {
                var kind = (string?)node["kind"];
                var previous = sourceNodes.FirstOrDefault(n => (string?)n["id"] == (string?)node["id"] && (string?)n["kind"] == kind)
                    ?? sourceNodes.FirstOrDefault(n => (string?)n["kind"] == kind);
                return (kind, policy: previous == null ? null : source.Obj("policies").Obj(PolicyId(previous)));
            }).Where(pair => pair.policy != null).ToArray();
            if(candidates.Length > 0) {
                mapped = (JObject)candidates[0].policy!.DeepClone();
                foreach(var kind in candidates.GroupBy(pair => pair.kind)) {
                    if(kind.Skip(1).Any(pair => !JToken.DeepEquals(pair.policy, kind.First().policy)))
                        throw new InvalidOperationException("多个执行块合并到同一新策略时原配置参数不同；请先为这些执行块保留独立策略。");
                    var field = kind.Key == "cut" ? "cut_options" : kind.Key == "career" ? "career_options" : null;
                    if(field != null)mapped[field] = kind.First().policy![field]?.DeepClone() ?? new JObject();
                }
            }
            policies[group.Key] = mapped;
        }
        // Preserve unreferenced mode policy IDs without importing their values.
        foreach(var policy in (modeDocument["policies"] as JObject ?? new()).Properties())
            if(policies[policy.Name] == null)policies[policy.Name] = EmptyPolicy();
        document["policies"] = policies;
        return document;
    }

    private static void ArchiveRemovedParameters(JObject profile, JObject document)
    {
        if(profile["node_parameters"] is not JObject parameters)return;
        var ids = Nodes(document).Select(node => (string?)node["id"]).ToHashSet();
        var archive = profile["archived_node_parameters"] as JObject ?? new JObject();
        foreach(var item in parameters.Properties().Where(p => !ids.Contains(p.Name)).ToArray()) {
            archive[item.Name] = item.Value.DeepClone();
            item.Remove();
        }
        if(archive.Count > 0)profile["archived_node_parameters"] = archive;
    }

    public static bool SameTopology(JObject first, JObject second)
    {
        JObject Shape(JObject doc) => new() {
            ["entry"] = doc.Obj("run_graph").Val("entry")?.DeepClone(),
            ["edges"] = doc.Obj("run_graph").Val("edges")?.DeepClone(),
            ["nodes"] = new JArray((doc.Obj("run_graph").Arr("nodes") ?? new()).OfType<JObject>()
                .Select(node => new JObject { ["id"] = node["id"]?.DeepClone(), ["kind"] = node["kind"]?.DeepClone(), ["policy"] = node["policy"]?.DeepClone() }))
        };
        return JToken.DeepEquals(Shape(first), Shape(second));
    }

    public static JObject CopyProfile(JObject profile, string name)
    {
        var copy = (JObject)profile.DeepClone(); copy["id"] = "profile_" + Guid.NewGuid().ToString("N"); copy["name"] = name;
        return copy;
    }

    public static JObject CopyMode(JObject mode, JObject profile, JObject draft, string name)
    {
        var copy = (JObject)mode.DeepClone(); copy["id"] = "workflow_" + Guid.NewGuid().ToString("N"); copy["name"] = name;
        copy["document"] = draft.DeepClone(); copy["document"]!["label"] = name;
        var configuration = CopyProfile(profile, (string?)profile["name"] ?? "常用配置");
        Capture(copy, configuration, draft); copy["profiles"] = new JArray(configuration); copy["selected_profile_id"] = configuration["id"]!.DeepClone();
        return copy;
    }

    public static JObject CreateBlankProfile(JObject mode, string name, JObject? newPolicyDefaultsByKind)
    {
        var document = (JObject)(mode.Obj("document") ?? new JObject()).DeepClone();
        var policies = document.Obj("policies")?.DeepClone() as JObject ?? new JObject();
        foreach (var node in Nodes(document).Where(n => (string?)n["kind"] is "career" or "cut"))
        {
            var policyId = (string?)node["policy"] ?? "default";
            var kind = (string)node["kind"]!;
            var policy = policies[policyId] as JObject ?? (JObject)(policies[policyId] = EmptyPolicy());
            var optionKey = kind == "cut" ? "cut_options" : "career_options";
            var optObj = new JObject();
            if (newPolicyDefaultsByKind?[kind] is JObject defPolicy)
            {
                optObj["strategy"] = "baseline";
                optObj["larc_policy"] = defPolicy.DeepClone();
            }
            else
            {
                optObj["larc_policy"] = JValue.CreateNull();
            }
            if (kind == "cut") optObj["cut"] = new JObject();
            policy[optionKey] = optObj;
        }
        return new JObject
        {
            ["id"] = "profile_" + Guid.NewGuid().ToString("N"),
            ["name"] = name,
            ["policies"] = policies,
            ["node_parameters"] = new JObject()
        };
    }

    public static bool RemoveProfile(JObject mode, string profileId, out string? nextSelectedId)
    {
        nextSelectedId = null;
        if (mode["profiles"] is not JArray profiles || profiles.Count <= 1)
            return false;
        var list = profiles.OfType<JObject>().ToList();
        var idx = list.FindIndex(p => string.Equals((string?)p["id"], profileId, StringComparison.Ordinal));
        if (idx < 0) return false;
        list.RemoveAt(idx);
        var nextIdx = Math.Min(idx, list.Count - 1);
        nextSelectedId = (string?)list[nextIdx]["id"];
        profiles.Clear();
        foreach (var item in list) profiles.Add(item);
        if (!string.IsNullOrEmpty(nextSelectedId))
            mode["selected_profile_id"] = nextSelectedId;
        return true;
    }

    // ==================== V2 Build-First Model (Option A: build x mode) ====================

    public const string SchemaV2 = "uma.career_workflow_library.v2";

    public static readonly (string Id, string Name)[] BuiltinModes =
    {
        ("direct_career", "自动育成"),
        ("cut_preserve", "刷切"),
        ("cut_then_career", "刷切（出切后同局养完）"),
        ("ss_sieve_cycle", "SS筛局循环（旧版）"),
        ("ace_career_cycle", "筛选后养"),
    };

    public static readonly (string Id, string Name)[] ConsolidatedModes =
    {
        ("direct_career", "自动育成"),
        ("cut_preserve", "刷切"),
        ("ace_career_cycle", "筛选后养"),
    };

    public static readonly (string Id, string Name)[] PublicVisibleModes =
    {
        ("direct_career", "自动育成"),
    };

    public static (string Id, string Name)[] VisibleModes() =>
        ConsolidatedModes.Where(m => StrategyPackCatalog.IsWorkflowModeUnlocked(m.Id)).ToArray();

    public static void MigrateLegacySsSieveIntoAce(JObject library)
    {
        if (library["builds"] is JArray builds)
        {
            foreach (var b in builds.OfType<JObject>())
            {
                if (b["mode_settings"] is not JObject ms) continue;
                if (ms["ss_sieve_cycle"] is not JObject oldSieve) continue;
                // Check the original field before filling defaults. A JSON null is
                // an explicit switch-off and the legacy slot may be a template.
                if (ms.Obj("ace_career_cycle").Obj("ace_cycle")?.Property("ss_sieve") != null
                    || oldSieve["ss_sieve"] is not JObject srcSieve) continue;
                if (ms["ace_career_cycle"] is not JObject aceSetting)
                {
                    aceSetting = (JObject)DefaultModeSettings()["ace_career_cycle"]!.DeepClone();
                    ms["ace_career_cycle"] = aceSetting;
                }
                if (aceSetting["ace_cycle"] is not JObject aceCycle)
                {
                    aceCycle = (JObject)DefaultModeSettings()["ace_career_cycle"]!["ace_cycle"]!.DeepClone();
                    aceSetting["ace_cycle"] = aceCycle;
                }
                aceCycle["ss_sieve"] = srcSieve.DeepClone();
                if (oldSieve["continuation"] is JObject srcCont && aceSetting.Property("continuation") == null)
                    aceSetting["continuation"] = srcCont.DeepClone();
                // The picker hides the legacy mode. Keeping its settings here
                // prevents a later save from resetting its threshold and budget.
            }
        }
        if (string.Equals((string?)library["selected_mode_id"], "ss_sieve_cycle", StringComparison.Ordinal))
            library["selected_mode_id"] = "ace_career_cycle";
    }

    public static void SyncCutSettingsBetweenModes(JObject build, string fromMode, string toMode)
    {
        if (string.Equals(fromMode, toMode, StringComparison.Ordinal)) return;
        if (build["mode_settings"] is not JObject ms || ms[fromMode] is not JObject src) return;
        var defAll = DefaultModeSettings();
        if (defAll[toMode] is not JObject defTarget) return;
        var dst = ms[toMode] as JObject ?? (JObject)(ms[toMode] = defTarget.DeepClone());
        foreach (var k in new[] { "cut_params", "continuation", "screening", "check_at" })
        {
            if (src.Property(k) != null) dst[k] = src[k]!.DeepClone();
            else dst.Remove(k);
        }
    }

    private static readonly string[] SetupKeys =
    {
        "character_id",
        "character_name",
        "validation_character_name",
        "support_deck",
        "borrow_card_id",
        "borrow_min_level",
        "borrow_min_break",
    };

    private static readonly string[] RecipeTopKeys =
    {
        "support_profile",
        "strategy",
        "larc_policy",
        "targets",
        "failure_limit",
        "max_actions",
        "race_retry",
        "running_style",
        "race_running_styles",
        "custom_races",
        "terminal_skills",
        "arc_policy",
        "mid_skill_learning",
        "early_skill_allowlist",
        "mei_breaks",
        "with_ramonu",
        "retain_training",
        "decision_preferences",
        "event_preferences",
        "ai_options",
    };

    private static readonly HashSet<string> CareerPhaseOnlyKeys = new(StringComparer.Ordinal)
    {
        "custom_races",
        "terminal_skills",
        "arc_policy",
        "mid_skill_learning",
        "early_skill_allowlist",
        "mei_breaks",
        "with_ramonu",
    };

    private static readonly HashSet<string> CareerModeOnlyKeys = new(StringComparer.Ordinal)
    {
        "setup",
        "manual_handoff",
        "manual_pause_dates",
        "continuation",
    };

    private static readonly HashSet<string> CutInnerSharedKeys = new(SetupKeys, StringComparer.Ordinal)
    {
        "decision_preferences",
        "event_preferences",
        "ai_options",
    };

    private static readonly HashSet<string> DocReservedKeys = new(StringComparer.Ordinal)
    {
        "schema_version",
        "id",
        "label",
        "template_id",
        "run_graph",
        "policies",
        "editor",
        "career_batch",
    };

    public static bool IsV2(JObject? library) =>
        string.Equals((string?)library?["schema_version"], SchemaV2, StringComparison.Ordinal);

    public static bool IsBuiltinMode(string? modeId) =>
        BuiltinModes.Any(m => string.Equals(m.Id, modeId, StringComparison.Ordinal));

    public static string BuiltinModeName(string? modeId) =>
        BuiltinModes.FirstOrDefault(m => string.Equals(m.Id, modeId, StringComparison.Ordinal)).Name ?? modeId ?? "育成模式";
}
