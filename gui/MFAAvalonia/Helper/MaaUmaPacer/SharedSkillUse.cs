using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

// References are live while editing. Send a single immutable copy to a new run.
// The ordinary resume path reads its original workflow and never calls RefreshForStart.
internal static class SharedSkillUse
{
    internal const string Field = "shared_skill_lists";
    internal const string Hints = "event_skill_hints";
    internal const string Daily = "harvest";
    internal const string Single = "single";
    private static string PathName => Path.Combine(UmaPublicRuntime.BackendRoot, "runs", "skill-list-uses.json");
    internal static event Action<string>? LocalChanged;

    internal static JObject? Local(string key) => ReadLocal()[key] as JObject;
    private static JObject ReadLocal() => File.Exists(PathName) ? JObject.Parse(File.ReadAllText(PathName)) : new JObject();

    internal static void SaveLocal(string key, JObject? value)
    {
        var data = ReadLocal();
        if (value == null) data.Remove(key);
        else data[key] = new JObject { ["id"] = value["id"]!.DeepClone(), ["through"] = value["through"]!.DeepClone() };
        WriteLocal(data);
        LocalChanged?.Invoke(key);
    }

    internal static bool SpendDown(string key) => (bool?)ReadLocal()[key+"_spend_down"] ?? true;

    internal static void SaveSpendDown(string key, bool enabled)
    {
        var data=ReadLocal();
        data[key+"_spend_down"]=enabled;
        WriteLocal(data);
        LocalChanged?.Invoke(key);
    }

    private static void WriteLocal(JObject data)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(PathName)!);
        var temp = PathName + "." + Guid.NewGuid().ToString("N") + ".tmp";
        File.WriteAllText(temp, data.ToString(Formatting.Indented));
        File.Move(temp, PathName, true);
    }

    internal static void Set(JObject options, string stage, JObject? chosen)
    {
        var bindings = options[Field] as JObject ?? new JObject();
        if (chosen == null) bindings.Remove(stage);
        else bindings[stage] = chosen.DeepClone();
        if (!bindings.HasValues) options.Remove(Field);
        else if (options[Field] == null) options[Field] = bindings;
    }

    internal static JObject? Resolve(JObject? saved, JArray catalog)
    {
        if (saved == null) return null;
        var id = (string?)saved["id"];
        var list = catalog.OfType<JObject>().FirstOrDefault(x => (string?)x["id"] == id);
        if (list?["tiers"] is not JArray { Count: > 0 } tiers || (int?)saved["through"] is not int k || k < 1)
            return null;
        var copy = (JObject)list.DeepClone();
        copy["through"] = Math.Min(k, tiers.Count);
        return copy;
    }

    internal static bool CutUsesTiming(JObject options, string key)
    {
        if (key is not ("mid_skill_learning" or "early_skill_allowlist")) return false;
        var mid = options["mid_skill_learning"] as JObject;
        var specific = (bool?)mid?["before_race"]?["enabled"] == true ||
            (bool?)mid?["full_discount_trigger"]?["enabled"] == true ||
            (bool?)mid?["support_unique_trigger"]?["enabled"] == true ||
            (mid?["dates"] as JArray)?.OfType<JObject>().Any(x=>x["skill_list"] is JObject) == true;
        return key == "early_skill_allowlist" ? specific && options[Field]?["mid"] == null
            : specific || options[Field]?["mid"] is JObject;
    }

    // Refresh only references. The editable manual event targets remain independent.
    internal static void RefreshSavedReferences(JObject document, bool starting=false)
    {
        JArray? lists = null;
        void Refresh(JObject item,string key)
        {
            if (item[key] is not JObject saved) return;
            lists ??= SharedSkillLibraryStore.Lists();
            var current=Resolve(saved,lists);
            if(current!=null) item[key]=current;
            else if(starting)
            {
                // Keep the empty binding so a deleted list cannot revive a legacy list.
                foreach(var tier in (saved["tiers"] as JArray??new JArray()).OfType<JObject>())
                    tier["skills"]=new JArray();
                saved["avoid"]=new JArray();
            }
        }
        foreach(var field in document.Descendants().OfType<JProperty>().Where(x=>
            x.Name is Field or Hints or "mid_skill_learning").ToArray())
        {
            if(field.Value is not JObject data)continue;
            if(field.Name==Field)
                foreach(var slot in data.Properties().ToArray())Refresh(data,slot.Name);
            else if(field.Name==Hints)Refresh(data,"list");
            else
            {
                if(data["before_race"] is JObject race) Refresh(race,"skill_list");
                if(data["full_discount_trigger"] is JObject fd) Refresh(fd,"skill_list");
                if(data["support_unique_trigger"] is JObject su) Refresh(su,"skill_list");
                if(data["dates"] is JArray dates)
                    foreach(var date in dates.OfType<JObject>())Refresh(date,"skill_list");
            }
        }
    }

    internal static JObject RefreshForStart(JObject document) => RefreshForStartWithDefaults(document,null);

    internal static JObject RefreshForStartWithDefaults(JObject document,JObject? sharedDefaults)
    {
        var snapshot=(JObject)document.DeepClone();
        RefreshSavedReferences(snapshot,starting:true);
        FactorPlanPicker.Freeze(snapshot);
        if(snapshot["policies"] is not JObject policies)return snapshot;
        foreach (var policy in policies.Properties().Select(p=>p.Value).OfType<JObject>())
        foreach (var key in new[]{"career_options","cut_options"})
        {
            if(key=="career_options" && policy[key]?["arc_policy"] is JObject terminal &&
                terminal["spend_down"]==null)
                terminal["spend_down"]=true; // Freeze the new default only for a new run.
            if(policy[key] is not JObject phase || phase[Hints] is not JObject hints
                || (string?)hints["mode"] is not ("list" or "auto"))continue;
            var target=key=="cut_options" && phase["cut"] is JObject cut ? cut : phase;
            var original=target["event_preferences"] as JObject ?? phase["event_preferences"] as JObject;
            if(original is not { Count:>0 })original=(string?)snapshot["scenario_id"]=="uaf"?null:sharedDefaults;
            var prefs=original?.DeepClone() as JObject ?? new JObject();
            var list=(string?)hints["mode"]=="list" ? hints["list"] as JObject : null;
            prefs["target_skills"]=new JArray(Skills(list));
            prefs["ignored_skills"]=list?["avoid"]?.DeepClone() ?? new JArray();
            target["event_preferences"]=prefs;
            if(target!=phase && phase["event_preferences"] is JObject)phase["event_preferences"]=prefs.DeepClone();
        }
        return snapshot;
    }

    internal static IEnumerable<string> Skills(JObject? list)
    {
        if (list?["tiers"] is not JArray tiers) return Array.Empty<string>();
        var avoid = list["avoid"]?.Values<string>().OfType<string>() ?? Enumerable.Empty<string>();
        return tiers.Take((int?)list["through"] ?? 0)
            .SelectMany(t => (t["skills"] as JArray ?? new JArray()).Values<string>().OfType<string>())
            .Except(avoid, StringComparer.Ordinal);
    }

    internal static JObject? HarvestSnapshot(JObject? store)
    {
        var selection = store?["selection"] as JObject;
        JObject? Selected(string kind, string field) => (store?[kind] as JArray)?.OfType<JObject>()
            .FirstOrDefault(r => (string?)r["id"] == (string?)selection?[field]);
        var link = Local(Daily);
        var list = link == null ? Selected("skills", "skill_list_id") : Resolve(link, SharedSkillLibraryStore.Lists());
        var factor = Selected("factors", "factor_profile_id");
        if (list == null && factor == null && ((int?)selection?["rerolls"] ?? 0) == 0 && link == null) return null;
        var snapshot=new JObject { ["version"]=1, ["skill_list"]=list?.DeepClone(), ["factor_profile"]=factor?.DeepClone(),
            ["rerolls"]=(int?)selection?["rerolls"] ?? 0, ["tp_budget"]=(int?)selection?["tp_budget"] ?? 0,
            ["jewel_budget"]=(int?)selection?["jewel_budget"] ?? 0 };
        if(list!=null)snapshot["spend_down"]=SpendDown(Daily);
        if(selection?["reroll_sources"] is JToken sources)snapshot["reroll_sources"]=sources.DeepClone();
        FactorPlanPicker.ClampSpend(snapshot);
        return snapshot;
    }
}
