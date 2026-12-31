using System.Reflection;
using DailyNode = MFAAvalonia.Extensions.MaaFW.MaaProcessor.NodeAndParam;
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
if (args.Contains("--terminal-import"))
{
    ProbeTerminalImport(runs,args.Length>2 ? args[2] : null);
    return;
}

static void ProbeTerminalImport(string runs,string? packs)
{
    const string opts="policies.default.career_options";
    const string list=opts+".shared_skill_lists.terminal";
    const string json="""{"name":"终局测试","ladder":{"tiers":[{"skills":["弧线大师","直线能手"]},{"skills":["抢占先机"]}],"avoid":["直线能手"]},"tp_budget":999,"jewel_budget":999,"spend_down":true}""";
    var assembly=typeof(SharedSkillLibraryStore).Assembly;
    var refresh=assembly.GetType("MFAAvalonia.Helper.SharedSkillUse",true)!
        .GetMethod("RefreshForStart",BindingFlags.Static|BindingFlags.NonPublic)!;
    var scratch=new SharedSkillLibraryView();
    var other=new Window{Content=scratch,Width=1100,Height=760};
    other.Show(); Dispatcher.UIThread.RunJobs();
    var draft=(JObject)typeof(SharedSkillLibraryView).GetField("draft",BindingFlags.Instance|BindingFlags.NonPublic)!.GetValue(scratch)!;
    draft["name"]="仍在编辑";
    Check(scratch.HasChanges,"independent library editor starts dirty");
    foreach(var scenario in new[]{"uaf","larc"})
    {
        var build=UmaWorkflowLibraryModel.CreateBlankBuild("导入验证",null);
        build["scenario_id"]=scenario;
        build["purpose_id"]="direct_career";
        var doc=UmaWorkflowLibraryModel.CompileV2(build,"direct_career");
        var options=(JObject)doc.SelectToken(opts)!;
        options["terminal_skills"]=false;
        var view=new UmaWorkflowRunConfigurationEditor(doc,next=>doc=next,section:"mid_skills");
        var host=new Window{Content=new ScrollViewer{Content=view},Width=870,Height=860};
        host.Show(); Dispatcher.UIThread.RunJobs(); host.UpdateLayout();
        T Find<T>(string name) where T:Control=>view.GetLogicalDescendants().OfType<T>().Single(c=>c.Name==name);
        var editor=view.GetLogicalDescendants().OfType<UmaArcSkillPolicyEditor>().Single();
        var action=Find<Button>("ArcTerminalImportAndUse");
        var notice=Find<TextBlock>("ArcTerminalImportHint");
        var mode=view.GetLogicalDescendants().OfType<ComboBox>().Single(c=>c.Name?.EndsWith("terminal_skills")==true);
        var picker=Find<ComboBox>("SharedSkills_terminal_List");
        var spend=Find<CheckBox>("TerminalSpendDown");
        Check(mode.SelectedIndex==2 && action.IsEffectivelyVisible && !picker.IsEffectivelyVisible &&
            view.GetLogicalDescendants().OfType<Button>().Any(b=>b.Name?.EndsWith("ManageSharedSkillLists")==true),
            scenario+" import accessible in manual mode alongside original manager");
        var method=editor.GetType().GetMethod("ImportAndUseTerminalAsync",BindingFlags.Instance|BindingFlags.NonPublic)!;
        int confirmations=0;
        void Import(string? text,bool accept)
        {
            Func<Task<string?>> read=()=>Task.FromResult(text);
            Func<string,Task<bool>> confirm=message=>{
                confirmations++;
                Check(message.Contains("第 1 档")&&message.Contains("保存方案"),scenario+" explicit first tier and save confirmation");
                return Task.FromResult(accept);
            };
            ((Task)method.Invoke(editor,[read,confirm])!).GetAwaiter().GetResult();
            Dispatcher.UIThread.RunJobs();host.UpdateLayout();
        }
        var before=doc.DeepClone();
        var frozen=(JObject)refresh.Invoke(null,[doc])!;
        var priorCount=SharedSkillLibraryStore.Lists().Count;
        Import(null,true);
        Import("{",true);
        Import("""{"skill_ids":["未知技能12345"]}""",true);
        Import("""{"lists":[{"skill_ids":["专注力"]},{"skill_ids":["弧线大师"]}]}""",true);
        Import(json,false);
        Check(confirmations==1 && action.IsEnabled && mode.SelectedIndex==2 && JToken.DeepEquals(doc,before) &&
              priorCount==SharedSkillLibraryStore.Lists().Count,scenario+" cancel, malformed data, unknown and multi-list do not change draft");
        Import(json,true);
        var name=priorCount==0?"终局测试":$"终局测试 ({priorCount+1})";
        Check(view.TryCommitPending() && picker.IsEffectivelyVisible && picker.SelectedItem?.ToString()==name &&
             mode.SelectedIndex==1 && spend.IsChecked==false && notice.Text!.Contains("第 1 档") &&
             notice.Text.Contains("补学已关闭") && notice.Text.Contains("保存"),scenario+" terminal mode, list, cutoff and spend are visible");
        var imported=doc.SelectToken(list)!;
        Check((int?)imported["through"]==1 && (string?)imported["name"]==name &&
            imported.SelectToken("tiers[0].skills")!.Values<string>().SequenceEqual(["cn:弧线大师"]) &&
            (string?)imported.SelectToken("tiers[1].skills[0]")=="cn-db:202801" &&
            (string?)imported.SelectToken("avoid[0]")=="cn:直线能手" && SharedSkillLibraryStore.Lists().Count==priorCount+1,
            scenario+" import keeps tiers, UAF skills and ban precedence with a fresh name");
        Check((string?)doc.SelectToken(opts+".arc_policy.stage_policy.terminal.mode")=="full_ladder" &&
             (bool?)doc.SelectToken(opts+".terminal_skills")!=false &&
             (bool?)doc.SelectToken(opts+".arc_policy.spend_down")==false && frozen.SelectToken(list)==null &&
             doc.SelectToken(opts+".shared_skill_lists.mid")==null &&
             !doc.SelectTokens("$..tp_budget").Concat(doc.SelectTokens("$..jewel_budget"))
                 .Any(value=>value.Type==JTokenType.Integer && (int?)value==999) &&
             scratch.HasChanges && (string?)draft["name"]=="仍在编辑",
             scenario+" other stages, budgets, in-flight copy and unsaved library draft isolated");
        var current=doc.DeepClone();
        Import(json,false);
        Import("""{"junk":0}""",true);
        Check(JToken.DeepEquals(current,doc)&&picker.SelectedItem?.ToString()==name &&
            SharedSkillLibraryStore.Lists().Count==priorCount+1,scenario+" existing terminal selection survives failure or cancellation");
        Find<Button>("SharedSkills_terminal_Through2").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Check(view.TryCommitPending() && (int?)doc.SelectToken(list+".through")==2 && notice.Text!.Contains("第 2 档"),
             scenario+" imported cutoff remains editable");
        UmaWorkflowLibraryModel.CaptureV2(build,"direct_career",doc);
        var restored=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(build.ToString()),"direct_career");
        var launched=(JObject)refresh.Invoke(null,[restored])!;
        Check((int?)launched.SelectToken(list+".through")==2 && (string?)launched.SelectToken(list+".id")== (string?)imported["id"],
            scenario+" saved reference survives reopening and launch projection");
        if(scenario=="uaf"&&packs!=null)
        {
            ((JObject)launched.SelectToken(opts)!)["setup"]=new JObject {["character_id"]="103202"};
            var run=assembly.GetType("MFAAvalonia.Helper.UafRunOptions",true)!;
            var request=(JObject)run.GetMethod("BuildRequest",BindingFlags.Static|BindingFlags.NonPublic)!
                    .Invoke(null,[launched,"127.0.0.1:65535",false,"离线",packs])!;
            Check((string?)request["finish"]=="list" && (string?)request.SelectToken("skill_list.id")== (string?)imported["id"] &&
                (int?)request.SelectToken("skill_list.through")==2 && (bool?)request["spend_down"]==false,
                "UAF readback includes imported terminal cutoff and no extra Pt");
        }
        spend.IsChecked=true;
        Import(json,true);
        Check(spend.IsChecked==true && notice.Text!.Contains("补学已开启") && (int?)doc.SelectToken(list+".through")==1,
            scenario+" existing explicit spend-down retained on replacement");
        var storeFile=Path.Combine(runs,"shared-skill-lists.json");
        var saved=File.ReadAllText(storeFile);
        current=doc.DeepClone();
        var picked=picker.SelectedItem?.ToString();
        File.WriteAllText(storeFile,"{");
        try
        {
            Import(json,true);
            Check(File.ReadAllText(storeFile)=="{" && JToken.DeepEquals(current,doc) && picker.SelectedItem?.ToString()==picked,
                scenario+" unreadable library preserves file and selection");
        }
        finally { File.WriteAllText(storeFile,saved); }
        Func<Task<string?>> selected=()=>Task.FromResult<string?>(json);
        Func<string,Task<bool>> leave=_=>{host.Close();return Task.FromResult(true);};
        ((Task)method.Invoke(editor,[selected,leave])!).GetAwaiter().GetResult();
        Check(File.ReadAllText(storeFile)==saved && JToken.DeepEquals(current,doc),
              scenario+" detached editor cannot accept a stale import");
    }
    other.Close();
}

if (args.Contains("--one-harvest"))
{
    ProbeSingleHarvest(runs);
    return;
}

static void ProbeSingleHarvest(string runs)
{
    const BindingFlags flags = BindingFlags.Static | BindingFlags.NonPublic;
    var path = Path.Combine(runs, "seed-cycle-settings.json");
    JObject data = new() { ["max_cycles"]=1, ["targets"]=new JArray(), ["total_jewel_budget"]=0 };
    bool active=false;
    int saves=0;
    Task<JArray> Request(JObject req)
    {
        if ((string?)req["action"]=="save")
        {
            saves++;
            data=(JObject)req["settings"]!.DeepClone();
            File.WriteAllText(path,data.ToString());
        }
        return Task.FromResult(new JArray(new JObject { ["settings"]=data.DeepClone() }));
    }
    Window Open()
    {
        var settings=typeof(UmaSeedCycle).GetMethod("CycleSettings",flags)!;
        var form=(Control)settings.Invoke(null,[(Func<bool>)(()=>active),(Func<JObject,Task<JArray>>)Request])!;
        var w=new Window {Content=form,Width=430,Height=410};
        w.Show();
        Dispatcher.UIThread.RunJobs();
        return w;
    }
    Window window=Open();
    T Field<T>(string name) where T:Control => window.GetLogicalDescendants().OfType<T>().Single(c=>c.Name==name);
    CheckBox Auto()=>Field<CheckBox>("SeedHarvestAfterSingle");
    CheckBox Adopt()=>Field<CheckBox>("SeedAdoptExisting");
    void Save()=>Field<Button>("SeedCycleSave").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    DailyNode Node(string entry)=>new(){Entry=entry,Param=entry=="UmaHarvest"
        ? """[{"UmaHarvest":{"custom_action_param":{"learn_skills":false,"skill_recheck_min_pt":40}}}]"""
        : entry=="UmaPlant" ? """[{"UmaPlant":{"custom_action_param":{"scenario":"uaf"}}}]""" : "[]"};
    var warnings=new List<string>();
    JObject Launch(List<DailyNode> tasks)
    {
        var apply=typeof(UmaSeedCycle).GetMethod("Apply",flags)!;
        apply.Invoke(null,[tasks,"offline",(Action<string>)warnings.Add]);
        var seed=tasks.Single(t=>t.Entry=="UmaSeedCycle");
        Check(seed.Count==1,"one owner node per launch");
        return (JObject)JArray.Parse(seed.Param!).Last!["UmaSeedCycle"]!["custom_action_param"]!;
    }
    Check(Auto().IsVisible && Auto().IsChecked==false && Adopt().IsChecked==false,"legacy save has two independent opt-ins off");
    Check((bool?)Launch([Node("UmaPlant")]).SelectToken("cycle.harvest_after_single")==false,"missing single-harvest setting stays off");
    Auto().IsChecked=true;
    active=true;
    Save();
    Check(saves==0,"running tasks retain frozen settings");
    active=false;
    Save();
    Check(saves==1 && (bool?)data["harvest_after_single"]==true && (bool?)data["adopt_existing"]==false &&
          (int?)data["total_jewel_budget"]==0,"single harvest opt-in saves without adopting or raising budgets");
    window.Close();
    window=Open();
    Check(Auto().IsChecked==true && Adopt().IsChecked==false,"reload restores single-harvest preference");
    var queue=new List<DailyNode> {Node("UmaPlant"),Node("UmaJjc")};
    var request=Launch(queue);
    Check((bool?)request.SelectToken("cycle.harvest_after_single")==true &&
        (int?)request.SelectToken("cycle.max_cycles")==1 &&
        queue.Select(n=>n.Entry).SequenceEqual(["UmaSeedCycle","UmaJjc"]),"single cycle keeps other dailies in user order");
    queue=[Node("UmaPlant"),Node("UmaJjc"),Node("UmaHarvest")];
    request=Launch(queue);
    Check(queue.Select(n=>n.Entry).SequenceEqual(["UmaHarvest","UmaSeedCycle","UmaJjc"]) &&
        (bool?)request.SelectToken("harvest.learn_skills")==false,"explicit harvest precedes automatic planting, retaining skill settings");
    Adopt().IsChecked=true;
    Save();
    queue=[Node("UmaHarvest"),Node("UmaJjc"),Node("UmaPlant")];
    request=Launch(queue);
    Check(queue.Select(n=>n.Entry).SequenceEqual(["UmaJjc","UmaSeedCycle"]) && warnings.Count==1 &&
        (bool?)request.SelectToken("cycle.adopt_existing")==true &&
        (bool?)request.SelectToken("harvest.learn_skills")==false,"combined existing harvest is counted once and announced");
    Field<NumericUpDown>("SeedCycleCount").Value=2;
    Check(!Auto().IsVisible,"multiple cycles already harvest automatically");
    Save();
    queue=[Node("UmaPlant"),Node("UmaJjc"),Node("UmaHarvest")];
    request=Launch(queue);
    Check(queue.Select(n=>n.Entry).SequenceEqual(["UmaJjc","UmaHarvest","UmaSeedCycle"]) &&
        (bool?)request.SelectToken("cycle.harvest_after_single")==false &&
        (bool?)request.SelectToken("cycle.adopt_existing")==true,"multiple-cycle behavior remains intact");
    Field<NumericUpDown>("SeedCycleCount").Value=1;
    Save();
    Check((bool?)data["adopt_existing"]==true && (bool?)data["harvest_after_single"]==false,"adoption remains independent");
    window.Close();
}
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
Check(SharedSkillAssets.Catalog.Count >= 691 &&
    SharedSkillAssets.Catalog.Count(t=>(string?)t["i"]=="cn-db:202801" && (string?)t["n"]=="抢占先机")==1 &&
    Find<TextBlock>("SkillListMatchCount").Text == $"{SharedSkillAssets.Catalog.Count} 项", "full skill catalog");
Check(SharedSkillAssets.Icon("cn:弧线大师", 32).Source != null, "embedded game icon");
foreach(var (id,icon) in new[]{("210301","20222"),("210302","20221"),("210311","20231")})
{
    var key="cn-db:"+id;
    Check(SharedSkillAssets.Catalog.Any(t=>(string?)t["i"]==key && (string?)t["icon"]==icon)
          && SharedSkillAssets.Icon(key,32).Source!=null,"embedded UAF skill icon "+id);
}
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
Check(Find<TextBlock>("SkillListMatchCount").Text == "126 项", "green filter");
Find<ComboBox>("SkillListRarity").SelectedIndex = 1;
Flush();
Check(Find<TextBlock>("SkillListMatchCount").Text != "126 项", "rarity filter");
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
Check((int?)savedHarvest["version"]==1 && (int?)savedHarvest.SelectToken("skill_list.through")==2 &&
    (string?)savedHarvest.SelectToken("skill_list.id")==firstId &&
    (string?)savedHarvest.SelectToken("factor_profile.id")=="keep" && (int?)savedHarvest["tp_budget"]==6 &&
    (int?)savedHarvest["jewel_budget"]==0 && (int?)savedHarvest["rerolls"]==2,"daily preserves factor, rerolls and budgets");
Check((bool?)savedHarvest["spend_down"]==true,"daily default fills spare Pt");
var dailyControls=UmaHarvestPresets.CreateControls(()=>false);
var dailyFill=dailyControls.GetLogicalDescendants().OfType<CheckBox>().Single(x=>x.Name=="HarvestSpendDown");
Check(dailyFill.IsChecked==true,"daily toggle defaults on");
dailyFill.IsChecked=false;
var overridden=JObject.Parse(File.ReadAllText(Path.Combine(runs,"skill-list-uses.json")));
Check((bool?)overridden["harvest_spend_down"]==false && overridden["single_spend_down"]==null,
    "daily opt-out persists independently of single purchase");
dailyFill.IsChecked=true;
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
var terminalFill=Stage<CheckBox>("TerminalSpendDown");
Check(terminalFill.IsChecked==true && (bool?)opt.SelectToken("arc_policy.spend_down")==true,
    "terminal opt-in defaults on");
terminalFill.IsChecked=false;
Check(stages.TryCommitPending() &&
    (bool?)workflow.SelectToken("policies.default.career_options.arc_policy.spend_down")==false,
    "terminal opt-out commits to policy");
var roundTrip=UmaWorkflowLibraryModel.CreateBlankBuild("测试",null);
UmaWorkflowLibraryModel.CaptureV2(roundTrip,"direct_career",workflow);
var restored=UmaWorkflowLibraryModel.CompileV2(roundTrip,"direct_career");
Check(JToken.DeepEquals(opt["shared_skill_lists"],restored.SelectToken("policies.default.career_options.shared_skill_lists")),
    "save/reload keeps references and snapshots");
var uses=typeof(SharedSkillLibraryStore).Assembly.GetType("MFAAvalonia.Helper.SharedSkillUse",true)!;
var resolve=uses.GetMethod("RefreshForStart",BindingFlags.Static|BindingFlags.NonPublic)!;
var older=(JObject)resolve.Invoke(null,[restored])!;
Check((bool?)older.SelectToken("policies.default.career_options.arc_policy.spend_down")==false,
    "terminal opt-out survives save and freeze");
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

// Factor imports use arbitrary tiers, independent of the purchase cutoff.
void CheckWhiteTierImport()
{
    File.WriteAllText(path, """
    {"version":1,"lists":[{"id":"race","name":"长距离领跑","avoid":["never"],"tiers":[
    {"id":"T0","label":"必学","skills":["prime","base"]},
    {"id":"T1","label":"优先","skills":["speed","line","no-match"]},
    {"id":"T2","label":"备选","skills":["line-plus","base-plus","rain"]},
    {"id":"T3","label":"补充","skills":[]}]}]}
    """);
    var keys = new Dictionary<string,string> {
        ["prime"]="打基础", ["base"]="长距离直线", ["speed"]="位置感", ["line"]="领跑直线",
        ["line-plus"]="领跑直线", ["base-plus"]="长距离直线", ["rain"]="雨天", ["never"]="禁买"
    };
    var catalog = new JObject {
        ["factors"]=new JArray(keys.Values.Distinct().Select(v=>new JObject {
            ["key"]="white:"+v, ["kind"]="白因子", ["name"]=v
        }).Append(new JObject { ["key"]="blue:速度", ["kind"]="蓝因子", ["name"]="速度" })),
        ["skills"]=new JArray(keys.Select(p=>new JObject { ["id"]=p.Key,["factor_key"]="white:"+p.Value }))
    };
    var original=JObject.Parse("""
    {"version":1,"selection":{"factor_profile_id":"p"},"skills":[{"name":"旧清单","id":"flat","skill_ids":["prime"]}],
     "factors":[{"id":"p","name":"长距离测试","star_weights":[1,2,3],
      "weights":[{"key":"blue:速度","min_stars":1,"weight":100},{"key":"white:位置感","weight":31,"min_stars":2}],
      "requirements":{"white":{"min_groups":1,"groups":[[{"key":"white:位置感","min_stars":3}]]}}}]}
    """);
    var factor = new SharedFactorEditor(original,catalog);
    var host = new Window { Content=factor,Width=1170,Height=802,RequestedThemeVariant=ThemeVariant.Light };
    host.Show();
    void Layout(Window target)
    {
        for(int i=0;i<3;i++) { Dispatcher.UIThread.RunJobs(); target.UpdateLayout(); }
    }
    T Ctrl<T>(Window target,string id) where T:Control =>
        target.GetVisualDescendants().OfType<T>().Single(x=>x.Name==id);
    void ClickIn(Window target,string id)
    {
        var b=Ctrl<Button>(target,id);
        Check(b.IsEffectivelyVisible && b.IsEffectivelyEnabled,"enabled "+id);
        b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Layout(host);
    }
    Window OpenImport(string id)
    {
        ClickIn(host,id);
        var picker=host.OwnedWindows.OfType<Window>().Single();
        Layout(picker);
        return picker;
    }
    JObject Active()=> (JObject)factor.ReadStore()["factors"]![0]!;
    Layout(host);
    var dlg=OpenImport("GoalImportWhites");
    Check(!Ctrl<CheckBox>(dlg,"FactorTier_3").IsEnabled &&
        Ctrl<TextBlock>(dlg,"FactorImportCount").Text!.Contains("选中 5 项"),"empty tier disabled and all tiers deduplicated");
    ClickIn(dlg,"FactorTierNone");
    Check(!Ctrl<Button>(dlg,"FactorConfirmImport").IsEnabled,"no empty import");
    Ctrl<CheckBox>(dlg,"FactorTier_2").IsChecked=true;
    Check(Ctrl<TextBlock>(dlg,"FactorImportCount").Text!.Contains("新增 3 项"),"T2 includes an upgrade of unchecked T0");
    Ctrl<CheckBox>(dlg,"FactorTier_1").IsChecked=true;
    Check(Ctrl<TextBlock>(dlg,"FactorImportCount").Text!.Contains("选中 4 项  ·  已有 1 项  ·  新增 3 项"),
        "T1 plus T2 excludes already present goals");
    Ctrl<ComboBox>(dlg,"WhiteGroupPlacement").SelectedIndex=1;
    Layout(dlg);
    using(var pic=dlg.CaptureRenderedFrame()) pic?.Save(Path.Combine(output,"tier-import.png"));
    ClickIn(dlg,"FactorConfirmImport");
    var groups=(JArray)Active().SelectToken("requirements.white.groups")!;
    Check(groups.Count==2 && groups[1].Count()==3 &&
        (int)groups[0][0]!["min_stars"]! == 3 &&
        groups[1].Select(x=>(string)x["key"]!).SequenceEqual(new[]{"white:领跑直线","white:长距离直线","white:雨天"}),
        "combined import preserves earlier stars, order and exclusions");
    dlg=OpenImport("GoalImportWhites");
    Ctrl<ComboBox>(dlg,"HarvestWhiteSource").SelectedIndex=1;
    Layout(dlg);
    Check(!Ctrl<Control>(dlg,"FactorTierPanel").IsVisible &&
        Ctrl<TextBlock>(dlg,"FactorImportCount").Text!.Contains("新增 1 项"),"flat history imports without synthetic tier");
    ClickIn(dlg,"FactorCancel");
    Check(JToken.DeepEquals(groups,Active().SelectToken("requirements.white.groups")),"cancel leaves goals alone");
    ClickIn(host,"FactorScoreTab");
    Check(Ctrl<ComboBox>(host,"FactorScoreScope").SelectedIndex==0,"legacy profiles keep all colors");
    Ctrl<ComboBox>(host,"FactorScoreScope").SelectedIndex=1;
    Layout(host);
    Check((string?)Active()["score_scope"]=="white","white-only mode is opt-in");
    dlg=OpenImport("HarvestImportWhites");
    ClickIn(dlg,"FactorTierNone");
    Ctrl<CheckBox>(dlg,"FactorTier_0").IsChecked=true;
    Ctrl<CheckBox>(dlg,"FactorTier_2").IsChecked=true;
    Check(Ctrl<TextBlock>(dlg,"FactorImportCount").Text!.Contains("新增 4 项"),"score import accepts noncontiguous tiers");
    ClickIn(dlg,"FactorConfirmImport");
    var scored=(JArray)Active()["weights"]!;
    Check(scored.Count==6 && (int)scored[0]["weight"]! == 100 &&
          (int)scored[1]["weight"]! == 31 && (int)scored[1]["min_stars"]! == 2,
          "score import preserves all earlier scores including the hidden blue score");
    Ctrl<ComboBox>(host,"FactorScoreScope").SelectedIndex=0;
    Layout(host);
    Check(Active()["score_scope"]==null && JToken.DeepEquals(scored,Active()["weights"]),
        "switch back restores all colors without rewriting weights");
    Check(original["factors"]![0]!["weights"]!.Count()==2,"editor never writes through to the input profile");
    host.Close();
}
CheckWhiteTierImport();

// Plain-text imports never write before the editor's own Save. Unresolved
// duplicate values are omitted, never chosen by ordering of pasted rows.
void CheckTextImport()
{
    var savedSkills="""
    {"version":1,"lists":[{"id":"unrelated","name":"原清单","avoid":["cn:弧线大师"],"tiers":[
    {"id":"T0","label":"必学","skills":["cn:直线能手"]},{"id":"T1","label":"优先","skills":[]},
    {"id":"T2","label":"备选","skills":[]}]}]}
    """;
    File.WriteAllText(path,savedSkills);
    var list=new SharedSkillLibraryView();
    var parent=new Window { Content=list,Width=1230,Height=825,RequestedThemeVariant=ThemeVariant.Light };
    parent.Show();
    void Layout(Window target) {
        for(int i=0;i<4;i++) { Dispatcher.UIThread.RunJobs(); target.UpdateLayout(); }
    }
    T ControlOf<T>(Window w,string id) where T:Control =>
        w.GetVisualDescendants().OfType<T>().Single(x=>x.Name==id);
    void ClickIn(Window w,string id)
    {
        var button=ControlOf<Button>(w,id);
        Check(button.IsEffectivelyEnabled && button.IsEffectivelyVisible, "clickable "+id);
        button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Layout(parent);
    }
    Window TypeText(string text)
    {
        var dialog=parent.OwnedWindows.OfType<Window>().Single();
        Layout(dialog);
        ControlOf<TextBox>(dialog,"GroupText").Text=text;
        Layout(dialog);
        return dialog;
    }
    Layout(parent);
    var paste=typeof(SharedSkillLibraryView).GetMethod("PasteSkills",BindingFlags.NonPublic|BindingFlags.Instance)!;
    var pending=(Task)paste.Invoke(list,null)!;
    var dlg=TypeText("顺时针，顺时针○；顺时针◎、直线能手\n弧线大师, 未知技能名\t马力全开！,马力全开");
    ControlOf<ComboBox>(dlg,"GroupDestination").SelectedIndex=2;
    Layout(dlg);
    Check(ControlOf<TextBlock>(dlg,"GroupWarnings").Text!.Contains("未知技能名"),"unrecognized text visible");
    Check(ControlOf<TextBlock>(dlg,"GroupSummary").Text!.Contains("新增 4 项"),"exact punctuation and circle fallback");
    ClickIn(dlg,"GroupImport");
    Check(pending.IsCompletedSuccessfully && list.HasChanges && File.ReadAllText(path)==savedSkills,
        "paste modifies a draft only");
    var draft=(JObject)typeof(SharedSkillLibraryView).GetField("draft",BindingFlags.NonPublic|BindingFlags.Instance)!.GetValue(list)!;
    Check(draft["tiers"]![2]!["skills"]!.Values<string>().SequenceEqual(
        new[]{"cn:顺时针○","cn:顺时针◎","cn:马力全开！","cn:马力全开"}) &&
        draft["avoid"]!.First!.ToString()=="cn:弧线大师" && draft["tiers"]![0]!["skills"]!.Count()==1,
        "correct destination, existing and banned skills unchanged");

    var store=JObject.Parse("""
    {"version":1,"selection":{"factor_profile_id":"p"},"skills":[],"factors":[
     {"id":"p","name":"文本试验","star_weights":[1,2.2,4.5],"weights":[{"key":"white:位置感","weight":31,"min_stars":2}]}]}
    """);
    var catalog=JObject.Parse("""
    {"factors":[{"name":"位置感","key":"white:位置感","kind":"白因子"},
        {"name":"打基础","key":"white:打基础","kind":"白因子"},
        {"name":"弯道能手","key":"white:弯道能手","kind":"白因子"}],
     "skills":[{"id":"cn:弧线大师","factor_key":"white:弯道能手"}]}
    """);
    var editor=new SharedFactorEditor(store,catalog);
    parent.Content=editor;
    Layout(parent);
    ClickIn(parent,"GoalPasteWhites");
    dlg=TypeText("弧线大师、弯道能手；打基础，位置感");
    ControlOf<ComboBox>(dlg,"GroupDestination").SelectedIndex=1;
    ClickIn(dlg,"GroupImport");
    JObject Active()=> (JObject)editor.ReadStore()["factors"]![0]!;
    var groups=Active().SelectToken("requirements.white.groups")!;
    Check(groups.Count()==1 && groups[0]!.Count()==3,"alias and upgrade map to one goal with shared grouping");
    ClickIn(parent,"FactorScoreTab");
    ClickIn(parent,"ScorePasteWhites");
    dlg=TypeText("打基础=25，打基础=10，位置感＝35；弧线大师：15, 不认识=10, 未知=-8");
    var summary=ControlOf<TextBlock>(dlg,"GroupSummary").Text!;
    Check(summary.Contains("新增 1 项") && summary.Contains("已有 1 项") && summary.Contains("未匹配 2 项"),
        "conflicting points skipped until explicitly chosen");
    ControlOf<ComboBox>(dlg,"GroupConflict0").SelectedIndex=2;
    ControlOf<ComboBox>(dlg,"GroupDestination").SelectedIndex=1;
    Layout(dlg);
    ClickIn(dlg,"GroupImport");
    var weights=(JArray)Active()["weights"]!;
    Check(weights.Count==3 && (int)weights[0]["weight"]! == 31 && (int)weights[1]["weight"]! == 10
        && weights[1]["scores"]!.Values<int>().SequenceEqual(new[]{10,10,10}),
        "literal per-hit score and existing scores protected");
    ClickIn(parent,"ScorePasteWhites");
    dlg=TypeText("位置感 = 42.5");
    Check(!ControlOf<Button>(dlg,"GroupImport").IsEnabled,"existing-only input cannot silently overwrite");
    ControlOf<CheckBox>(dlg,"GroupReplace").IsChecked=true;
    ClickIn(dlg,"GroupImport");
    var first=Active()["weights"]![0]!;
    Check((decimal)first["weight"]! == 42.5m && (int)first["min_stars"]! == 2 && first["scores"]==null,
        "explicit replacement preserves the star threshold");
    ClickIn(parent,"ScorePasteWhites");
    dlg=TypeText("位置感=-1,打基础=1000001,弯道能手=NaN");
    Check(!ControlOf<Button>(dlg,"GroupImport").IsEnabled,"malformed scores blocked");
    ClickIn(dlg,"GroupCancel");
    Check((decimal)Active()["weights"]![0]!["weight"]! == 42.5m,"cancel preserves previous edit");
    parent.Close();
}
CheckTextImport();

// Run the real configuration editor and save/reopen without starting a device.
void CheckRaceSettings()
{
    var uiAssembly=typeof(SharedSkillLibraryStore).Assembly;
    var runType=uiAssembly.GetType("MFAAvalonia.Helper.UafRunOptions",true)!;
    var flags=BindingFlags.Static|BindingFlags.NonPublic;
    var choices=runType.GetMethod("StrategyChoices",flags)!;
    var risk=runType.GetMethod("DefaultRisk",flags)!;
    var send=uiAssembly.GetType("MFAAvalonia.Helper.CareerRunSettings",true)!.GetMethod("Apply",flags)!;
    (string Id,string Label)[] Menu(bool parent)=>((string,string)[])choices.Invoke(null,[parent])!;
    void CheckRoles(bool parent,string[] expected)
    {
        Check(Menu(parent).Select(c=>c.Id).SequenceEqual(expected),"stable choices "+(parent?"parent":"ace"));
        foreach(var entry in Menu(parent))
            Check((int)risk.Invoke(null,[parent,entry.Id])! == (entry.Id=="uaf.w2.parent"?9:28),"risk default "+entry.Id);
    }
    const string aceN1="uaf.n1l.reserve";
    CheckRoles(false,["uaf.r3.reserve","uaf.r3.vote","uaf.w2.regular","uaf.r5.reserve",aceN1]);
    const string n1="uaf.n1p0.gauge_ue",n1Label="历战种马 N1";
    CheckRoles(true,[n1]);
    Check(Menu(true).Single().Label==n1Label,"public parent label");
    var setType=typeof(UmaWorkflowLibraryModel).GetMethod("SetPlanType",flags)!;
    var newParent=UmaWorkflowLibraryModel.CreateBlankBuild("种马新方案",null);
    setType.Invoke(null,[newParent,"uaf","parent_career",true,true]);
    var newDoc=UmaWorkflowLibraryModel.CompileV2(newParent,"parent_career");
    const string strategyPath="policies.default.career_options.uaf_strategy_id";
    const string restartKey="uaf_restart_on_stall",restartPath="policies.default.career_options."+restartKey;
    CheckBox? StallField(Control panel)=>panel.GetLogicalDescendants().OfType<CheckBox>()
        .SingleOrDefault(z=>z.Name?.EndsWith("UafRestartOnStall",StringComparison.Ordinal)==true);
    foreach(var purpose in new[]{"direct_career","parent_career"})
    {
        var plan=UmaWorkflowLibraryModel.CreateBlankBuild("卡死恢复",null);
        setType.Invoke(null,[plan,"uaf",purpose,true,true]);
        var document=UmaWorkflowLibraryModel.CompileV2(plan,purpose);
        var original=document;
        var settings=new UmaWorkflowRunConfigurationEditor(document,v=>document=v,section:"cycle");
        var field=StallField(settings)!;
        Check(field is {IsChecked:false} && field.Content?.ToString()=="画面卡死时重启游戏" &&
            ReferenceEquals(original,document) && document.SelectToken(restartPath)==null,
            "stall defaults off without editing "+purpose);
        Check(settings.GetLogicalDescendants().OfType<TextBlock>().Any(t=>
            t.Text?.Contains("连续 30 秒完全静止")==true && t.Text.Contains("每局最多一次")),
            "stall limit visible "+purpose);
        field!.IsChecked=true;
        Check(document.SelectToken(restartPath) is JValue {Value:true} && original.SelectToken(restartPath)==null,
            "stall explicit opt-in "+purpose);
        UmaWorkflowLibraryModel.CaptureV2(plan,purpose,document);
        var restored=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(plan.ToString()),purpose);
        var reopen=new UmaWorkflowRunConfigurationEditor(restored,v=>restored=v,section:"cycle");
        var reopened=StallField(reopen)!;
        Check(reopened.IsChecked==true && restored.SelectToken(restartPath) is JValue {Value:true},
            "stall save and reopen "+purpose);
        reopened.IsChecked=false;
        var savedOff=(JObject)plan.DeepClone();
        UmaWorkflowLibraryModel.CaptureV2(savedOff,purpose,restored);
        Check(UmaWorkflowLibraryModel.CompileV2(savedOff,purpose).SelectToken(restartPath)==null,
            "stall restored off "+purpose);
        var stale=(JObject)plan.DeepClone();
        stale["scenario_id"]="larc";
        Check(UmaWorkflowLibraryModel.CompileV2(stale,purpose).SelectToken(restartPath)==null,
            "stall stripped from stale L'Arc recipe "+purpose);
        setType.Invoke(null,[plan,"larc",purpose,true,false]);
        var other=UmaWorkflowLibraryModel.CompileV2(plan,purpose);
        Check(StallField(new UmaWorkflowRunConfigurationEditor(other,_=>{},section:"cycle"))==null &&
            other.SelectToken(restartPath)==null && plan.SelectToken("recipe.extra_options."+restartKey)==null,
            "stall isolated on scenario change "+purpose);
    }
    ComboBox StrategyField(UmaWorkflowRunConfigurationEditor panel)=>panel.GetLogicalDescendants().OfType<ComboBox>()
        .Single(z=>z.Name?.EndsWith("UafStrategyCombo",StringComparison.Ordinal)==true);
    var regular=UmaWorkflowLibraryModel.CreateBlankBuild("常规新方案",null);
    setType.Invoke(null,[regular,"uaf","direct_career",true,true]);
    var regularDoc=UmaWorkflowLibraryModel.CompileV2(regular,"direct_career");
    var regularOptions=(JObject)regularDoc.SelectToken("policies.default.career_options")!;
    regularOptions["failure_limit"]=10;
    var regularEditor=new UmaWorkflowRunConfigurationEditor(regularDoc,v=>regularDoc=v,section:"strategy_targets");
    var regularPicker=StrategyField(regularEditor);
    Check(regularPicker.SelectedIndex==0 && regularPicker.ItemCount==5 &&
        regularDoc.SelectToken(strategyPath)==null,"new regular plan still defaults to R3 Reserve without writing an ID");
    foreach(var idx in Enumerable.Range(0,regularPicker.ItemCount).Reverse())
    {
        regularPicker.SelectedIndex=idx;
        var id=Menu(false)[idx].Id;
        var saved=(JObject)regular.DeepClone();
        UmaWorkflowLibraryModel.CaptureV2(saved,"direct_career",regularDoc);
        var opened=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(saved.ToString()),"direct_career");
        var loadedEditor=new UmaWorkflowRunConfigurationEditor(opened,v=>opened=v,section:"strategy_targets");
        Check((string?)opened.SelectToken(strategyPath)==id && StrategyField(loadedEditor).SelectedIndex==idx &&
            (int?)opened.SelectToken("policies.default.career_options.failure_limit")==10,"regular save and reopen "+id);
        if(id!=aceN1)continue;
        Check((string?)StrategyField(loadedEditor).SelectedItem=="战马 N1" &&
            (string?)runType.GetMethod("DisplayStrategy",flags)!.Invoke(null,[id,"N1L"])=="战马 N1","ace N1 display name");
        try
        {
            runType.GetMethod("BuildRequest",flags)!.Invoke(null,[opened,"127.0.0.1:65535",true,"离线",app]);
            throw new InvalidOperationException("parent accepted regular N1");
        }
        catch(TargetInvocationException error) when(error.InnerException is InvalidDataException failure)
        {
            Check(failure.Message.Contains("战马 N1"),"UAF parent refuses regular N1");
        }
    }
    var newEditor=new UmaWorkflowRunConfigurationEditor(newDoc,v=>newDoc=v,section:"strategy_targets");
    Check((string?)newDoc.SelectToken(strategyPath)==n1 && StrategyField(newEditor).ItemCount==1 &&
        (string?)StrategyField(newEditor).SelectedItem==n1Label,"clean UAF parent selects N1 alone");
    const string betKey="uaf_parent_last_bet",betPath="policies.default.career_options."+betKey;
    RadioButton[] Bets(Control panel)=>panel.GetLogicalDescendants().OfType<RadioButton>()
        .Where(r=>r.Name?.Contains("LastBet_")==true).ToArray();
    var choicesBet=Bets(newEditor);
    Check(choicesBet.Select(r=>r.Content?.ToString()).SequenceEqual(["关","只冲 UE","冲 UE 或补色"])
        && choicesBet[0].IsChecked==true && newDoc.SelectToken(betPath)==null,"last training defaults off without modifying the plan");
    Check(Bets(regularEditor).Length==0,"no last training modes for regular UAF");
    var regularCopy=(JObject)regularDoc.DeepClone();
    regularCopy["scenario_id"]="larc";regularCopy["purpose_id"]="parent_career";
    Check(Bets(new UmaWorkflowRunConfigurationEditor(regularCopy,_=>{},section:"strategy_targets")).Length==0,
        "no UAF exception for L'Arc parents");
    var betHost=new Window{Content=new ScrollViewer{Content=newEditor},Width=900,Height=750};
    betHost.Show();
    Dispatcher.UIThread.RunJobs();
    foreach(var entry in new[]{(1,"ue"),(2,"ue_or_color"),(0,"off")})
    {
        choicesBet[entry.Item1].IsChecked=true;
        Check(choicesBet.Count(r=>r.IsChecked==true)==1 && (string?)newDoc.SelectToken(betPath)==entry.Item2,
            "explicit last training choice "+entry.Item2);
        var draft=(JObject)newParent.DeepClone();
        UmaWorkflowLibraryModel.CaptureV2(draft,"parent_career",newDoc);
        var loaded=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(draft.ToString()),"parent_career");
        var reopenedEditor=new UmaWorkflowRunConfigurationEditor(loaded,v=>loaded=v,section:"strategy_targets");
        Check(Bets(reopenedEditor)[entry.Item1].IsChecked==true && (string?)loaded.SelectToken(betPath)==entry.Item2 &&
            (string?)loaded.SelectToken(strategyPath)==n1 && loaded.SelectToken("policies.default.career_options.uaf_parent_ue_finish")==null,
            "last training mode reopens independently of skill buying "+entry.Item2);
        Check(reopenedEditor.GetLogicalDescendants().OfType<TextBlock>().Any(t=>t.Text?.Contains(
            entry.Item1==0?"最后一练也遵守平时的训练失败率上限":"50%")==true),"last training risk note "+entry.Item2);
        setType.Invoke(null,[draft,"uaf","direct_career",true,false]);
        Check(UmaWorkflowLibraryModel.CompileV2(draft,"direct_career").SelectToken(betPath)==null,
            "no last training transfer to regular UAF "+entry.Item2);
    }
    betHost.Close();
    setType.Invoke(null,[newParent,"uaf","direct_career",true,false]);
    Check(UmaWorkflowLibraryModel.CompileV2(newParent,"direct_career").SelectToken(strategyPath)==null,
        "copy to regular does not carry parent ID");
    setType.Invoke(null,[newParent,"uaf","parent_career",true,false]);
    Check((string?)UmaWorkflowLibraryModel.CompileV2(newParent,"parent_career").SelectToken(strategyPath)==n1,
        "copy to parent uses N1");
    foreach(var scenario in new[]{"uaf","larc"})
    {
        var build=UmaWorkflowLibraryModel.CreateBlankBuild("重赛回放",null);
        build["scenario_id"]=scenario;
        build["purpose_id"]="parent_career";
        var doc=UmaWorkflowLibraryModel.CompileV2(build,"parent_career");
        const string opts="policies.default.career_options";
        ((JObject)doc.SelectToken(opts)!).Remove("race_retry");
        var view=new UmaWorkflowRunConfigurationEditor(doc,value=>doc=value,section:"custom_races");
        var host=new Window{Content=new ScrollViewer{Content=view},Width=1008,Height=1000,RequestedThemeVariant=ThemeVariant.Light};
        host.Show();
        void Tick(){
            for(int i=0;i<3;i++){Dispatcher.UIThread.RunJobs();host.UpdateLayout();}
        }
        Tick();
        T FindControl<T>(string suffix) where T:Control => view.GetLogicalDescendants().OfType<T>()
            .Single(z=>z.Name?.EndsWith(suffix,StringComparison.Ordinal)==true);
        var expand=FindControl<Expander>("RaceRetry");
        expand.IsExpanded=true;Tick();
        var master=FindControl<CheckBox>("RaceRetryEnabled");
        Check(master.IsChecked==(scenario=="larc"),scenario+" preserves legacy opt-in");
        Check(view.TryCommitPending() && doc.SelectToken(opts+".race_retry")==null,"opening clock settings does not dirty a draft");
        if(scenario=="uaf")
        {
            var maiden=FindControl<CheckBox>("RaceRetryRescueMaiden");
            Check(maiden.IsChecked==false && maiden.IsEffectivelyEnabled,"maiden rescue defaults off and remains available without retries");
            maiden.IsChecked=true;
            Check(view.TryCommitPending() && master.IsChecked==false,"maiden rescue does not enable retries");
            var savedMaiden=(JObject)build.DeepClone();
            UmaWorkflowLibraryModel.CaptureV2(savedMaiden,"parent_career",doc);
            var maidenDoc=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(savedMaiden.ToString()),"parent_career");
            if(args.Length>1)
            {
                ((JObject)maidenDoc.SelectToken(opts)!)["setup"]=new JObject { ["character_id"]="103202" };
                var maidenRequest=(JObject)runType.GetMethod("BuildRequest",flags)!.Invoke(null,
                    [maidenDoc,"127.0.0.1:65535",true,"离线",args[1]])!;
                Check((bool?)maidenRequest.SelectToken("race_retry.enabled")==false &&
                      (bool?)maidenRequest.SelectToken("race_retry.rescue_maiden")==true,
                      "maiden rescue survives save and UAF request with retries off");
            }
        }
        master.IsChecked=true;
        FindControl<NumericUpDown>("RaceRetryMaxClockUses").Value=2;
        FindControl<Button>("RaceRetryFirstWin").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        FindControl<ComboBox>("RaceRetry_other").SelectedIndex=0;
        FindControl<ComboBox>("RaceRetry_finals").SelectedIndex=2;
        if(scenario=="uaf")FindControl<CheckBox>("RaceRetryRescueMaiden").IsChecked=true;
        Tick();
        Check(view.TryCommitPending(),"commit clock settings");
        if(scenario=="uaf")
        {
            var cycle=new UmaWorkflowRunConfigurationEditor(doc,_=>{},section:"cycle");
            Check(cycle.GetLogicalDescendants().OfType<TextBox>().Single(c=>c.Name?.EndsWith("failure_limit")==true)
                .Watermark=="默认 28","UAF parent watermark matches default");
            Check(!cycle.GetLogicalDescendants().OfType<Control>().Any(c=>c.Name?.EndsWith("RaceRetry")==true),
                "full career clocks only appear with the calendar");
            host.Height=900;
            // Allow the expander's animation to settle before recording layout.
            for (int i=0;i<36;i++)
            {
                System.Threading.Thread.Sleep(16);
                AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);
                Tick();
            }
            FindControl<CheckBox>("RaceRetryRescueMaiden").BringIntoView();
            for (int i=0;i<4;i++)
            {
                Tick();
                AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);
                using var middle=host.CaptureRenderedFrame();
            }
            var bottom=FindControl<CheckBox>("RaceRetryRescueMaiden");
            var point=bottom.TranslatePoint(new Point(0,0),host);
            Check(point.HasValue && point.Value.Y>0 && point.Value.Y+bottom.Bounds.Height<=host.Bounds.Height,
                "maiden rescue fits after expansion and scrolling");
            using(var frame=host.CaptureRenderedFrame())frame?.Save(Path.Combine(output,"clock.png"));
        }
        var config=(JObject)doc.SelectToken(opts)!;
        var selected=(JObject)config["race_retry"]!;
        Check((int?)selected["max_clock_uses"]==2 && (bool?)selected["enabled"]==true &&
              (string?)selected.SelectToken("rules.debut")=="clock" &&
              (string?)selected.SelectToken("rules.goal")=="free" &&
              (string?)selected.SelectToken("rules.g1")=="free" &&
              (string?)selected.SelectToken("rules.other")=="off" &&
              (string?)selected.SelectToken("rules.finals")=="clock",scenario+" per-category settings");
        Check(((bool?)selected["rescue_maiden"]==true)==(scenario=="uaf"),"only UAF adds maiden rescue preference");
        if(scenario=="uaf")config["uaf_strategy_id"]="uaf.r5.gauge_ue_1link";
        UmaWorkflowLibraryModel.CaptureV2(build,"parent_career",doc);
        var back=UmaWorkflowLibraryModel.CompileV2(build,"parent_career");
        var restored=(JObject)back.SelectToken(opts)!;
        Check(JToken.DeepEquals(selected,restored["race_retry"]),scenario+" save/reload retry policy");
        if(scenario=="uaf")
        {
            Check((string?)restored["uaf_strategy_id"]=="uaf.r5.gauge_ue_1link","R5-L save/reopen");
            var copy=(JObject)back.DeepClone();
            var copyOpts=(JObject)copy.SelectToken(opts)!;
            copyOpts["uaf_strategy_id"]="uaf.r3.gauge_ue";
            var targetView=new UmaWorkflowRunConfigurationEditor(copy,value=>copy=value,section:"strategy_targets");
            var hint=targetView.GetLogicalDescendants().OfType<TextBlock>().Single(z=>z.Name?.EndsWith("UafNewStrategyNote",StringComparison.Ordinal)==true);
            var chase=targetView.GetLogicalDescendants().OfType<CheckBox>().Single(z=>z.Name?.EndsWith("UafParentUeFinish",StringComparison.Ordinal)==true);
            Check(chase.IsChecked!=true && copy.SelectToken(opts+".uaf_parent_ue_finish")==null,"parent UE defaults off");
            chase.IsChecked=true;
            var chosen=(JObject)build.DeepClone();
            UmaWorkflowLibraryModel.CaptureV2(chosen,"parent_career",copy);
            var checkedDoc=UmaWorkflowLibraryModel.CompileV2(chosen,"parent_career");
            Check((bool?)checkedDoc.SelectToken(opts+".uaf_parent_ue_finish")==true &&
                restored["uaf_parent_ue_finish"]==null,"parent UE flag survives save/reload without mutating base");
            chase.IsChecked=false;
            Check(copy.SelectToken(opts+".uaf_parent_ue_finish")==null,"parent UE can turn back off");
            var picker=StrategyField(targetView);
            Check(hint.IsVisible && picker.ItemCount==2 && (string?)copy.SelectToken(strategyPath)=="uaf.r3.gauge_ue",
                "old R3 remains selected");
            var legacy=new string?[]{null,"uaf.r3.gauge_ue","uaf.r3.gauge_safe","uaf.r3.gauge","uaf.w2.parent",
                "uaf.r5.gauge_ue","uaf.r5.gauge_ue_1link","uaf.r6.gauge_ue","uaf.r61.gauge_ue","uaf.r65.gauge_ue"};
            foreach(var id in legacy)
            {
                var prev=(JObject)back.DeepClone();
                if(id==null)((JObject)prev.SelectToken(opts)!).Remove("uaf_strategy_id");
                else prev.SelectToken(strategyPath)!.Replace(id);
                var previous=new UmaWorkflowRunConfigurationEditor(prev,v=>prev=v,section:"strategy_targets");
                var oldPicker=StrategyField(previous);
                var effective=id??"uaf.r3.gauge_ue";
                var oldId=(string?)runType.GetMethod("StrategyId",flags)!.Invoke(null,[true,prev.SelectToken(opts)]);
                Check(Bets(previous)[0].IsChecked==true && prev.SelectToken(betPath)==null,
                    "legacy parent keeps implicit off "+effective);
                Check(oldId==effective && oldPicker.ItemCount==2 && oldPicker.SelectedIndex==1 &&
                    oldPicker.SelectedItem!.ToString()!.Contains("兼容"),"only selected legacy and N1 "+(id??"implicit R3"));
                var saved=(JObject)build.DeepClone();
                UmaWorkflowLibraryModel.CaptureV2(saved,"parent_career",prev);
                var reloaded=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(saved.ToString()),"parent_career");
                Check((string?)reloaded.SelectToken(strategyPath)==id,"old ID unchanged on save "+(id??"implicit R3"));
                oldPicker.SelectedIndex=0;
                Check((string?)oldPicker.SelectedItem==n1Label && (string?)prev.SelectToken(strategyPath)==n1,
                    "explicit N1 selection "+(id??"implicit R3"));
            }
            picker.SelectedIndex=0;
            Check(hint.IsVisible && hint.Text!.Contains("失败率上限") && (string?)copy.SelectToken(strategyPath)==n1,
                "N1 explains risk limit");
            var savedN1=(JObject)build.DeepClone();
            UmaWorkflowLibraryModel.CaptureV2(savedN1,"parent_career",copy);
            var reopened=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(savedN1.ToString()),"parent_career");
            var reopenedView=new UmaWorkflowRunConfigurationEditor(reopened,v=>reopened=v,section:"strategy_targets");
            Check(StrategyField(reopenedView).ItemCount==1 && (string?)StrategyField(reopenedView).SelectedItem==n1Label &&
                (string?)reopened.SelectToken(strategyPath)==n1,"N1 save and reopen");
            try
            {
                runType.GetMethod("BuildRequest",flags)!.Invoke(null,[reopened,"127.0.0.1:65535",false,"离线",app]);
                throw new InvalidOperationException("N1 unexpectedly allowed for regular UAF");
            }
            catch(TargetInvocationException e) when(e.InnerException is InvalidDataException failure)
            {
                Check(failure.Message.Contains("N1"),"regular UAF rejects N1");
            }
            var request=new JObject { ["mode"]="parent", ["finish"]="manual" };
            send.Invoke(null,[restored,request,2]);
            Check(JToken.DeepEquals(request["race_retry"],selected) &&
                (int?)request.SelectToken("career_batch.max_careers")==2,"UAF frozen request for consecutive runs");
            if(args.Length>1)
            {
                var buildRequest=runType.GetMethod("BuildRequest",flags)!;
                foreach(var entry in new[] {(false,"uaf.r5.reserve"),(false,aceN1),(true,"uaf.r5.gauge_ue"),
                                              (true,"uaf.r5.gauge_ue_1link"),(true,"uaf.r6.gauge_ue"),(true,"uaf.r61.gauge_ue"),
                                              (true,"uaf.r65.gauge_ue"),(true,n1),(true,"uaf.w2.parent")})
                {
                    var testDoc=(JObject)back.DeepClone();
                    var config2=(JObject)testDoc.SelectToken(opts)!;
                    config2["setup"]=new JObject { ["character_id"]="103202" };
                    config2["uaf_strategy_id"]=entry.Item2;
                    config2.Remove("failure_limit");
                    config2["custom_races"]=new JArray("race.1022.junior.12.first");
                    JObject Build()=> (JObject)buildRequest.Invoke(null,
                        [testDoc,"127.0.0.1:65535",entry.Item1,"离线",args[1]])!;
                    var snapshot=Build();
                    Check(snapshot[restartKey]==null,"stall absent on old request "+entry.Item2);
                    config2[restartKey]=true;
                    var withRestart=Build();
                    var expectedRestart=(JObject)snapshot.DeepClone();
                    expectedRestart[restartKey]=true;
                    Check(JToken.DeepEquals(withRestart,expectedRestart),"stall is the only opt-in request change "+entry.Item2);
                    foreach(var bad in new JToken[]{false,1,"true",JValue.CreateNull()})
                    {
                        config2[restartKey]=bad;
                        Check(JToken.DeepEquals(Build(),snapshot),"stall rejects "+bad.Type+" "+entry.Item2);
                    }
                    config2.Remove(restartKey);
                    {
                        var testFlags=(JObject)config2.DeepClone();
                        testFlags["uaf_parent_ue_finish"]=true;
                        testFlags["terminal_skills"]=true;
                        testFlags["shared_skill_lists"]=JObject.Parse("""{"terminal":{"id":"ue-lab","name":"终局测试","through":1,"avoid":[],"tiers":[{"id":"T0","label":"必学","skills":["cn:弧线大师"]}]}}""");
                        testFlags["arc_policy"]=JObject.Parse("""{"enabled":true,"mode":"tiered_ladder","spend_down":true}""");
                        var docUE=(JObject)testDoc.DeepClone();
                        docUE.SelectToken(opts)!.Replace(testFlags);
                        JObject UE()=> (JObject)buildRequest.Invoke(null,
                            [docUE,"127.0.0.1:65535",entry.Item1,"离线",args[1]])!;
                        var u=UE();
                        Check((string?)u["finish"]=="list" && ((bool?)u["uaf_parent_ue_finish"]==true)==entry.Item1 &&
                            snapshot["uaf_parent_ue_finish"]==null,"UE request only on opted-in parent "+entry.Item2);
                        docUE.SelectToken(opts+".arc_policy.spend_down")!.Replace(false);
                        Check(UE()["uaf_parent_ue_finish"]==null,"UE respects list-only "+entry.Item2);
                        docUE.SelectToken(opts+".terminal_skills")!.Replace(false);
                        Check(UE()["uaf_parent_ue_finish"]==null,"UE respects manual "+entry.Item2);
                    }
                    Check(snapshot["strategy_id"]!.ToString()==entry.Item2 &&
                          JToken.DeepEquals(snapshot["race_retry"],selected) &&
                          (int)snapshot["max_risk"]! == (entry.Item2=="uaf.w2.parent"?9:28),
                        "real UAF request "+entry.Item2);
                    config2["failure_limit"]=10;
                    var strict=Build();
                    Check((int)strict["max_risk"]! == 10 && (string?)strict["mode"]==(entry.Item1?"parent":"regular") &&
                          (string?)strict["strategy_id"]==entry.Item2,"explicit cap 10 and mode "+entry.Item2);
                    Check(strict[betKey]==null,"unconfigured request has no last training field "+entry.Item2);
                    foreach(var mode in new[]{"ue","ue_or_color","off","unknown"})
                    {
                        config2[betKey]=mode;
                        var withBet=Build();
                        var expected=(JObject)strict.DeepClone();
                        if(entry.Item1 && mode!="unknown")expected[betKey]=mode;
                        Check(JToken.DeepEquals(expected,withBet),"only last training field changes "+entry.Item2+" "+mode);
                    }
                    File.WriteAllText(Path.Combine(output,entry.Item2+".json"),strict.ToString());
                }
            }
            restored["race_retry"]!["enabled"]=false;
            Check((bool?)request.SelectToken("race_retry.enabled")==true,"frozen request immune to subsequent edits");
        }
        host.Close();
    }
}
CheckRaceSettings();

void CheckFactorProjection()
{
    var appAssembly = typeof(UmaWorkflowLibraryModel).Assembly;
    var picker = appAssembly.GetType("MFAAvalonia.Helper.FactorPlanPicker",true)!;
    const BindingFlags stat = BindingFlags.NonPublic | BindingFlags.Static;
    var resolve = picker.GetMethod("EffectiveCareerPlan",stat)!;
    var freeze = picker.GetMethod("Freeze",stat)!;
    var requestSettings = appAssembly.GetType("MFAAvalonia.Helper.CareerRunSettings",true)!.GetMethod("Apply",stat)!;
    var profileFile = Path.Combine(runs,"harvest-presets.json");
    var previous = File.ReadAllText(profileFile);
    var store = JObject.Parse("""
        {"version":1,"selection":{"skill_list_id":"other","factor_profile_id":"summer","ui_extra":12,
         "rerolls":4,"tp_budget":30,"jewel_budget":50,"reroll_sources":{"free":true,"tp":true,"jewel":true}},
         "factors":[{"id":"summer","name":"夏","star_weights":[1,2,3],"weights":[{"key":"blue:速度","weight":1}]},
         {"id":"winter","name":"冬","star_weights":[1,2,3],"weights":[{"key":"blue:力量","weight":1}]}]}
        """);
    JObject? Effective(JObject options) => (JObject?)resolve.Invoke(null,[options,store,false]);
    JObject Send(JObject options,string finish="skip")
    {
        var req=new JObject {["mode"]="parent",["finish"]=finish,["factor_plan"]=new JObject()};
        requestSettings.Invoke(null,[options,req,1]);
        return req;
    }
    JObject Freeze(JObject options)
    {
        var frozen=new JObject { ["purpose_id"]="parent_career",["policies"]=new JObject {
            ["default"]=new JObject {["career_options"]=options.DeepClone()} }};
        freeze.Invoke(null,[frozen]);
        return (JObject)frozen.SelectToken("policies.default.career_options")!;
    }
    try
    {
        File.WriteAllText(profileFile,store.ToString());
        var original=store.DeepClone();
        var auto=new JObject {["terminal_skills"]=true};
        var shared=Effective(auto)!;
        Check(shared.Count==5 && (string?)shared.SelectToken("factor_profile.id")=="summer"
            && (int?)shared["rerolls"]==5 && (int?)shared["tp_budget"]==30 && (int?)shared["jewel_budget"]==50
            && shared["skill_list_id"]==null && shared["factor_profile_id"]==null && shared["ui_extra"]==null,
            "new automatic parent projects only shared factor rule and its permitted sources");
        Check(JToken.DeepEquals(shared,Send(Freeze(auto))["factor_plan"]),"shared defaults survive freeze and request");
        var explicitPlan=(JObject)shared.DeepClone();
        explicitPlan["factor_profile"]=new JObject{["id"]="winter",["name"]="旧名"};
        explicitPlan["skill_list_id"]="must-not-leak";
        explicitPlan["jewel_budget"]=10;
        var own=new JObject{["terminal_skills"]=true,["factor_plan"]=explicitPlan};
        var selected=Send(Freeze(own));
        Check((string?)selected.SelectToken("factor_plan.factor_profile.name")=="冬"
            && (int?)selected.SelectToken("factor_plan.jewel_budget")==10
            && selected.SelectToken("factor_plan.skill_list_id")==null
            && (string?)explicitPlan.SelectToken("factor_profile.name")=="旧名" && JToken.DeepEquals(store,original),
            "explicit profile refreshes by ID but keeps its own budget without mutating either source");
        var disabled=new JObject {["terminal_skills"]=true,["factor_plan_disabled"]=true};
        Check(Send(Freeze(disabled))["factor_plan"]==null && Effective(disabled)==null,
            "keep original suppresses shared defaults");
        var stopped=(JObject)own.DeepClone();
        stopped["factor_plan_disabled"]=true;
        Check(Effective(stopped)==null,"explicit off wins over stale embedded profile");
        var orphan=(JObject)own.DeepClone();
        orphan.SelectToken("factor_plan.factor_profile.id")!.Replace(new JValue("removed"));
        var frozenOrphan=Freeze(orphan);
        Check(Effective(orphan)==null && Send(orphan)["factor_plan"]==null &&
              frozenOrphan["factor_plan"]==null && frozenOrphan["factor_plan_disabled"]==null,
              "removed profile drops its snapshot without inventing a persistent opt-out");
        // Keep the downstream behaviour visible. Apply resolves defaults again
        // when a frozen request has no factor_plan. Use only this fixture store.
        var afterRemoval=Send(frozenOrphan)["factor_plan"];
        Console.WriteLine("OBSERVE removed profile after Freeze -> Apply: "+(afterRemoval==null ? "none" :
            $"id={afterRemoval.SelectToken("factor_profile.id")} tp={afterRemoval["tp_budget"]} jewel={afterRemoval["jewel_budget"]}"));
        Check(afterRemoval==null || JToken.DeepEquals(afterRemoval,shared),
              "a removed profile never reuses its stale settings");
        Check((bool?)Freeze(disabled)["factor_plan_disabled"]==true &&
              Send(Freeze(stopped))["factor_plan"]==null,
              "freeze preserves explicit keep-first even with stale plan data");

        var legacy=new JObject();
        Check(JToken.DeepEquals(Effective(legacy),shared) &&
              JToken.DeepEquals(Send(Freeze(legacy))["factor_plan"],shared) && !legacy.HasValues,
              "absent finish marker retains configured shared TP and jewel limits");
        var nullMarker=new JObject {["terminal_skills"]=JValue.CreateNull()};
        Check(JToken.DeepEquals(Effective(nullMarker),shared),
              "explicit null finish marker follows the same configured budget");
        var oldPaidOnly=(JObject)own.DeepClone();
        oldPaidOnly.Remove("terminal_skills");
        oldPaidOnly.SelectToken("factor_plan.reroll_sources.free")!.Replace(new JValue(false));
        var paid=Send(Freeze(oldPaidOnly))["factor_plan"];
        Check((int?)paid?["rerolls"]==4 && (int?)paid?["tp_budget"]==30 &&
              (int?)paid?["jewel_budget"]==10 && (bool?)paid?.SelectToken("reroll_sources.free")==false &&
              (bool?)paid?.SelectToken("reroll_sources.tp")==true &&
              (bool?)paid?.SelectToken("reroll_sources.jewel")==true,
              "legacy explicit profile keeps its own paid cap and does not gain free attempts");
        var freeOnly=(JObject)own.DeepClone();
        freeOnly.Remove("terminal_skills");
        freeOnly.SelectToken("factor_plan.reroll_sources.tp")!.Replace(new JValue(false));
        freeOnly.SelectToken("factor_plan.reroll_sources.jewel")!.Replace(new JValue(false));
        var freePlan=Send(Freeze(freeOnly))["factor_plan"];
        Check((int?)freePlan?["tp_budget"]==0 && (int?)freePlan?["jewel_budget"]==0 &&
              (bool?)freePlan?.SelectToken("reroll_sources.free")==true,
              "disabled paid sources still take precedence over numeric limits");

        var paused=(JObject)own.DeepClone();
        paused["terminal_skills"]=false;
        var manual=new JObject {["terminal_skills"]=false};
        var frozenManual=Freeze(manual);
        Check(Effective(manual)==null && frozenManual["factor_plan"]==null &&
              frozenManual["factor_plan_disabled"]==null && Freeze(paused)["factor_plan"]==null &&
              Send(paused,"manual")["factor_plan"]==null && Send(frozenManual,"manual")["factor_plan"]==null,
              "manual finish does not request rerolls or persist an implicit opt-out");
        Check(JToken.DeepEquals(Send(frozenManual)["factor_plan"],shared) &&
              JToken.DeepEquals(Send(manual,"list")["factor_plan"],shared),
              "explicit auto finish can use shared settings without an embedded profile");
        manual["factor_plan_disabled"]=true;
        Check(Send(Freeze(manual))["factor_plan"]==null,
              "explicit keep-first overrides a switch to automatic finish");
        var emptyStore=(JObject)store.DeepClone();
        emptyStore.Remove("selection");
        File.WriteAllText(profileFile,emptyStore.ToString());
        var noDefault=Freeze(auto);
        Check(noDefault["factor_plan"]==null && noDefault["factor_plan_disabled"]==null &&
              Send(noDefault)["factor_plan"]==null,"no default leaves both factor fields absent");
        File.WriteAllText(profileFile,store.ToString());
        Check(JToken.DeepEquals(Send(noDefault)["factor_plan"],shared),
              "an empty snapshot can resolve a later shared selection");
        if(args.Length>1)
        {
            var runType=appAssembly.GetType("MFAAvalonia.Helper.UafRunOptions",true)!;
            const BindingFlags instance=BindingFlags.NonPublic|BindingFlags.Instance;
            paused["setup"]=new JObject {["character_id"]="103202"};
            paused["uaf_strategy_id"]="uaf.r6.gauge_ue";
            var panel=Activator.CreateInstance(runType,instance,null,[paused,true,"offline",args[1]],null)!;
            var finish=(ComboBox)runType.GetField("finish",instance)!.GetValue(panel)!;
            JObject Build() => (JObject)runType.GetMethod("Request",instance)!.Invoke(panel,["127.0.0.1:65535"])!;
            Check(finish.SelectedIndex==1 && Build()["factor_plan"]==null,"UAF manual selector starts without rerolls");
            finish.SelectedIndex=0;
            var built=Build();
            Check((string?)built.SelectToken("factor_plan.factor_profile.id")=="winter"
                  && (int?)built.SelectToken("factor_plan.jewel_budget")==10,
                  "explicit UAF switch to automatic uses the selected profile only");
            var noLocal=(JObject)paused.DeepClone();
            noLocal.Remove("factor_plan");
            var sharedPanel=Activator.CreateInstance(runType,instance,null,[noLocal,true,"offline",args[1]],null)!;
            var sharedFinish=(ComboBox)runType.GetField("finish",instance)!.GetValue(sharedPanel)!;
            JObject BuildShared() => (JObject)runType.GetMethod("Request",instance)!.Invoke(sharedPanel,["127.0.0.1:65535"])!;
            Check(sharedFinish.SelectedIndex==1 && BuildShared()["factor_plan"]==null,
                  "manual UAF without local rule starts without rerolls");
            sharedFinish.SelectedIndex=0;
            Check(JToken.DeepEquals(BuildShared()["factor_plan"],shared),
                  "switching UAF from manual to automatic uses the shared profile");
            sharedFinish.SelectedIndex=1;
            Check(BuildShared()["factor_plan"]==null,"switching back to manual cancels rerolls");
        }
        File.WriteAllText(profileFile,"{");
        var unreadable=Freeze(own);
        Check(Send(own)["factor_plan"]==null && Send(unreadable)["factor_plan"]==null &&
              unreadable["factor_plan"]==null && unreadable["factor_plan_disabled"]==null,
              "unreadable store drops stale plan without writing a disabled flag");
    }
    finally { File.WriteAllText(profileFile,previous); }
}
CheckFactorProjection();


void CheckUafRaceCards()
{
    var catalogPath=Path.Combine(app,"pacer","backend","data","cn_uaf_end");
    Directory.CreateDirectory(catalogPath);
    File.WriteAllText(Path.Combine(catalogPath,"goals.json"),
        new JObject { ["schema"]=1, ["entries"]=new JArray(new JObject {
            ["card_id"]=104601,["goals"]=new JArray(new JObject{ ["turn"]=24,["type"]="condition",["count"]=2 })
        }, new JObject {
            ["card_id"]=103202,
            ["goals"]=new JArray(new[] {
                (28,2006,"弥生奖"), (30,1005,"皋月奖"), (43,1015,"菊花奖"),
                (53,1003,"大阪杯"), (59,1012,"宝冢纪念"), (67,1016,"天王奖（秋）"), (71,1023,"中山大奖赛")
            }.Select(r => new JObject {["turn"]=r.Item1, ["race_id"]=r.Item2, ["type"]="race",
                ["name"]=r.Item3, ["grade"]=r.Item2==2006?"G2":"G1"}))
        })}.ToString());
    var typ=typeof(UmaCustomRaceCalendarEditor);
    var flags=BindingFlags.NonPublic|BindingFlags.Instance;
    var panel=new UmaCustomRaceCalendarEditor(new JObject {
        ["setup"]=new JObject{["character_id"]="104601"},
        ["custom_races"]=new JArray("race.1007.classic.05.first")
    },"career","Smoke",()=>{},uaf:true);
    T Find<T>(string suffix) where T:Control=>panel.GetLogicalDescendants().OfType<T>().Single(
        x=>x.Name=="Smoke"+suffix);
    var entries=(UmaCustomRaceEntry[])typ.GetField("catalog",flags)!.GetValue(panel)!;
    var dirt=entries.Where(x=>x.Grade=="Pre-OP").ToArray();
    Check(dirt.Length==6 && dirt.All(x=>x.Surface=="dirt" && x.YearIndex==1),"six UAF junior dirt options");
    Check(UmaCustomRaceCalendarEditor.LoadCatalog().All(x=>x.Grade!="Pre-OP"),"LArc roster unchanged");
    var preset=Find<ComboBox>("PresetScheduleCombo");
    preset.SelectedIndex=Array.FindIndex(preset.Items.Cast<object>().Select(o=>o!.ToString()!).ToArray(),
        s=>s.Contains("初级泥地两场"));
    Check(preset.SelectedIndex>=0 && ((ComboBox)typ.GetField("gradeFilter",flags)!.GetValue(panel)!).Items.Count==5,"junior two-race shortcut and Pre-OP filter");
    Find<Button>("ApplyPresetScheduleBtn").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Check(panel.SelectedRaceIds.Contains("race.4505.junior.10.first") &&
          panel.SelectedRaceIds.Contains("race.4514.junior.11.second") &&
          panel.SelectedRaceIds.Contains("race.1007.classic.05.first"),"dirt shortcut preserves schedule");
    var names=typ.GetMethod("BannerLines", BindingFlags.NonPublic|BindingFlags.Static)!;
    var title=(string[])names.Invoke(null,["广播协会英里杯"])!;
    Check(title.SequenceEqual(new[]{"广播协会","英里杯"}),"no orphan title suffix");
    var cards=new WrapPanel{Width=528,Margin=new Thickness(10)};
    var plate=typ.GetNestedType("RaceTitlePlate",BindingFlags.NonPublic)!;
    var load=plate.GetMethod("LoadTitle",BindingFlags.NonPublic|BindingFlags.Static)!;
    var resources=typ.Assembly.GetManifestResourceNames().Where(n=>n.StartsWith("MaaUma.RaceTitles.")).ToArray();
    if(resources.Length>0)
    {
        Check(entries.All(r=>load.Invoke(null,[r.RaceId]) is Avalonia.Media.Imaging.Bitmap),
            "all race calendar rows resolve to a Simplified Chinese title image");
        Check(ReferenceEquals(load.Invoke(null,["race.1110.classic.10.first"]),
            load.Invoke(null,["race.1110.senior.10.first"])),"share image across years");
    }
    Check(load.Invoke(null,["race.9999.junior.10.first"])==null,"unknown race falls back to a text title");
    foreach(var row in new[]{"1007","1110","4505","4514","4506","4525","3041","2032"}
        .Select(id=>entries.First(x=>x.RaceId.StartsWith("race."+id+"."))))
    {
        var visual=(Control)Activator.CreateInstance(plate,row)!;
        visual.Margin=new Thickness(8);
        cards.Children.Add(visual);
    }
    var host=new Window{Content=cards,Width=548,Height=174,RequestedThemeVariant=ThemeVariant.Light};
    host.Show();
    for(int i=0;i<4;i++){Dispatcher.UIThread.RunJobs();host.UpdateLayout();AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);
        using var warm=host.CaptureRenderedFrame();}
    using(var image=host.CaptureRenderedFrame())image?.Save(Path.Combine(output,"race-cards.png"));
    host.Close();

    // Render the real four-column plan. Fixed goals may occupy dates with
    // several other races, so validate the title by race ID, not position.
    var sampleCodes=new[] {1022,1024,1007,1010,1102,1017,1018,1106,1107,1001,1006,1008,1011,1110,1019,1020};
    var turns=new[] {22,23,32,33,36,44,45,47,50,51,55,56,58,66,69,70};
    var selected=turns.Select((t,i)=>entries.Single(r=>r.LarcOrdinal==t &&
        r.RaceId.StartsWith("race."+sampleCodes[i]+".")).RaceId).ToArray();
    var gridOptions=new JObject { ["setup"]=new JObject { ["character_id"]="103202" },
        ["custom_races"]=new JArray(selected) };
    var sample=new UmaCustomRaceCalendarEditor(gridOptions,"career","Art",()=>{},uaf:true);
    T Art<T>(string key) where T:Control =>sample.GetLogicalDescendants().OfType<T>().Single(x=>x.Name=="Art"+key);
    void ClickSlot(string id) => Art<Button>(id).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    ClickSlot("CalYearTab3");
    ClickSlot("CalSlot_50");
    Check(Art<TextBlock>("ActiveTurnTitle").Text!.Contains("2月上半月"),"picture slot keeps calendar navigation");
    Check(sample.SelectedRaceIds.SequenceEqual(selected),"calendar navigation preserves the running schedule");
    if(resources.Length>0)
    {
        foreach(var (turn,code) in new[]{(50,1107),(53,1003),(55,1006),(59,1012),(66,1110),(67,1016),(71,1023)})
        {
            var picture=Art<Button>("CalSlot_"+turn).GetLogicalDescendants().OfType<Image>().Single();
            Check(ReferenceEquals(picture.Source,load.Invoke(null,["race."+code+".senior"])),
                "calendar image for turn "+turn);
        }
        Check(!Art<Button>("CalSlot_48").GetLogicalDescendants().OfType<Image>().Any(),"no image on empty slots");
    }
    var grid = Art<Grid>("CalendarSplitGrid");
    var preview = new Window{ Content=sample,Width=1056, Height=900, RequestedThemeVariant=ThemeVariant.Light };
    preview.Show();
    void CapturePlan(string file)
    {
        for(int i=0;i<4;i++)
        {
            Dispatcher.UIThread.RunJobs(); preview.UpdateLayout(); AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);
            using var warm=preview.CaptureRenderedFrame();
        }
        var scale=1.5;
        var size=new PixelSize((int)Math.Ceiling(grid.Bounds.Width*scale),(int)Math.Ceiling(grid.Bounds.Height*scale));
        using var target=new Avalonia.Media.Imaging.RenderTargetBitmap(size,new Vector(96*scale,96*scale));
        target.Render(grid);
        target.Save(Path.Combine(output,file+".png"));
    }
    CapturePlan("calendar-senior");
    preview.RequestedThemeVariant=ThemeVariant.Dark;
    CapturePlan("calendar-dark");
    preview.Width = 710;
    preview.RequestedThemeVariant = ThemeVariant.Light;
    CapturePlan("calendar-narrow");
    var imageSlots = Art<Button>("CalSlot_53").GetLogicalDescendants().OfType<Image>().ToArray();
    if (resources.Length > 0) Check(imageSlots.Length == 1 && imageSlots[0].Bounds.Width >= 55,
        "title remains visible when the calendar stacks");
    ClickSlot("SlotRemove_50");
    Check(!sample.SelectedRaceIds.Contains(selected[8]) && sample.SelectedRaceIds.Count()==15,
        "hover remove button only removes the selected race");
    preview.Close();

    var overseas = new UmaCustomRaceCalendarEditor(new JObject(),"career","ArcArt",()=>{});
    typ.GetMethod("JumpToTurn",flags)!.Invoke(overseas,[33]);
    Button ArcCell(int t)=>overseas.GetLogicalDescendants().OfType<Button>().Single(x=>x.Name=="ArcArtCalSlot_"+t);
    if(resources.Length>0)
        Check(ReferenceEquals(ArcCell(33).GetLogicalDescendants().OfType<Image>().Single().Source,
            load.Invoke(null,["race.1010.classic.05.second"])),"Arc derby uses corresponding title");
    Check(!ArcCell(42).GetLogicalDescendants().OfType<Image>().Any() &&
        ArcCell(42).GetLogicalDescendants().OfType<TextBlock>().Any(t=>t.Text=="凯旋门奖"),
        "overseas goal with no matching artwork keeps the race name");
}
CheckUafRaceCards();

void CheckDailySeedRecovery()
{
    const BindingFlags flags=BindingFlags.Static|BindingFlags.NonPublic;
    var method=typeof(UmaPublicRuntime).GetMethod("FilterSeedStart",flags)!;
    var warnings=new List<string>();
    var calls=0;
    var fail=true;
    Task<JArray> Inspect()
    {
        calls++;
        return fail?Task.FromException<JArray>(new InvalidOperationException("seed_new_start_previous_transaction_unverified")):
            Task.FromResult(new JArray(new JObject {["ready"]=true}));
    }
    void Filter(List<DailyNode> queue, bool resume=false)
    {
        Task job=(Task)method.Invoke(null,[queue,resume,(Func<Task<JArray>>)Inspect,(Action<string>)warnings.Add])!;
        job.GetAwaiter().GetResult();
    }
    DailyNode Node(string name)=>new(){Entry=name,Param="[]"};
    var separate=new List<DailyNode> {Node("UmaHarvest"),Node("UmaJjc"),Node("UmaGuildDaily"),Node("UmaFreeGacha"),Node("UmaDailyRewards")};
    Filter(separate);
    Check(calls==0 && separate.Count==5 && warnings.Count==0,"independent dailies never inspect an old seed batch");
    // Call the full launcher with no editor runtime and a deliberately
    // unreadable old seed pointer. No device or worker may be invoked.
    var otherDevice=Path.Combine(runs,"seed-cycles","65531");
    Directory.CreateDirectory(otherDevice);
    var stale=Path.Combine(otherDevice,"latest.json");
    File.WriteAllText(stale,"incomplete previous seed");
    var fakeAdb=Path.Combine(app,"offline-adb.exe");
    File.WriteAllText(fakeAdb,"not an executable");
    UmaPublicRuntime.Prepare(separate, fakeAdb, "127.0.0.1:65531","independent").GetAwaiter().GetResult();
    Check(File.ReadAllText(stale)=="incomplete previous seed" && separate.Count==5,
        "full daily startup bypasses corrupt seed pointer; no seed subprocess needed");
    var mixed=new List<DailyNode>{separate[0],Node("UmaPlant"),separate[2],Node("UmaSeedCycle"),separate[4]};
    Filter(mixed);
    Check(calls==1 && mixed.SequenceEqual(new[]{separate[0],separate[2],separate[4]}) &&
          warnings.Count==1 && warnings[0].Contains("跳过开种") && warnings[0].Contains("上次育成"),
          "blocked plant skipped without removing other daily tasks");
    var blocked=new List<DailyNode>{Node("UmaPlant")};
    var blockedNotice=false;
    try{Filter(blocked);}catch(InvalidOperationException ex){blockedNotice=ex.Message.Contains("重新检测游戏状态");}
    Check(blockedNotice && blocked.Count==1 && calls==2,"single blocked plant retains a useful recovery hint");
    Filter(blocked,true);
    Check(calls==2 && blocked.Count==1,"resume bypasses fresh-start guard");
    fail=false;Filter(blocked);
    Check(calls==3 && blocked.Count==1,"normal plant keeps startup and options");
    var legacyQueue=new List<DailyNode>{ Node("UmaSeedCycle"), Node("UmaJjc") };
    Filter(legacyQueue);
    Check(calls==4 && legacyQueue.Count==2,"legacy seed selection goes through the same admission");
    var notReady=new List<DailyNode>{Node("UmaPlant"), Node("UmaJjc")};
    Task<JArray> Reject() => Task.FromResult(new JArray(new JObject{["ready"]=false}));
    var reject=(Task)method.Invoke(null,[notReady,false,(Func<Task<JArray>>)Reject,(Action<string>)warnings.Add])!;
    reject.GetAwaiter().GetResult();
    Check(notReady.Count==1 && notReady[0].Entry=="UmaJjc" && warnings.Count==2,"negative admission keeps unrelated tasks");

    // AppContext points at this probe's disposable profile. No device calls.
    var directory=Path.Combine(runs,"seed-cycles","65535","112233445566778899");
    Directory.CreateDirectory(directory);
    var statePath=Path.Combine(directory,"state.json");
    var pointer=Path.Combine(Path.GetDirectoryName(directory)!,"latest.json");
    var probeState=new JObject {
        ["version"]=1, ["endpoint"]="127.0.0.1:65535", ["status"]="paused",
        ["reason"]="seed_uncertain_input_or_account_pause",["tp_spent"]=60,["jewel_spent"]=3,
        ["completed_cycles"]=2, ["config"]=new JObject{["cycle"]=new JObject{["max_cycles"]=5}},
        ["current"]=new JObject{["phase"]="harvest",["number"]=3,["attempt"]=new JObject()}
    };
    File.WriteAllText(pointer,new JObject{["directory"]=directory}.ToString());
    var count=0;
    Func<JObject> select=()=>new JObject {["endpoint"]="127.0.0.1:65535",["adb_path"]="offline-only"};
    var recovery=typeof(UmaSeedCycle).GetMethod("RecoveryPanel",flags)!;
    void Render(string title, int width, bool dark, string? expectedHint=null)
    {
        File.WriteAllText(statePath,probeState.ToString(),new System.Text.UTF8Encoding(true));
        var pane=(Control)recovery.Invoke(null,[(Func<bool>)(()=>false),(Action)(()=>count++),select,null])!;
        var wrap=new Border{Padding=new Thickness(12),Child=pane};
        var win=new Window{Content=wrap,Width=width,SizeToContent=SizeToContent.Height,
            RequestedThemeVariant=dark?ThemeVariant.Dark:ThemeVariant.Light};
        win.Show();
        for(int i=0;i<4;i++){Dispatcher.UIThread.RunJobs();win.UpdateLayout();AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);
            using var warm=win.CaptureRenderedFrame();}
        T Item<T>(string name) where T:Control=>pane.GetLogicalDescendants().OfType<T>().Single(x=>x.Name=="SeedRecovery"+name);
        var pending=(string?)probeState["status"]=="paused";
        if(expectedHint!=null)
            Check(Item<TextBlock>("Hint").Text!.Contains(expectedHint), "recovery hint "+title);
        var summary=Item<TextBlock>("Summary").Text!;
        Check(summary.Contains("2 / 5") && summary.Contains("60 TP") && summary.Contains("3 萝卜"),"resume summary and counters "+title);
        Check(Item<Button>("Resume").IsVisible==pending && Item<Button>("Inspect").IsVisible &&
              Item<Button>("Archive").IsVisible==pending && Item<Button>("Abandon").IsVisible==
              (pending && (string?)probeState["current"]!["phase"]=="plant"),"recovery actions scoped to phase "+title);
        using(var shot=win.CaptureRenderedFrame())shot?.Save(Path.Combine(output,"daily-recovery-"+title+".png"));
        if(title=="paused"){
            Item<Button>("Resume").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Check(count==1,"recovery dispatch is explicit");
            File.WriteAllText(statePath,probeState.ToString()+" ");
            Item<Button>("Resume").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Check(count==1 && Item<TextBlock>("Result").Text!.Contains("变化"),"stale recovery selection cannot resume a changed batch");
        }
        win.Close();
    }
    Render("paused",498,false);
    probeState["reason"]="operator_stop";
    probeState["current"]!["phase"]="plant";
    Render("narrow",330,false);
    probeState["reason"]="seed_scenario_observation_unverified";
    Render("setup-wait",330,false,"继续原任务");
    probeState["reason"]="seed_input_unconfirmed";
    Render("input-uncertain",330,false,"未重复点击");
    probeState["reason"]="seed_account_requires_user";
    Render("plant-account",330,true,"恢复原账号");
    probeState["current"]!["phase"]="harvest";
    Render("conflict",490,true);
    probeState["status"]="completed";
    probeState["current"]!["phase"]="completed";
    Render("completed",480,false);
}
CheckDailySeedRecovery();
