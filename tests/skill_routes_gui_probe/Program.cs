using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();

static T Find<T>(Control root, string name) where T : Control =>
    root.GetLogicalDescendants().OfType<T>().Single(x => x.Name == name);
static void Click(Control root, string name) =>
    Find<Button>(root, name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
static void Check(bool result, string title)
{
    if (!result) throw new InvalidOperationException(title);
    Console.WriteLine("PASS " + title);
}
static void Modes(JObject p, string classic, string senior, string terminal)
{
    Check((string?)p.SelectToken("stage_policy.classic_arc.mode") == classic
        && (string?)p.SelectToken("stage_policy.senior_arc.mode") == senior
        && (string?)p.SelectToken("stage_policy.terminal.mode") == terminal
        && (bool?)p["enabled"] == (classic != "skip" || senior != "skip" || terminal != "skip"),
        $"independent choices {classic}, {senior}, {terminal}");
}

var blank = UmaWorkflowLibraryModel.CreateBlankBuild("skill probe", null);
var doc = UmaWorkflowLibraryModel.CompileV2(blank, "direct_career");
JObject Options() => (JObject)doc.SelectToken("policies.default.career_options")!;
var old = JObject.Parse("""{"enabled":true, "mode":"auto_cm", "auto_cm":true}""");
Options()["arc_policy"] = old.DeepClone();
Options()["terminal_skills"] = true;
var workflow = new UmaWorkflowRunConfigurationEditor(doc, value => doc = value, section:"mid_skills");
var arc = workflow.GetLogicalDescendants().OfType<UmaArcSkillPolicyEditor>().Single();
Check(workflow.TryCommitPending() && JToken.DeepEquals(Options()["arc_policy"], old),
    "browsing and saving a legacy build does not materialize defaults");
var classicPicker = Find<ComboBox>(arc, "ArcLadderClassicMode");
var seniorPicker = Find<ComboBox>(arc, "ArcLadderSeniorMode");
var terminalPicker = arc.GetLogicalDescendants().OfType<ComboBox>().Single(c => c.Name?.EndsWith("terminal_skills") == true);
Modes(arc.Read(), "skip", "skip", "skip");
Check(arc.Summary.Contains("清单为空") && arc.TerminalSkills, "empty legacy automatic mode settles without purchases");
terminalPicker.SelectedIndex = 1;
Modes((JObject)Options()["arc_policy"]!, "skip", "skip", "full_ladder");
Check((bool?)Options()["terminal_skills"] == true, "only terminal enabled");
classicPicker.SelectedIndex = 0;
seniorPicker.SelectedIndex = 2;
terminalPicker.SelectedIndex = 2;
Modes((JObject)Options()["arc_policy"]!, "allowlist", "full", "skip");
Check((bool?)Options()["terminal_skills"] == false, "manual finish preserved while learning before both races");
terminalPicker.SelectedIndex = 0;
Check((bool?)Options()["terminal_skills"] == true, "manual to auto finish even when arc draft is identical");
classicPicker.SelectedIndex = seniorPicker.SelectedIndex = 1;
Check(workflow.TryCommitPending() && JToken.DeepEquals(Options()["arc_policy"], old), "undo restores original policy");

var editor = new UmaArcSkillPolicyEditor();
editor.Load(null);
Find<ComboBox>(editor, "ArcLadderClassicMode").SelectedIndex = 0;
Modes(editor.Read(), "allowlist", "skip", "skip");
Check(!editor.Read().SelectTokens("ladder.tiers[*].skills[*]").Any(), "empty list is valid and no preset was injected");
Check((int?)editor.Read().SelectToken("stage_policy.classic_arc.min_discount_percent") == 0
    && editor.Read().SelectToken("stage_policy.classic_arc.allowed_tiers") is JArray { Count: 4 },
    "new first race selection starts with all tiers and accepts original price");
Find<TextBox>(editor, "ArcLadderSkillSearch").Text = "直线能手";
Click(editor, "ArcLadderAddTyped");
var saved = editor.Read();
Check((string?)saved.SelectToken("ladder.tiers[0].skills[0]") == "直线能手", "add by hand");
Click(editor, "ArcLadderBucket_4");
Click(editor, "ArcLadderAddTyped");
Check(editor.Summary.Contains("仅含禁买") && editor.Read().SelectToken("ladder.avoid[0]") != null, "ban wins and can save");
saved["classic_allowlist"] = new JArray("过期旧名单");
saved["ladder"]!["allow_lower_fallback"] = true;
saved["ladder"]!["unlisted_policy"] = "safe_cm_fallback";
saved["stage_policy"]!["classic_arc"]!["mode"] = "stat_rescue";
editor.Load(saved);
var migrated = editor.Read();
Modes(migrated, "stat_rescue", "skip", "skip");
Check((string?)migrated.SelectToken("ladder.unlisted_policy") == "skip"
    && (bool?)migrated.SelectToken("ladder.allow_lower_fallback") == false
    && migrated["classic_only"] == null && migrated["classic_allowlist"] is JArray { Count: 0 },
    "obsolete fallbacks and hidden legacy list cannot override tiers");
saved["enabled"] = false;
editor.Load(saved);
Modes(editor.Read(), "skip", "skip", "skip");
Check((string?)editor.Read().SelectToken("ladder.tiers[0].skills[0]") == "直线能手", "disabled policy retains entries");

old["classic_allowlist"] = new JArray("弯道能手○");
old["mid_reserve_pt"] = 240;
old["min_mid_discount_percent"] = 15;
editor.Load(old, false);
var classic = editor.Read();
Modes(classic, "allowlist", "skip", "skip");
Check(!editor.TerminalSkills && (bool?)classic["classic_only"] == true
    && (int?)classic.SelectToken("stage_policy.classic_arc.reserve_pt") == 240
    && (int?)classic.SelectToken("stage_policy.classic_arc.min_discount_percent") == 15
    && !classic.SelectTokens("ladder.tiers[*].skills[*]").Any(), "classic-only migration");
editor.Load(classic);
Click(editor, "ArcClassicMerge");
Check(editor.Read()["classic_only"] == null && (string?)editor.Read().SelectToken("ladder.tiers[0].skills[0]") == "弯道能手○",
    "only explicit merge shares the classic list");
editor.Load(classic);
Click(editor, "ArcClassicClear");
Check(editor.Read()["classic_only"] == null && !editor.Read().SelectTokens("ladder.tiers[*].skills[*]").Any(),
    "explicit removal does not invent a replacement");

editor.Load(classic, false);
var presetPicker = Find<ComboBox>(editor, "ArcLadderPackPreset");
Check(presetPicker.ItemCount > 0, "preset choices available");
Click(editor, "ArcLadderLoadPreset");
Modes(editor.Read(), "allowlist", "skip", "skip");
Check((bool?)editor.Read()["classic_only"] == true && !editor.TerminalSkills
    && editor.Read().SelectTokens("ladder.tiers[*].skills[*]").Any(),
    "explicit preset loading does not enable a new stage or remove the classic-only list");

var evo = JObject.Parse("""{"enabled":true,"default_branch":"branch_2","overrides":{"大胃王":"skip"}}""");
classic["evolution_policy"] = evo.DeepClone();
editor.Load(classic);
Find<ComboBox>(editor, "ArcLadderSeniorMode").SelectedIndex = 2;
Check(JToken.DeepEquals(editor.Read()["evolution_policy"], evo), "stage edits preserve evolution overrides");
var fallback = Find<ComboBox>(editor, "ArcLadderEvoBranch");
Check(fallback.SelectedItem?.ToString()=="优先第二个分支", "legacy branch_2 resolves to the second branch");
fallback.SelectedItem = fallback.Items.Cast<string>().Single(title=>title=="优先第一个分支");
Check((string?)editor.Read().SelectToken("evolution_policy.default_branch") == "original"
      && (string?)editor.Read().SelectToken("evolution_policy.overrides.大胃王")=="skip",
      "explicit first branch selection keeps per-skill overrides");

Options().Remove("terminal_skills");
Options().Remove("arc_policy");
var fresh = new UmaWorkflowRunConfigurationEditor(doc, value => doc = value, section:"mid_skills");
Check(fresh.TryCommitPending() && Options()["terminal_skills"] == null && Options()["arc_policy"] == null,
    "opening an absent policy leaves both fields absent");
Find<Avalonia.Controls.Primitives.ToggleButton>(fresh, "MidSkillEnabled").IsChecked = true;
Check(Find<TextBlock>(fresh, "MidSkillsSummaryHeader").Text?.Contains("未添加日期") == true,
    "an empty schedule does not imply automatic purchases");
Click(fresh, "MidSkillAddDate");
Check(Find<ComboBox>(fresh,"midDate1Year").SelectedIndex==-1 &&
      Find<ComboBox>(fresh,"midDate1Month").SelectedIndex==-1 &&
      Find<ComboBox>(fresh,"midDate1Half").SelectedIndex==-1,"a new row never picks a date for the user");
Find<ComboBox>(fresh,"midDate1Year").SelectedIndex=1;
Find<ComboBox>(fresh,"midDate1Month").SelectedIndex=9;
Find<ComboBox>(fresh,"midDate1Half").SelectedIndex=0;
Check(fresh.TryCommitPending() && Options().SelectToken("mid_skill_learning.dates") is JArray { Count: 1 }
    && (bool?)Options().SelectToken("mid_skill_learning.interval_enabled") == false
    && Options()["arc_policy"] == null, "mid-run dates, interval and empty list stay independent");
