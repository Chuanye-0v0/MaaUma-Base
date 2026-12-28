// Build against the compiled GUI (CompiledGuiDir), never the installed application.
// All settings are synthetic. No desktop host, device, profile or background service.
using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Threading;
using Avalonia.VisualTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

var output = AppContext.BaseDirectory;
var root = Path.Combine(output, "empty-profile-" + Guid.NewGuid().ToString("N"));
Environment.SetEnvironmentVariable("MAAUMA_SESSION_CATALOG", null);
Environment.SetEnvironmentVariable("MAAUMA_SESSION_SHA256", null);
AppContext.SetData("MaaUma.DeckInventoryRoot", root);
Environment.SetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR", root);
AppBuilder.Configure<Application>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing = false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
Application.Current.Styles.Add(new SukiUI.SukiTheme());
AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY", root + Path.DirectorySeparatorChar);
var runs=Path.Combine(UmaPublicRuntime.BackendRoot,"runs");
if(!Path.GetFullPath(runs).StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
    throw new InvalidOperationException("Expected isolated test profile");
Directory.CreateDirectory(runs);
var uafData=Path.Combine(root,"pacer","backend","data","cn_uaf_end");
Directory.CreateDirectory(uafData);
var sourceArg=Array.IndexOf(args,"--uaf-source");
if(sourceArg>=0)
{
    foreach(var file in new[]{"goals.json","roster.json","supports.json","skills.json","evolution.json"})
        File.Copy(Path.Combine(args[sourceArg+1],file),Path.Combine(uafData,file));
    var skills=Path.Combine(Path.GetDirectoryName(args[sourceArg+1])!,"skills","cn_larc_end","cn_skill_planner_catalog.json");
    if(File.Exists(skills)){
        var folder=Path.Combine(root,"pacer","backend","data","skills","cn_larc_end");
        Directory.CreateDirectory(folder);
        File.Copy(skills,Path.Combine(folder,Path.GetFileName(skills)));
    }
}
else File.WriteAllText(Path.Combine(uafData,"goals.json"),"""
{"schema":1,"entries":[{"card_id":"100601","goals":[
  {"turn":11,"type":"debut"},
  {"turn":20,"type":"condition","name":"粉丝数目标"},
  {"turn":23,"type":"race","name":"公开赛","grade":"OP"},
  {"turn":33,"type":"race","name":"全国德比","race_id":1005,"grade":"G1","surface":"turf","distance_category":"medium"},
  {"turn":33,"type":"race","name":"全国德比","race_id":1005,"grade":"G1","surface":"turf","distance_category":"medium"},
  {"turn":39,"type":"branch","stage":5,"name":"分支甲","grade":"G1"},
  {"turn":42,"type":"branch","stage":5,"name":"分支乙","grade":"G1"},
  {"turn":47,"type":"race","name":"同日甲","grade":"G1"},
  {"turn":47,"type":"race","name":"同日乙","grade":"G1"},
  {"turn":59,"type":"race","name":"泥地目标","grade":"G2","surface":"dirt","distance_category":"mile"},
  {"turn":73,"type":"final","name":"URA预选赛","grade":"G1"}
]}]}
""");
var offlineCatalog = Path.Combine(UmaPublicRuntime.BackendRoot, "data", "harvest");
Directory.CreateDirectory(offlineCatalog);
File.WriteAllText(Path.Combine(offlineCatalog, "catalog.json"), new JObject
{
    ["version"] = 1,
    ["skills"] = new JArray(SharedSkillAssets.Catalog.OfType<JObject>().Select(skill => new JObject
    {
        ["id"] = (string?)skill["i"], ["name"] = (string?)skill["n"],
        ["db_id"] = (string?)skill["db"], ["description"] = (string?)skill["desc"],
        ["rarity"] = (bool?)skill["g"] == true ? "gold" : "normal"
    }))
}.ToString());
File.WriteAllText(Path.Combine(runs, "shared-skill-lists.json"), """
{"version":1,"lists":[{"id":"hint_list","name":"中距离 · 跟前","tiers":[
  {"id":"T0","label":"必学","skills":["cn:弧线大师"]},
  {"id":"T1","label":"优先","skills":["cn:速度之星"]},
  {"id":"T2","label":"备选","skills":["cn:跟前直线○"]},
  {"id":"T3","label":"补充","skills":["cn:弯道恢复○"]}],
  "avoid":["cn:耳边风"]}]}
""");

var bridge = new OfflineBridge();
if(args.Contains("--review-history"))
{
    var historyRoot=Path.Combine(root,"pacer");
    {
        var folder=Path.Combine(historyRoot,"runs","uaf-cn","65535-20261228-135554-136");
        Directory.CreateDirectory(Path.Combine(folder,"round-0002"));
        var plan="""{"name":"测试角色","outfit":"初始装","strategy_id":"uaf.r61.gauge_ue"}""";
        File.WriteAllText(Path.Combine(folder,"plan.json"),plan);
        File.WriteAllText(Path.Combine(folder,"round-0002","plan.json"),plan);
        File.WriteAllText(Path.Combine(folder,"series.json"),"""{"career_batch":{"max_careers":2,"runs":[{"run_id":"65535-20261228-135554-136","status":"completed"},{"run_id":"round-0002","status":"stopped"}]}}""");
        File.WriteAllText(Path.Combine(folder,"state.json"),"""{"done":true,"factor_submitted":true,"factor_result":{"rolls":1,"done":true,"history":[{"roll":0,"rows":[{"key":"blue:速度","stars":1}],"score":0},{"roll":1,"rows":[{"key":"white:直线恢复","stars":3}],"score":73.6,"contributions":[{"key":"white:直线恢复","score":73.6}]}],"best_roll":1,"retained":{"rows":[{"key":"white:直线恢复","stars":3}],"score":73.6}}}""");
        File.WriteAllLines(Path.Combine(folder,"trace.jsonl"),[
            """{"at":"2026-12-28 13:56:03","kind":"decision","turn":0}""",
            """{"at":"2026-12-28 13:56:04","kind":"input","purpose":"execute-speed"}""",
            """{"at":"2026-12-28 13:56:05","kind":"event","title":"测试事件","options":["训练","回家"],"chosen":2}""",
            """{"at":"2026-12-28 13:56:06","kind":"input","purpose":"event-2"}""",
            """{"kind":"complete"}""",
            """{"kind":"input","purpose":"execute-power"}"""]);
        var learn=Path.Combine(folder,"learn","skills","batch_001");
        Directory.CreateDirectory(learn);
        File.WriteAllText(Path.Combine(learn,"worker_report.json"),
             """{"ok":true,"stage":"complete","reason":"race_skill_learning_verified","before":{"current_skill_points":130},"remaining_skill_points":10,"selected_action_ids":["cn:弯道恢复○"],"selected_skills":[{"skill_id":"cn:弯道恢复○","display_cost":120}]}""");
        File.WriteAllText(Path.Combine(folder,"complete.json"),"""{"career_complete":true,"final_page":"home"}""");
    }
    var reviewType=typeof(UmaPacerView).Assembly.GetType("UmaCutPanel.ReviewExportView",true)!;
    var serviceType=typeof(UmaPacerView).Assembly.GetType("UmaCutPanel.CutServiceClient");
    var service=serviceType==null?null:Activator.CreateInstance(serviceType,[root,null,null,null]);
    var view=(Control)Activator.CreateInstance(reviewType,[bridge,null,service,historyRoot,true,null])!;
    var frame=new Window{Width=1220,Height=820,Content=view};
    void Update(){
        Dispatcher.UIThread.RunJobs();frame.UpdateLayout();Dispatcher.UIThread.RunJobs();
    }
    T? Part<T>(string id) where T:Control=>view.GetLogicalDescendants().OfType<T>().FirstOrDefault(c=>c.Name==id);
    void Pump(Func<bool> ready,string message){
        for(int i=0;i<250;i++){Update();if(ready()){Console.WriteLine("PASS "+message);return;} Thread.Sleep(12);}
        throw new InvalidOperationException(message+" not ready");
    }
    void Select(string id){
        var target=Part<Button>(id)??throw new InvalidOperationException("Missing "+id);
        target.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));Update();
    }
    void Shot(string name){
        if(!args.Contains("--render"))return;
        Update();AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);Update();
        using var bmp=frame.CaptureRenderedFrame()!;
        bmp.Save(Path.Combine(output,"review-"+name+".png"));
    }
    frame.Show();
    Pump(()=>Part<Control>("ReviewDetailBody")!=null,"history opened");
    var historyList=Part<ListBox>("ReviewRuns")!;
    Check(historyList.ItemCount>=2,"Multiple rounds listed");
    {
        historyList.SelectedItem=historyList.Items.Cast<object>().First(item=>item.GetType().GetProperty("Index")?.GetValue(item) is 1);
        Pump(()=>Part<Button>("ReviewTabFactors")?.Content?.ToString()?.Contains("2")==true,"two factor groups");
    }
    Shot("turns");
    {
        Check(Part<ListBox>("ReviewTurnRows")?.ItemCount==2,"Exclude sibling career actions");
        var notes=view.GetVisualDescendants().OfType<TextBlock>().Select(c=>c.Text??"");
        Check(notes.Any(x=>x.Contains("回家")),"Read the chosen event option");
    }
    Select("ReviewTabSkills");Shot("skills");
    Check(view.GetLogicalDescendants().OfType<TextBlock>().Any(t=>t.Text=="120 Pt"),"Actual purchased skill cost");
    Select("ReviewTabFactors");Shot("factors");
    var words=view.GetLogicalDescendants().OfType<TextBlock>().Select(c=>c.Text??"").ToArray();
    Check(words.Contains("保留")&&words.Contains("放弃")&&words.Contains("73.6 分"),"Kept and rejected groups with scores");
    Select("FactorJump0");
    Check(Part<Button>("FactorJump0")!=null,"Factor switch");
    var deliveries=new List<JObject>();
    Func<JObject,Task<JObject>> receive=request=>{
        deliveries.Add((JObject)request.DeepClone());
        return Task.FromResult(deliveries.Count==1?new JObject{["ok"]=false}:
            new JObject{["ok"]=true,["submission_confirmed"]=true,["feedback_id"]="BF-12345678-1234-1234-1234-123456789abc"});
    };
    reviewType.GetField("sendReview",BindingFlags.Instance|BindingFlags.NonPublic)!.SetValue(view,receive);
    Select("PrepareFeedback");
    var report=Part<TextBlock>("FeedbackOutcome")!.Text!;
    Check(report.Contains("放弃")&&report.Contains("弯道恢复○")&&report.Contains("73.6 分")&&
        Part<TextBlock>("FeedbackSteps")!.Text!.Contains("回家"),"Preview selected run only");
    Check(!Part<Button>("SubmitFeedback")!.IsEnabled&&deliveries.Count==0,"Preview is local and opt in");
    Shot("submission");
    Part<CheckBox>("ConfirmFeedback")!.IsChecked=true;
    Part<TextBox>("FeedbackDescription")!.Text="请核对第二组";
    Update();
    Check(!Part<Button>("SubmitFeedback")!.IsEnabled,"Editing resets consent");
    Part<CheckBox>("ConfirmFeedback")!.IsChecked=true;
    Select("SubmitFeedback");
    Check(deliveries.Count==1&&!Part<Button>("SubmitFeedback")!.IsEnabled,"No automatic retry");
    Part<CheckBox>("ConfirmFeedback")!.IsChecked=true;
    Select("SubmitFeedback");
    Check(deliveries.Count==2&&JToken.DeepEquals(deliveries[0],deliveries[1])&&
        deliveries[0].Count==6&&(string?)deliveries[0]["actual"]==report&&
        (string?)deliveries[0]["expected"]=="请核对第二组"&&
        !deliveries[0].ToString().Contains("16384")&&Part<TextBox>("ReviewFeedbackId")!=null,
        "Confirmed text only, stable retry identity and receipt");
    Select("CancelFeedback");
    Select("PrepareFeedback");
    var prior=Part<Button>("SubmitFeedback")!;
    Part<CheckBox>("ConfirmFeedback")!.IsChecked=true;
    historyList.SelectedItem=historyList.Items.Cast<object>().First(item=>item.GetType().GetProperty("Index")?.GetValue(item) is 2);
    Pump(()=>Part<Button>("PrepareFeedback")!=null,"Switched to sibling");
    prior.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Check(deliveries.Count==2&&Part<Button>("SubmitFeedback")==null,"Changing runs invalidates preview");
    historyList.SelectedItem=historyList.Items.Cast<object>().First(item=>item.GetType().GetProperty("Index")?.GetValue(item) is 1);
    Pump(()=>Part<Button>("ReviewTabFactors")?.Content?.ToString()?.Contains("2")==true,"Back to selected career");
    Select("ReviewTabTools");Shot("tools");
    {
        Select("ExportReview");
        Pump(()=>Part<TextBox>("ReviewOutput")?.IsVisible==true,"Local export ready");
        var exported=File.ReadAllText(Part<TextBox>("ReviewOutput")!.Text!);
        Check(new[]{"回家","弯道恢复○","73.6 分","放弃"}.All(exported.Contains),"Export spans the selected run");
    }
    Select("ReviewTabTurns");
    frame.Width=706;Update();Shot("compact");
    Select("ReviewBack");Check(Part<Control>("ReviewBrowser")!.IsEffectivelyVisible,"Narrow record browser");
    frame.Width=1160;Update();
    Select("ReviewTabTools");Select("ReviewTabFactors");
    if(Part<Button>("ReviewFeedback")!=null){
        Select("ReviewFeedback");
        Check(Part<Control>("ReviewFeedbackScroll")!.IsEffectivelyVisible,"Feedback opens");
        Select("ReviewFeedback");
    }
    frame.Close();
    return;
}
var runtime = new UmaPacerView(bridge, () => new UmaPacerContext("offline", false, false),
    standaloneCutProfiles: true, pacerCenter: true);
var preferences = new EventPreferenceEditor(root, bridge, _ => { }, collapseAfterSave: false);
var legacyMei = preferences.GetLogicalDescendants().OfType<ToggleSwitch>().Single(c=>c.Name=="MeiUnlockGamble");
Check(!legacyMei.IsEnabled,"New event settings cannot enable a retired restart rule");
var oldEvents=JObject.Parse("""{"mei_unlock_policy":{"mode":"gamble_when_low","below_vitality_percent":35}}""");
JObject? pendingEvents=null;
preferences.BindWorkflowProfile(()=>oldEvents,value=>pendingEvents=value,()=>"legacy");
Check(legacyMei.IsEnabled && legacyMei.IsChecked==true && pendingEvents==null,"Opening an old restart rule keeps the draft unchanged");
legacyMei.IsChecked=false;
Check(!legacyMei.IsEnabled && (string?)pendingEvents?.SelectToken("mei_unlock_policy.mode")=="safe"
    && (int?)pendingEvents?.SelectToken("mei_unlock_policy.below_vitality_percent")==35
    && (string?)oldEvents.SelectToken("mei_unlock_policy.mode")=="gamble_when_low",
    "Legacy restart rule can only be cleared and keeps its threshold in the draft");

var layoutType = typeof(UmaPacerView).Assembly.GetType("UmaCutPanel.PacerCenterLayout", true)!;
// Instantiate the actual internal layout, with inert placeholders for unrelated pages.
var layout = (Grid)Activator.CreateInstance(layoutType, new Border(), new Border(), runtime, preferences,
    new Border(), new Border(), null, null, false)!;
const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
var library = (UmaWorkflowLibraryView)typeof(UmaPacerView).GetProperty("WorkflowLibraryView", Private)!.GetValue(runtime)!;
var build = UmaWorkflowLibraryModel.CreateBlankBuild("导航测试", new JObject());
build["purpose_id"]="direct_career";build["scenario_id"]="larc";
build["recipe"]!["setup"]!["character_id"] = "101001";
var parentBuild=UmaWorkflowLibraryModel.CreateBlankBuild("中距离 · 因子",new JObject());
parentBuild["purpose_id"]="parent_career";parentBuild["scenario_id"]="larc";
parentBuild["recipe"]!["setup"]!["character_id"]="100601";
parentBuild["recipe"]!["setup"]!["character_name"]="小栗帽";
parentBuild["recipe"]!["setup"]!["support_deck"]=7;
library.LoadLibrary(new JObject {
    ["schema_version"] = UmaWorkflowLibraryModel.SchemaV2, ["revision"] = 0, ["builds"] = new JArray(build,parentBuild),
    ["selected_build_id"] = build["id"]!.DeepClone(), ["selected_mode_id"] = "direct_career"
}, new JObject());
Check(library.LibraryReady, "Loaded in-memory workflow");
var window = new Window { Content = layout, Width = 1250, Height = 900 };
static void Check(bool condition, string description)
{
    if (!condition) throw new InvalidOperationException(description);
    Console.WriteLine("PASS " + description);
}
T Find<T>(string name) where T : Control =>
    layout.GetLogicalDescendants().OfType<T>().FirstOrDefault(control => control.Name == name)
    ?? throw new InvalidOperationException("Missing " + name);
void Flush()
{
    Dispatcher.UIThread.RunJobs();
    window.UpdateLayout();
    Dispatcher.UIThread.RunJobs();
}
void Click(string name)
{
    var button = Find<Button>(name);
    if (!button.IsEffectivelyEnabled || !button.IsEffectivelyVisible)
        throw new InvalidOperationException("Inactive " + name);
    button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Flush();
}
// Enter configuration before showing the window, so the overview cannot start polling.
Find<Button>("Nav_育成配置").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
window.Show();
Flush();
runtime.SetSettingsHostVisible(false);
var planPicker=Find<ComboBox>("WorkflowLibraryConfiguration");
var scenarioPicker=Find<ComboBox>("WorkflowScenario");
Check(!Find<Control>("WorkflowLibraryMode").IsEffectivelyVisible && scenarioPicker.ItemCount==2
    && planPicker.SelectedItem?.ToString()?.Contains("常规")==true,"Three selectors with plan type");
var original=library.ReadLibraryDraft();
if (args.Contains("--review-fit"))
{
    var doc=(JObject)original.DeepClone();
    var item=doc["builds"]![1]!;
    doc["selected_build_id"]=item["id"]!.DeepClone();
    doc["selected_mode_id"]="parent_career";
    item["scenario_id"]="uaf";
    var recipe=item["recipe"]!;
    recipe["setup"]!["character_id"]=sourceArg>=0?"106801":"100601";
    recipe["setup"]!["character_name"]="北部玄驹（锦绣·溢彩盛典）";
    recipe["setup"]!["support_deck"]=0;
    recipe["targets"]=JObject.Parse("""{"speed":1500,"stamina":1100,"power":1100,"guts":700,"wisdom":1100}""");
    recipe["extra_options"]=JObject.Parse("""{"tp_refill":{"tp_items_enabled":true,"max_tp_items":3,"carrots_enabled":false,"max_carrots":0}}""");
    library.LoadLibrary(doc,new JObject());
    Flush();
    Click("PacerConfigTabCycle");

    void CheckRows(ScrollViewer host,bool scroll)
    {
        Check(host.IsEffectivelyVisible && (host.Extent.Height>host.Viewport.Height)==scroll,
            $"Review viewport {host.Bounds.Size}, scrolling={scroll}");
        var rows=host.GetLogicalDescendants().OfType<Button>().Select(button=>button.Content)
            .OfType<Grid>().Where(g=>g.Children.Count==2 && g.Children[0] is TextBlock && g.Children[1] is TextBlock)
            .ToDictionary(g=>((TextBlock)g.Children[0]).Text!,g=>(TextBlock)g.Children[1]);
        Check(rows["目标属性"].Text!.EndsWith("1100",StringComparison.Ordinal) &&
            rows["整轮补给"].Text!.Contains("3 瓶"),"Plan and resources visible");
        var name=rows["因子方案"];
        var saved=name.Text;
        name.Text=string.Concat(Enumerable.Repeat("长距离种马因子清单",5));
        Flush();
        Check(name.TextLayout.TextLines.Count>=3,"Long review value wraps beyond two lines");
        foreach(var (title,value) in rows)
        {
            var button=value.GetLogicalAncestors().OfType<Button>().First();
            var end=value.TranslatePoint(new Point(value.Bounds.Width,value.Bounds.Height),button);
            if (end is not Point point || Math.Abs(point.X-button.Bounds.Width)>.5 || point.Y>button.Bounds.Height+.5 ||
                value.Bounds.Width<=0 || value.TextLayout.Height>value.Bounds.Height+1 ||
                value.TextAlignment!=Avalonia.Media.TextAlignment.Right || value.TextLayout.TextLines.Any(line=>line.HasCollapsed))
                throw new InvalidOperationException($"Review row {title} ends at {end}, button {button.Bounds.Size}");
        }
        name.Text=saved;
        Flush();
    }
    var rail=Find<ScrollViewer>("PlanReviewRail");
    window.Width=1792; window.Height=978; Flush();
    CheckRows(rail,true);
    rail.ScrollToEnd(); Flush();
    RenderReview("rail-window.png");
    if (args.Contains("--render"))
    {
        var content=(Panel)rail.Content!;
        PacerPolishTheme.Bind(content,Panel.BackgroundProperty,PacerPolishTheme.Bg);
        using var shot=new Avalonia.Media.Imaging.RenderTargetBitmap(
            new PixelSize((int)Math.Ceiling(content.Bounds.Width*1.5),(int)Math.Ceiling(content.Bounds.Height*1.5)),
            new Vector(144,144));
        shot.Render(content);
        shot.Save(Path.Combine(output,"rail-detail.png"));
    }
    window.Height=1500; Flush();
    CheckRows(rail,false);
    window.Width=910; window.Height=720; Flush();
    Check(!rail.IsEffectivelyVisible && Find<Border>("PlanReviewStrip").IsVisible,"Compact checklist available");
    var open=Find<Button>("OpenPlanReview");
    var flyout=(Flyout)open.Flyout!;
    flyout.ShowAt(open); Flush();
    CheckRows((ScrollViewer)flyout.Content!,true);
    flyout.Hide();
    window.Close();
    return;
}

string[] ToolTabs() => Find<Control>("PacerStrategyTabBar").GetLogicalDescendants()
    .OfType<Button>().Select(b=>b.Name??"").Where(n=>n.StartsWith("Pacer", StringComparison.Ordinal)).ToArray();
string[] expectedTools = ["PacerStrategyTabWeights","PacerStrategyTabFlow","PacerStrategyTabAi","PacerUafReferenceTab"];
Click("Nav_策略与权重");
Check(ToolTabs().SequenceEqual(expectedTools),"Only the four supported tools are created");
Click("Nav_育成配置");
var pushes=new MaaUmaNotificationSettingsView(bridge.Request);
Check(pushes.GetLogicalDescendants().OfType<CheckBox>().Select(c=>c.Name)
    .Where(n=>n?.StartsWith("MaaUmaNotifyEvent_")==true)
    .SequenceEqual(new[]{"task_completed","task_failed","seed_factor_hit","manual_takeover","career_completed","career_stopped"}
        .Select(n=>"MaaUmaNotifyEvent_"+n)), "Notification settings follow available tasks");
if(sourceArg>=0)
{
    window.Width=1600;window.Height=1090;Flush();
    var roster=UmaTraineePicker.LoadUafPreview(root).ToDictionary(c=>c.CardId);
    var table=(JArray)JObject.Parse(File.ReadAllText(Path.Combine(uafData,"goals.json")))["entries"]!;
    var lookup=typeof(UmaCustomRaceCalendarEditor).GetMethod("UafProjection",BindingFlags.Static|BindingFlags.NonPublic)!;
    foreach(var row in table.OfType<JObject>())
    {
        string id=row["card_id"]!.ToString();
        var expected=row["goals"]!.OfType<JObject>().Where(g=>(string?)g["type"]=="race"&&(string?)g["grade"] is "G1" or "G2" or "G3").ToArray();
        var data=lookup.Invoke(null,new object[]{id})!;
        int Count(string name)=>(int)data.GetType().GetProperty(name)!.GetValue(data)!;
        if(!roster.ContainsKey(id)||Count("Target")!=expected.Length||Count("G1")!=expected.Count(g=>(string?)g["grade"]=="G1")||Count("Debut")!=1)
            throw new InvalidOperationException("UAF schedule mismatch for "+id);
    }
    Check(table.Count==roster.Count&&table.Count>0,$"Roster and personal goals for {table.Count} outfits");
    var exercise=(JObject)original.DeepClone();
    exercise["selected_build_id"]=parentBuild["id"]!.DeepClone();
    exercise["selected_mode_id"]="parent_career";
    library.LoadLibrary(exercise,new JObject());Flush();
    Click("PacerConfigTabStrategy");
    ComboBox CourseBox(string field)=>Find<ComboBox>("WorkflowConfig_default_career_Course"+field);
    CourseBox("Venue").SelectedIndex=9;Flush();
    CourseBox("Surface").SelectedIndex=1;Flush();
    CourseBox("Route").SelectedIndex=2;Flush();
    CourseBox("Season").SelectedIndex=2;CourseBox("Weather").SelectedIndex=3;
    CourseBox("Ground").SelectedIndex=2;CourseBox("Style").SelectedIndex=2;CourseBox("Field").SelectedIndex=2;
    Flush();
    var targetPath="policies.default.career_options.arc_policy.final_target";
    var target=library.ReadSelectedDocument().SelectToken(targetPath)!.DeepClone();
    Check((int?)target["course_id"]==10902 && (int?)target["weather"]==3,"Actual course bound before switching tabs");
    Click("PacerConfigTabSkills");
    Find<ComboBox>("ArcEvolutionFrom201351").SelectedIndex=2;Flush();
    var combined=library.ReadSelectedDocument();
    Check((string?)combined.SelectToken("policies.default.career_options.arc_policy.evolution_policy.by_card.100601.201351")=="100601121"
        && JToken.DeepEquals(target,combined.SelectToken(targetPath)),"A named evolution cannot replace the selected course");
    Click("PacerConfigTabStrategy");
    Check(CourseBox("Season").SelectedIndex==2 && CourseBox("Field").SelectedIndex==2,"Selected course survives returning to its page");
    library.SaveAsync().GetAwaiter().GetResult();Flush();
    var savedCourse=library.ReadSelectedDocument();
    Check(!library.HasPolishUnsavedChanges && JToken.DeepEquals(target,savedCourse.SelectToken(targetPath))
        && (string?)savedCourse.SelectToken("policies.default.career_options.arc_policy.evolution_policy.by_card.100601.201351")=="100601121","Plan saved with both course and personal evolution");
    File.WriteAllText(Path.Combine(output,"course-evolution.json"),savedCourse.ToString());
    Click("PacerConfigTabSkills");
    Find<Avalonia.Controls.Primitives.ToggleButton>("MidSkillEnabled").IsChecked=true;Flush();
    Click("MidSkillAddDate");
    Find<ComboBox>("midDate1Year").SelectedIndex=0;
    Find<ComboBox>("midDate1Month").SelectedIndex=11;
    Find<ComboBox>("midDate1Half").SelectedIndex=1;
    Find<ComboBox>("SharedSkills_midDate1_List").SelectedIndex=1;Flush();
    Click("SharedSkills_midDate1_Through2");
    Find<NumericUpDown>("midDate1min_discount").Value=30;
    Click("midDate1More");
    Find<NumericUpDown>("midDate1reserve_pt").Value=280;
    Click("MidSkillAddDate");
    Find<ComboBox>("midDate2Year").SelectedIndex=1;
    Find<ComboBox>("midDate2Month").SelectedIndex=3;
    Find<ComboBox>("midDate2Half").SelectedIndex=0;
    Find<NumericUpDown>("midDate2max_skills").Value=3;
    Find<NumericUpDown>("midDate2min_discount").Value=20;
    Find<ComboBox>("WorkflowConfig_default_career_terminal_skills").SelectedIndex=1;Flush();
    Find<ComboBox>("SharedSkills_terminal_List").SelectedIndex=1;Flush();
    Click("SharedSkills_terminal_Through4");
    library.SaveAsync().GetAwaiter().GetResult();Flush();
    var dated=library.ReadSelectedDocument();
    var opt=dated.SelectToken("policies.default.career_options")!;
    Check(!library.HasPolishUnsavedChanges && (int?)opt.SelectToken("mid_skill_learning.max_skills")==2 &&
        (int?)opt.SelectToken("mid_skill_learning.dates[0].min_discount")==30 &&
        (int?)opt.SelectToken("mid_skill_learning.dates[1].max_skills")==3 &&
        (int?)opt.SelectToken("mid_skill_learning.dates[1].reserve_pt")==280 &&
        (int?)opt.SelectToken("mid_skill_learning.dates[1].skill_list.through")==2 &&
        (int?)opt.SelectToken("shared_skill_lists.terminal.through")==4 &&
        JToken.DeepEquals(target,dated.SelectToken(targetPath)), "Dated limits and independent terminal tier persist after plan save");
    File.WriteAllText(Path.Combine(output,"dated-plan.json"),dated.ToString());
    File.WriteAllText(Path.Combine(output,"dated-library.json"),library.ReadLibraryDraft().ToString());
    Flush();
    if(!Find<Control>("midDate1Limits").IsVisible)Click("midDate1More");
    if(args.Contains("--render")) {Thread.Sleep(300);Flush();}
    RenderReview("learning-plan.png");
    Click("PacerConfigTabDeck");
    foreach(var id in new[]{"100601","100901","101601","105201"})
    {
        var doc=(JObject)original.DeepClone();
        var choice=doc["builds"]![0]!;
        choice["scenario_id"]="uaf";
        choice["recipe"]!["setup"]!["character_id"]=id;
        choice["recipe"]!["setup"]!["character_name"]=roster[id].CharacterName;
        library.LoadLibrary(doc,new JObject());Flush();
        var goals=Find<Expander>("PlanPersonalGoals");
        goals.Classes.Add("no-transitions");goals.IsExpanded=true;Flush();
        var text=ReviewText();
        Check(!Find<Button>("PacerConfigTabRaces").IsVisible&&library.StartBlockReason?.Contains("UAF")==true
              &&(id switch {
                "100601"=>text.Count(t=>t.Contains("中山大奖赛"))==2&&text.Contains("5 场 · G1 5 场"),
                "100901"=>text.Any(t=>t.Contains("奥克斯")&&t.Contains("分支")),
                "101601"=>text.Count(t=>t.Contains("天王奖（春）"))==1,
                "105201"=>text.Any(t=>t.Contains("剧情特殊赛")&&t.Contains("待游戏确认")),
                _=>false
              }),"UAF preview "+id);
        RenderReview("uaf-goals-"+id+".png");
    }
    window.Close();
    return;
}
var parentItem=planPicker.Items.Cast<object>().First(p=>p.ToString()!.StartsWith("〔种马〕"));
planPicker.SelectedItem=parentItem; Flush();
var parentDoc=library.ReadSelectedDocument();
Check((string?)parentDoc["scenario_id"]=="larc" && (string?)parentDoc["purpose_id"]=="parent_career"
    && (string?)parentDoc["template_id"]=="direct_career", "Parent purpose on ordinary execution path");
Click("PacerConfigTabCycle");
Check(Find<ComboBox>("WorkflowConfig_default_career_FactorProfile").IsEffectivelyVisible, "Parent factor settings on cycle page");
Click("PacerConfigTabSkills");
Check(!layout.GetLogicalDescendants().OfType<Control>().Any(c=>c.Name?.EndsWith("FactorSettingCard")==true && c.IsEffectivelyVisible),"No rerolls under skills");
Check(Find<Control>("WorkflowConfig_default_career_SkillTimingCard").IsEffectivelyVisible,"Date editor kept");
var more=Find<Expander>("ArcInlineLadder");
more.IsExpanded=true;Flush();
Check(!Find<StackPanel>("ArcLegacyListTools").IsEffectivelyVisible &&
    Find<StackPanel>("ArcEvolution").IsEffectivelyVisible,"Shared setup shows evolution without duplicate skill editor");
more.IsExpanded=false;
Find<Avalonia.Controls.Primitives.ToggleButton>("MidSkillEnabled").IsChecked=true;
Click("MidSkillAddDate");Click("MidSkillAddDate");
Check(Find<StackPanel>("MidSkillDateRows").Children.Count==2,"Two incomplete rows can coexist");
Click("PacerConfigTabCycle");
Check(Find<StackPanel>("MidSkillDateRows").Children.Count==2,"Leaving a pending date does not drop its row");
library.DiscardPolishChanges();Flush();
scenarioPicker.SelectedIndex=1;Flush();
Check((string?)library.ReadSelectedDocument()["scenario_id"]=="uaf" && library.StartBlockReason?.Contains("UAF")==true
    && !Find<Button>("PacerConfigTabRaces").IsVisible,"UAF preview does not offer L'Arc racing or start");
Check(library.ReadSelectedDocument().SelectToken("policies.default.career_options.setup.character_id")==null,"New scenario has separate setup");
scenarioPicker.SelectedIndex=0;Flush();
Check((string?)library.ReadSelectedDocument().SelectToken("policies.default.career_options.setup.character_id")=="100601","Returning to L'Arc restores setup");
var copyFields=typeof(UmaWorkflowLibraryView).GetMethod("CopyPlanFields",Private)!;
Check((bool)copyFields.Invoke(library,new object[]{build["id"]!.ToString(),new HashSet<string>{"Horse"}})!,"Copy only trainee");
Flush();
var copied=library.ReadSelectedDocument().SelectToken("policies.default.career_options.setup")!;
Check((string?)copied["character_id"]=="101001" && (int?)copied["support_deck"]==7 && library.HasPolishUnsavedChanges,"Copy preserves deck and creates draft");
library.DiscardPolishChanges();Flush();
Check((string?)library.ReadSelectedDocument().SelectToken("policies.default.career_options.setup.character_id")=="100601","Discard copied part");
Check((bool)copyFields.Invoke(library,new object[]{build["id"]!.ToString(),new HashSet<string>{"Horse"}})!,"Prepare Save As source");
library.SaveAsAsync().GetAwaiter().GetResult();Flush();
Check(!library.HasAnyPolishUnsavedChanges && library.ConfirmPolishCloseAsync(window).IsCompletedSuccessfully,
    "Saving the current changes as a copy does not leave a phantom close prompt");
var savedRows=library.ReadLibraryDraft()["builds"]!.OfType<JObject>().ToArray();
Check(savedRows.Length==3 &&
    (string?)savedRows.Single(x=>(string?)x["id"]==(string?)parentBuild["id"]).SelectToken("recipe.setup.character_id")=="100601"
    && (string?)savedRows.Last().SelectToken("recipe.setup.character_id")=="101001","Saving a copy preserves the original on disk");
var oldSelection=(JObject)original.DeepClone();
var oldBuild=UmaWorkflowLibraryModel.CreateBlankBuild("Legacy",null);oldBuild["purpose_id"]="cut_then_career";
((JArray)oldSelection["builds"]!).Add(oldBuild);
oldSelection["selected_mode_id"]="cut_then_career";oldSelection["selected_build_id"]=oldBuild["id"]!.DeepClone();
library.LoadLibrary(oldSelection,new JObject()); Flush();
Check(library.StartBlockReason!=null && planPicker.SelectedIndex==-1,"No silent replacement of an unsupported plan");
Check(library.StartBlockReason!.Contains("原方案已保留") && library.StartBlockReason.Contains("请选择其他方案"),
      "An unsupported plan explains how to choose another one");
var retained=library.ReadLibraryDraft();
Check(JToken.DeepEquals(retained["selected_build_id"],oldBuild["id"])
      && JToken.DeepEquals(retained["builds"]!.Last,oldBuild),
      "An unavailable selection and its payload are preserved before the user chooses");
planPicker.SelectedItem=planPicker.Items.Cast<object>().First(p=>p.ToString()!.StartsWith("〔常规〕"));Flush();
Check(library.StartBlockReason==null,"User selects a public purpose");
library.LoadLibrary(oldSelection,new JObject{["advanced_available"]=true});Flush();
Check(library.StartBlockReason!=null && !planPicker.Items.Cast<object>().Any(p=>p.ToString()!.Contains("刷切")),
    "A stale availability flag does not change supported plans");
library.LoadLibrary(original,new JObject());Flush();
if(args.Contains("--panel-check"))
{
    Click("Nav_策略与权重");
    Check(Find<Button>("PacerUafReferenceTab").IsEffectivelyVisible,"Reference tab remains linked");
    Check(ToolTabs().SequenceEqual(expectedTools), "Reloading settings does not add tools");
    if(args.Contains("--render"))
    {
        AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);Flush();
        using var shot=window.CaptureRenderedFrame()!;
        shot.Save(Path.Combine(output,"tools.png"));
    }
    window.Close();
    return;
}
window.Width=1600; Flush();
Check(Find<ScrollViewer>("PlanReviewRail").IsEffectivelyVisible && !Find<Border>("PlanReviewStrip").IsVisible,"Wide checklist");
var sample=(JObject)original.DeepClone();
var entries=UmaCustomRaceCalendarEditor.LoadCatalog(AppContext.BaseDirectory).Where(x=>x.LarcSelectable&&x.Grade=="G1").ToList();
var mud=entries.First(r=>r.Surface=="dirt");
var grass=entries.First(r=>r.Surface=="turf" && r.LarcOrdinal!=mud.LarcOrdinal);
sample["builds"]![0]!["recipe"]!["custom_races"]=new JArray(mud.RaceId,grass.RaceId,mud.RaceId);
library.LoadLibrary(sample,new JObject());Flush();
string[] ReviewText()=>Find<ScrollViewer>("PlanReviewRail").GetLogicalDescendants().OfType<TextBlock>().Select(t=>t.Text??"").ToArray();
void RenderReview(string file)
{
    if(!args.Contains("--render"))return;
    using var frame=window.CaptureRenderedFrame();
    Flush();
    using var actual=window.CaptureRenderedFrame()??throw new InvalidOperationException("No schedule preview");
    actual.Save(Path.Combine(output,file));
}
var review=ReviewText();
Check(review.Contains("8 场 · G1 6 场")&&review.Contains("目标 6 场 · 自选 2 场")&&review.Contains("出道战 1 场")
    &&review.Any(t=>t.Contains("草地 7")&&t.Contains("泥地 1"))
    &&review.Any(t=>t.Contains("短 ")&&t.Contains("英 ")&&t.Contains("中 ")&&t.Contains("长 ")),
    "Combine six L'Arc goals and optional races by date, debut separate");
Click("PacerConfigTabRaces");
RenderReview("larc-races.png");
Click("PacerConfigTabDeck");
var uafSample=(JObject)sample.DeepClone();
var uafBuild=(JObject)uafSample["builds"]![0]!;
uafBuild["scenario_id"]="uaf";
uafBuild["recipe"]!["setup"]!["character_id"]="100601";
library.LoadLibrary(uafSample,new JObject());Flush();
review=ReviewText();
Check(review.Contains("2 场 · G1 1 场")&&review.Contains("个人目标 2 场")&&review.Contains("出道战 1 场 · 非重赏 1 场")
    &&review.Any(t=>t.Contains("草地 1")&&t.Contains("泥地 1"))&&review.Any(t=>t.Contains("英 1")&&t.Contains("中 1"))
    &&!Find<Button>("PacerConfigTabRaces").IsVisible&&library.StartBlockReason?.Contains("UAF")==true,
    "UAF counts only confirmed personal graded races without L'Arc, URA, conditions or choices");
var personalGoals=Find<Expander>("PlanPersonalGoals");
if(args.Contains("--render"))personalGoals.Classes.Add("no-transitions");
personalGoals.IsExpanded=true;Flush();
review=ReviewText();
Check(review.Any(t=>t.Contains("经典级 5月下")&&t.Contains("全国德比"))&&review.Any(t=>t.Contains("粉丝数目标"))
    &&review.Any(t=>t.Contains("分支甲"))&&review.Any(t=>t.Contains("同日甲")&&t.Contains("待确认")),
    "UAF goal details show dates, conditions, branches and same-day conflicts");
RenderReview("uaf-goals.png");
uafBuild["recipe"]!["setup"]!["character_id"]="100602";
library.LoadLibrary(uafSample,new JObject());Flush();
Check(ReviewText().Any(t=>t.Contains("待确认")&&t.Contains("衣装"))&&!ReviewText().Contains("预计重赏"),
    "Missing UAF outfit does not borrow another card's schedule");
uafBuild["recipe"]!["setup"]!["character_id"]="current";
library.LoadLibrary(uafSample,new JObject());Flush();
Check(ReviewText().Any(t=>t.Contains("请先选择马娘")),"Unspecified UAF trainee waits for selection");
library.LoadLibrary(original,new JObject());Flush();
Check(ReviewText().Contains("6 场 · G1 4 场"),"L'Arc without custom races still includes both Arc starts");
var allRaces=UmaCustomRaceCalendarEditor.LoadCatalog(AppContext.BaseDirectory);
var fullCalendar=new UmaCustomRaceCalendarEditor(new JObject{["custom_races"]=new JArray(allRaces.Select(r=>r.RaceId))},
    "career","MaxRaces",()=>{});
Check(fullCalendar.GetLogicalDescendants().OfType<TextBlock>().Single(t=>t.Name=="MaxRacesSelectedCountBadge").Text
    =="预计重赏 30 场 · 自选 24/24","Custom cap excludes the six goal dates and duplicate choices");
window.Width=910;Flush();
Check(!Find<ScrollViewer>("PlanReviewRail").IsEffectivelyVisible && Find<Border>("PlanReviewStrip").IsVisible,"Compact checklist");
window.Width=1250;Flush();
const string Prefix = "WorkflowConfig_default_career_";
string[] controls = [Prefix + "DeckEvents", "PacerOpenAdvancedWeights", Prefix + "ModeGuideBanner",
                     "EventSearch", Prefix + "SkillTimingCard", Prefix + "RunningStyleCombo"];
string[] tabs = ["Deck", "Strategy", "Cycle", "Events", "Skills", "Races"];
string[] pages = ["PacerDeckScroll", "PacerStrategyTargetsScroll", "PacerCycleScroll", "EventChoicesScroll",
                  "EventMidSkillsScroll", "EventCustomRacesScroll"];
static string Tab(string key) => "PacerConfigTab" + key;
void OnPage(int i, string label)
{
    var page = Find<ScrollViewer>(pages[i]);
    Check(page.IsEffectivelyVisible && page.Bounds.Width > 0 && page.Bounds.Height > 0 &&
        page.GetLogicalDescendants().OfType<Control>().Any(c => c.Name == controls[i]) &&
        page.GetVisualAncestors().Any(a => a is ContentControl {Name:"PacerConfigurationHubContent"}),
        label + " -> " + pages[i]);
    if(i is 3 or 4)
    {
        var here=page.GetLogicalDescendants().OfType<Control>().Select(c=>c.Name).ToHashSet();
        Check(new[]{"EventSkillHintMode","EventTargetSkills","EventIgnoredSkills","SharedSkills_events"}.All(name=>here.Contains(name)==(i==3)),
            "event-only controls belong to Events: "+label);
    }
}

OnPage(0, "Initial configuration");
void CheckBar(int width)
{
    window.Width = width;
    Flush();
    var buttons = tabs.Select(key => Find<Button>(Tab(key))).ToArray();
    var panel = Find<Control>("PacerConfigTabBar");
    var rects = buttons.Select(b => new Rect(b.TranslatePoint(default, panel)!.Value, b.Bounds.Size)).ToArray();
    Check(rects.All(r => r.Width > 0 && r.Height > 0 && r.Left >= -1 && r.Top >= -1 &&
          r.Right <= panel.Bounds.Width+1 && r.Bottom <= panel.Bounds.Height+1) &&
          rects.SelectMany((r,i) => rects.Skip(i+1).Select(s => !r.Intersects(s))).All(ok => ok),
          $"Six visible tabs without clipping or overlap at {width}");
    if (width == 1250) Check(rects.All(rect => rect.Y == rects[0].Y), "Wide bar fits one row");
}
foreach (int width in new[] {1250, 710})
{
    CheckBar(width);
    for (int i = 0; i < tabs.Length; i++)
    {
        Click(Tab(tabs[i]));
        OnPage(i, $"{width} {tabs[i]}");

        if (args.Contains("--render") && i is 1 or 3)
        {
            using var frame = window.CaptureRenderedFrame() ?? throw new InvalidOperationException("No frame");
            Flush();
            using var actual = window.CaptureRenderedFrame() ?? throw new InvalidOperationException("No settled frame");
            actual.Save(Path.Combine(output, $"{(i == 1 ? "goals" : "events")}-{width}.png"));
        }
    }
}
Check(!library.HasPolishUnsavedChanges, "Browsing deck through races does not create a skill draft");
Click(Tab("Deck"));
Click(Prefix + "DeckEvents");
OnPage(3, "Deck event shortcut");
var conserve = Find<CheckBox>("EventConserveEnergy");
conserve.IsChecked = conserve.IsChecked != true;
Flush();
void CheckBadges(params int[] expected)
{
    var actual = Enumerable.Range(0,tabs.Length).Select(library.PolishChangesInSection).ToArray();
    Check(actual.SequenceEqual(expected), $"Unsaved counts {string.Join("/",actual)} (expected {string.Join("/",expected)})");
    for (int i = 0; i < tabs.Length; i++)
    {
        var button = Find<Button>(Tab(tabs[i]));
        var badge = ((Panel)button.Content!).Children.OfType<Border>().Single();
        var text = ((TextBlock)badge.Child!).Text;
        if (badge.IsVisible != (actual[i] > 0) || badge.IsVisible && text != $"{actual[i]}" && text != $"{actual[i]} 处修改")
            throw new InvalidOperationException("Wrong badge " + tabs[i] + ": " + text);
    }
}
CheckBadges(0,0,0,1,0,0);

// Named hint choices must never become Pt purchase lists.
JObject? Binding() => (JObject?)typeof(UmaWorkflowLibraryView)
    .GetMethod("ReadEventSkillHints",Private|BindingFlags.Public)!.Invoke(library,null);
JObject Projected()
{
    var launch=typeof(SharedSkillLibraryStore).Assembly.GetType("MFAAvalonia.Helper.SharedSkillUse",true)!
        .GetMethod("RefreshForStart",BindingFlags.Static|BindingFlags.NonPublic)!;
    return (JObject)((JObject)launch.Invoke(null,[library.ReadSelectedDocument()])!).SelectToken("policies.default.career_options")!;
}
var mode = Find<ComboBox>("EventSkillHintMode");
Check(mode.SelectedIndex==0 && !Find<Control>("EventTargetSkills").IsEffectivelyVisible, "empty build uses automatic hints");
mode.SelectedIndex=1;
Flush();
var hintPicker=Find<ComboBox>("SharedSkills_events_List");
Check(hintPicker.IsEffectivelyVisible, "show event hint selector without opening the skill page");
hintPicker.SelectedIndex=1;
Flush();
Click("SharedSkills_events_Through2");
Check((string?)Binding()?["mode"]=="list" && (int?)Binding()?["list"]?["through"]==2 &&
    (string?)Binding()?["list"]?["avoid"]?[0]=="cn:耳边风", "event-only list snapshot has effective cutoff and bans");
CheckBadges(0,0,0,2,0,0);
Check(library.ReadPrimaryEventPreferences()?["target_skills"]?.Any()!=true,
    "following a list does not overwrite manual targets");
var active = Projected();
Check(active.SelectToken("event_preferences.target_skills")!.Values<string>().SequenceEqual(["cn:弧线大师","cn:速度之星"]) &&
    active.SelectToken("event_preferences.ignored_skills")!.Values<string>().SequenceEqual(["cn:耳边风"]) &&
    !active.SelectTokens("shared_skill_lists.*.tiers[*].skills[*]").Any(),
    "only selected hint tiers and ignored IDs reach event scoring, no skill purchases");
var launchWithDefaults=typeof(SharedSkillLibraryStore).Assembly.GetType("MFAAvalonia.Helper.SharedSkillUse",true)!
    .GetMethod("RefreshForStartWithDefaults",BindingFlags.Static|BindingFlags.NonPublic)!;
var shared=JObject.Parse("""{"manual_choices":{"keep-me":2},"target_skills":["直线能手"],"ignored_skills":["跟前诀窍○"]}""");
var fromShared=(JObject)library.ReadSelectedDocument().DeepClone();
((JObject)fromShared.SelectToken("policies.default.career_options")!).Remove("event_preferences");
var started=(JObject)launchWithDefaults.Invoke(null,[fromShared,shared])!;
Check((int?)started.SelectToken("policies.default.career_options.event_preferences.manual_choices.keep-me")==2 &&
    JToken.DeepEquals(started.SelectToken("policies.default.career_options.event_preferences.target_skills"),
                      active.SelectToken("event_preferences.target_skills")) &&
    (string?)shared.SelectToken("target_skills[0]")=="直线能手", "list-only launch retains manual rules and leaves shared defaults unchanged");
if(args.Contains("--render"))
{
    window.Width=1320;
    Flush();
    Find<ScrollViewer>("EventChoicesScroll").ScrollToEnd();
    Flush();
    using var first = window.CaptureRenderedFrame();
    Flush();
    using var actual = window.CaptureRenderedFrame()!;
    actual.Save(Path.Combine(output,"event-list.png"));
}
mode.SelectedIndex=2;
Flush();
var targets = Find<EventSkillPicker>("EventTargetSkills");
var ignored = Find<EventSkillPicker>("EventIgnoredSkills");
Check(targets.IsEffectivelyVisible && ignored.IsEffectivelyVisible, "custom event goals and ignore list shown");
Check(targets.AppendValue("弯道恢复○", raiseChanged:true) && ignored.AppendValue("直线能手",raiseChanged:true),
    "add custom hint and ignored hint");
Flush();
mode.SelectedIndex=0;
Flush();
Check((string?)Binding()?["mode"]=="auto" && !targets.IsEffectivelyVisible && !hintPicker.IsEffectivelyVisible,
    "automatic mode hides both sources");
Check(!Projected().SelectToken("event_preferences.target_skills")!.Any() &&
    !Projected().SelectToken("event_preferences.ignored_skills")!.Any(), "auto clears runtime targets only");
mode.SelectedIndex=1;
Flush();
Check((int?)Binding()?["list"]?["through"]==2, "reselect list without losing cutoff");
mode.SelectedIndex=2;
Flush();
Check(targets.Count==1 && ignored.Count==1 && (string?)targets.Values[0]=="弯道恢复○" &&
    (string?)ignored.Values[0]=="直线能手" && library.ReadPrimaryEventPreferences()?["conserve_energy"]?.Value<bool>()==conserve.IsChecked,
    "custom hint lists and other event settings survive mode changes");
Check((string?)Projected().SelectToken("event_preferences.target_skills[0]")=="弯道恢复○" &&
    (string?)Projected().SelectToken("event_preferences.ignored_skills[0]")=="直线能手",
    "custom mode uses the original manual values");
CheckBadges(0,0,0,4,0,0);
if(args.Contains("--render"))
{
    window.Height=1230;
    Flush();
    Find<ScrollViewer>("EventChoicesScroll").ScrollToEnd();
    Flush();
    using var first = window.CaptureRenderedFrame();
    Flush();
    using var actual = window.CaptureRenderedFrame()!;
    actual.Save(Path.Combine(output,"event-custom.png"));
    window.Height=900;
    Flush();
}

// Use the same library request handlers as the legacy workflow editor shortcuts.
void OpenFromWorkflow(string handler, int index)
{
    typeof(UmaWorkflowLibraryView).GetMethod(handler, Private)!.Invoke(library, null);
    Flush();
    OnPage(index, handler);
}
OpenFromWorkflow("RequestSkillLearning", 4);
CheckBadges(0,0,0,4,0,0);
OpenFromWorkflow("RequestRaceSchedule", 5);
var style = Find<ComboBox>(Prefix + "RunningStyleCombo");
style.SelectedIndex = style.SelectedIndex == 1 ? 2 : 1;
Flush();
CheckBadges(0,0,0,4,0,1);
CheckBar(1250);
CheckBar(710);
Click(Tab("Strategy"));
Click("PacerOpenAdvancedWeights");
Check(Find<Grid>("PacerStrategyHub").IsEffectivelyVisible, "Goals to advanced weights");
Click("Nav_育成配置");
Click(Tab("Events"));
Check(ReferenceEquals(Find<CheckBox>("EventConserveEnergy"), conserve), "Return to same editor");
Click("Nav_策略与权重");
Check(Find<Grid>("PacerStrategyHub").IsEffectivelyVisible, "Advanced tools sidebar remains linked");
Click("Nav_育成配置");
CheckBadges(0,0,0,4,0,1);
preferences.ReloadFromBoundProfile();
Flush();
Check(targets.Count==1 && ignored.Count==1 && mode.SelectedIndex==2 && library.PolishChangesInSection(4)==0,
    "return to the current profile keeps custom hint lists on Events");
library.DiscardPolishChanges();
Flush();
CheckBadges(0,0,0,0,0,0);
Click(Tab("Events"));
Check(Find<ComboBox>("EventSkillHintMode").SelectedIndex==0 && Find<EventSkillPicker>("EventTargetSkills").Count==0,
    "discard resets event hint mode and manual draft");
var portablePath=Path.Combine(root,"portable_config.json");
var fallback = JObject.Parse("""{"target_skills":["cn:速度之星"],"ignored_skills":["cn:耳边风"],"manual_choices":{"event-example":1}}""");
File.WriteAllText(portablePath, new JObject{["event_preferences"]=fallback.DeepClone()}.ToString());
preferences.PersistPortableFallback(JObject.Parse("""{"target_skills":["cn:弧线大师"],"ignored_skills":[],"conserve_energy":true}"""));
var portable=(JObject)JObject.Parse(File.ReadAllText(portablePath))["event_preferences"]!;
Check(JToken.DeepEquals(portable["target_skills"],fallback["target_skills"]) &&
      JToken.DeepEquals(portable["ignored_skills"],fallback["ignored_skills"]) &&
      JToken.DeepEquals(portable["manual_choices"],fallback["manual_choices"]) && (bool?)portable["conserve_energy"]==true,
      "profile saves do not replace shared hint defaults");
window.Close();

sealed class OfflineBridge : IUmaPacerBridge
{
    public Task<JObject> Request(JObject request)
    {
        return Task.FromResult((string?)request["action"]=="save_workflow_library_v2"
        ? new JObject { ["library"]=request["library"]!.DeepClone() } : new JObject { ["available"] = false });
    }
}
