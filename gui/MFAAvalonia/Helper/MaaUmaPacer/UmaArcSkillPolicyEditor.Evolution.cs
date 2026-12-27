using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaArcSkillPolicyEditor
{
    private sealed record Evolution(string Card, string BaseId, string BaseName, string Id, string Name, bool Verified);

    private sealed record ScenarioEvolution(string SkillId, string FromName, string Name, bool Verified);

    private readonly List<Evolution> evolutions = new();
    private readonly List<ScenarioEvolution> scenarioEvolutions = new();
    private readonly Dictionary<string,string> evolutionTrainees = new();
    private readonly StackPanel evolutionPanel = new() {Name="ArcEvolution", Spacing=7};
    private readonly StackPanel evolutionRows = new() {Name="ArcEvolutionChoices", Spacing=5};
    private readonly StackPanel scenarioEvolutionRows = new() {Name="ArcScenarioEvolutionChoices", Spacing=4};
    private readonly TextBlock evolutionNote = Note("");
    private readonly TextBlock evolutionReference = Note("");
    private readonly Expander scenarioEvolution = new()
    {
        Name="ArcScenarioEvolution", HorizontalContentAlignment=HorizontalAlignment.Stretch, IsVisible=false
    };
    private JObject byCard = new();
    private string evolutionCard = "";
    private string? evolutionScenario;

    // CardId is the six-digit trainee card key. The outfit artwork id can be different.
    public void SetEvolutionCharacter(string? cardId, string? scenario = null)
    {
        if (evolutionCard == (cardId ?? "") && evolutionScenario == scenario) return;
        evolutionCard = cardId ?? "";
        evolutionScenario = scenario;
        // UAF passes the selected shared list and the course target separately.
        // The inline L'Arc ladder and its legacy race stages are not evaluated.
        ladderDetails.IsVisible=scenario!="uaf";
        RefreshStages();
        RenderEvolutionChoices();
    }

    private void LoadEvolutionCatalog(JArray rows, string data)
    {
        foreach (var row in rows.OfType<JObject>())
        {
            if ((string?)row["rarity"] != "evolved"
                || !skillByKey.TryGetValue((string?)row["skill_id"] ?? "", out var target)
                || row["knowledge"]?["evolution"] is not JArray links) continue;
            foreach (var link in links.OfType<JObject>())
                if (skillByKey.TryGetValue((string?)link["from_skill_id"] ?? "", out var original)
                    && link["card_id"]?.ToString() is {Length: > 0} card
                    && original.DbId.Length > 0 && target.DbId.Length > 0)
                {
                    evolutions.Add(new(card,original.DbId,original.Name,target.DbId,target.Name,true));
                    if (link["character_name_zh_cn"]?.ToString() is {Length:>0} name
                        && link["outfit_name_zh_cn"]?.ToString() is {Length:>0} outfit)
                        evolutionTrainees.TryAdd(card, name+" · "+outfit.Trim('[',']'));
                }
        }

        // A translated title is useful as a reference only. Never replace a verified CN name.
        var path = Path.Combine(data, "cn_uaf_end", "evolution.json");
        if (!File.Exists(path)) return;
        try
        {
            var extra = JObject.Parse(File.ReadAllText(path));
            if (extra["schema"]?.ToString() != "1" || extra["entries"] is not JArray entries) return;
            var known = evolutions.Select(e => (e.Card,e.BaseId,e.Id)).ToHashSet();
            foreach (var row in entries.OfType<JObject>())
            {
                var card = row["card_id"]?.ToString() ?? "";
                var original = row["from_skill_id"]?.ToString() ?? "";
                var id = row["skill_id"]?.ToString() ?? "";
                var fromName = row["from_name"]?.ToString() ?? "";
                var name = row["name"]?.ToString() ?? "";
                if (card.Length == 0 || original.Length == 0 || id.Length == 0
                    || string.IsNullOrWhiteSpace(name) || string.IsNullOrWhiteSpace(fromName)
                    || !known.Add((card,original,id))) continue;
                evolutions.Add(new(card,original,fromName,id,name,row["cn_verified"]?.Type == JTokenType.Boolean
                    && (bool)row["cn_verified"]!));
            }
            if (extra["scenario_entries"] is JArray scenario)
            {
                var seen = new HashSet<string>(StringComparer.Ordinal);
                foreach (var r in scenario.OfType<JObject>())
                {
                    var sid = r["skill_id"]?.ToString() ?? "";
                    var fromName = r["from_name"]?.ToString() ?? "";
                    var name = r["name"]?.ToString() ?? "";
                    if (r["scenario_id"]?.ToString() != "uaf" || sid.Length == 0
                        || string.IsNullOrWhiteSpace(fromName) || string.IsNullOrWhiteSpace(name)
                        || !seen.Add(sid)) continue;
                    var verified = r["cn_verified"]?.Type == JTokenType.Boolean && (bool)r["cn_verified"]!;
                    scenarioEvolutions.Add(new(sid, fromName, name, verified));
                }
                if (scenarioEvolutions.Count > 0)
                {
                    scenarioEvolution.Content = scenarioEvolutionRows;
                    PacerPolishTheme.StyleContentExpander(scenarioEvolution,
                        $"UAF 剧本进化 · {scenarioEvolutions.Count} 项（可单独取消勾选跳过）");
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            LoggerHelper.Warning($"Could not load optional evolution names: {ex.GetType().Name}");
        }
    }

    private void BuildEvolutionPanel()
    {
        var title = PacerPolishTheme.TextBlock("技能进化",PacerPolishTheme.BodySize);
        title.FontWeight = FontWeight.SemiBold;
        title.VerticalAlignment = VerticalAlignment.Center;
        var fallback = PacerPolishTheme.TextBlock("默认选择",PacerPolishTheme.HintSize,PacerPolishTheme.Sub);
        fallback.VerticalAlignment = VerticalAlignment.Center;
        evolutionPanel.Children.Add(new WrapPanel { Children =
        {
            new StackPanel {Orientation=Orientation.Horizontal,Spacing=14, Margin=new Avalonia.Thickness(0,0,18,0), Children={title,evoEnabled}},
            new StackPanel {Orientation=Orientation.Horizontal,Spacing=8, Children={fallback,evoBranchPicker}},
        }});
        evolutionNote.Name = "ArcEvolutionHint";
        evolutionReference.Name = "ArcEvolutionReference";
        foreach (var note in new[]{evolutionNote,evolutionReference})
            PacerPolishTheme.Bind(note,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        evolutionPanel.Children.Add(evolutionRows);
        evolutionPanel.Children.Add(evolutionReference);
        evolutionPanel.Children.Add(evolutionNote);
        evolutionPanel.Children.Add(scenarioEvolution);
        Children.Add(evolutionPanel);
    }

    private static string? CanonicalBranch(string? key) => key switch
    {
        "branch_1" => "original", "branch_2" => "scenario", _ => key
    };

    private void LoadEvolution(JObject? policy)
    {
        evoEnabled.IsChecked = (bool?)policy?["enabled"] != false;
        var branch = (string?)policy?["default_branch"] ?? "original";
        evoBranchPicker.SelectedIndex = FindChoiceIndex(EvolutionBranches, CanonicalBranch(branch), -1);
        byCard = policy?["by_card"]?.DeepClone() as JObject ?? new JObject();
        RenderEvolutionChoices();
    }

    private void RenderScenarioEvolutionChoices()
    {
        scenarioEvolutionRows.Children.Clear();
        var overrides = loaded.Obj("evolution_policy")?.Obj("overrides");
        foreach (var item in scenarioEvolutions)
        {
            var skipped = string.Equals((string?)overrides?[item.FromName], "skip", StringComparison.OrdinalIgnoreCase);
            var suffix = item.Verified ? "" : "（译名仅供参考）";
            var cb = new CheckBox
            {
                Name = "ArcScenarioEvo" + item.SkillId,
                Content = $"{item.FromName} → {item.Name}{suffix}",
                IsChecked = !skipped,
            };
            cb.IsCheckedChanged += (_, _) =>
            {
                if (loading) return;
                var policy = loaded["evolution_policy"] as JObject;
                if (policy == null)
                {
                    policy = new JObject { ["enabled"] = evoEnabled.IsChecked == true, ["overrides"] = new JObject() };
                    loaded["evolution_policy"] = policy;
                }
                var map = policy["overrides"] as JObject;
                if (map == null)
                {
                    map = new JObject();
                    policy["overrides"] = map;
                }
                if (cb.IsChecked == false) map[item.FromName] = "skip";
                else if (string.Equals((string?)map[item.FromName], "skip", StringComparison.OrdinalIgnoreCase)) map.Remove(item.FromName);
                Notify();
            };
            scenarioEvolutionRows.Children.Add(cb);
        }
    }

    private JObject ReadEvolution()
    {
        var policy = loaded.Obj("evolution_policy")?.DeepClone() as JObject ?? new JObject();
        policy["enabled"] = evoEnabled.IsChecked == true;
        var index = evoBranchPicker.SelectedIndex;
        if (index >= 0 && index < EvolutionBranches.Length
            && CanonicalBranch((string?)policy["default_branch"]) != EvolutionBranches[index].Key)
            policy["default_branch"] = EvolutionBranches[index].Key;
        policy["overrides"] ??= new JObject();
        if (byCard.Count > 0) policy["by_card"] = byCard.DeepClone();
        else policy.Remove("by_card");
        return policy;
    }

    private void RenderEvolutionChoices()
    {
        evolutionRows.Children.Clear();
        var card = evolutionCard;
        var owned = evolutions.Where(e => e.Card == card).ToArray();
        var saved = byCard[card] as JObject;
        var legacy = loaded.Obj("evolution_policy")?.Obj("overrides");
        var reference = owned.Where(e => !e.Verified).Select(e => $"{e.BaseName} → {e.Name}").ToArray();
        evolutionReference.Text = reference.Length > 0
            ? "译名仅供参考，暂不可指定 · "+string.Join("、",reference) : "";
        foreach (var group in owned.Where(e => e.Verified).GroupBy(e => e.BaseId))
        {
            var first = group.First();
            var key = first.BaseId;
            var choices = new List<ChoiceItem> {new("default", "遵循默认")};
            choices.AddRange(group.OrderBy(e => e.Id, StringComparer.Ordinal).Select(e => new ChoiceItem(e.Id,e.Name)));
            choices.Add(new("skip", "不进化"));
            var old = (string?)legacy?[first.BaseName];
            if (!string.IsNullOrEmpty(old))
            {
                var description = EvolutionBranches.FirstOrDefault(b => b.Key == CanonicalBranch(old))?.Label ?? old;
                choices.Add(new(null, "沿用旧设置 · "+description));
            }
            var selected = (string?)saved?[key] ?? (string.IsNullOrEmpty(old) ? "default" : null);
            var picker = new ComboBox
            {
                Name = "ArcEvolutionFrom"+key, HorizontalAlignment=HorizontalAlignment.Stretch,
                ItemsSource = choices.Select(c => c.Label).ToArray(),
                SelectedIndex = choices.FindIndex(c => c.Key == selected),
                PlaceholderText = "原目标未收录，不进化",
            };
            picker.SelectionChanged += (_,_) =>
            {
                if (loading || picker.SelectedIndex < 0 || card != evolutionCard) return;
                var value = choices[picker.SelectedIndex].Key;
                if (value == null || (value == "default" && string.IsNullOrEmpty(old)))
                {
                    if (byCard[card] is JObject map)
                    {
                        map.Remove(key);
                        if (!map.HasValues) byCard.Remove(card);
                    }
                }
                else
                {
                    if (byCard[card] is not JObject map) byCard[card] = map = new JObject();
                    map[key] = value;
                }
                Notify();
            };
            var name = PacerPolishTheme.TextBlock(first.BaseName,PacerPolishTheme.BodySize);
            name.VerticalAlignment=VerticalAlignment.Center;
            var arrow = PacerPolishTheme.TextBlock("→",PacerPolishTheme.BodySize,PacerPolishTheme.Sub);
            arrow.VerticalAlignment=VerticalAlignment.Center;
            var row = new Grid { ColumnDefinitions=new("150,Auto,*"), ColumnSpacing=10 };
            Grid.SetColumn(arrow,1);
            Grid.SetColumn(picker,2);
            row.Children.Add(name);
            row.Children.Add(arrow);
            row.Children.Add(picker);
            evolutionRows.Children.Add(row);
        }
        RenderScenarioEvolutionChoices();
        RefreshEvolutionState();
    }

    private void RefreshEvolutionState()
    {
        var enabled = evoEnabled.IsChecked == true;
        evolutionPanel.IsVisible = TerminalSkills;
        scenarioEvolution.IsVisible = evolutionScenario == "uaf" && scenarioEvolutions.Count > 0;
        scenarioEvolutionRows.IsEnabled = enabled;
        evoBranchPicker.IsEnabled = enabled;
        evolutionRows.IsVisible = enabled && evolutionRows.Children.Count > 0;
        evolutionReference.IsVisible = enabled && !string.IsNullOrEmpty(evolutionReference.Text);
        var trainee = evolutionTrainees.TryGetValue(evolutionCard, out var name) ? name+" · " : "";
        evolutionNote.Text = !enabled ? "结算时所有技能均选择「不进化」。"
            : evolutionRows.IsVisible ? trainee+"终局按清单学技时会自动补买未设为「不进化」且未禁买的觉醒与剧本进化原技能，并在满足条件时自动进化。"
            : evolutionCard is "" or "validation" or "current" ? "指定育成马娘和衣装后可逐项选择进化。当前沿用通用设置。"
            : "暂未收录该衣装的国服进化分支，当前沿用通用设置。";
    }
}
