using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaCustomRaceCalendarEditor
{
    // A race run in two years is two starts. These counts describe the schedule,
    // not the number of victories or distinct races for parent compatibility.
    internal sealed record GradedRace(string Grade, string? Surface, string? Distance);
    internal sealed record Projection(GradedRace[] Races, int Custom, int Debut, int Other,
        bool Pending, string[] Details)
    {
        public int G1 => Races.Count(r => r.Grade == "G1");
        public int Target => Races.Length - Custom;
        public string SurfaceText => $"草地 {Races.Count(r => r.Surface == "turf")}　泥地 {Races.Count(r => r.Surface == "dirt")}";
        public string DistanceText => $"短 {Distance("sprint")}　英 {Distance("mile")}　中 {Distance("medium")}　长 {Distance("long")}";
        private int Distance(string key) => Races.Count(r => r.Distance == key);
    }

    internal static Projection LarcProjection(JObject options)
    {
        var optional = SelectedRaces(options);
        // All six L'Arc goals are medium turf. Selection already reserves their dates.
        var races = LarcFixedGoals.Values.Select(g => new GradedRace(g.Grade, "turf", "medium"))
            .Concat(optional.Select(r => new GradedRace(r.Grade, r.Surface, r.DistanceCategory)));
        return new(races.ToArray(), optional.Length, 1, 0, false, []);
    }

    // Read-only data for the UAF preview. Never populate custom_races or fall
    // back to another outfit (or the L'Arc calendar) when a card is unknown.
    private static readonly Lazy<Dictionary<string, Projection>> UafGoals = new(LoadUafGoals);
    internal static Projection? UafProjection(string? cardId) =>
        string.IsNullOrWhiteSpace(cardId) || cardId == "current" ? null : UafGoals.Value.GetValueOrDefault(cardId);

    private static Dictionary<string, Projection> LoadUafGoals()
    {
        var rows = new Dictionary<string, Projection>();
        try
        {
            foreach (var entry in UmaUafPreviewCatalog.Entries(AppContext.BaseDirectory, "goals.json"))
                if (entry.Str("card_id") is { Length: > 0 } id && entry.Arr("goals") is { Count: > 0 } goals)
                    rows[id] = ProjectPersonalGoals(goals);
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException or JsonException)
        {
            // Optional calendar unavailable. Let the user know that goals are pending.
        }
        return rows;
    }

    private static Projection ProjectPersonalGoals(JArray goals)
    {
        var races = new List<GradedRace>();
        var details = new List<string>();
        var debut = 0;
        var other = 0;
        var pending = false;
        static int Turn(JObject goal) => int.TryParse(goal.Str("turn"), out var t) && t is >= 0 and < 72 ? t : -1;
        static string Label(JObject goal) => goal.Str("name") ?? goal.Str("description") ?? "名称待确认";
        static string Requirement(JObject goal) => goal.Str("description") is { Length: > 0 } text && text != Label(goal)
            ? $" · {text}" : "";
        var personal = goals.OfType<JObject>().Where(g => g.Str("type") != "final");
        foreach (var date in personal.GroupBy(Turn).OrderBy(g => g.Key < 0 ? 72 : g.Key))
        {
            var turn = date.Key;
            var when = turn < 0 ? "日期待确认" : $"{YearTabName(YearFromOrdinal(turn))} {turn % 24 / 2 + 1}月{(turn % 2 == 0 ? "上" : "下")}";
            var starts = date.Where(g => g.Str("type") is "race" or "debut")
                .DistinctBy(g => g.Str("race_id") ?? Label(g)).ToArray();
            if ((turn < 0 && starts.Length > 0) || starts.Length > 1)
            {
                pending = true;
                details.Add($"{when} · 待确认　{string.Join(" / ", starts.Select(Label))}");
            }
            else if (starts.Length == 1)
            {
                var goal = starts[0];
                var grade = goal.Str("grade");
                var label = Label(goal);
                if (goal.Str("type") == "debut")
                {
                    debut++;
                    details.Add($"{when} · 出道战（另计）");
                }
                else
                {
                    var surface = goal.Str("surface");
                    var distance = goal.Str("distance_category");
                    if (grade is "G1" or "G2" or "G3")
                    {
                        races.Add(new(grade, surface, distance));
                        pending |= surface is not ("turf" or "dirt") || distance is not ("sprint" or "mile" or "medium" or "long");
                    }
                    else if (string.IsNullOrWhiteSpace(grade)) pending = true;
                    else other++;
                    var track = surface switch { "turf" => "草地", "dirt" => "泥地", _ => "" };
                    var meters = goal.Str("distance_m") is { } length ? length + "m" : "";
                    var reference = goal.Str("source") == "tw" ? "（台服名）" : "";
                    details.Add($"{when} · {grade ?? "级别待确认"} {label}{reference}\n{track}{meters}{Requirement(goal)}".Trim());
                }
            }
            foreach (var goal in date.Where(g => g.Str("type") is not ("race" or "debut")))
            {
                var kind = goal.Str("type") switch { "condition" => "条件", "branch" => "分支", _ => "待确认" };
                if (kind != "条件" || goal.Str("description") == "待游戏确认") pending = true;
                var stage = kind == "分支" && goal.Str("stage") is { } n ? $" {n}" : "";
                details.Add($"{when} · {kind}{stage}　{Label(goal)}{Requirement(goal)}");
            }
        }
        return new(races.ToArray(), 0, debut, other, pending, details.ToArray());
    }
}
