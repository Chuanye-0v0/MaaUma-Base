using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Read-only list sources. No source file or active binding is written on browse.</summary>
public static class SharedSkillHistory
{
    public static JArray Read()
    {
        var result = new JArray();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var runs = Path.Combine(UmaPublicRuntime.BackendRoot, "runs");
        var panel = Path.Combine(AppContext.BaseDirectory, "pacer", "backend", "runs", "standalone-panel");

        void Add(JObject row, string source, string? note = null)
        {
            if (row["tiers"] is not JArray tiers || row["avoid"] is not JArray avoid) return;
            var fingerprint = source + "\n" + (string?)row["name"] + "\n" +
                tiers.ToString(Formatting.None) + "\n" + avoid.ToString(Formatting.None);
            if (!seen.Add(fingerprint)) return;
            result.Add(new JObject {
                ["id"] = "history-" + result.Count,
                ["name"] = (string?)row["name"] ?? "旧清单",
                ["source"] = source,
                ["note"] = note ?? "",
                ["tiers"] = tiers.DeepClone(),
                ["avoid"] = avoid.DeepClone(),
            });
        }

        void ConvertRow(JObject entry, string source)
        {
            try
            {
                var lists = SharedSkillLibraryExchange.Import(entry, Array.Empty<string>(), out var report);
                var split = report.IndexOf('\n');
                var note = split < 0 ? null : report[(split + 1)..].Trim();
                foreach (var row in lists) Add(row, source, note);
            }
            catch (Exception e) when (e is InvalidDataException or JsonException or ArgumentException or InvalidCastException)
            {
                // Old builds can contain no explicit list. Keep other sources available.
            }
        }

        void ReadFile(string path, Action<JObject> visit)
        {
            if (!File.Exists(path)) return;
            try { visit(JObject.Parse(File.ReadAllText(path))); }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException)
            {
                // A legacy file being updated must not make current lists inaccessible.
            }
        }

        try
        {
            foreach (var row in SharedSkillLibraryStore.PreviousVersions().OfType<JObject>())
                Add(row, (string?)row["source"] ?? "保存历史");
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException or InvalidDataException)
        {
            // The list editor reports the current store error separately.
        }

        ReadFile(Path.Combine(runs, "harvest-presets.json"), doc =>
        {
            foreach (var row in (doc["skills"] as JArray ?? new JArray()).OfType<JObject>())
                ConvertRow(row,"收菜");
        });
        ReadFile(Path.Combine(panel, "career-workflow-library-v2.json"), doc =>
        {
            foreach (var build in (doc["builds"] as JArray ?? new JArray()).OfType<JObject>())
                ConvertRow(build,"育成方案");
        });
        // A local preview can carry a list-only snapshot from a different installation.
        // There is no discovery of other users, installations or run directories.
        ReadFile(Path.Combine(runs,"skill-list-sources.json"), doc =>
        {
            foreach (var row in (doc["sources"] as JArray ?? new JArray()).OfType<JObject>())
                ConvertRow(row, (string?)row["source"] ?? "导入历史");
        });
        return result;
    }
}
