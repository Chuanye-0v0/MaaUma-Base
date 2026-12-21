using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.LogicalTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

static void Assert(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}

static JObject Senior(JObject policy) => (JObject)policy["stage_policy"]!["senior_arc"]!;

AppBuilder.Configure<Application>()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions())
    .SetupWithoutStarting();

var original = JObject.Parse("""
{
    "enabled": true,
    "mode": "tiered_ladder",
    "ladder": { "tiers": [ { "id": "T0", "skills": ["直线能手", "弯道能手○"] } ] },
    "stage_policy": {
        "senior_arc": {
            "mode": "t0_only", "allowed_tiers": ["T0", "T1"],
            "max_skills": 3, "reserve_pt": 500, "allow_recovery": false,
            "skill_allowlist": ["直线能手", "弯道能手○"], "max_spend_pt": 600
        }
    }
}
""");

var editor = new UmaArcSkillPolicyEditor();
editor.Load(original);
foreach (var output in new[] { editor.ReadDraft(), editor.Read() })
{
    Assert(JToken.DeepEquals(Senior(original), Senior(output)), "scope lost in editor round trip");
}

// No aliasing to the caller's policy or to previously returned drafts.
((JArray)Senior(original)["skill_allowlist"]!).Clear();
var draft = editor.ReadDraft();
((JArray)Senior(draft)["skill_allowlist"]!).Clear();
Assert(((JArray)Senior(editor.Read())["skill_allowlist"]!).Count == 2, "allowlist not isolated");

// An explicit stage-mode switch must not export unsupported scoped fields.
var picker = (ComboBox)typeof(UmaArcSkillPolicyEditor)
    .GetField("seniorModePicker", BindingFlags.Instance | BindingFlags.NonPublic)!
    .GetValue(editor)!;
picker.SelectedIndex = 1; // skip
Assert(Senior(editor.Read())["skill_allowlist"] == null, "skip carried allowlist");
Assert(Senior(editor.Read())["max_spend_pt"] == null, "skip carried cap");
picker.SelectedIndex = 2; // full
Assert(Senior(editor.Read())["skill_allowlist"] == null, "full carried allowlist");
Assert(Senior(editor.Read())["max_spend_pt"] == null, "full carried cap");
picker.SelectedIndex = 0; // t0_only
Assert((int?)Senior(editor.Read())["max_spend_pt"] == 600, "t0-only edits lost scope");

// Reusing this same editor for another saved build must not leak the scope.
var oldPolicy = editor.Read();
Senior(oldPolicy).Remove("skill_allowlist");
Senior(oldPolicy).Remove("max_spend_pt");
editor.Load(oldPolicy);
foreach (var output in new[] { editor.ReadDraft(), editor.Read() })
{
    Assert(JToken.DeepEquals(Senior(oldPolicy), Senior(output)), "old configuration changed");
    Assert(Senior(output)["skill_allowlist"] == null, "other preset inherited allowlist");
    Assert(Senior(output)["max_spend_pt"] == null, "other preset inherited cap");
}

// A new tiered build defaults to generic speed-only buying. No named policy's
// specific skills or limits are copied into it.
editor.Load(new JObject { ["enabled"] = true, ["mode"] = "tiered_ladder" });
var defaultStage = Senior(editor.Read());
Assert((string?)defaultStage["mode"] == "speed_only", "new build didn't select speed-only");
Assert(JToken.DeepEquals(defaultStage["allowed_tiers"], new JArray("T0", "T1", "T2", "T3")), "wrong default tier scope");
Assert((int?)defaultStage["max_skills"] == 8 && (int?)defaultStage["reserve_pt"] == 400, "wrong speed-only defaults");
Assert((int?)defaultStage["max_spend_pt"] == 1200 && (bool?)defaultStage["allow_recovery"] == false, "wrong cap or recovery default");
Assert(defaultStage["skill_allowlist"] == null, "new build inherited another build's allowlist");

// Explicit speed-only settings survive repeated read/save and another Load.
var customSpeed = editor.Read();
var customStage = Senior(customSpeed);
customStage["max_skills"] = 4;
customStage["reserve_pt"] = 450;
customStage["max_spend_pt"] = 700;
customStage["allowed_tiers"] = new JArray("T1");
customStage["skill_allowlist"] = new JArray("直线能手");
editor.Load(customSpeed);
foreach (var output in new[] { editor.ReadDraft(), editor.Read() })
    Assert(JToken.DeepEquals(customStage, Senior(output)), "explicit speed-only config was changed");

// The new mode cannot request more than the shared stage maximum. Old modes
// retain their own controls and valid explicit values.
customStage["max_skills"] = 10;
customStage["reserve_pt"] = 0;
customStage["max_spend_pt"] = 1800;
editor.Load(customSpeed);
var boundedStage = Senior(editor.Read());
Assert((int?)boundedStage["max_skills"] == 8 && (int?)boundedStage["reserve_pt"] == 400 &&
       (int?)boundedStage["max_spend_pt"] == 1200, "speed-only bounds not enforced in editor");
var maxPicker = (NumericUpDown)typeof(UmaArcSkillPolicyEditor)
    .GetField("seniorMaxSkills", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(editor)!;
var reservePicker = (NumericUpDown)typeof(UmaArcSkillPolicyEditor)
    .GetField("seniorReservePt", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(editor)!;
Assert(maxPicker.Maximum == 8 && maxPicker.Value == 8 && reservePicker.Minimum == 400 && reservePicker.Value == 400,
       "speed-only displayed controls disagree with saved bounds");
var explicitOldStage = Senior(oldPolicy);
explicitOldStage["max_skills"] = 10;
explicitOldStage["reserve_pt"] = 0;
explicitOldStage["max_spend_pt"] = 1800;
editor.Load(oldPolicy);
Assert(JToken.DeepEquals(Senior(oldPolicy), Senior(editor.Read())), "old preset changed after speed-only load");
Assert(maxPicker.Maximum == 10 && reservePicker.Minimum == 0, "old controls inherited speed-only bounds");

Console.WriteLine("PASS: editor scope round trip, old preset isolation, speed-only defaults/explicit bounds and mode switches.");

ComboBox Picker(string name) => editor.GetLogicalDescendants().OfType<ComboBox>()
    .Single(box=>box.Name=="ArcCourse"+name);

void CheckTarget(string scenario, JObject expected, string? preset = null)
{
    foreach (var output in new[] { editor.ReadDraft(), editor.Read() })
    {
        Assert((string?)output["preset_id"] == preset, $"{scenario}: wrong preset");
        Assert(JToken.DeepEquals(expected, output["final_target"]),
            $"{scenario}: unexpected target {output["final_target"]}");
    }
}

var custom = JObject.Parse("""
{
    "enabled": true, "mode": "tiered_ladder", "preset_id": null,
    "final_target": {
        "distance_type": "short", "style": "front", "distance_m": 1400,
        "surface": "turf", "track_id": 10009, "rotation": 1
    }
}
""");
var target = (JObject)custom["final_target"]!.DeepClone();
editor.Load(custom);
CheckTarget("custom course", target);
editor.Load(editor.Read());
editor.ReadDraft()["final_target"]!["distance_m"] = 1200;
Picker("Style").SelectedIndex = 1; // leader
target["style"] = "leader";
CheckTarget("style only after reload", target);

// Automatic selection, with preset_id omitted and additional race conditions.
target["weather"] = 1;
target["ground_condition"] = 1;
target["season"] = 4;
target["field_size"] = 12;
editor.Load(new JObject { ["enabled"] = true, ["final_target"] = target.DeepClone() });
CheckTarget("custom course without preset_id", target);
Picker("Venue").SelectedIndex = 0;
Picker("Distance").SelectedIndex = 2; // mile
target.Remove("track_id"); target.Remove("distance_m"); target.Remove("rotation");
target["distance_type"] = "mile";
CheckTarget("changed distance keeps the meet conditions",target);
Picker("Distance").SelectedIndex = 0;
target.Remove("distance_type");
CheckTarget("automatic distance keeps the meet conditions",target);

editor.Load(custom);
Picker("Venue").SelectedIndex = Picker("Venue").Items.OfType<string>().ToList().IndexOf("中京");
Picker("Route").SelectedIndex = 1;
CheckTarget("changed to exact course",new JObject {["style"]="front",["track_id"]=10007,["course_id"]=10701,
    ["distance_m"]=1200,["surface"]="turf",["rotation"]=2,["distance_type"]="short"});
var presetPolicy = new JObject {["enabled"]=true,["preset_id"]="chukyo_1200_turf",
    ["final_target"]=new JObject {["distance_m"]=1200,["style"]="front"}};
editor.Load(presetPolicy);
CheckTarget("unchanged preset", (JObject)presetPolicy["final_target"]!, "chukyo_1200_turf");
Picker("Venue").SelectedIndex = 0;
CheckTarget("removed legacy route",new JObject {["style"]="front",["surface"]="turf",["season"]=2,["ground_condition"]=1,["field_size"]=9});
Console.WriteLine("PASS: custom course draft/save, style edits, distance changes and preset switches.");
