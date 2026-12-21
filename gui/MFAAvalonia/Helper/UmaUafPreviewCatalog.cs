using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Scenario-bound, read-only roster. Existing art can decorate a matching card ID only.</summary>
internal static class UmaUafPreviewCatalog
{
    internal const string PendingLabel="待国服核实";
    // A simplified-Chinese reference can predate in-game confirmation.
    internal static bool Pending(JObject row) => (string?)row["cn_status"]=="pending" || (string?)row["source"]!="cn";

    internal static IEnumerable<JObject> Entries(string appDirectory, string file)
    {
        var folders = new[] { Path.Combine(appDirectory, "pacer", "backend"), Path.Combine(appDirectory, "backend") };
        var path = folders.Select(dir => Path.Combine(dir,"data","cn_uaf_end",file)).FirstOrDefault(File.Exists);
        if (path == null) throw new InvalidDataException("未找到 UAF 预览名册 "+file);
        var doc = JObject.Parse(File.ReadAllText(path));
        if (doc["schema"]?.ToString() != "1" || doc["entries"] is not JArray entries)
            throw new InvalidDataException("UAF 预览名册格式不支持 "+file);
        var key=file switch { "skills.json"=>"skill_id", "events.json"=>"story_id", _=>"card_id" };
        return entries.OfType<JObject>().Where(c=>int.TryParse(c[key]?.ToString(),out var id) && id>0)
            .DistinctBy(c=>c[key]!.ToString());
    }

    internal static string Aliases(JObject row) => string.Join(" ", new[] {"name","name_tw","outfit","outfit_tw","character_name","card_id"}
        .Select(key => row[key]?.ToString()).Concat(row["aliases"]?.Values<string>() ?? Array.Empty<string>())
        .Where(value => !string.IsNullOrWhiteSpace(value)).Distinct());

    internal static string First(params string?[] options) =>
        options.FirstOrDefault(s => !string.IsNullOrWhiteSpace(s))?.Trim() ?? "";
}
