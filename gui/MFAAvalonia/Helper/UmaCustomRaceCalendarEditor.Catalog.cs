using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Rectangle = Avalonia.Controls.Shapes.Rectangle;
using Shape = Avalonia.Controls.Shapes.Shape;
using Avalonia.Collections;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaCustomRaceCalendarEditor
{
    private static UmaCustomRaceEntry[] uafOpenEntries = Array.Empty<UmaCustomRaceEntry>();

    public static UmaCustomRaceEntry[] LoadCatalog(string? baseDirectory = null)
    {
        EnsureLoaded(baseDirectory);
        return cachedEntries!;
    }

    public static UmaRaceSchedulePreset[] LoadPresets(string? baseDirectory = null)
    {
        EnsureLoaded(baseDirectory);
        return cachedPresets!;
    }

    public static UmaSpecialRaceTarget[] LoadSpecialTargets(string? baseDirectory = null)
    {
        EnsureLoaded(baseDirectory);
        return cachedSpecialTargets!;
    }

    private static void EnsureLoaded(string? baseDirectory)
    {
        lock (CatalogLock)
        {
            if (cachedEntries != null && cachedPresets != null && cachedSpecialTargets != null)
                return;

            string? json = null;
            if (!string.IsNullOrWhiteSpace(baseDirectory))
            {
                var candidates = new[]
                {
                    Path.Combine(baseDirectory, "pacer", "backend", "core", "auto_trainer", "assets", "cn_larc_custom_races_v1.json"),
                    Path.Combine(baseDirectory, "backend", "core", "auto_trainer", "assets", "cn_larc_custom_races_v1.json"),
                    Path.Combine(baseDirectory, "resource", "cn_larc_custom_races_v1.json"),
                };
                foreach (var candidate in candidates)
                {
                    if (File.Exists(candidate))
                    {
                        json = File.ReadAllText(candidate, Encoding.UTF8);
                        break;
                    }
                }
            }

            if (json == null)
            {
                var asm = typeof(UmaCustomRaceCalendarEditor).Assembly;
                var resName = asm.GetManifestResourceNames()
                    .FirstOrDefault(n => n.EndsWith("cn_larc_custom_races_v1.json", StringComparison.OrdinalIgnoreCase));
                if (resName != null)
                {
                    using var stream = asm.GetManifestResourceStream(resName);
                    if (stream != null)
                    {
                        using var reader = new StreamReader(stream, Encoding.UTF8);
                        json = reader.ReadToEnd();
                    }
                }
            }

            if (string.IsNullOrWhiteSpace(json))
            {
                cachedEntries = Array.Empty<UmaCustomRaceEntry>();
                cachedById = new Dictionary<string, UmaCustomRaceEntry>(StringComparer.Ordinal);
                cachedPresets = Array.Empty<UmaRaceSchedulePreset>();
                cachedSpecialTargets = Array.Empty<UmaSpecialRaceTarget>();
                return;
            }

            var root = JObject.Parse(json);

            var spList = new List<UmaSpecialRaceTarget>();
            foreach (var sp in (root["special_race_targets"] as JArray ?? new JArray()).OfType<JObject>())
            {
                var id = (string?)sp["id"] ?? "";
                if (string.IsNullOrWhiteSpace(id)) continue;
                spList.Add(new UmaSpecialRaceTarget(
                    id,
                    (string?)sp["label_zh"] ?? id,
                    (string?)sp["short_zh"] ?? id,
                    (string?)sp["hint_zh"] ?? ""));
            }
            cachedSpecialTargets = spList.ToArray();

            var prList = new List<UmaRaceSchedulePreset>();
            foreach (var pr in (root["schedule_presets"] as JArray ?? new JArray()).OfType<JObject>())
            {
                var pid = (string?)pr["preset_id"] ?? "";
                if (string.IsNullOrWhiteSpace(pid)) continue;
                var rids = (pr["race_ids"] as JArray)?.Select(x => x.ToString()).Where(x => x.Length > 0).ToArray() ?? Array.Empty<string>();
                prList.Add(new UmaRaceSchedulePreset(
                    pid,
                    (string?)pr["title_zh"] ?? pid,
                    (string?)pr["tag_zh"] ?? "预设",
                    (string?)pr["description_zh"] ?? "",
                    (string?)pr["recommended_aptitude_zh"] ?? "",
                    rids));
            }
            cachedPresets = prList.ToArray();

            var rows = (root["races"] as JArray ?? new JArray()).OfType<JObject>()
                .Concat((root["uaf_preop_races"] as JArray ?? new JArray()).OfType<JObject>());
            var parsed = new List<UmaCustomRaceEntry>();
            foreach (var r in rows)
            {
                var raceId = (string?)r["race_id"] ?? "";
                if (string.IsNullOrWhiteSpace(raceId)) continue;
                var nameZhCn = (string?)r["name_zh_cn"] ?? "";
                var shortZhCn = (string?)r["short_name_zh_cn"] ?? nameZhCn;
                var primaryAlias = (string?)r["primary_alias_zh"] ?? shortZhCn;
                var displayZh = (string?)r["display_name_zh"] ?? nameZhCn;
                var aliases = (r["aliases"] as JArray)?.Select(a => a.ToString()).Where(s => s.Length > 0).ToArray() ?? Array.Empty<string>();
                var grade = (string?)r["grade"] ?? "G3";
                var surface = (string?)r["surface"] ?? "turf";
                var surfaceZh = (string?)r["surface_zh"] ?? "草地";
                var distM = (int?)r["distance_m"] ?? 1600;
                var distCat = (string?)r["distance_category"] ?? "mile";
                var distCatZh = (string?)r["distance_category_zh"] ?? "英里";
                var venueZh = (string?)r["venue_zh"] ?? "";
                var fans = (int?)r["fan_requirement"] ?? 0;
                var yearIdx = (int?)r["year_index"] ?? 1;
                var yearZh = (string?)r["year_zh"] ?? "初级年";
                var month = (int?)r["month"] ?? 1;
                var half = (string?)r["half"] ?? "first";
                var dateLabel = (string?)r["date_label_zh"] ?? "";
                var ordinal = (int?)r["larc_ordinal"] ?? 0;
                var selectable = (bool?)r["larc_selectable"] == true;
                var conflict = (string?)r["larc_conflict_reason"];
                var direction = ((string?)r["direction"] ?? "").Trim().ToLowerInvariant();
                var directionZh = direction switch
                {
                    "right" => "顺",
                    "left" => "逆",
                    "straight" => "直",
                    _ => "",
                };

                var sb = new StringBuilder();
                sb.Append(displayZh).Append(' ')
                  .Append(nameZhCn).Append(' ')
                  .Append(shortZhCn).Append(' ')
                  .Append(primaryAlias).Append(' ')
                  .Append(venueZh).Append(' ')
                  .Append(dateLabel).Append(' ')
                  .Append(grade).Append(' ')
                  .Append(surfaceZh).Append(' ')
                  .Append(distCatZh).Append(' ')
                  .Append(directionZh).Append(' ')
                  .Append(distM);
                foreach (var alias in aliases)
                    sb.Append(' ').Append(alias);

                parsed.Add(new UmaCustomRaceEntry(
                    raceId, nameZhCn, shortZhCn, primaryAlias, displayZh, aliases,
                    grade, surface, surfaceZh, distM, distCat, distCatZh,
                    venueZh, fans, yearIdx, yearZh, month, half, dateLabel,
                    ordinal, selectable, conflict, sb.ToString().ToLowerInvariant(),
                    direction, directionZh));
            }

            uafOpenEntries = parsed.Where(e => e.Grade == "Pre-OP").ToArray();
            cachedEntries = parsed.Where(e => e.Grade != "Pre-OP")
                .OrderBy(e => e.LarcOrdinal)
                .ThenBy(e => GradeRank(e.Grade))
                .ThenByDescending(e => e.FanRequirement)
                .ThenBy(e => e.NameZhCn, StringComparer.Ordinal)
                .ToArray();
            cachedById = cachedEntries.ToDictionary(e => e.RaceId, StringComparer.Ordinal);
        }
    }

    // Use the calendar's own conflict resolution and race IDs. Script goals are
    // separate from the optional races shown in the plan preview.
    internal static UmaCustomRaceEntry[] SelectedRaces(JObject options)
    {
        EnsureLoaded(AppContext.BaseDirectory);
        if(cachedById==null)return Array.Empty<UmaCustomRaceEntry>();
        return ReadNormalizedRaceIds(options,cachedById).Select(id=>cachedById[id]).ToArray();
    }

    public static string FormatSummary(JObject options, string kind)
    {
        EnsureLoaded(AppContext.BaseDirectory);
        var styleId = NormalizeRunningStyle((string?)options["running_style"]) ?? "keep";
        var styleShort = RunningStyles.FirstOrDefault(s => s.Id == styleId).ShortLabel ?? "保持当前";
        var overridesCount = (options["race_running_styles"] as JObject)?.Properties()
            .Count(p => NormalizeRunningStyle(p.Value?.ToString()) != null) ?? 0;
        var overrideTag = overridesCount > 0 ? $"（含 {overridesCount} 项单场跑法）" : "";

        if (kind != "career")
            return "默认跑法：" + styleShort + overrideTag + " · 加赛在自动育成设置";

        var lookup = cachedById ?? new Dictionary<string, UmaCustomRaceEntry>(StringComparer.Ordinal);
        var ids = ReadNormalizedRaceIds(options, lookup);
        if (ids.Count == 0)
            return "默认跑法：" + styleShort + overrideTag + " · 未安排额外加赛";

        var preview = ids
            .Select(id => lookup.TryGetValue(id, out var e) ? ShortChipTitle(e) : id)
            .Take(2)
            .ToArray();
        var suffix = ids.Count > 2 ? "等" : "";
        return "默认：" + styleShort + overrideTag + " · 自选加赛 " + ids.Count + " 场（" + string.Join("、", preview) + suffix + "）";
    }

    public static string? NormalizeRunningStyle(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return null;
        return raw.Trim().ToLowerInvariant() switch
        {
            "inherit" or "auto" => null,
            "default" or "keep" => "keep",
            "leader" => "leader",
            "front" => "front",
            "middle" or "betweener" => "middle",
            "back" or "chaser" => "back",
            _ => null,
        };
    }

    private static List<string> ReadNormalizedRaceIds(JObject options, Dictionary<string, UmaCustomRaceEntry> lookup, IEnumerable<int>? occupied=null)
    {
        var result = new List<UmaCustomRaceEntry>();
        var seenTurns = (occupied??LarcFixedGoals.Keys).ToHashSet();
        if (options["custom_races"] is JArray arr)
        {
            foreach (var item in arr)
            {
                var id = item.Type == JTokenType.Object ? (string?)item["race_id"] : item.ToString();
                if (string.IsNullOrWhiteSpace(id)) continue;
                if (!lookup.TryGetValue(id.Trim(), out var entry) || !entry.LarcSelectable) continue;
                if (!seenTurns.Add(entry.LarcOrdinal)) continue;
                result.Add(entry);
                if (result.Count >= MaxCustomRaces) break;
            }
        }
        return result.OrderBy(e => e.LarcOrdinal).Select(e => e.RaceId).ToList();
    }

    private static int GradeRank(string grade) => grade switch
    {
        "G1" => 0,
        "G2" => 1,
        "G3" => 2,
        _ => 3,
    };
}
