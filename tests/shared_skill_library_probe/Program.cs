using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Styling;
using Avalonia.Threading;
using Avalonia.VisualTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

// Run as a test executable only. Give the actual store its own empty backend.
AppBuilder.Configure<Application>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing = false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
Application.Current.Styles.Add(new SukiUI.SukiTheme { ThemeColor = SukiUI.Enums.SukiColor.Blue });
var output = Path.GetFullPath(args.FirstOrDefault() ?? AppContext.BaseDirectory);
Directory.CreateDirectory(output);
var app = Path.Combine(output, "profile-" + Guid.NewGuid().ToString("N"));
AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY", app + Path.DirectorySeparatorChar);
if (!Path.GetFullPath(UmaPublicRuntime.BackendRoot).StartsWith(app + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
    throw new InvalidOperationException("Expected a fresh isolated profile");

static void Check(bool value, string title)
{
    if (!value) throw new InvalidOperationException(title);
    Console.WriteLine("PASS " + title);
}
var runs = Path.Combine(UmaPublicRuntime.BackendRoot, "runs");
Directory.CreateDirectory(runs);
var oldHarvest = Path.Combine(runs, "harvest-presets.json");
const string legacy = """{"skills":[{"name":"旧收菜 · 英里常用","skill_ids":["cn:弧线大师","cn:弧线大师","历史未识别技能"]},{"name":"旧收菜 · 长距离种马历战方案","skill_ids":["cn:速度之星"]}]}""";
File.WriteAllText(oldHarvest, legacy);
var editor = new SharedSkillLibraryView();
var win = new Window { Width = 1340, Height = 850, Content = editor, RequestedThemeVariant = ThemeVariant.Light };
void Flush()
{
    for (var i = 0; i < 3; i++)
    {
        Dispatcher.UIThread.RunJobs();
        win.UpdateLayout();
    }
}
void Render(string filename)
{
    Flush();
    using var first = win.CaptureRenderedFrame();
    Flush();
    using var image = win.CaptureRenderedFrame() ?? throw new InvalidOperationException("Missing headless frame");
    image.Save(Path.Combine(output, filename + ".png"));
}
T Find<T>(string name) where T : Control =>
    editor.GetVisualDescendants().OfType<T>().FirstOrDefault(c => c.Name == name)
    ?? throw new InvalidOperationException("Missing " + name);
void Click(string name)
{
    var b = Find<Button>(name);
    if (!b.IsEffectivelyVisible || !b.IsEffectivelyEnabled) throw new InvalidOperationException("Inactive " + name);
    b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Flush();
}
void Search(string text)
{
    Find<TextBox>("SkillListSearch").Text = text;
    Flush();
}
void Add(string name, string? query = null)
{
    Search(query ?? name);
    Click("SkillListAdd_cn:" + name);
}
JObject Draft() => (JObject)typeof(SharedSkillLibraryView).GetField("draft", BindingFlags.NonPublic | BindingFlags.Instance)!.GetValue(editor)!;
string[] Group(int index) => Draft().SelectToken($"tiers[{index}].skills")!.Values<string>().OfType<string>().ToArray();

win.Show();
Flush();
Check(!editor.HasChanges && !SharedSkillLibraryStore.Lists().HasValues && Group(0).Length == 0, "no preloaded list");
Check(Find<StackPanel>("SkillListHistoryRows").Children.Count == 2 &&
      Find<TextBlock>("SkillListHeading").Text!.Contains("新"), "saved list empty state and history visible together");
Check(!editor.GetLogicalDescendants().OfType<Control>().Any(c => c.Name is "SkillListApply" or "SkillListCutoff" or "SkillListRangeSummary"),
    "editor does not apply to a task or choose a cutoff");
Check(SharedSkillAssets.Catalog.Count == 666 && Find<TextBlock>("SkillListMatchCount").Text == "666 项", "full skill catalog");
Check(SharedSkillAssets.Icon("cn:弧线大师", 32).Source != null, "embedded game icon");
Check(editor.GetVisualDescendants().Count(c => c is Button b && b.Name?.StartsWith("SkillListAdd_") == true) < 130,
    "virtualized list");
Render("blank");
int saves = 0;
SharedSkillLibraryStore.Changed += () => saves++;
Click("SkillListRename");
Find<TextBox>("SkillListTitle").Text = "中距离 · 跟前";
Flush();
Add("弧线大师", "弧線のプロフェッサー");
Add("速度之星", "200581");
Add("圆弧艺术家");
Check(Group(0).SequenceEqual(["cn:弧线大师","cn:速度之星","cn:圆弧艺术家"]), "Japanese name and database ID resolution");
Click("SkillListTier1");
foreach (var name in new[] { "跟前弯道○", "中距离直线○", "一阵狂风", "中距离弯道○" }) Add(name);
Click("SkillListTier2");
foreach (var name in new[] { "直线能手", "跟前诀窍○", "跟前直线○" }) Add(name);
Click("SkillListTier3");
Add("顺时针○");
Add("不屈之心");
Click("SkillListTier4");
Add("耳边风");
Click("SkillListTier1");
Click("SkillListReset");
Check(Find<TextBlock>("SkillListSummary").Text!.Contains("12 项技能") &&
    Find<TextBlock>("SkillListSummary").Text!.Contains("1 项禁买"), "list summary separates skills and bans");
Check(saves == 0 && editor.HasChanges, "unsaved draft isolated");
Click("SkillListSave");
var firstId = (string)Draft()["id"]!;
var snapshot = SharedSkillLibraryStore.Snapshot(firstId, 2)!;
Check(!editor.HasChanges && saves == 1 && (int)snapshot["through"]! == 2 && snapshot["tiers"]!.Count() == 4 &&
      (string)snapshot["avoid"]![0]! == "cn:耳边风", "save and full snapshot");
Check(SharedSkillLibraryStore.Snapshot(firstId, 0) == null && SharedSkillLibraryStore.Snapshot(firstId, 5) == null &&
      SharedSkillLibraryStore.Snapshot("invalid", 1) == null, "invalid stage selection not widened");
Check(Find<StackPanel>("SkillListSavedRows").Children.Count == 1, "newly saved row in manager");
var place = typeof(SharedSkillLibraryView).GetMethod("Place", BindingFlags.Instance | BindingFlags.NonPublic)!;
place.Invoke(editor, ["cn:速度之星", 0, 0]);
Flush();
Check(Group(0)[0] == "cn:速度之星", "reorder");
place.Invoke(editor, ["cn:速度之星", 4, null]);
Flush();
Check(!Group(0).Contains("cn:速度之星") && Draft()["avoid"]!.Count() == 2, "cross-tier move to ban");
Click("SkillListRemove_cn:速度之星");
Check(Draft()["avoid"]!.Count() == 1, "remove entry");
Click("SkillListHistory0");
var confirmation = win.OwnedWindows.OfType<Window>().Single();
confirmation.Close(false);
Flush();
Check(editor.HasChanges && Group(0).Length == 2 && (string?)Draft()["id"] == firstId, "cancelling list switch preserves draft");
Click("SkillListDiscard");
Check(Group(0).Length == 3 && !editor.HasChanges, "restore saved list");
Click("SkillListCopy");
Find<TextBox>("SkillListTitle").Text = "短距离 · 居中";
Flush();
Click("SkillListSave");
Check(SharedSkillLibraryStore.Lists().Count == 2 && (string)Draft()["id"]! != firstId, "copy as independent list");
Click("SkillListNew");
Find<TextBox>("SkillListTitle").Text = "长距离 · 种马";
Flush();
Click("SkillListSave");
Check(SharedSkillLibraryStore.Lists().Count == 3 && !Group(0).Any(), "explicit empty list supported");
Click("SkillListSaved0");
Check((string)Draft()["id"]! == firstId && Group(0).Length == 3, "navigate to named list");
Click("SkillListTier1");
Render("library");
Find<TextBox>("SkillListFind").Text = "旧收菜";
Flush();
Check(Find<StackPanel>("SkillListHistoryRows").Children.Count == 2 &&
    !Find<StackPanel>("SkillListSavedRows").GetVisualDescendants().OfType<Button>().Any(), "manager search by name");
Click("SkillListHistory0");
Check(!editor.HasChanges && !editor.SaveDraft() && !Find<Button>("SkillListDelete").IsVisible &&
    Find<Button>("SkillListSaveCopy").IsVisible && Group(0).SequenceEqual(["cn:弧线大师"]) &&
    Find<TextBlock>("SkillListFeedback").Text!.Contains("未匹配") &&
    Find<TextBlock>("SkillListSummary").Text!.Contains("收菜"), "read-only history, source and import caveats");
Click("SkillListHistory1");
Check(Group(0).SequenceEqual(["cn:速度之星"]) && SharedSkillLibraryStore.Lists().Count == 3,
    "browse another history entry without writing");
Find<TextBox>("SkillListFind").Text = "";
Flush();
Click("SkillListHistory0");
Render("history");
Click("SkillListSaveCopy");
Check(SharedSkillLibraryStore.Lists().Count == 4 && (string?)Draft()["id"] != "history-0" && Draft()["source"] == null &&
    Draft()["note"] == null, "explicit history copy becomes an independent saved list");
Add("速度之星");
Click("SkillListSave");
Check(File.ReadAllText(oldHarvest) == legacy && SharedSkillHistory.Read().OfType<JObject>().Any(x =>
    (string?)x["name"] == (string?)Draft()["name"] && x.SelectToken("tiers[0].skills")!.Count() == 1),
    "edits to a copy leave the old source untouched and remember prior version");
Check(SharedSkillHistory.Read().OfType<JObject>().Any(x => (string?)x["name"] == "旧收菜 · 英里常用" &&
    x.SelectToken("tiers[0].skills")!.Count() == 1), "legacy source remains available");
editor.SelectList(firstId);
Flush();
Click("SkillListReset");
Click("SkillListKind4");
Check(Find<TextBlock>("SkillListMatchCount").Text == "124 项", "green filter");
Find<ComboBox>("SkillListRarity").SelectedIndex = 1;
Flush();
Check(Find<TextBlock>("SkillListMatchCount").Text != "124 项", "rarity filter");
Search("良场地恶煞");
Check(Find<Button>("SkillListAdd_cn:良场地恶煞").IsVisible, "filtered skill available");
Click("SkillListReset");

var exchange = typeof(SharedSkillLibraryView).Assembly.GetType("MFAAvalonia.Helper.SharedSkillLibraryExchange")!;
var import = exchange.GetMethod("Import", BindingFlags.Static | BindingFlags.NonPublic)!;
List<JObject> Import(string data)
{
    object?[] values = { JObject.Parse(data), Array.Empty<string>(), null };
    return (List<JObject>)import.Invoke(null, values)!;
}
var preview = Import("""{"name":"预览","ladder":{"tiers":[{"skills":["直线能手","cn:弧线大师"]},{"skills":["cn-db:200581"]}],"avoid":["直线能手"]}}""");
Check((string)preview.Single().SelectToken("tiers[0].skills[0]")! == "cn:弧线大师" &&
    (string)preview.Single().SelectToken("tiers[1].skills[0]")! == "cn:速度之星" &&
    (string)preview.Single()["avoid"]![0]! == "cn:直线能手", "preview import resolves aliases and ban precedence");
var harvest = Import("""{"version":1,"skills":[{"name":"日活","skill_ids":["cn:弯道能手○","cn:直线能手"]}]}""");
Check(harvest.Single().SelectToken("tiers[0].skills")!.Count() == 2, "flat daily import preserves order");
var config = Import("""{"build":{"name":"战马","recipe":{"arc_policy":{"mode":"tiered_ladder","ladder":{"tiers":[{"id":"A","skills":["弧线大师"]}]}},"early_skill_allowlist":["速度之星"]}}}""");
Check(config.Count == 2 && (string)config[1].SelectToken("tiers[0].skills[0]")! == "cn:速度之星", "dedicated Pacer mid list remains separate");
var pacer = JObject.Parse("""{"build":{"name":"导出方案","recipe":{"arc_policy":{"ladder":{"tiers":[{"skills":["弯道恢复○"]}]}}}}}""");
var later = (JObject)snapshot.DeepClone();
later["through"] = 4;
var other = (JObject)snapshot.DeepClone();
other["id"] = "distinct";
pacer["build"]!["recipe"]!["shared_skill_lists"] = new JObject {
    ["mid"] = snapshot.DeepClone(), ["classic_arc"] = later, ["terminal"] = other };
var migrated = Import(pacer.ToString());
Check(migrated.Count == 3 && migrated[0].SelectToken("tiers[3].skills")!.Count() == 2 &&
      (string)migrated[2].SelectToken("tiers[0].skills[0]")! == "cn:弯道恢复○",
      "Pacer snapshot IDs deduplicated while retaining the original independent ladder");
var export = exchange.GetMethod("Export", BindingFlags.NonPublic | BindingFlags.Static)!;
var exported = (JObject)export.Invoke(null, [snapshot])!;
Check(JToken.DeepEquals(Import(exported.ToString())[0]["tiers"], snapshot["tiers"]), "export round trip");
Click("SkillListRemove_cn:弧线大师");
Click("SkillListSave");
Check(snapshot.SelectToken("tiers[0].skills")!.Count() == 3 &&
    SharedSkillLibraryStore.Snapshot(firstId, 1)!.SelectToken("tiers[0].skills")!.Count() == 2, "in-flight snapshot isolated from edits");
win.RequestedThemeVariant = ThemeVariant.Dark;
win.Width = 1000;
Render("dark");
Check(Find<Button>("SkillListBrowse").IsVisible && !Find<Border>("SkillListBrowser").IsVisible,
    "compact list selector has saved and history counts");
Click("SkillListBrowse");
Render("drawer");
Check(Find<Border>("SkillListBrowser").IsEffectivelyVisible, "compact drawer opens");
Click("SkillListSaved0");
Check(!Find<Border>("SkillListBrowser").IsVisible, "compact drawer closes after selection");
win.RequestedThemeVariant = ThemeVariant.Light;
win.Width = 770;
Render("narrow");
win.Width = 580;
win.Height = 450;
Render("compact");
Check(Find<Control>("SkillListMatches").IsEffectivelyVisible && Find<Control>("SkillListBoard").IsEffectivelyVisible,
    "narrow layout");
win.Close();

// Verify the actual consumers with the same library in an isolated desktop profile.
File.WriteAllText(Path.Combine(runs,"skill-list-uses.json"),new JObject{
    ["harvest"]=new JObject{["id"]=firstId,["through"]=2},
    ["single"]=new JObject{["id"]=firstId,["through"]=3}
}.ToString());
File.WriteAllText(Path.Combine(runs,"harvest-presets.json"),"""
{"version":1,"skills":[{"id":"old","name":"flat","skill_ids":["cn:耳边风"]}],"factors":[{"id":"keep","name":"keep","star_weights":[1,2,3],"weights":[{"key":"blue:速度","min_stars":1,"weight":10}]}],
"selection":{"skill_list_id":"old","factor_profile_id":"keep","rerolls":2,"tp_budget":6,"jewel_budget":0}}
""");
var queue=new List<MFAAvalonia.Extensions.MaaFW.MaaProcessor.NodeAndParam>{
    new(){Entry="UmaPlant",Param="""[{"UmaPlant":{"custom_action_param":{}}}]"""},
    new(){Entry="UmaHarvest",Param="""[{"UmaHarvest":{"custom_action_param":{"learn_skills":true}}}]"""}
};
UmaHarvestPresets.Apply(queue);
JToken Harvest(string entry,string selector)=>JToken.Parse(queue.First(n=>n.Entry==entry).Param!).SelectToken(selector)!;
var savedHarvest=Harvest("UmaHarvest","[0].UmaHarvest.custom_action_param.preset");
Check((int?)savedHarvest.SelectToken("skill_list.through")==2 &&
    (string?)savedHarvest.SelectToken("skill_list.id")==firstId &&
    (string?)savedHarvest.SelectToken("factor_profile.id")=="keep" && (int?)savedHarvest["tp_budget"]==6 &&
    (int?)savedHarvest["jewel_budget"]==0 && (int?)savedHarvest["rerolls"]==2,"daily preserves factor, rerolls and budgets");
UmaSeedCycle.Apply(queue);
var cycle=Harvest("UmaSeedCycle","[0].UmaSeedCycle.custom_action_param.harvest");
Check(JToken.DeepEquals(cycle["preset"],savedHarvest)&&(bool?)cycle["learn_skills"]==true,"continuous and daily freeze the same list");
var workflow=UmaWorkflowLibraryModel.CompileV2(UmaWorkflowLibraryModel.CreateBlankBuild("学习范围",null),"direct_career");
var stages=new UmaWorkflowRunConfigurationEditor(workflow,updated=>workflow=updated,section:"mid_skills");
var stageWindow=new Window{Content=new ScrollViewer {Content=stages},Width=1230,Height=900};
stageWindow.Show();Dispatcher.UIThread.RunJobs();
T Stage<T>(string name) where T:Control => stages.GetLogicalDescendants().OfType<T>().Single(c=>c.Name==name);
Stage<Avalonia.Controls.Primitives.ToggleButton>("MidSkillEnabled").IsChecked=true;
Stage<ComboBox>("ArcLadderClassicMode").SelectedIndex=0;
Stage<ComboBox>("ArcLadderSeniorMode").SelectedIndex=2;
stages.GetLogicalDescendants().OfType<ComboBox>().Single(c=>c.Name?.EndsWith("terminal_skills")==true).SelectedIndex=1;
var keys=new[]{"mid","classic_arc","senior_arc","terminal"};
for(var i=0;i<keys.Length;i++)
{
    var key="SharedSkills_"+keys[i];
    Stage<ComboBox>(key+"_List").SelectedIndex=1;
    Stage<Button>(key+"_Through"+(i+1)).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
}
Check(stages.TryCommitPending(),"stage bindings commit");
var opt=workflow.SelectToken("policies.default.career_options")!;
Check(keys.Select(k=>(int)opt["shared_skill_lists"]![k]!["through"]!).SequenceEqual(new[]{1,2,3,4}),
    "independent cutoffs for all four stages");
Check((bool?)opt.SelectToken("mid_skill_learning.enabled")==true &&
      (string?)opt.SelectToken("arc_policy.stage_policy.classic_arc.mode")=="allowlist" &&
      (string?)opt.SelectToken("arc_policy.stage_policy.senior_arc.mode")=="full" &&
      (string?)opt.SelectToken("arc_policy.stage_policy.terminal.mode")=="full_ladder","explicit stage settings remain independent of list selection");
var roundTrip=UmaWorkflowLibraryModel.CreateBlankBuild("测试",null);
UmaWorkflowLibraryModel.CaptureV2(roundTrip,"direct_career",workflow);
var restored=UmaWorkflowLibraryModel.CompileV2(roundTrip,"direct_career");
Check(JToken.DeepEquals(opt["shared_skill_lists"],restored.SelectToken("policies.default.career_options.shared_skill_lists")),
    "save/reload keeps references and snapshots");
var uses=typeof(SharedSkillLibraryStore).Assembly.GetType("MFAAvalonia.Helper.SharedSkillUse",true)!;
var resolve=uses.GetMethod("RefreshForStart",BindingFlags.Static|BindingFlags.NonPublic)!;
var older=(JObject)resolve.Invoke(null,[restored])!;
var path=Path.Combine(runs,"shared-skill-lists.json");
var data=JObject.Parse(File.ReadAllText(path));
var row=data["lists"]!.OfType<JObject>().Single(r=>(string?)r["id"]==firstId);
((JArray)row.SelectToken("tiers[0].skills")!).Clear();File.WriteAllText(path,data.ToString());
var newer=(JObject)resolve.Invoke(null,[restored])!;
const string first="policies.default.career_options.shared_skill_lists.mid.tiers[0].skills";
Check(older.SelectToken(first)!.Any()&&!newer.SelectToken(first)!.Any() &&
    restored.SelectToken(first)!.Any(),"only new runs refresh references");
row.Remove();File.WriteAllText(path,data.ToString());
var afterDelete=(JObject)resolve.Invoke(null,[restored])!;
Check(!afterDelete.SelectTokens("policies.default.career_options.shared_skill_lists.*.tiers[*].skills[*]").Any(),
    "a removed list cannot authorize new purchases");
stageWindow.Close();
