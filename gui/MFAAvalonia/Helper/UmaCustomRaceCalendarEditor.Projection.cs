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

    // Dates in the game calendar are zero based. The catalog is shared, availability is not.
    private static IEnumerable<JObject> UafRaceGoals(JArray goals) => goals.OfType<JObject>()
        .Where(g => g.Str("type") == "race" && (int?)g["turn"] is >= 12 and < 72);

    // Keep fixed objectives visible and reserved even when a branch makes goal.<turn> ambiguous.
    internal static HashSet<int> UafStyleGoals(JArray goals)
    {
        var turns = UafRaceGoals(goals).Select(g => (int)g["turn"]!).ToHashSet();
        foreach (var goal in goals.OfType<JObject>())
            if (goal.Str("type") == "branch" && (int?)goal["turn"] is int day) turns.Remove(day);
        return turns;
    }

    private static Dictionary<int,LarcFixedGoal> UafFixedGoals(string? cardId)
    {
        var fixedRaces=new Dictionary<int,LarcFixedGoal>();
        if(string.IsNullOrEmpty(cardId)||cardId=="current")return fixedRaces;
        var entry=UmaUafPreviewCatalog.Entries(AppContext.BaseDirectory,"goals.json")
            .FirstOrDefault(v=>v.Str("card_id")==cardId);
        if(entry?["goals"] is not JArray goals)return fixedRaces;
        var styleDays=UafStyleGoals(goals);
        foreach(var g in UafRaceGoals(goals)){
            int turn=(int)g["turn"]!;
            fixedRaces[turn]=new(g.Str("name")??"个人目标",g.Str("grade")??"目标",
                g.Str("description")??"按目标参赛","goal."+turn,"#9F1239","#E11D48",g.Str("race_id"),
                CanSetStyle:styleDays.Contains(turn));
        }
        return fixedRaces;
    }

    private static UmaCustomRaceEntry[] UafCatalog(Dictionary<int,LarcFixedGoal> dates)
        => LoadCatalog(AppContext.BaseDirectory).Concat(uafOpenEntries)
            .Where(r=>r.LarcOrdinal is >=12 and <72).OrderBy(r=>r.LarcOrdinal).ThenBy(r=>GradeRank(r.Grade))
            .Select(r=>r with { LarcSelectable=!dates.ContainsKey(r.LarcOrdinal),
                LarcConflictReason=dates.TryGetValue(r.LarcOrdinal,out var target)?"个人目标 · "+target.Title:null }).ToArray();

    internal static Projection? UafProjection(string? cardId,JObject options)
    {
        var personal=UafProjection(cardId);
        if(personal==null && options["custom_races"] is not JArray{Count:>0})return null;
        var reserved=UafFixedGoals(cardId);
        var lookup=UafCatalog(reserved).ToDictionary(r=>r.RaceId,StringComparer.Ordinal);
        var custom=ReadNormalizedRaceIds(options,lookup,reserved.Keys)
            .Select(id=>lookup[id]).Select(r=>new GradedRace(r.Grade,r.Surface,r.DistanceCategory)).ToArray();
        personal??=new([],0,0,0,true,["请先选择马娘和衣装"]);
        return personal with {Races=personal.Races.Concat(custom).ToArray(),Custom=custom.Length};
    }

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
