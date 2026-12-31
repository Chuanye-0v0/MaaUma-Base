using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using MFAAvalonia.Helper;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

/// <summary>Read a single career's local action journal. Never open paths supplied by the journal.</summary>
internal static class CareerReviewTurns
{
    private const int MaxRows = 1024;
    private const int MaxBytes = 8 * 1024 * 1024;
    private static readonly string[] Training = ["速度", "耐力", "力量", "毅力", "智力"];
    private static readonly string[] MoodLabels = ["", "极差", "较差", "一般", "上佳", "极佳"];
    private static Dictionary<string, string>? _supportNames;

    private static Dictionary<string, string> SupportNames()
    {
        if (_supportNames != null) return _supportNames;
        var map = new Dictionary<string, string>(StringComparer.Ordinal);
        try
        {
            foreach (var entry in UmaUafPreviewCatalog.Entries(AppContext.BaseDirectory, "supports.json"))
            {
                var id = entry["card_id"]?.ToString();
                var name = (string?)entry["character_name"] ?? (string?)entry["name"];
                if (!string.IsNullOrEmpty(id) && !string.IsNullOrEmpty(name))
                    map[id] = name;
            }
        }
        catch { }
        _supportNames = map;
        return map;
    }

    private static string ActionLabel(string raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "";
        var parts = raw.Split('+', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var labels = new List<string>();
        foreach (var part in parts)
        {
            if (part.StartsWith("train:", StringComparison.Ordinal)
                && int.TryParse(part[6..], out var slot) && slot is >= 0 and <= 4)
                labels.Add(Training[slot] + "训练");
            else if (part.StartsWith("consult:", StringComparison.Ordinal))
            {
                var c = part.Split(':');
                labels.Add(c.Length == 3 ? $"商量({ColorName(c[1])}→{ColorName(c[2])})" : "商量");
            }
            else if (part == "rest") labels.Add("休息");
            else if (part == "infirmary") labels.Add("医务室");
            else if (part == "outing:ryoka") labels.Add("凉花外出");
            else if (part.StartsWith("outing", StringComparison.Ordinal)) labels.Add("外出");
            else if (part.StartsWith("race", StringComparison.Ordinal)) labels.Add("比赛");
            else labels.Add(part);
        }
        return string.Join(" + ", labels);
    }

    private static JObject? ReadUafBoardInspect(DirectoryInfo dir, int zeroBasedTurn)
    {
        var raw = Snapshot(dir, $"board-{zeroBasedTurn:00}.json");
        var doc = Parse(raw);
        if (doc == null) return null;
        var inspect = new JObject { ["kind"] = "turn" };
        if (doc["hud"] is JObject hud)
        {
            var moodIdx = Number(hud["mood"], 5) ?? 0;
            inspect["hud"] = new JObject
            {
                ["vital"] = hud["vital"]?.DeepClone(),
                ["max_vital"] = hud["max_vital"]?.DeepClone(),
                ["mood"] = moodIdx is >= 1 and <= 5 ? MoodLabels[moodIdx] : "",
                ["stats"] = hud["stats"]?.DeepClone(),
                ["totals"] = hud["totals"]?.DeepClone(),
            };
        }
        string chosenRaw = "";
        if (doc["decision"] is JObject dec)
        {
            chosenRaw = Text(dec["action"]);
            inspect["rule"] = Text(dec["applied_rule"]);
            inspect["risk_limit"] = dec["risk_limit"]?.DeepClone();
            inspect["consults"] = dec["consults_before"]?.DeepClone();
            inspect["action"] = ActionLabel(chosenRaw);
            var top3 = new JArray();
            if (dec["top3"] is JArray arr)
            {
                foreach (var entry in arr.OfType<JArray>().Take(3))
                {
                    if (entry.Count < 2) continue;
                    var act = Text(entry[0]);
                    var score = entry[1].Type is JTokenType.Float or JTokenType.Integer ? entry[1].Value<double>() : (double?)null;
                    if (score == null) continue;
                    top3.Add(new JObject
                    {
                        ["label"] = ActionLabel(act),
                        ["score"] = Math.Round(score.Value, 2),
                        ["chosen"] = act == chosenRaw,
                    });
                }
            }
            inspect["top3"] = top3;
        }
        if (doc["tabs"] is JArray tabs)
        {
            var names = SupportNames();
            var list = new JArray();
            foreach (var tab in tabs.OfType<JObject>().Take(5))
            {
                var slot = Number(tab["slot"], 4) ?? list.Count;
                var cards = new JArray();
                if (tab["cards"] is JArray cardArr)
                {
                    foreach (var c in cardArr.OfType<JObject>())
                    {
                        var cid = c["card_id"]?.ToString() ?? "";
                        var cname = names.TryGetValue(cid, out var found) ? found : (cid.Length > 0 ? $"卡#{cid}" : "支援卡");
                        cards.Add(new JObject
                        {
                            ["name"] = cname,
                            ["bond"] = c["bond_estimate"]?.DeepClone(),
                            ["shining"] = (bool?)c["shining"] == true,
                            ["hint"] = (bool?)c["hint"] == true,
                        });
                    }
                }
                list.Add(new JObject
                {
                    ["slot"] = slot,
                    ["slot_name"] = Training[Math.Clamp(slot, 0, 4)],
                    ["name"] = Text(tab["name"]),
                    ["color"] = ColorName(Text(tab["color"])),
                    ["risk"] = Number(tab["risk"], 100),
                    ["gain"] = tab["gain"]?.DeepClone(),
                    ["level_gain"] = Number(tab["level_gain"], 99),
                    ["hp_delta"] = tab["hp_delta"]?.DeepClone(),
                    ["cards"] = cards,
                });
            }
            inspect["tabs"] = list;
        }
        return inspect;
    }

    private static JObject BuildEventInspect(JObject choice)
    {
        var opts = choice["options"] as JArray ?? new JArray();
        var visible = choice["visible_effects"] as JArray ?? new JArray();
        var local = choice["local_effects"] as JArray ?? new JArray();
        var scores = choice["scores"] as JArray ?? new JArray();
        var chosen = Number(choice["chosen"], 20) ?? 0;
        var items = new JArray();
        for (int idx = 0; idx < opts.Count && idx < 6; idx++)
        {
            var eff = idx < visible.Count ? Text(visible[idx]) : "";
            if (eff.Length == 0 && idx < local.Count) eff = Text(local[idx]);
            double? sc = idx < scores.Count && scores[idx].Type is JTokenType.Float or JTokenType.Integer
                ? Math.Round(scores[idx].Value<double>(), 2) : null;
            items.Add(new JObject
            {
                ["index"] = idx + 1,
                ["text"] = Text(opts[idx]),
                ["effect"] = eff,
                ["score"] = sc,
                ["chosen"] = idx + 1 == chosen,
            });
        }
        return new JObject
        {
            ["kind"] = "event",
            ["source"] = Text(choice["source"]),
            ["options"] = items,
        };
    }

    internal static JArray Read(string directory, bool uaf)
    {
        var result = new JArray();
        try
        {
            if (string.IsNullOrWhiteSpace(directory) || !Path.IsPathFullyQualified(directory)
                || directory.StartsWith(@"\\", StringComparison.Ordinal)) return result;
            var dir = new DirectoryInfo(directory);
            for (var p = dir; p != null; p = p.Parent)
                if (!p.Exists || (p.Attributes & FileAttributes.ReparsePoint) != 0) return result;
            if (uaf) ReadUaf(dir, result);
            else ReadArc(dir, result);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException
                                    or NotSupportedException or JsonException or System.Security.SecurityException) { }
        return result;
    }

    private static string Snapshot(DirectoryInfo dir, string name)
    {
        var file = new FileInfo(Path.Combine(dir.FullName, name));
        if (!file.Exists || (file.Attributes & FileAttributes.ReparsePoint) != 0 || file.Length > MaxBytes) return "";
        using var stream = new FileStream(file.FullName, FileMode.Open, FileAccess.Read,
            FileShare.ReadWrite | FileShare.Delete);
        if (stream.Length > MaxBytes) return "";
        var bytes = new byte[(int)stream.Length];
        stream.ReadExactly(bytes);
        return Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF');
    }

    private static JObject? Parse(string text)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        try
        {
            using var reader = new JsonTextReader(new StringReader(text)) { DateParseHandling = DateParseHandling.None, MaxDepth = 32 };
            var value = JObject.Load(reader);
            return reader.Read() ? null : value;
        }
        catch (JsonException) { return null; }
    }

    private static int? Number(JToken? token, int max = 999) =>
        token?.Type == JTokenType.Integer && int.TryParse(token.ToString(), out int n) && n >= 0 && n <= max ? n : null;

    private static string Text(JToken? token)
    {
        if (token?.Type != JTokenType.String) return "";
        var raw = token.ToString().Trim();
        return raw.Length > 150 || raw.Contains(@":\") || raw.Contains("://") || raw.Any(char.IsControl)
            ? "" : raw;
    }

    private static string Option(JToken? options, int? chosen, string explicitText = "")
    {
        if (chosen is not > 0) return explicitText;
        var label = explicitText;
        if (label.Length == 0 && options is JArray a && a.Count >= chosen.Value) label = Text(a[chosen.Value - 1]);
        return "第 " + chosen + " 项" + (label.Length == 0 ? "" : " · " + label);
    }

    private static JObject Row(int? turn, string time, string kind, string title, string detail)
    {
        var item = new JObject { ["time"] = time, ["kind"] = kind, ["title"] = title, ["detail"] = detail };
        if (turn is > 0) item["turn"] = turn.Value;
        return item;
    }

    private static string ColorName(string color) => color switch
    {
        "blue" => "蓝色", "red" => "红色", "yellow" => "黄色", _ => ""
    };

    private static void ReadUaf(DirectoryInfo dir, JArray result)
    {
        // The series root is round 1. Its trace continues to receive batch-level markers for later rounds.
        int round = dir.Name.StartsWith("round-", StringComparison.Ordinal)
            && int.TryParse(dir.Name[6..], out var index) ? index : 1;
        using var reader = new StringReader(Snapshot(dir, "trace.jsonl"));
        int? turn = null, rank = null;
        string race = "", from = "", to = "", submitted = "";
        JObject? choice = null, verified = null, primary = null;
        var boardCache = new Dictionary<int, JObject?>();
        JObject? GetBoard(int oneBasedTurn)
        {
            int idx = oneBasedTurn - 1;
            if (idx < 0 || idx > 77) return null;
            if (!boardCache.TryGetValue(idx, out var cached))
            {
                cached = ReadUafBoardInspect(dir, idx);
                boardCache[idx] = cached;
            }
            return cached?.DeepClone() as JObject;
        }
        for (int i = 0; i < 32000 && result.Count < MaxRows && reader.ReadLine() is { } line; i++)
        {
            if (line.Length > 65536 || Parse(line) is not { } entry) { choice = null; continue; }
            var kind = Text(entry["kind"]);
            if (kind == "career-start" && Number(entry["index"], 1000) is int current && current != round) break;
            if (kind is "complete" or "career-complete") break;
            var at = Text(entry["at"]);
            string time = DateTime.TryParse(at, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out var when)
                ? when.ToString("HH:mm", CultureInfo.InvariantCulture) : "";
            var next = Number(entry["turn"], 77) + 1;
            if (kind is "career-start" or "run" or "pause" || next.HasValue && turn != next)
            {
                turn = next;
                rank = null;
                race = from = to = submitted = "";
                choice = verified = primary = null;
            }
            // Only associate a choice with the matching tap, not with a forecast or a later event.
            var purpose = Text(entry["purpose"]);
            if (kind == "input" && choice != null && (purpose == "needle-decline"
                || purpose.StartsWith("event-", StringComparison.Ordinal) && purpose.Length > 6 && char.IsDigit(purpose[6])))
            {
                var title = Text(choice["title"]);
                var source = Text(choice["source"]);
                var option = Option(choice["options"], Number(choice["chosen"], 20));
                var detail = string.Join(" · ", new[] { option, source.Length == 0 ? "" : "依据 " + source }.Where(s => s.Length > 0));
                var row = Row(turn, time, "事件", title.Length > 0 ? title : "事件选择", detail);
                if (choice["options"] is JArray)
                    row["inspect"] = BuildEventInspect(choice);
                result.Add(row);
            }
            choice = kind == "event" ? entry : null;
            if (kind == "race-start") race = Text(entry["name"]);
            if (kind == "training-verified") verified = entry;
            if (kind == "decision")
            {
                var parts = Text(entry["chosen"]).Split('+')[0].Split(':');
                to = parts.Length == 3 && parts[0] == "consult" ? ColorName(parts[2]) : "";
            }
            if (kind == "submitted") submitted = Text(entry["action"]);
            if (kind == "input" && purpose.StartsWith("convert-", StringComparison.Ordinal)) from = ColorName(purpose[8..]);
            if (kind == "input" && purpose == "consult-confirm")
            {
                var desc = from.Length == 0 ? "确认商量" : from + (to.Length == 0 ? "转色" : " → " + to);
                result.Add(Row(turn, time, "商量", desc, "点击确认"));
                from = "";
            }
            if (kind == "race-retry")
            {
                var reason = Text(entry["reason"]);
                if (reason == "open") rank = Number(entry["rank"], 18);
                if (reason is "clock" or "free" or "declined")
                {
                    string action = reason switch { "free" => "免费重赛", "clock" => "使用闹钟重赛", _ => "放弃重赛" };
                    result.Add(Row(turn, time, "比赛", action, (rank > 0 ? $"第 {rank} 名 · " : "") + (race.Length > 0 ? race : "目标赛")));
                    rank = null;
                }
            }
            if (kind == "meet-result" && Number(entry["stage"],4) is int stage && Number(entry["wins"],15) is int wins)
                result.Add(Row(turn, time, "比赛", $"第 {stage + 1} 届 UAF 大赛", $"{wins} 项获胜"));
            if (kind == "settled")
            {
                if (primary != null && Text(entry["action"]) == submitted)
                    primary["detail"] = Text(primary["detail"]).Replace("已点击", "回合已推进");
                turn = null;
                rank = null;
                race = from = to = submitted = "";
                verified = primary = null;
            }
            if (kind != "input") continue;
            JObject? actionRow = null;
            var slot = purpose switch
            {
                "execute-speed" => 0, "execute-stamina" => 1, "execute-power" => 2,
                "execute-guts" => 3, "execute-wisdom" => 4, _ => -1
            };
            if (slot >= 0)
            {
                var detail = "已点击";
                if (verified != null && Number(verified["slot"],4) == slot)
                {
                    if (Number(verified["risk"],100) is int risk) detail = $"失败率 {risk}% · " + detail;
                    var color = ColorName(Text(verified["color"]));
                    if (color.Length > 0) detail = color + " · " + detail;
                }
                actionRow = Row(turn, time, "训练", Training[slot] + "训练", detail);
            }
            else if (purpose == "confirm-race")
            {
                var name = race;
                if (name.Length == 0 && submitted.StartsWith("race:", StringComparison.Ordinal))
                    name = submitted == "race:goal" ? "目标赛" : submitted[5..];
                actionRow = Row(turn, time, "比赛", name.Length > 0 ? name : "确认参赛", "已点击");
            }
            else if (purpose is "rest" or "infirmary" or "select-ryoka" or "outing-confirm" or "rest-confirm" or "infirmary-confirm")
            {
                if (primary != null && purpose.EndsWith("-confirm", StringComparison.Ordinal)) continue;
                actionRow = purpose switch
                {
                    "rest" or "rest-confirm" => Row(turn,time,"休息","休息","已点击"),
                    "infirmary" or "infirmary-confirm" => Row(turn,time,"其他","医务室","已点击"),
                    _ => Row(turn,time,"外出",purpose == "select-ryoka" ? "与都留岐凉花外出" : "外出","已点击")
                };
            }
            if (actionRow != null)
            {
                if (turn is > 0 && GetBoard(turn.Value) is JObject inspect)
                    actionRow["inspect"] = inspect;
                primary = actionRow;
                result.Add(actionRow);
            }
        }
    }

    private static void ReadArc(DirectoryInfo dir, JArray result)
    {
        var session = new DirectoryInfo(Path.Combine(dir.FullName, "session"));
        if (session.Exists)
        {
            if ((session.Attributes & FileAttributes.ReparsePoint) != 0) return;
            dir = session;
        }
        var actions = Parse(Snapshot(dir, "larc_confirmed_strategy_history.json"))?["actions"] as JArray;
        var events = Parse(Snapshot(dir, "event_progress_summary.json"))?["confirmed_occurrences"] as JArray
            ?? Parse(Snapshot(dir, "event_progress.json"))?["occurrences"] as JArray;
        var ordered = new System.Collections.Generic.List<(int turn, int order, JObject row)>();
        if (actions != null)
        foreach (var action in actions.OfType<JObject>().Take(MaxRows))
        {
            int? turn = Number(action["turn_index"]);
            if (turn is not > 0 || action["execution_confirmed"]?.Type != JTokenType.Boolean || !(bool)action["execution_confirmed"]!) continue;
            var (kind, title) = Text(action["action_type"]) switch
            {
                "train" => ("训练", "训练"), "ss" => ("其他","SS 对决"), "race" => ("比赛","参赛"),
                "outing" => ("外出","外出"), "rest" => ("休息","休息"), _ => ("","")
            };
            if (title.Length > 0) ordered.Add((turn.Value,1,Row(turn, "", kind, title, "已确认执行")));
        }
        if (events != null)
        foreach (var e in events.OfType<JObject>().Take(MaxRows))
        {
            var chosen = Number(e["selected_option_index"], 20);
            var detail = Option(e["visible_option_texts"], chosen, Text(e["selected_option_text"]));
            if (detail.Length == 0) continue;
            var turn = Number(e["turn_index"]);
            var title = Text(e["title"]);
            ordered.Add((turn is > 0 ? turn.Value : int.MaxValue, Text(e["phase"]) == "before" ? 0 : 2,
                Row(turn, "", "事件", title.Length > 0 ? title : "事件选择", detail)));
        }
        foreach (var line in ordered.OrderBy(o => o.turn).ThenBy(o => o.order).Take(MaxRows)) result.Add(line.row);
    }
}
