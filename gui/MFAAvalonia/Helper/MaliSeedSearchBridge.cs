// Request signing, factor filter schema, and rate-limiting pacing adapted from
// yyahz/umamusume-seed-optimizer (Copyright (c) 2026 yyahz, MIT License).
// Operates strictly within the user's manual login session on https://game.bilibili.com/tool/pd/.

using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia.Controls;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Compliant in-app Mali-Mali (game.bilibili.com/tool/pd/) search bridge and candidate-pool sync.</summary>
internal static partial class MaliSeedSearchBridge
{
    internal const string OfficialToolUrl = "https://game.bilibili.com/tool/pd/";
    private static MaliToolWindow? activeWindow;
    private static DateTimeOffset nextSearchAt = DateTimeOffset.MinValue;
    private static DateTimeOffset riskCooldownUntil = DateTimeOffset.MinValue;

    private static readonly Dictionary<string, string> RedNameAliases = new(StringComparer.Ordinal)
    {
        ["草"] = "草地",
        ["沙"] = "泥地",
        ["沙地"] = "泥地",
        ["泥"] = "泥地",
        ["短"] = "短距离",
        ["英"] = "英里",
        ["哩"] = "英里",
        ["中"] = "中距离",
        ["长"] = "长距离",
        ["逃"] = "领跑",
        ["逃马"] = "领跑",
        ["领放"] = "领跑",
        ["先"] = "跟前",
        ["先行"] = "跟前",
        ["前列"] = "跟前",
        ["差"] = "居中",
        ["差行"] = "居中",
        ["追"] = "后追",
        ["追马"] = "后追",
    };

    internal static void OpenOrActivate(
        Window? owner,
        Func<JObject, Task<JObject>> backendRequest,
        Func<JObject> getContext,
        Action? onPoolUpdated,
        Action<string>? onWhiteSkillsEdited = null)
    {
        if (activeWindow != null)
        {
            activeWindow.UpdateBindings(backendRequest, getContext, onPoolUpdated, onWhiteSkillsEdited);
            activeWindow.SyncFromDraft(autoUpdateHintOnly: false);
            activeWindow.Activate();
            return;
        }

        var win = new MaliToolWindow(backendRequest, getContext, onPoolUpdated, onWhiteSkillsEdited);
        win.Closed += (_, _) =>
        {
            if (ReferenceEquals(activeWindow, win)) activeWindow = null;
        };
        activeWindow = win;
        if (owner != null) win.Show(owner);
        else win.Show();
    }

    internal static string NormalizeRedName(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "";
        var clean = raw.Normalize(NormalizationForm.FormKC).Trim();
        if (clean.StartsWith("red:", StringComparison.Ordinal)) clean = clean[4..].Trim();
        else if (clean.StartsWith("pink:", StringComparison.Ordinal)) clean = clean[5..].Trim();
        if (clean.EndsWith("适性", StringComparison.Ordinal) && clean.Length > 2)
            clean = clean[..^2].Trim();
        return RedNameAliases.TryGetValue(clean, out var mapped) ? mapped : clean;
    }

    internal static JObject DeriveSearchSpec(JObject? context)
    {
        var draft = context?["local_route"] as JObject;
        var avoidList = new List<string>();
        var avoidSet = new HashSet<string>(StringComparer.Ordinal);
        foreach (var item in (draft?["avoid_a_factors"] as JArray ?? new()).OfType<JObject>())
        {
            var name = NormalizeRedName(Str(item["factor_key"]));
            if (name.Length > 0 && avoidSet.Add(name)) avoidList.Add(name);
        }

        var redList = new List<string>();
        var redSet = new HashSet<string>(StringComparer.Ordinal);
        void AddRed(string? key)
        {
            var name = NormalizeRedName(key);
            if (name.Length > 0 && !avoidSet.Contains(name) && redSet.Add(name))
                redList.Add(name);
        }

        foreach (var goal in (draft?["aptitude_goals"] as JArray ?? new()).OfType<JObject>())
        {
            if (Str(goal["target_rank"]).Length == 0) continue;
            AddRed(Str(goal["factor_key"]));
        }
        foreach (var fk in (draft?["chase_s_factors"] as JArray ?? new()))
            AddRed(Str(fk));

        var nodes = draft?["nodes"] as JArray;
        var hasPlannedParent = false;
        if (nodes != null)
        {
            foreach (var pi in new[] { 0, 3 })
            {
                if (nodes.ElementAtOrDefault(pi) is JObject pNode
                    && Str(pNode["kind"]) == "planned"
                    && pNode["character_id"] is { Type: not JTokenType.Null })
                {
                    hasPlannedParent = true;
                    break;
                }
            }
        }
        var suggestDirt = hasPlannedParent && !avoidSet.Contains("泥地") && !redSet.Contains("泥地");

        var whiteNames = new List<string>();
        var whiteSet = new HashSet<string>(StringComparer.Ordinal);
        void AddWhite(string? raw)
        {
            if (string.IsNullOrWhiteSpace(raw) || whiteNames.Count >= 8) return;
            var clean = raw.Normalize(NormalizationForm.FormKC).Trim();
            if (clean.StartsWith("white:", StringComparison.Ordinal)) clean = clean[6..].Trim();
            if (clean.Length > 0 && whiteSet.Add(clean)) whiteNames.Add(clean);
        }

        foreach (var t in (context?["targets"] as JArray ?? new()).OfType<JObject>())
        {
            var name = Str(t["display_name"]).Length > 0 ? Str(t["display_name"]) : Str(t["name"]);
            if (name.Length == 0 && Str(t["target_id"]) is { Length: > 0 } tid && tid.StartsWith("white:", StringComparison.Ordinal))
                name = tid[6..];
            AddWhite(name);
        }
        foreach (var rt in (context?["raw_targets"] as JArray ?? new()).OfType<JObject>())
            AddWhite(Str(rt["name"]));

        return new JObject
        {
            ["red_factors"] = new JArray(redList),
            ["avoid_red_factors"] = new JArray(avoidList),
            ["white_names"] = new JArray(whiteNames),
            ["suggest_dirt"] = suggestDirt,
        };
    }

    internal static JArray FilterRecordsByAvoidA(JArray records, IEnumerable<string>? avoidRedNames)
    {
        var protectedSet = new HashSet<string>(
            (avoidRedNames ?? Array.Empty<string>()).Select(NormalizeRedName).Where(x => x.Length > 0),
            StringComparer.Ordinal);
        if (protectedSet.Count == 0)
            return (JArray)records.DeepClone();

        var kept = new JArray();
        foreach (var record in records.OfType<JObject>())
        {
            var factors = (record.Obj("hero_card").Arr("factors") ?? new()).OfType<JObject>();
            var polluted = false;
            foreach (var f in factors)
            {
                var fType = Number(f["type"]);
                var fKind = Str(f["kind"]);
                if (fType != 2 && !string.Equals(fKind, "red", StringComparison.Ordinal)) continue;
                var norm = NormalizeRedName(Str(f["name"]).Length > 0 ? Str(f["name"]) : Str(f["factor_name"]));
                if (norm.Length == 0 || !protectedSet.Contains(norm)) continue;
                var selfStars = Number(f["rarity"]) ?? 0;
                var totalStars = Number(f["total_rarity"]) ?? 0;
                if (selfStars > 0 || totalStars > 0)
                {
                    polluted = true;
                    break;
                }
            }
            if (!polluted) kept.Add(record.DeepClone());
        }
        return kept;
    }

    internal static string[] ParseTerms(string? text) =>
        (text ?? "").Split([',', '，', '、', ';', '；', '\n', '\r'], StringSplitOptions.RemoveEmptyEntries)
            .Select(s => s.Trim())
            .Where(s => s.Length > 0)
            .Distinct(StringComparer.Ordinal)
            .ToArray();

    private static string Str(JToken? token) =>
        token?.Type is JTokenType.String or JTokenType.Integer ? token.ToString() : "";

    private static int? Number(JToken? token) =>
        token?.Type == JTokenType.Integer ? (int?)token : null;
}
