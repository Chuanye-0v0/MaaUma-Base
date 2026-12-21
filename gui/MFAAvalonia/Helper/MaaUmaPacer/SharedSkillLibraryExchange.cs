using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Import skill membership and order only. Never import a user's account, budgets or stage switches.</summary>
internal static class SharedSkillLibraryExchange
{
    private static readonly Lazy<Dictionary<string,string>> Identifiers = new(() =>
    {
        var ids = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        var aliases = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in SharedSkillAssets.Catalog.OfType<JObject>())
        {
            var id = (string)item["i"]!;
            ids[id] = id;
            foreach (var alias in ((item["a"] as JArray)?.Values<string>() ?? []).Append((string?)item["n"]))
            {
                if (string.IsNullOrWhiteSpace(alias)) continue;
                if (!aliases.TryAdd(alias, id) && aliases[alias] != id) aliases[alias] = "";
            }
            if (item["db"]?.ToString() is { Length: > 0 } db)
                ids[db] = ids["cn-db:" + db] = id;
        }
        foreach (var (name,id) in aliases)
            if (id.Length > 0) ids.TryAdd(name, id);
        return ids;
    });

    internal static JObject Export(JObject row) => new()
    {
        ["schema_version"] = "maauma.skill_list.v1",
        ["name"] = row["name"]!.DeepClone(),
        ["ladder"] = new JObject
        {
            ["tiers"] = row["tiers"]!.DeepClone(), ["avoid"] = row["avoid"]!.DeepClone(),
            ["within_tier_order"] = "strict_order", ["unlisted_policy"] = "skip",
            ["allow_lower_fallback"] = false
        }
    };

    private static IEnumerable<JObject> Sources(JObject data)
    {
        foreach (var key in new[] { "lists", "builds", "skill_ladder_presets", "skills" })
        {
            if (data[key] is not JArray rows) continue;
            foreach (var row in rows.OfType<JObject>()) yield return row;
            yield break;
        }
        yield return data["skill_list"] as JObject ?? data;
    }

    internal static List<JObject> Import(JObject data, IEnumerable<string> existing, out string report)
    {
        var names = new HashSet<string>(existing, StringComparer.OrdinalIgnoreCase);
        var unknown = new HashSet<string>();
        var sharedIds = new HashSet<string>(StringComparer.Ordinal);
        var duplicates = 0;
        var result = new List<JObject>();
        foreach (var source in Sources(data))
        {
            var build = source["build"] as JObject ?? source;
            var recipe = build["recipe"] as JObject ?? build;
            var policy = recipe["arc_policy"] as JObject ?? recipe["policy"] as JObject ?? recipe;
            var ladder = policy["ladder"] as JObject ?? policy;
            if (policy["ladder_preset_id"]?.Type == JTokenType.String &&
                StrategyPackCatalog.SkillLadderPresets.FirstOrDefault(p => p.Id == (string?)policy["ladder_preset_id"]) is { } preset &&
                JObject.Parse(preset.PolicyJson)["ladder"] is JObject baseLadder)
            {
                baseLadder.Merge(ladder, new JsonMergeSettings { MergeArrayHandling = MergeArrayHandling.Replace });
                ladder = baseLadder;
            }
            var name = ((string?)build["name"] ?? (string?)build["title"] ?? "导入的清单").Trim();
            if (name.Length == 0) name = "导入的清单";

            void Include(string title, JArray tiers, JArray? avoid)
            {
                if (tiers.Count is < 1 or > 8) throw new InvalidDataException("清单应包含 1 至 8 档。");
                var unique = SharedSkillLibraryStore.Unused(title, names);
                var list = SharedSkillLibraryStore.Blank(unique, Math.Max(4, tiers.Count));
                var used = new HashSet<string>();
                var requested = 0;
                JArray Parse(JArray? values)
                {
                    var ids = new JArray();
                    if (values == null) return ids;
                    foreach (var value in values)
                    {
                        requested++;
                        var text = value.ToString().Trim();
                        if (!Identifiers.Value.TryGetValue(text, out var id))
                            unknown.Add(text);
                        else if (!used.Add(id))
                            duplicates++;
                        else ids.Add(id);
                    }
                    return ids;
                }
                list["avoid"] = Parse(avoid);
                for (var i = 0; i < tiers.Count; i++)
                {
                    if (tiers[i] is not JObject tier || tier["skills"] is not JArray skills)
                        throw new InvalidDataException("档位中缺少技能列表。");
                    list["tiers"]![i]!["skills"] = Parse(skills);
                    if (i >= 4 && tier["label"]?.Type == JTokenType.String && !string.IsNullOrWhiteSpace((string?)tier["label"]))
                        list["tiers"]![i]!["label"] = tier["label"]!.DeepClone();
                }
                if (requested > 0 && used.Count == 0) return;
                names.Add(unique);
                result.Add(list);
            }

            void Flat(string title, JArray values, JArray? avoid = null) =>
                Include(title, new JArray(new JObject { ["skills"] = values.DeepClone() }), avoid);

            // A Pacer export freezes the same list separately at every enabled
            // stage. Take all tiers just once, irrespective of each cutoff.
            if (recipe[SharedSkillUse.Field] is JObject bindings)
            {
                foreach (var snapshot in bindings.Properties().Select(p => p.Value).OfType<JObject>())
                {
                    if (snapshot["tiers"] is not JArray { Count: > 0 } saved) continue;
                    if ((string?)snapshot["id"] is { Length: > 0 } id && !sharedIds.Add(id)) continue;
                    Include((string?)snapshot["name"] ?? name, saved, snapshot["avoid"] as JArray);
                }
            }
            if (ladder["tiers"] is JArray { Count: > 0 } groups &&
                (recipe["arc_policy"] == null || groups.Any(group => group["skills"] is JArray { Count: > 0 }) ||
                 ladder["avoid"] is JArray { Count: > 0 }))
                Include(name, groups, ladder["avoid"] as JArray);
            else if (source["skill_ids"] is JArray flat)
                Flat(name, flat);
            if (policy["classic_allowlist"] is JArray { Count: > 0 } classic &&
                ((string?)policy["mode"] != "tiered_ladder" || (bool?)policy["classic_only"] == true))
                Flat(name + " · 首凯", classic, ladder["avoid"] as JArray);
            if (recipe["early_skill_allowlist"] is JArray { Count: > 0 } early)
                Flat(name + " · 中途", early);
        }
        if (result.Count == 0)
            throw new InvalidDataException("没有识别到有效清单。支持技能清单、收菜清单和含有技能的 Pacer 方案。");
        report = string.Join("、", result.Take(5).Select(l => (string)l["name"]!)) + (result.Count > 5 ? " 等" : "");
        if (unknown.Count > 0)
            report += $"\n未匹配的 {unknown.Count} 项将跳过，包括 " + string.Join("、", unknown.Take(4)) + "。";
        if (duplicates != 0)
            report += $"\n已合并 {duplicates} 个重复项，禁买优先。";
        return result;
    }
}
