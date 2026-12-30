using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

/// <summary>Read one career's verified Pt debits and scanned candidates separately. Never open draft carts.</summary>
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

    // Same 24 half-month slots per year as career_runtime.services.date_for_turn.
    // Debut countdown and URA rounds do not have a regular calendar label.
    private static string VisitLabel(string kind, int? turn, bool uaf, int? day)
    {
        if (day is >= 12 and < 72)
        {
            int slot = day.Value;
            var year = slot < 24 ? "初级" : slot < 48 ? "经典" : "资深";
            var date = $"{year}年 {slot%24/2+1} 月{(slot%2==0 ? "上" : "下")}";
            return kind == "中途" ? date : $"{date} · 凯旋门";
        }
        return turn is >= 0 and < 1000 && (uaf || turn>0) ? $"{kind}第 {turn.Value+(uaf ? 1 : 0)} 回合" : kind;
    }

    private static int? ScheduledDay(JObject? visit)
    {
        if (visit?["trigger_reasons"] is not JArray { Count: > 0 and <= 32 } reasons) return null;
        int? day = null;
        foreach (var token in reasons)
        {
            // skill_schedule.trigger_reasons may record the date and race together.
            if (Text(token) is not string key) continue;
            if (key.StartsWith("race:",StringComparison.Ordinal))
            {
                int end = key.IndexOf(':',5);
                if (end<=5 || end>=key.Length-1) continue;
                key = "date:" + key[5..end];
            }
            if (!key.StartsWith("date:",StringComparison.Ordinal)) continue;
            var match = System.Text.RegularExpressions.Regex.Match(key,@"^date:([1-3])-(0[1-9]|1[0-2])-(first|second)$");
            if (!match.Success) return null;
            int slot = (int.Parse(match.Groups[1].Value)-1)*24 + (int.Parse(match.Groups[2].Value)-1)*2
                + (match.Groups[3].Value=="second" ? 1 : 0);
            if (day!=null && day!=slot) return null;
            day = slot;
        }
        return day;
    }

    private static int? ArcDay(JObject stage, string kind, int turn)
    {
        int year = kind == "经典级凯旋门" ? 2 : 3;
        var race = stage["race_context"] as JObject;
        var period = (race?["period"] as JObject)?["value"] as JObject;
        return Number(stage["turn_index"]) == turn && Number(stage["year"]) == year
            && Text(race?["status"]) == "verified"
            && Text(race?["target_id"]) == (year==2 ? "larc_arc_participation" : "larc_final_arc_top5")
            && Number(period?["year_index"]) == year && Number(period?["month"]) == 10 && Text(period?["half"]) == "first"
            ? (year-1)*24 + 18 : null;
    }

    internal static JArray Read(string directory, bool uaf) => ReadCore(directory, uaf, null);

    internal static JArray ReadAvailable(string directory, bool uaf)
    {
        var scans = new JArray();
        ReadCore(directory, uaf, scans);
        return scans;
    }

    private static JArray Candidates(JObject packet, HashSet<string> purchased)
    {
        var skills = new JArray();
        if (packet["candidates"] is not JArray { Count: > 0 and <= 512 } candidates) return skills;
        var allowed = new HashSet<string>(StringComparer.Ordinal);
        if (packet["allowed_action_ids"] is JArray { Count: <= 512 } ids)
            foreach (var token in ids)
                if (Text(token) is { Length: > 0 and <= 180 } id) allowed.Add(id);
        var seen = new Dictionary<string,JObject>(StringComparer.Ordinal);
        foreach (var item in candidates.OfType<JObject>())
        {
            var id = Text(item["skill_id"]);
            if (id is not { Length: > 0 and <= 180 } || id.Any(char.IsControl)) continue;
            var name = Text(item["display_name"]);
            if (name is not { Length: > 0 and <= 160 } || name.Any(char.IsControl)) name = null;
            var rarity = Text(item["rarity"]);
            if (rarity is not { Length: > 0 and <= 32 } || rarity.Any(char.IsControl)) rarity = null;
            var cost = Number(item["display_cost"]);
            var discount = Number(item["observed_discount_percent"]);
            var hint = Number(item["observed_hint_level"]);
            var uncertain = cost == null || !allowed.Contains(id)
                || item["risk_flags"] is not (null or JArray { Count: 0 });
            var row = new JObject { ["id"]=id, ["name"]=name == null ? JValue.CreateNull() : new JValue(name), ["cost"]=cost,
                ["discount"]=discount is <= 100 ? discount : null,
                ["hint"]=hint is <= 5 ? hint : null, ["rarity"]=rarity == null ? JValue.CreateNull() : new JValue(rarity),
                ["purchased"]=purchased.Contains(id), ["uncertain"]=uncertain };
            if (!seen.TryAdd(id,row))
            {
                var prior = seen[id];
                if (!JToken.DeepEquals(prior,row)) prior["uncertain"]=true;
                if (Number(prior["cost"])!=cost) prior["cost"]=null;
                continue;
            }
            skills.Add(row);
        }
        return skills;
    }

    private static JArray ReadCore(string directory, bool uaf, JArray? scans)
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
            long bytesLeft = (scans == null ? 12 : 32) * 1024 * 1024;
            // Optional visit reports never use up the purchase/scan read budget.
            long visitBytes = 4 * 1024 * 1024;
            int visitReports = 80;
            JObject? Load(string? path, bool recoverySource = false, bool visit = false)
            {
                if (path == null) return null;
                if (visit ? visitReports-- <= 0 :
                    opened.Count >= (scans == null ? 200 : 384) || (!recoverySource && !opened.Add(path))) return null;
                try
                {
                    using var stream = new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite | FileShare.Delete);
                    long length=stream.Length;
                    if (length is <= 0 or > MaxBytes || length > (visit ? visitBytes : bytesLeft)) return null;
                    if (visit) visitBytes -= length;
                    else bytesLeft -= length;
                    var bytes = new byte[(int)length];
                    stream.ReadExactly(bytes);
                    return JObject.Parse(System.Text.Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF'),
                        new JsonLoadSettings { DuplicatePropertyNameHandling = DuplicatePropertyNameHandling.Error });
                }
                catch (Exception e) when (Unavailable(e)) { return null; }
            }

            var purchases = new HashSet<string>(StringComparer.Ordinal);
            int terminal = 0;
            void Add(JObject receipt, string kind, int? turn, string label, bool ledger = false)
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
                if (kind == "终局") label = $"终局第 {++terminal} 批";
                output.Add(new JObject { ["label"]=label, ["before"]=before.Value, ["spent"]=spent,
                    ["remaining"]=after.Value, ["skills"]=skills });
            }

            var packets = new Dictionary<string,JObject>(StringComparer.OrdinalIgnoreCase);
            var scansOnly = new List<(JObject group, int paid)>();
            int remainingRows=8192;

            void Scan(string? path, JObject worker, string kind, int? turn, JObject? debit, string label)
            {
                if (scans == null || path == null || remainingRows <= 0) return;
                try
                {
                    var folder = Path.GetDirectoryName(path)!;
                    var terminalBatch = kind == "终局";
                    var expectedRun = uaf ? (terminalBatch ? "learn" : Path.GetFileName(Path.GetDirectoryName(folder)))
                                          : Path.GetFileName(root);
                    if (Text(worker["run_session_id"]) is string owner && owner != expectedRun) return;
                    if (Text(worker["output_dir"]) is string location &&
                        !string.Equals(folder,Path.GetFullPath(location,root),StringComparison.OrdinalIgnoreCase)) return;
                    if (uaf && !terminalBatch && turn is int day && expectedRun != $"t{day:D2}") return;
                    const string leaf = "skill_inventory.packet.json";
                    var scope = terminalBatch ? Path.Combine(folder,"transaction") : folder;
                    var preferred = kind == "中途" ? "support_preference" : "race_preference";
                    var choices = new[] { Local(Path.Combine(preferred,leaf),leaf,scope),
                                          Local(Path.Combine("prepare",leaf),leaf,scope) };
                    var reference = Text(worker["executed_inventory_path"])
                        ?? Text((worker["learning_result"] as JObject)?["executed_inventory_path"])
                        ?? Text((worker["preference_preparation"] as JObject)?["inventory_path"]);
                    var file = reference == null ? choices.FirstOrDefault(x=>x!=null) : Local(reference,leaf,folder);
                    if (file==null || !choices.Contains(file,StringComparer.OrdinalIgnoreCase)) return;

                    // Reuse the verified debit, never planned or pending selections.
                    var purchased = new HashSet<string>(StringComparer.Ordinal);
                    if (debit?["skills"] is JArray bought)
                        foreach (var skill in bought.OfType<JObject>())
                            if (Text(skill["id"]) is string id) purchased.Add(id);
                    if (packets.TryGetValue(file,out var earlier))
                    {
                        foreach (var row in ((JArray)earlier["skills"]!).OfType<JObject>())
                            if (Text(row["id"]) is string id && purchased.Contains(id)) row["purchased"]=true;
                        if (terminalBatch && debit!=null) earlier["label"]=debit["label"];
                        return;
                    }
                    var packet = Load(file);
                    if (packet == null || Text(packet["schema_version"]) != "uma.skill_inventory_packet.v1" ||
                        packet["currency_scope"] != null && Text(packet["currency_scope"]) != "skill_points_only") return;
                    var scanTurn = Text((packet["capture_binding"] as JObject)?["turn_id"]);
                    var workerTurn = Text(worker["turn_id"]) ?? Text((worker["context"] as JObject)?["turn_id"]);
                    if (scanTurn != null && workerTurn != null && scanTurn!=workerTurn) return;
                    var before = Number((worker["before"] as JObject)?["current_skill_points"]);
                    var observed = Number(packet["current_skill_points"]);
                    if (before!=null && observed!=null && before!=observed) return;
                    var skills = Candidates(packet,purchased);
                    if (skills.Count==0 || skills.Count>remainingRows) return;
                    remainingRows -= skills.Count;
                    // batch_NNN numbers physical attempts, including failed swipes.
                    // A verified purchase always has the same ordinal in both tabs.
                    if (terminalBatch) label=Text(debit?["label"]) ?? "";
                    var group=new JObject { ["label"]=label, ["before"]=observed ?? before, ["skills"]=skills };
                    if (terminalBatch && debit==null) scansOnly.Add((group,terminal));
                    packets.Add(file,group);
                    scans.Add(group);
                }
                catch (Exception e) when (Unavailable(e)) { }
            }

            JObject? mid = null;
            int? LedgerDay(int? turn) => turn is > 0 && Number(mid?["last_checked_turn"]) == turn
                && (Text(mid?["run_session_id"]) is not string owner || owner == Path.GetFileName(root))
                ? ScheduledDay(mid) : null;

            int? VisitDay(string path, JObject worker, string kind, int? turn, JObject? stage)
            {
                if (kind == "终局" || turn is not (>= 0 and < 1000)) return null;
                var folder = Path.GetDirectoryName(path)!;
                var visit = Path.GetDirectoryName(folder);
                string? owner = uaf ? Path.GetFileName(visit) : Path.GetFileName(root);
                if (Text(worker["run_session_id"]) is string run && run!=owner) return null;
                var year = Number(worker["year"]);
                if (uaf) return owner == $"t{turn:D2}" && (year==null || year==turn/24+1) ? turn : null;
                // L'Arc next_turn counts actions from 1, not calendar slots. Fixed
                // races and resumed careers make arithmetic on that counter unsafe.
                if (turn == 0) return null;
                if (stage != null) return year==null || Number(stage["year"])==year ? ArcDay(stage,kind,turn.Value) : null;
                var day = LedgerDay(turn);
                if (visit!=null && Path.GetFileName(folder)=="worker")
                {
                    var entry = Load(Local("report.json","report.json",visit),visit:true);
                    if (entry?["worker"] is JObject proof && Number(proof["turn_index"])==turn
                        && (Text(proof["run_session_id"]) is not string sessionId || sessionId == owner)
                        && ScheduledDay(entry) is int observed)
                    {
                        if (day!=null && day!=observed) return null;
                        day = observed;
                    }
                }
                return day is int slot && year!=null && slot/24+1!=year ? null : day;
            }

            void Worker(string? raw, string kind, string? relativeTo = null, JObject? ledger = null, JObject? stage = null)
            {
                var path = Local(raw,"worker_report.json",relativeTo);
                var worker = Load(path);
                if (worker == null) return;
                var turn = Number(worker["turn_index"]);
                var label = VisitLabel(kind,turn,uaf,VisitDay(path!,worker,kind,turn,stage));
                var verified = IsTrue(worker["ok"])
                    && Text(worker["stage"]) == "complete"
                    && Text(worker["reason"]) is ("race_skill_learning_verified" or "harvest_skill_learning_verified"
                        or "prerace_skills_learned" or "confirmed_purchase_returned")
                    && (worker["learning_result"] is not JObject learned || IsTrue(learned["ok"]));
                var count = output.Count;
                var original = worker;
                var inventoryOwner = path;
                if (verified)
                {
                    if (Text(worker["reason"]) == "confirmed_purchase_returned" && (scans != null || worker["selected_skills"] == null)
                        && Text(worker["recovery_of"]) is string from)
                    {
                        inventoryOwner = Local(Path.Combine(from,"worker_report.json"),"worker_report.json");
                        var source = Load(inventoryOwner,recoverySource:true);
                        if (source == null || Number(source["turn_index"]) != turn ||
                            Number(source["remaining_skill_points"]) != Number(worker["remaining_skill_points"])) return;
                        original = source;
                        if (worker["selected_skills"] == null) worker = source;
                    }
                    Add(worker,kind,turn,label);
                }
                if (scans!=null && ledger!=null && count==output.Count && Number(ledger["turn_index"])==turn)
                    Add(ledger,kind,turn,label,ledger:true);
                Scan(inventoryOwner,original,kind,turn,count < output.Count ? output.Last as JObject : null,label);
            }

            void UnrecordedVisits()
            {
                // L'Arc appends purchase_history only for successful debits.
                // Follow bounded, known segment names for scans with no cart.
                int left=80;
                var segments = Directory.EnumerateFileSystemEntries(root).Take(256)
                    .Where(path=>System.Text.RegularExpressions.Regex.IsMatch(Path.GetFileName(path),
                        @"^autonomous_[0-9]{12}_[0-9a-f]{4}$")).OrderBy(p=>p,StringComparer.Ordinal).Take(16);
                foreach (var path in segments)
                {
                    var name=Path.GetFileName(path);
                    if (Local(name,name) is not string segment || !Directory.Exists(segment)) continue;
                    try
                    {
                        foreach (var visit in Directory.EnumerateFileSystemEntries(segment).Take(256))
                        {
                            var leaf=Path.GetFileName(visit);
                            if (!System.Text.RegularExpressions.Regex.IsMatch(leaf,@"^support_skills_[0-9]{3}$")) continue;
                            if (left--<=0) return;
                            Worker(Path.Combine(visit,"worker","worker_report.json"),"中途");
                        }
                        // Race-day visits sit inside a route directory. Follow the
                        // segment's own references rather than walking its subtree.
                        if (bytesLeft < 16 * 1024 * 1024) continue;
                        var summary = Load(Local("summary.json","summary.json",segment));
                        if (Text(summary?["run_session_id"]) != Path.GetFileName(root)
                            || summary?["support_skill_startup"] is not JArray visits) continue;
                        foreach (var entry in visits.OfType<JObject>().Take(80))
                        {
                            var prep=(entry["worker"] as JObject)?["preparation"] as JObject;
                            var file=Local(Text(prep?["inventory_path"]),"skill_inventory.packet.json",segment);
                            if (file==null || !file.StartsWith(segment+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)) continue;
                            var route=Directory.GetParent(file)?.Parent;
                            if (route?.Name!="worker" || !System.Text.RegularExpressions.Regex.IsMatch(
                                    route.Parent?.Name??"", @"^race_day_skills_[0-9]{2,4}$")) continue;
                            if (left--<=0) return;
                            Worker(Path.Combine(route.FullName,"worker_report.json"),"中途");
                        }
                    }
                    catch (Exception e) when (Unavailable(e)) { }
                }
            }

            var home = uaf ? Path.Combine(root,"learn") : root;
            if (uaf)
            {
                if (Local("m","m") != null)
                    for (int i=0;i<78;i++) Worker($"m/t{i:D2}/worker/worker_report.json","中途");
            }
            else
            {
                mid = Load(Local("session/larc_support_skill_startup.json","larc_support_skill_startup.json"));
                if (mid?["purchase_history"] is JArray history)
                    foreach (var purchase in history.OfType<JObject>().Take(100))
                    {
                        var count = output.Count;
                        Worker(Text(purchase["worker_report_path"]),"中途",ledger:purchase);
                        var turn = Number(purchase["turn_index"]);
                        if (count==output.Count) Add(purchase,"中途",turn,VisitLabel("中途",turn,false,LedgerDay(turn)),ledger:true);
                    }
                if (scans!=null) UnrecordedVisits();
                var stages = Load(Local("session/larc_arc_skills.json","larc_arc_skills.json"))?["stages"] as JObject;
                foreach (var year in new[]{"2","3"})
                    if (stages?[year] is JObject stage && stage["batches"] is JArray batches)
                        foreach(var entry in batches.Take(24))
                            Worker(Text(entry),year=="2"?"经典级凯旋门":"资深级凯旋门",stage:stage);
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
            else if (scans!=null && terminalPath==null && Local("s","s",home)!=null)
                for(int i=1;i<=32;i++) Worker($"s/batch_{i:D3}/worker_report.json","终局",home);
            Worker(Text(session?["worker_report_path"]),"终局",home);
            int skipped=0, finalBatch=terminal;
            foreach (var (group,paid) in scansOnly)
                if (Text(group["label"])=="") // A later recovery may have linked this scan to its debit.
                    group["label"]=paid<terminal ? $"终局扫描 {++skipped} · 未见购买" : $"终局第 {++finalBatch} 批";
        }
        catch(Exception e) when (Unavailable(e)) { return new JArray(); }
        return output;
    }
}
