using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

/// <summary>Read verified Pt debits for one career. Never inspect draft carts or sibling rounds.</summary>
internal static class CareerReviewSkills
{
    private const int MaxBytes = 2 * 1024 * 1024;

    private static bool Unavailable(Exception ex) =>
        ex is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException
            or System.Security.SecurityException or JsonException or OverflowException;

    private static bool IsTrue(JToken? token) => token?.Type==JTokenType.Boolean && (bool)token;

    private static int? Number(JToken? token) =>
        token?.Type == JTokenType.Integer && int.TryParse(token.ToString(), out var n) && n >= 0 ? n : null;

    private static string? Text(JToken? token) =>
        token?.Type == JTokenType.String ? token.ToString().Trim() : null;

    internal static JArray Read(string directory, bool uaf)
    {
        var output = new JArray();
        if (string.IsNullOrWhiteSpace(directory)) return output;
        try
        {
            var root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(directory));
            for (var parent = new DirectoryInfo(root); parent != null; parent = parent.Parent)
                if (!parent.Exists || parent.Attributes.HasFlag(FileAttributes.ReparsePoint)) return output;

            // Paths in old journals may be absolute. Validate before opening any file, including
            // each intermediate directory. A series root must never pick up round-0002 or later.
            string? Local(string? input, string leaf, string? relativeTo = null)
            {
                if (string.IsNullOrWhiteSpace(input) || input.Length > 1024) return null;
                try
                {
                    var path = Path.GetFullPath(input, relativeTo ?? root);
                    var rel = Path.GetRelativePath(root, path);
                    if (Path.IsPathRooted(rel) || !Path.GetFileName(path).Equals(leaf,StringComparison.OrdinalIgnoreCase))
                        return null;
                    var cursor = root;
                    foreach (var part in rel.Split(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar))
                    {
                        if (part is "." or ".." || part.Contains(':') || part.StartsWith("round-",StringComparison.OrdinalIgnoreCase))
                            return null;
                        cursor = Path.Combine(cursor,part);
                        if (!Path.Exists(cursor) || File.GetAttributes(cursor).HasFlag(FileAttributes.ReparsePoint)) return null;
                    }
                    return cursor;
                }
                catch (Exception e) when (Unavailable(e)) { return null; }
            }

            var opened = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            long bytesLeft = 12 * 1024 * 1024;
            JObject? Load(string? path, bool recoverySource = false)
            {
                if (path == null || opened.Count >= 200 || (!recoverySource && !opened.Add(path))) return null;
                try
                {
                    using var stream = new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite | FileShare.Delete);
                    long length=stream.Length;
                    if (length is <= 0 or > MaxBytes || length > bytesLeft) return null;
                    bytesLeft -= length;
                    var bytes = new byte[(int)length];
                    stream.ReadExactly(bytes);
                    return JObject.Parse(System.Text.Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF'),
                        new JsonLoadSettings { DuplicatePropertyNameHandling = DuplicatePropertyNameHandling.Error });
                }
                catch (Exception e) when (Unavailable(e)) { return null; }
            }

            var purchases = new HashSet<string>(StringComparer.Ordinal);
            int terminal = 0;
            void Add(JObject receipt, string kind, int? turn, bool ledger = false)
            {
                var before = Number(ledger ? receipt["before_pt"] : (receipt["before"] as JObject)?["current_skill_points"]);
                var after = Number(ledger ? receipt["after_pt"] : receipt["remaining_skill_points"])
                            ?? Number((receipt["after"] as JObject)?["current_skill_points"]);
                if (before == null || after == null || after >= before) return;
                int spent = before.Value-after.Value;
                if (ledger && Number(receipt["spent_pt"]) != spent) return;
                var ids = receipt["selected_action_ids"] as JArray;
                if (ids is not { Count: > 0 and <= 64 }) return;
                var skills = new JArray();
                var selected = receipt["selected_skills"] as JArray;
                if (selected != null && selected.Count != ids.Count) return;
                for (int i=0; i<ids.Count; i++)
                {
                    var item = selected?[i] as JObject;
                    string? action = Text(ids[i]);
                    string? id = Text(item?["skill_id"]) ?? action;
                    if (action is not { Length: > 0 and <= 180 } || id is not { Length: > 0 and <= 180 }
                        || id.Any(char.IsControl) || (Text(item?["action_id"]) ?? id) != action) return;
                    var name = Text(item?["display_name"]) ?? Text(item?["name"])
                               ?? (id.StartsWith("cn:",StringComparison.Ordinal) ? id[3..] : id);
                    if (name.Length is 0 or > 160 || name.Any(char.IsControl)) return;
                    var skill = new JObject { ["name"]=name, ["id"]=id };
                    if (Number(item?["display_cost"]) is int price) skill["cost"]=price;
                    skills.Add(skill);
                }
                // Recovered workers may have a different report path for the same transaction.
                var key = $"{kind}/{turn}/{before}/{after}/" + string.Join("|", ids.Select(Text).OrderBy(x=>x,StringComparer.Ordinal));
                if (!purchases.Add(key)) return;
                if (skills.Sum(s => (long)(Number(s!["cost"]) ?? 0)) != spent)
                    foreach (var item in skills.OfType<JObject>()) item.Remove("cost");
                var label = kind == "终局" ? $"终局第 {++terminal} 批" :
                    turn is >=0 and < 1000 ? $"{kind}第 {turn.Value+(uaf ? 1 : 0)} 回合" : kind;
                output.Add(new JObject { ["label"]=label, ["before"]=before.Value, ["spent"]=spent,
                    ["remaining"]=after.Value, ["skills"]=skills });
            }

            void Worker(string? raw, string kind, string? relativeTo = null)
            {
                var worker = Load(Local(raw,"worker_report.json",relativeTo));
                if (worker == null || !IsTrue(worker["ok"])
                    || Text(worker["stage"]) != "complete"
                    || Text(worker["reason"]) is not ("race_skill_learning_verified" or "harvest_skill_learning_verified"
                        or "prerace_skills_learned" or "confirmed_purchase_returned")
                    || worker["learning_result"] is JObject learned && !IsTrue(learned["ok"]))
                    return;
                var turn = Number(worker["turn_index"]);
                if (Text(worker["reason"]) == "confirmed_purchase_returned" && worker["selected_skills"] == null
                    && Text(worker["recovery_of"]) is string from)
                {
                    var source = Load(Local(Path.Combine(from,"worker_report.json"),"worker_report.json"), recoverySource:true);
                    if (source == null || Number(source["turn_index"]) != turn ||
                        Number(source["remaining_skill_points"]) != Number(worker["remaining_skill_points"])) return;
                    worker = source;
                }
                Add(worker,kind,turn);
            }

            var home = uaf ? Path.Combine(root,"learn") : root;
            if (uaf)
            {
                if (Local("m","m") != null)
                    for (int i=0;i<78;i++) Worker($"m/t{i:D2}/worker/worker_report.json","中途");
            }
            else
            {
                var mid = Load(Local("session/larc_support_skill_startup.json","larc_support_skill_startup.json"));
                if (mid?["purchase_history"] is JArray history)
                    foreach (var purchase in history.OfType<JObject>().Take(100))
                    {
                        var count = output.Count;
                        Worker(Text(purchase["worker_report_path"]),"中途");
                        if (count==output.Count) Add(purchase,"中途",Number(purchase["turn_index"]),ledger:true);
                    }
                var stages = Load(Local("session/larc_arc_skills.json","larc_arc_skills.json"))?["stages"] as JObject;
                foreach (var year in new[]{"2","3"})
                    if ((stages?[year] as JObject)?["batches"] is JArray batches)
                        foreach(var entry in batches.Take(24))
                            Worker(Text(entry),year=="2"?"经典级凯旋门":"资深级凯旋门");
            }

            var marker = uaf ? "terminal_skills.json" : "larc_terminal_skills.json";
            var session = Load(Local("session/"+marker,marker,home));
            var terminalPath = Local(Text(session?["report_path"]),"report.json",home)
                            ?? Local("skills/report.json","report.json",home)
                            ?? Local("s/report.json","report.json",home);
            var report = Load(terminalPath);
            if (report?["batches"] is JArray end)
                foreach (var batch in end.Take(48)) Worker(Text(batch),"终局",home);
            else if (terminalPath == null && Local("skills","skills",home) != null)
                // A successful batch can outlive a truncated session, including after a crash.
                for(int i=1;i<=32;i++) Worker($"skills/batch_{i:D3}/worker_report.json","终局",home);
            Worker(Text(session?["worker_report_path"]),"终局",home);
        }
        catch(Exception e) when (Unavailable(e)) { return new JArray(); }
        return output;
    }
}
