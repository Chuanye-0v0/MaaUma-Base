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
Application.Current.Styles.Add(new SukiUI.SukiTheme{ThemeColor=SukiUI.Enums.SukiColor.Blue});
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
if (args.Contains("--first-run"))
{
    // Use the embedded shell path, where the ordinary connection toolbar is hidden.
    var shell=new MaaUmaPacerPage(Path.Combine(root,"pacer"), bridge,
        _=>Task.FromResult(new JObject()), ()=>false, ()=>throw new InvalidOperationException("offline"));
    var firstWindow=new Window {Content=shell,Width=1240,Height=850};
    T ByName<T>(string id) where T:Control =>
        shell.GetLogicalDescendants().OfType<T>().First(c=>c.Name==id);
    void TickFirst(){
        Dispatcher.UIThread.RunJobs();
        firstWindow.UpdateLayout();
        Dispatcher.UIThread.RunJobs();
    }
    void SaveFirst(string name){
        if(!args.Contains("--render"))return;
        using var beforeFrame=firstWindow.CaptureRenderedFrame();
        TickFirst();
        using var actualFrame=firstWindow.CaptureRenderedFrame()!;
        actualFrame.Save(Path.Combine(output,name+".png"));
    }
    void Go(string id){
        ByName<Button>(id).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        TickFirst();
    }
    var expander=ByName<Expander>("PacerConnection");
    Check(expander.IsVisible && expander.IsExpanded,"Expand embedded connection setup for new users");
    var updateLink=typeof(UmaPacerView).GetMethod("SetConnectionHelp",BindingFlags.Instance|BindingFlags.NonPublic)!;
    void Need(bool needed)=>updateLink.Invoke(shell.RuntimeView,new object[]{needed});
    expander.IsExpanded=false;Need(true);
    Check(!expander.IsExpanded,"Manual collapse survives refresh");
    Need(false);
    Check(!expander.IsVisible,"Hide setup for a valid connection");
    Need(true);
    Check(expander.IsExpanded && expander.IsVisible,"Reopen after a subsequent connection failure");
    Go("PacerGettingStartedTopBtn");
    firstWindow.Show();TickFirst();
    Check(ByName<Button>("MaaUmaPacerConnectionSettings").IsEffectivelyVisible,"Open the shared connection settings from the expanded card");
    Check(ByName<Button>("PacerGuideNavSkills").IsEffectivelyVisible,"Guide opens skill setup");
    string guideText=string.Join(" ",ByName<Control>("PacerGettingStarted").GetLogicalDescendants().OfType<TextBlock>().Select(t=>t.Text));
    Check(guideText.Contains("核对并启动 UAF") && guideText.Contains("导入并选用") && guideText.Contains("完成后自动收菜"),"Current UAF, skill import and daily instructions");
    Check(!guideText.Contains("回到凯旋门育成主界面") && !guideText.Contains("导出当前配置"),"No retired instructions");
    SaveFirst("first-connection");
    Need(false);TickFirst();
    Check(ByName<Button>("PacerGuideNavConnection").IsEffectivelyVisible, "Guide offers connection settings even with the setup card hidden");
    SaveFirst("first-guide");
    firstWindow.Width=955;firstWindow.Height=735;TickFirst();
    SaveFirst("first-guide-narrow");
    Go("PacerGuideNavSkills");
    Check(ByName<Button>("PacerConfigTabSkills").IsEffectivelyVisible,"Skill guide jumps directly to configuration");
    firstWindow.Close();
    return;
}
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
        void Mid(int turn,string id,int cost){
            var mid=Path.Combine(folder,"m",$"t{turn:D2}","worker");
            var path=Path.Combine(mid,"support_preference");
            Directory.CreateDirectory(path);
            var receipt=new {ok=true,stage="complete",reason="prerace_skills_learned",turn_index=turn,
                before=new {current_skill_points=350},remaining_skill_points=350-cost,
                selected_action_ids=new[]{id},selected_skills=new[]{new{skill_id=id,display_cost=cost}}};
            File.WriteAllText(Path.Combine(mid,"worker_report.json"),JObject.FromObject(receipt).ToString());
            var packet=new {schema_version="uma.skill_inventory_packet.v1",current_skill_points=350,
                allowed_action_ids=new[]{id},candidates=new[]{new{skill_id=id,display_cost=cost}}};
            File.WriteAllText(Path.Combine(path,"skill_inventory.packet.json"),JObject.FromObject(packet).ToString());
        }
        Mid(30,"cn:领跑直线○",91);
        Mid(54,"cn:领跑直线◎",98);
        var learn=Path.Combine(folder,"learn","skills","batch_001");
        Directory.CreateDirectory(learn);
        File.WriteAllText(Path.Combine(learn,"worker_report.json"),
             """{"ok":true,"stage":"complete","reason":"race_skill_learning_verified","before":{"current_skill_points":130},"remaining_skill_points":10,"selected_action_ids":["cn:弯道恢复○"],"selected_skills":[{"skill_id":"cn:弯道恢复○","display_cost":120}]}""");
        void Scan(string dir,int pt,string json){
            var path=Path.Combine(dir,"transaction","race_preference");
            Directory.CreateDirectory(path);
            var packet=new JObject {["schema_version"]="uma.skill_inventory_packet.v1",["current_skill_points"]=pt,
                ["allowed_action_ids"]=new JArray("cn-db:202801","cn-db:202802","cn:弯道恢复○"),
                ["candidates"]=JArray.Parse(json)};
            File.WriteAllText(Path.Combine(path,"skill_inventory.packet.json"),packet.ToString());
        }
        Scan(learn,130,"""
        [{"skill_id":"cn-db:202801","display_cost":304,"observed_discount_percent":10,"observed_hint_level":1},
         {"skill_id":"cn-db:202801","display_cost":304,"observed_discount_percent":10,"observed_hint_level":1},
         {"skill_id":"cn:弯道恢复○","display_cost":120},
         {"skill_id":"cn:样例待核","risk_flags":["partial"]}]
        """);
        var follow=Path.Combine(folder,"learn","skills","batch_002");
        Directory.CreateDirectory(follow);
        File.WriteAllText(Path.Combine(follow,"worker_report.json"),
            """{"ok":true,"stage":"complete","reason":"no_purchase_return_verified","before":{"current_skill_points":10},"remaining_skill_points":10}""");
        Scan(follow,10,"""[{"skill_id":"cn-db:202801","display_cost":144,"observed_discount_percent":10}]""");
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
    Select("ReviewTabAvailable");
    Pump(()=>Part<TextBox>("ReviewAvailableSearch")!=null,"Available skill scans loaded");
    string[] Observed()=>Part<ScrollViewer>("ReviewAvailableRows")!.GetLogicalDescendants()
        .OfType<TextBlock>().Select(t=>t.Text??"").ToArray();
    var names=Observed();
    Check(Part<Button>("ReviewTabAvailable")!.Content!.ToString()!.Contains("5")
        &&names.Count(n=>n=="抢占先机")==2&&names.Contains("304 Pt")&&names.Contains("144 Pt")
        &&names.Count(n=>n=="-10%")==2,"Preserve prices across scans, resolve missing names and merge duplicate rows");
    Check(names.Count(n=>n=="本批已学")==3&&names.Contains("待核"),"Only verified receipts count as learned");
    Shot("available");
    var search=Part<TextBox>("ReviewAvailableSearch")!;
    var filter=Part<ComboBox>("ReviewAvailableFilter")!;
    Check(names.Any(n=>n.Trim()=="经典年 4 月上")&&names.Any(n=>n.Trim()=="资深年 4 月上")&&names.Contains("合计 189 Pt"),
        "UAF dates and separate upgrade receipts");
    search.Text="领跑直线◎";
    Pump(()=>Observed().Contains("91 Pt")&&Observed().Contains("98 Pt")&&!Observed().Contains("304 Pt"),
        "Linked circle skills");
    search.Text="初期能手";
    Pump(()=>Observed().Contains("304 Pt")&&!Observed().Contains("领跑直线◎")&&!Observed().Contains("初期能手"),
        "Linked gold lookup does not invent unscanned white skill");
    search.Text="抢占";
    Pump(()=>!Observed().Contains("弯道恢复○")&&Observed().Contains("抢占先机"),"Available skill search");
    search.Text="抢占 弯道";
    Pump(()=>Observed().Contains("抢占先机")&&Observed().Contains("弯道恢复○")&&!Observed().Contains("样例待核"),
        "Space separated skill comparison");
    search.Text="抢占";
    filter.SelectedIndex=2;
    Pump(()=>Observed().Contains("没有匹配的技能"),"Empty search result");
    search.Text="";
    Pump(()=>Observed().Contains("弯道恢复○")&&!Observed().Contains("抢占先机"),"Purchase filter");
    filter.SelectedIndex=1;
    Pump(()=>!Observed().Contains("弯道恢复○")&&Observed().Contains("抢占先机"),"Gold filter from catalog");
    filter.SelectedIndex=0;
    Select("ReviewTabSkills");
    Check(!view.GetLogicalDescendants().OfType<TextBlock>().Any(x=>x.Text=="抢占先机"),"Learning view never imports unbought scans");
    Select("ReviewTabAvailable");
    Check(Part<TextBox>("ReviewAvailableSearch")==search,"Reuse current record when changing tabs");
    historyList.SelectedItem=historyList.Items.Cast<object>().First(item=>item.GetType().GetProperty("Index")?.GetValue(item) is 2);
    Pump(()=>view.GetLogicalDescendants().OfType<TextBlock>().Any(t=>t.Text=="暂无可学技能记录"),"Sibling has no scan history");
    Check(Part<TextBox>("ReviewAvailableSearch")==null,"Clear previous round when selecting a sibling");
    historyList.SelectedItem=historyList.Items.Cast<object>().First(item=>item.GetType().GetProperty("Index")?.GetValue(item) is 1);
    Pump(()=>Part<TextBox>("ReviewAvailableSearch")!=null,"Reload available skills in original record");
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
    Check(!report.Contains("暂停原因"),"No pause reason for a completed career");
    Check(!report.Contains("抢占先机")&&!report.Contains("样例待核")&&report.Contains("放弃")&&report.Contains("弯道恢复○")&&report.Contains("73.6 分")&&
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
    {
        var trace=Path.Combine(historyRoot,"runs","uaf-cn","65535-20261228-135554-136","round-0002","trace.jsonl");
        const string pause="""{"kind":"pause","at":"2026-12-28 15:06:04","message":"已取消重赛，等待返回结果页","frame":"private.jpg"}""";
        const string earlier="""{"kind":"pause","at":"2026-12-28 15:02:13","message":"已按要求暂停"}""";
        File.WriteAllLines(trace,[earlier,"""{"kind":"run"}""",pause]);
        Select("PrepareFeedback");
        var paused=Part<TextBlock>("FeedbackOutcome")!.Text!;
        Check(paused.StartsWith("暂停原因 · 已取消重赛，等待返回结果页")&&!paused.Contains("已按要求暂停")
            &&!paused.Contains("private.jpg"),"Only the selected round's final pause message appears in the preview");
        File.AppendAllText(trace,"{\"kind\":\"run\"}\n");
        Part<CheckBox>("ConfirmFeedback")!.IsChecked=true;
        Select("SubmitFeedback");
        Check(deliveries.Count==3&&(string?)deliveries[^1]["actual"]==paused,"Submit exactly the consented pause preview");
        Select("CancelFeedback");
        foreach(var tail in new[]{ "{\"kind\":\"run\"}\n",pause,
            pause.Replace("已取消重赛，等待返回结果页","账号 12345678 Alice /home/secret")+"\n" }){
            File.WriteAllText(trace,earlier+"\n"+tail);
            Select("PrepareFeedback");
            var safe=Part<TextBlock>("FeedbackOutcome")!.Text!;
            Check(!safe.Contains("已按要求暂停")&&!safe.Contains("等待返回结果页")&&!safe.Contains("Alice")
                &&!safe.Contains("secret")&&!safe.Contains("12345678"),"No stale, partial or sensitive pause text");
            Select("CancelFeedback");
        }
    }
    historyList.SelectedItem=historyList.Items.Cast<object>().First(item=>item.GetType().GetProperty("Index")?.GetValue(item) is 1);
    Pump(()=>Part<Button>("ReviewTabFactors")?.Content?.ToString()?.Contains("2")==true,"Back to selected career");
    Select("ReviewTabTools");Shot("tools");
    {
        Select("ExportReview");
        Pump(()=>Part<TextBox>("ReviewOutput")?.IsVisible==true,"Local export ready");
        var exported=File.ReadAllText(Part<TextBox>("ReviewOutput")!.Text!);
        Check(!exported.Contains("样例待核")&&new[]{"回家","弯道恢复○","73.6 分","放弃"}.All(exported.Contains),"Export spans the selected run");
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
if(args.Contains("--uaf-race-styles") || args.Contains("--uaf-events") || args.Contains("--transfer-budget"))
{
    if(sourceArg>=0)throw new InvalidOperationException("Use the synthetic calendar fixture alone");
    var assets=Path.Combine(root,"pacer","backend","core","auto_trainer","assets");
    Directory.CreateDirectory(assets);
    var asm=typeof(UmaCustomRaceCalendarEditor).Assembly;
    using(var catalog=asm.GetManifestResourceStream("cn_larc_custom_races_v1.json")!)
    using(var file=File.Create(Path.Combine(assets,"cn_larc_custom_races_v1.json")))catalog.CopyTo(file);
    File.WriteAllText(Path.Combine(uafData,"roster.json"),"""
    {"schema":1,"entries":[{"card_id":"100601","character_id":1006,"name":"测试角色","outfit":"初始装"},
      {"card_id":"100602","character_id":1006,"name":"测试角色","outfit":"测试服"},
      {"card_id":"102002","character_id":1020,"name":"青云天空","outfit":"星夜猫咪舞会"}]}
    """);
    File.WriteAllText(Path.Combine(uafData,"supports.json"),"""
    {"schema":1,"entries":[{"card_id":30001,"name":"测试支援","type":"speed","rarity":"SSR"}]}
    """);
    File.WriteAllText(Path.Combine(uafData,"goals.json"),"""
    {"schema":1,"entries":[{"card_id":"100601","goals":[
      {"turn":11,"type":"debut"},{"turn":20,"type":"condition","name":"粉丝目标"},
      {"turn":53,"type":"race","name":"大阪杯","grade":"G1","race_id":1003},
      {"turn":53,"type":"branch","name":"与固定目标同日的分支"},
      {"turn":56,"type":"branch","name":"与所选加赛同日的分支"},
      {"turn":59,"type":"race","name":"宝冢纪念","grade":"G1","race_id":1012,"description":"宝冢纪念中取得第 1 名"},
      {"turn":71,"type":"race","name":"中山大奖赛","grade":"G1","race_id":1023},
      {"turn":73,"type":"final","name":"URA预选赛"}]},
      {"card_id":"100602","goals":[{"turn":59,"type":"race","name":"同日目标","grade":"G1","race_id":1012}]}]}
    """);
    const string extra="race.1008.senior.05.first", path="policies.default.career_options";
    var raceBuild=UmaWorkflowLibraryModel.CreateBlankBuild("跑法测试",null);
    raceBuild["scenario_id"]="uaf";raceBuild["purpose_id"]="parent_career";
    raceBuild["recipe"]!["setup"]!["character_id"]="100601";
    raceBuild["recipe"]!["custom_races"]=new JArray(extra);
    var doc=UmaWorkflowLibraryModel.CompileV2(raceBuild,"parent_career");
    var opts=(JObject)doc.SelectToken(path)!;
    var make=asm.GetType("MFAAvalonia.Helper.UafRunOptions",true)!
        .GetMethod("BuildRequest",BindingFlags.Static|BindingFlags.NonPublic)!;
    JObject Request(JObject d)=>(JObject)make.Invoke(null,[d,"127.0.0.1:65535",true,"离线",root])!;
    var oldRequest=Request(doc);
    if(args.Contains("--transfer-budget"))
    {
        const string purpose="parent_career";
        const BindingFlags flags=BindingFlags.Static|BindingFlags.NonPublic;
        var setType=typeof(UmaWorkflowLibraryModel).GetMethod("SetPlanType",flags)!;
        var refresh=asm.GetType("MFAAvalonia.Helper.SharedSkillUse",true)!.GetMethod("RefreshForStart",flags)!;
        JObject FreezeRequest(JObject draft)=>Request((JObject)refresh.Invoke(null,[draft])!);
        JObject Imported(JObject template)
        {
            var created=UmaWorkflowLibraryModel.CreateBuildFromTemplate(template,"本机副本",null);
            setType.Invoke(null,[created,"uaf",purpose,true,false]);
            // Emulate a new editor opening the persisted JSON.
            return UmaWorkflowLibraryModel.CompileV2(JObject.Parse(created.ToString()),purpose);
        }
        var refill=JObject.Parse("""{"tp_items_enabled":true,"carrots_enabled":true,"max_tp_items":3,"max_carrots":9}""");
        var profile=JObject.Parse("""{"id":"foreign","name":"外部方案","star_weights":[1,2,3],"weights":[{"key":"blue:速度","min_stars":1,"weight":10}]}""");
        var local=(JObject)profile.DeepClone();
        local["id"]="local";local["name"]="本机默认";
        var store=JObject.Parse("""{"version":1,"selection":{"factor_profile_id":"local","rerolls":3,"tp_budget":30,"jewel_budget":20,"reroll_sources":{"free":true,"tp":true,"jewel":true}}}""");
        store["factors"]=new JArray(local);
        var factorFile=Path.Combine(runs,"harvest-presets.json");
        File.WriteAllText(factorFile,store.ToString());
        var originalStore=File.ReadAllText(factorFile);
        opts["tp_refill"]=refill.DeepClone();
        opts["factor_plan"]=new JObject {["factor_profile"]=profile.DeepClone(),["rerolls"]=3,["tp_budget"]=30,
            ["jewel_budget"]=50,["reroll_sources"]=store.SelectToken("selection.reroll_sources")!.DeepClone()};
        doc["career_batch"]=new JObject {["max_careers"]=4};
        UmaWorkflowLibraryModel.CaptureV2(raceBuild,purpose,doc);
        var originalJSON=raceBuild.ToString();
        var envelope=PacerConfigTransfer.CreateExportEnvelope(raceBuild);
        bool NoRefill(JToken? value)=>value?["tp_items_enabled"]?.Value<bool>()==false && value?["carrots_enabled"]?.Value<bool>()==false &&
            (int?)value?["max_tp_items"]==0 && (int?)value?["max_carrots"]==0;
        Check(NoRefill(envelope.SelectToken("build.recipe.extra_options.tp_refill")) &&
            (int?)envelope.SelectToken("build.mode_settings.parent_career.factor_plan.rerolls")==0 &&
            JToken.DeepEquals(envelope.SelectToken("build.mode_settings.parent_career.factor_plan.factor_profile"),profile),
            "Export clears opening and reroll permissions while retaining rules");
        Check(originalJSON==raceBuild.ToString() && JToken.DeepEquals(CareerRefill(raceBuild),refill),
            "Export never edits original settings");
        JToken? CareerRefill(JObject buildValue)=>UmaWorkflowLibraryModel.CompileV2(buildValue,purpose).SelectToken(path+".tp_refill");
        var oldEnvelope=(JObject)envelope.DeepClone();oldEnvelope["build"]=raceBuild.DeepClone();
        var legacy=(JObject)raceBuild.DeepClone();
        legacy["recipe"]!["factor_plan"]=opts["factor_plan"]!.DeepClone();
        legacy.Remove("mode_settings");legacy.Remove("purpose_id");
        var batch=new JObject { ["builds"]=new JArray(raceBuild.DeepClone(),legacy.DeepClone()) };
        var zipPath=Path.Combine(root,"legacy.zip");
        using(var zip=System.IO.Compression.ZipFile.Open(zipPath,System.IO.Compression.ZipArchiveMode.Create))
        using(var writer=new StreamWriter(zip.CreateEntry("builds/legacy.json").Open()))writer.Write(batch.ToString());
        var rawBuilds=PacerConfigTransfer.ImportZip(zipPath,root).ImportedBuilds;
        Check(rawBuilds.Count==2,"Read older JSON collections inside ZIP");
        foreach(var (kind,template) in new (string,JObject)[]{
            ("new",PacerConfigTransfer.ExtractBuildsFromJson(envelope.ToString())[0]),
            ("old",PacerConfigTransfer.ExtractBuildsFromJson(oldEnvelope.ToString())[0]),
            ("bare",PacerConfigTransfer.ExtractBuildsFromJson(originalJSON)[0]),
            ("ZIP",rawBuilds[0]),("legacy",rawBuilds[1])})
        {
            var imported=Imported(template);
            var prepared=FreezeRequest(imported);
            Check(NoRefill(prepared["tp_refill"]) && prepared["factor_plan"]==null &&
                (int?)prepared.SelectToken("career_batch.max_careers")==1 &&
                (bool?)imported.SelectToken(path+".factor_plan_disabled")==true &&
                (string?)imported.SelectToken(path+".factor_plan.factor_profile.id")=="foreign",
                kind+" import never inherits opening budgets or recipient daily rerolls");
        }
        var implicitParent=(JObject)raceBuild.DeepClone();
        ((JObject)implicitParent.SelectToken("mode_settings.parent_career")!).Remove("factor_plan");
        Check(FreezeRequest(Imported(PacerConfigTransfer.ExtractBuildsFromJson(implicitParent.ToString())[0]))["factor_plan"]==null,
            "Imported implicit parent does not spend shared budgets");
        Check((int?)FreezeRequest(UmaWorkflowLibraryModel.CompileV2(implicitParent,purpose)).SelectToken("factor_plan.jewel_budget")==20 &&
              originalStore==File.ReadAllText(factorFile),"Existing local shared defaults stay unchanged");
        var changed=Imported(rawBuilds[0]);
        var edit=new UmaWorkflowRunConfigurationEditor(changed, value=>changed=value,section:"cycle");
        T BySuffix<T>(string suffix) where T:Control=>edit.GetLogicalDescendants().OfType<T>().Single(x=>x.Name?.EndsWith(suffix,StringComparison.Ordinal)==true);
        BySuffix<CheckBox>("tp_items_enabled").IsChecked=true;
        BySuffix<NumericUpDown>("max_tp_items").Value=2;
        edit=new UmaWorkflowRunConfigurationEditor(changed, value=>changed=value,section:"mid_skills");
        BySuffix<ComboBox>("FactorProfile").SelectedIndex=1;
        BySuffix<Avalonia.Controls.Primitives.ToggleButton>("FactorTp").IsChecked=true;
        var saved=(JObject)rawBuilds[0].DeepClone();
        UmaWorkflowLibraryModel.CaptureV2(saved,purpose,changed);
        var allowed=FreezeRequest(UmaWorkflowLibraryModel.CompileV2(JObject.Parse(saved.ToString()),purpose));
        Check((bool?)allowed.SelectToken("tp_refill.tp_items_enabled")==true &&
              (int?)allowed.SelectToken("tp_refill.max_tp_items")==2 && (int?)allowed.SelectToken("tp_refill.max_carrots")==0 &&
              (string?)allowed.SelectToken("factor_plan.factor_profile.id")=="local" &&
              (int?)allowed.SelectToken("factor_plan.tp_budget")==30 && (int?)allowed.SelectToken("factor_plan.jewel_budget")==0,
              "Explicit local reauthorization survives save, reopen and launch");
        var finish=BySuffix<ComboBox>("_terminal_skills");
        finish.SelectedIndex=2;
        Check((bool?)changed.SelectToken(path+".terminal_skills")==false,"manual finish suspends the reroll plan");
        finish.SelectedIndex=0;
        Check(BySuffix<Avalonia.Controls.Primitives.ToggleButton>("FactorTp").IsChecked!=true &&
              (int?)changed.SelectToken(path+".factor_plan.tp_budget")==0,"switching back does not revive spending");
        BySuffix<Avalonia.Controls.Primitives.ToggleButton>("MidSkillEnabled").IsChecked=true;
        BySuffix<CheckBox>("MidSkillFullDiscountEnabled").IsChecked=true;
        BySuffix<CheckBox>("MidSkillSupportUniqueEnabled").IsChecked=true;
        Check(edit.TryCommitPending(),"conditional learning can be saved without adding a date");
        UmaWorkflowLibraryModel.CaptureV2(saved,purpose,changed);
        var savedTriggerPlan=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(saved.ToString()),purpose);
        var triggers=FreezeRequest(savedTriggerPlan)["mid_skill_learning"] as JObject;
        Check((bool?)triggers?["enabled"]==true && (bool?)triggers?["full_discount_trigger"]?["enabled"]==true &&
              (int?)triggers?["full_discount_trigger"]?["min_discount"]==40 &&
              (bool?)triggers?["support_unique_trigger"]?["enabled"]==true,"event flags survive save, reopen and launch");
        return;
    }
    if(args.Contains("--uaf-events"))
    {
        var refreshEvents=asm.GetType("MFAAvalonia.Helper.SharedSkillUse",true)!
            .GetMethod("RefreshForStartWithDefaults",BindingFlags.Static|BindingFlags.NonPublic)!;
        JObject LaunchEvents() => Request((JObject)refreshEvents.Invoke(null,[doc,
            JObject.Parse("""{"conserve_energy":false,"manual_choices":{"17":4},"target_skills":["cn:旧数据"]}""")])!);
        const string field="event_skill_preferences";
        Check(oldRequest[field]==null && LaunchEvents()[field]==null,"Unconfigured UAF leaves the request unchanged");
        Check(oldRequest["personal_event_choices"]==null && oldRequest["unsupported_event_choice_count"]==null,
            "Unconfigured UAF adds no manual choice fields");
        const string skyKey="umaassistant:5233e628df42a299";
        var skyDocument=(JObject)doc.DeepClone();
        var skyOptions=(JObject)skyDocument.SelectToken(path)!;
        skyOptions["setup"]!["character_id"]="102002";
        var manual=new JObject {
            [skyKey]=2,["support:30178:story:830178002"]=1,["830178002"]=1,["43"]=3
        };
        skyOptions["event_preferences"]=new JObject { ["manual_choices"]=manual };
        var beforeProjection=skyDocument.DeepClone();
        var skyRequest=Request(skyDocument);
        Check((string?)skyRequest["character_id"]=="102002" &&
            (int?)skyRequest["personal_event_choices"]?[skyKey]==2 &&
            skyRequest["personal_event_choices"]!.Count()==1 && skyRequest["event_choices"]!["501020715"]==null,
            "Preserve Sky source key without guessing a story ID");
        Check((int?)skyRequest["event_choices"]?["830178002"]==1 && (int?)skyRequest["event_choices"]?["43"]==3 &&
            skyRequest["event_choices"]!.Count()==2 && skyRequest["unsupported_event_choice_count"]==null &&
            JToken.DeepEquals(beforeProjection,skyDocument),"Merge equal story aliases without mutating preferences");
        manual["umaassistant:0000000000000001"]=5;
        manual["umaassistant:5233E628DF42A299"]=2;
        manual[skyKey+"0"]=3;
        manual["umaassistant:abababababababab"]=0;
        manual["reviewed:jp.single_mode_story:830178002"]=2;
        manual["reviewed:cn.observed:aaaaaaaaaaaa"]=1;
        manual["unbound:key:story:45"]=1;
        var mixedRequest=Request(skyDocument);
        Check((int?)mixedRequest["unsupported_event_choice_count"]==6 &&
            mixedRequest["personal_event_choices"]!.Count()==2 && mixedRequest["event_choices"]!.Count()==2 &&
            mixedRequest["event_choices"]!["45"]==null && skyRequest["personal_event_choices"]!.Count()==1,
            "Report unsupported choices without rewriting old rules or treating unknown suffixes as story IDs");
        manual["830178002"]=2;
        var conflictDetected=false;
        try { Request(skyDocument); }
        catch(TargetInvocationException ex) when(ex.InnerException is InvalidDataException issue)
        {
            conflictDetected=issue.Message.Contains("830178002") && issue.Message.Contains("事件偏好");
        }
        Check(conflictDetected,"Reject contradictory choices for the same story before launch");
        var eventDraft=JObject.Parse("""
        {"manual_choices":{"42":2},"conserve_energy":false,"target_skills":["cn-db:210301"],"ignored_skills":["cn:耳边风"],
         "prioritize_target_routes":false,"target_skill_break_chain_from":"classic_10_second","with_priority":["神鹰"],
         "mei_unlock_policy":{"mode":"gamble_when_low"}}
        """);
        opts["event_preferences"]=eventDraft;
        var legacyRequest=LaunchEvents();
        Check((string?)legacyRequest[field]?["mode"]=="custom" && (string?)legacyRequest.SelectToken(field+".target_skills[0]")=="cn-db:210301" &&
            (bool?)legacyRequest[field]?["prioritize_target_routes"]==false && (string?)legacyRequest[field]?["target_skill_break_chain_from"]=="classic_10_second",
            "Legacy UAF custom targets and break-chain rules");
        Check((int?)legacyRequest["event_choices"]?["42"]==2 && (bool?)legacyRequest["conserve_energy"]==false &&
            legacyRequest[field]!.Count()==5 && legacyRequest[field]!["with_priority"]==null && legacyRequest["mei_unlock_policy"]==null,
            "Only shared hints, manual choices and energy reach UAF");
        var storedHints=JObject.Parse("""{"mode":"list","list":{"id":"hint_list","through":2,"tiers":[],"avoid":[]}}""");
        opts["event_skill_hints"]=storedHints;
        var byList=LaunchEvents()[field]!;
        Check((string?)byList["mode"]=="list" &&
            byList["target_skills"]!.Values<string>().SequenceEqual(["cn:弧线大师","cn:速度之星"]) &&
            (string?)byList["ignored_skills"]?[0]=="cn:耳边风","Use latest saved list, cutoff and exclusions");
        storedHints["list"]!["id"]="missing";
        var missingHints=LaunchEvents()[field]!;
        Check((string?)missingHints["mode"]=="list"&&!missingHints["target_skills"]!.Any()&&!missingHints["ignored_skills"]!.Any(),
            "Deleted list remains explicitly empty");
        storedHints["mode"]="auto";
        var autoHints=LaunchEvents()[field]!;
        Check((string?)autoHints["mode"]=="auto" && autoHints.Count()==3 && autoHints["target_skills"]==null &&
            (bool?)autoHints["prioritize_target_routes"]==false,"Automatic hints use terminal policy, not stale custom picks");
        storedHints["mode"]="custom";
        Check(JToken.DeepEquals(LaunchEvents(),legacyRequest),"Switching back to custom preserves draft targets");
        opts.Remove("event_preferences");
        Check((string?)LaunchEvents()[field]?["mode"]=="custom" && !LaunchEvents()[field]!["target_skills"]!.Any(),"Explicit empty custom stays empty");
        storedHints["mode"]="list";
        var standalone=LaunchEvents();
        Check((bool?)standalone["conserve_energy"]==true && standalone["event_choices"]==null,"UAF cannot inherit standalone L'Arc defaults");
        var eventEdit=new EventPreferenceEditor(root,bridge,_=>{},collapseAfterSave:false);
        void Scenario(bool arc)=>typeof(EventPreferenceEditor).GetMethod("SetLarcEventRules",BindingFlags.Instance|BindingFlags.NonPublic)!.Invoke(eventEdit,[arc]);
        var tabsHost=new EventSettingsTabs(eventEdit);
        var eventWindow=new Window {Width=1080, Height=845,Content=tabsHost};
        eventWindow.Show();
        Scenario(false);
        JObject? modifiedPrefs=null;
        JObject? modeDraft=new JObject {["mode"]="auto"};
        eventEdit.BindWorkflowSkillHints(()=>modeDraft,x=>modeDraft=x);
        eventEdit.BindWorkflowProfile(()=>eventDraft,x=>modifiedPrefs=x,()=>"UAF");
        void LayoutEvents(){Dispatcher.UIThread.RunJobs();eventWindow.UpdateLayout();}
        T E<T>(string name) where T:Control=>tabsHost.GetLogicalDescendants().OfType<T>().Single(c=>c.Name==name);
        LayoutEvents();
        void EventTab(int tab){
            E<Button>("EventRouteTab"+tab).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            LayoutEvents();
        }
        Check(E<Control>("EventDeckDensity").IsEffectivelyVisible,"Card routes open first");
        EventTab(2);
        Check(E<Control>("EventExtraPractice").IsEffectivelyVisible && E<Control>("EventMealEnabled").IsEffectivelyVisible &&
            !E<Control>("LarcSpecialEvents").IsEffectivelyVisible && !E<Control>("EventInlineWithCard").IsEffectivelyVisible &&
            !E<Control>("MeiUnlockGamble").IsEffectivelyVisible,"UAF common events only");
        EventTab(3);
        var eventMode=E<ComboBox>("EventSkillHintMode");
        var keepHints=E<CheckBox>("EventPreserveTargets");
        var startBreak=E<ComboBox>("EventTargetBreakChainFrom");
        Check(modifiedPrefs==null && eventMode.IsEffectivelyVisible && keepHints.IsEffectivelyVisible && startBreak.IsEffectivelyVisible,
            "UAF shows only supported controls without writing an old draft");
        Check(!startBreak.IsEnabled && !startBreak.Items.Cast<string>().Any(x=>x.Contains("远征")||x.Contains("首凯")),"UAF break dates are scenario-neutral");
        eventMode.SelectedIndex=1; LayoutEvents();
        Check(E<Control>("EventHintListFields").IsEffectivelyVisible && (string?)modeDraft?["mode"]=="list","Event list mode visible");
        eventMode.SelectedIndex=2; LayoutEvents();
        Check(E<Control>("EventCustomHints").IsEffectivelyVisible && !E<Control>("EventMilePreset").IsEffectivelyVisible &&
            (string?)modeDraft?["mode"]=="custom","Event custom mode visible without L'Arc preset");
        keepHints.IsChecked=true;startBreak.SelectedIndex=1;
        Check((bool?)modifiedPrefs?["prioritize_target_routes"]==true &&
              (string?)modifiedPrefs?["target_skill_break_chain_from"]=="off" &&
              (string?)modifiedPrefs?["target_skills"]?[0]=="cn-db:210301","UAF editor writes target settings and retains UAF skill IDs");
        Scenario(true); LayoutEvents();
        Check(E<Control>("EventMilePreset").IsEffectivelyVisible &&
            startBreak.Items.Cast<string>().Any(x=>x.Contains("首凯")),"L'Arc event controls restored when switching back");
        EventTab(2);
        Check(E<Control>("LarcSpecialEvents").IsEffectivelyVisible && !E<Control>("EventExtraPractice").IsEffectivelyVisible,
            "L'Arc common events restored when switching back");
        eventWindow.Close();
        return;
    }
    var calendar=new UmaCustomRaceCalendarEditor(opts,"career","Run",()=>{},uaf:true);
    var frame=new Window{Width=1190,Height=825,Content=new Border{Padding=new Thickness(12),Child=calendar}};
    void Tick(){for(int i=0;i<3;i++){Dispatcher.UIThread.RunJobs();frame.UpdateLayout();}}
    T Get<T>(string suffix) where T:Control=>calendar.GetLogicalDescendants().OfType<T>().Single(c=>c.Name=="Run"+suffix);
    void SelectDay(string suffix){Get<Button>(suffix).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));Tick();}
    void Pick(string suffix,int index){
        var c=Get<ComboBox>(suffix);
        Check(c.IsEffectivelyVisible&&c.IsEffectivelyEnabled&&c.Bounds.Width>0,"Editable "+suffix);
        c.SelectedIndex=index;Tick();
    }
    frame.Show();Tick();
    SelectDay("CalYearTab3");SelectDay("CalSlot_59");
    Check(Get<ComboBox>("GoalTurnStyleCombo").SelectedIndex==0 && oldRequest["running_style"]==null
        &&oldRequest["race_running_styles"]==null&&JToken.DeepEquals(oldRequest,Request(doc)),"Opening a UAF goal keeps old requests unchanged");
    Pick("RunningStyleCombo",1);
    Pick("GoalTurnStyleCombo",2);
    foreach(var size in new[]{(1190,825),(790,840),(604,1100)}){
        frame.Width=size.Item1;frame.Height=size.Item2;Tick();
        var combo=Get<ComboBox>("GoalTurnStyleCombo");
        var host=Get<StackPanel>("ActiveTurnListPanel");
        var pos=combo.TranslatePoint(default,host)!.Value;
        Check(combo.SelectedIndex==2 && pos.X>=0 && pos.X+combo.Bounds.Width<=host.Bounds.Width+1,
            "Goal picker fits at "+size.Item1);
        if(args.Contains("--render")){
            AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);Tick();
            using var shot=frame.CaptureRenderedFrame()!;
            shot.Save(Path.Combine(output,"race-goal-"+size.Item1+".png"));
        }
    }
    SelectDay("CalSlot_53");
    Check(!Get<ComboBox>("GoalTurnStyleCombo").IsVisible
        &&Get<StackPanel>("ActiveTurnListPanel").GetLogicalDescendants().OfType<TextBlock>().Any(t=>t.Text=="大阪杯"),
        "A branch on the same day keeps the fixed goal card but disallows its override");
    SelectDay("CalSlot_56");Pick("TurnRaceStyle_"+extra.Replace('.','_'),3);
    SelectDay("RightTabSelected");
    Check(Get<ComboBox>("ChipStyle_"+extra.Replace('.','_')).SelectedIndex==3,"Add-on race run style synced across views");
    Pick("ChipStyle_"+extra.Replace('.','_'),5);
    UmaWorkflowLibraryModel.CaptureV2(raceBuild,"parent_career",doc);
    var reopened=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(raceBuild.ToString()),"parent_career");
    var request=Request(reopened);
    Check((string?)request["running_style"]=="leader" && request["race_running_styles"] is JObject {Count:2} map
        && (string?)map["goal.59"]=="front" && (string?)map[extra]=="keep"
        && JToken.DeepEquals(request["races"],oldRequest["races"]),"Goal and explicit keep survive save, reload and request");
    JObject? switched=null;
    var deckView=new UmaWorkflowRunConfigurationEditor(reopened,value=>switched=value,section:"deck");
    deckView.GetLogicalDescendants().OfType<Button>().Single(b=>b.Name?.EndsWith("Outfit100602")==true)
        .RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    var next=Request(switched!);
    Check((string?)next["character_id"]=="100602" && next["race_running_styles"] is JObject {Count:1} retainedStyles
        && (string?)retainedStyles[extra]=="keep" && (string?)next["running_style"]=="leader",
        "Changing trainee clears same-day goal overrides, keeps default and active extra");
    var stale=(JObject)reopened.SelectToken(path+".race_running_styles")!;
    foreach(var id in new[]{"goal.11","goal.20","goal.53","goal.56","goal.73","scenario.derby","race.1012.classic.06.second"})stale[id]="back";
    Check(JToken.DeepEquals(Request(reopened),request),"Exclude ambiguous goal days, non-races, unselected races and L'Arc keys, preserve active race IDs");
    SelectDay("RemoveChip_"+extra.Replace('.','_'));SelectDay("RightTabTurn");SelectDay("CalSlot_59");
    Check(opts["race_running_styles"] is JObject {Count:1},"Removing an extra race keeps goal style");
    opts.Remove("custom_races");
    Pick("GoalTurnStyleCombo",0);
    Check(opts["race_running_styles"]==null && opts["custom_races"]==null && Request(doc)["race_running_styles"]==null,
        "Inherit omits overrides without introducing a new schedule");
    var larc=new JObject();
    calendar=new UmaCustomRaceCalendarEditor(larc,"career","Run",()=>{});
    frame.Content=calendar;Tick();
    SelectDay("CalYearTab3");SelectDay("CalSlot_59");Pick("GoalTurnStyleCombo",4);
    Check((string?)larc["race_running_styles"]?["scenario.takarazuka"]=="back","Existing L'Arc key remains unchanged");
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
var build = UmaWorkflowLibraryModel.CreateBlankBuild(args.Contains("--uaf-tuning")?"纯净新方案":"导航测试", new JObject());
build["purpose_id"]="direct_career";build["scenario_id"]="larc";
build["recipe"]!["setup"]!["character_id"] = "101001";
if(args.Contains("--n1-pt")){
    build["scenario_id"]="uaf";
    build["recipe"]!["setup"]!["character_id"]="100601";
    build["recipe"]!["extra_options"]=new JObject{
        ["uaf_strategy_id"]="uaf.n1l.reserve", ["pt_weight"]=2.0,
        ["pt_target"]=4000, ["extra_races"]=true
    };
}
var parentBuild=UmaWorkflowLibraryModel.CreateBlankBuild("中距离 · 因子",new JObject());
parentBuild["purpose_id"]="parent_career";parentBuild["scenario_id"]="larc";
parentBuild["recipe"]!["setup"]!["character_id"]="100601";
parentBuild["recipe"]!["setup"]!["character_name"]="小栗帽";
parentBuild["recipe"]!["setup"]!["support_deck"]=7;
if(args.Contains("--tour-0846"))parentBuild["scenario_id"]="uaf";
library.LoadLibrary(new JObject {
    ["schema_version"] = UmaWorkflowLibraryModel.SchemaV2, ["revision"] = 0, ["builds"] = new JArray(build,parentBuild),
    ["selected_build_id"] = build["id"]!.DeepClone(), ["selected_mode_id"] = "direct_career"
}, new JObject());
Check(library.LibraryReady, "Loaded in-memory workflow");
var tourOverlay = args.Contains("--tour-0846") ? new MFAAvalonia.Views.UserControls.TeachingTipOverlay() : null;
var window = new Window { Content = tourOverlay == null ? layout : new Grid { Children={layout,tourOverlay} }, Width = 1250, Height = 900 };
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
if(args.Contains("--n1-pt"))
{
    const string ptPrefix="WorkflowConfig_default_career_";
    const string configPath="policies.default.career_options.";
    var calendarDir=Path.Combine(root,"pacer","backend","core","auto_trainer","assets");
    Directory.CreateDirectory(calendarDir);
    using(var source=typeof(UmaCustomRaceCalendarEditor).Assembly.GetManifestResourceStream("cn_larc_custom_races_v1.json")!)
    using(var file=File.Create(Path.Combine(calendarDir,"cn_larc_custom_races_v1.json")))source.CopyTo(file);
    Click("PacerConfigTabStrategy");
    var picker=Find<ComboBox>(ptPrefix+"UafStrategyCombo");
    var section=Find<Border>(ptPrefix+"UafPtLayerSection");
    var weight=Find<Slider>(ptPrefix+"UafPtWeight");
    var label=Find<TextBlock>(ptPrefix+"UafPtWeightLabel");
    var target=Find<TextBox>(ptPrefix+"UafPtTarget");
    var extra=Find<CheckBox>(ptPrefix+"UafExtraRaces");
    var titles=picker.Items.Cast<object>().Select(x=>x.ToString()!).ToList();
    Check(titles.Count(x=>x=="战马 N1")==1 && !titles.Any(x=>x.Contains("r3.2") || x.Contains("r4")),
        "one public battle N1 option");
    Check(picker.SelectedItem?.ToString()=="战马 N1" && weight.Value==2 && target.Text=="4000" && extra.IsChecked==true,
        "old max settings reopen unchanged");
    Check(section.IsEffectivelyVisible && !section.GetLogicalDescendants().OfType<TextBlock>()
        .Any(t=>t.Name==ptPrefix+"UafPtRushHint" || t.Text?.Contains("积极加赛")==true),
        "no extra notice in the N1 settings");
    Check(JToken.DeepEquals(library.ReadLibraryDraft(),original),"opening strategy page leaves draft unchanged");
    string Preview(){
        var data=library.GetType().GetMethod("ReviewPlan",Private)!.Invoke(library,null);
        var lines=JObject.FromObject(data!)["Plan"]!.OfType<JObject>();
        return string.Join(" ",lines.Where(x=>(string?)x["Title"]=="Pt 优先度").Select(x=>(string?)x["Value"]));
    }
    Check(Preview()=="权重 2.0 · 目标 4000 Pt · 自主加赛","review only shows the selected options");
    weight.Value=0;Flush();
    Check(label.Text!.Contains("自动调节") && !label.Text.Contains("原版") &&
          Preview().Contains("自动调节"),"zero plus target is dynamic");
    target.Text="";Flush();
    Check(Preview().Contains("未生效") && label.Text!.Contains("未生效"),"extra races with no Pt settings are inactive");
    extra.IsChecked=false;Flush();
    Check(label.Text!.Contains("原版默认") && Preview().Contains("原版默认"),"zero, blank and off is original");
    weight.Value=2;Flush();
    Check(Preview()=="权重 2.0","max without elective races shows the weight only");
    weight.Value=1.9;extra.IsChecked=true;Flush();
    Check(Preview()=="权重 1.9 · 自主加赛","below maximum uses the same concise preview");
    weight.Value=2;target.Text="4000";Flush();
    picker.SelectedIndex=0;Flush();
    Check(!section.IsVisible && Preview()=="","different strategies do not show N1 controls");
    picker.SelectedIndex=titles.IndexOf("战马 N1");Flush();
    var edited=library.ReadSelectedDocument();
    var cloned=(JObject)build.DeepClone();
    UmaWorkflowLibraryModel.CaptureV2(cloned,"direct_career",edited);
    var reopenedPt=UmaWorkflowLibraryModel.CompileV2(JObject.Parse(cloned.ToString()),"direct_career");
    Check((string?)reopenedPt.SelectToken(configPath+"uaf_strategy_id")=="uaf.n1l.reserve" &&
          (int?)reopenedPt.SelectToken(configPath+"pt_target")==4000 &&
          (double?)reopenedPt.SelectToken(configPath+"pt_weight")==2 &&
          (bool?)reopenedPt.SelectToken(configPath+"extra_races")==true,"switch and save keep the three values");
    var method=typeof(UmaPacerView).Assembly.GetType("MFAAvalonia.Helper.UafRunOptions",true)!
        .GetMethod("BuildRequest",BindingFlags.Static|BindingFlags.NonPublic)!;
    var packet=(JObject)method.Invoke(null,[reopenedPt,"127.0.0.1:65535",false,"离线",root])!;
    Check((string?)packet["strategy_id"]=="uaf.n1l.reserve" && (double?)packet["pt_weight"]==2 &&
          (int?)packet["pt_target"]==4000 && (bool?)packet["extra_races"]==true,"N1 launch projection without runtime");
    if(args.Contains("--uaf-advanced"))
    {
        const string key=ptPrefix+"UafAdvanced";
        var fold=Find<Expander>(key);
        Check(!fold.IsExpanded && packet["uaf_advanced"]==null,"advanced settings default to collapsed and omitted");
        var frozen=packet.ToString();
        fold.IsExpanded=true;Flush();
        var advanceTabs=Find<TabControl>(key+"_Tabs");
        void PageAt(int index){advanceTabs.SelectedIndex=index;Flush();}
        var limits=Find<ComboBox>(key+"_max_per_turn");
        Check(limits.SelectedIndex==2 && !Find<Button>(key+"_Reset").IsEnabled,"opening does not create settings");
        limits.SelectedIndex=1;
        Find<CheckBox>(key+"_allow_double_311").IsChecked=false;
        Find<ComboBox>(key+"_reserve").SelectedIndex=1;
        PageAt(1);
        Find<NumericUpDown>(key+"_camp_red").Value=1.2m;
        Find<NumericUpDown>(key+"_senior_red_heat").Value=1.1m;
        PageAt(2);
        Find<NumericUpDown>(key+"_ryoka").Value=1.2m;
        Find<ComboBox>(key+"_camp_target").SelectedIndex=80;
        PageAt(3);
        Check(!Find<CheckBox>(key+"_enabled").IsVisible && Find<StackPanel>(key+"_RaceFields").IsEnabled,
            "N1 uses only the existing Pt switch");
        weight.Value=0;target.Text="";Flush();
        Check(!Find<StackPanel>(key+"_RaceFields").IsEnabled,"N1 still requires a Pt priority or goal");
        weight.Value=2;target.Text="4000";Flush();
        Find<CheckBox>(key+"_G3").IsChecked=false;
        Find<CheckBox>(key+"_allow_consecutive").IsChecked=false;
        Find<ComboBox>(key+"_max_extra").SelectedIndex=4;
        Find<ComboBox>(key+"_min_gap").SelectedIndex=4;
        Find<NumericUpDown>(key+"_aggressiveness").Value=1.15m;Flush();
        JObject Project(JObject doc,bool parent=false)=>(JObject)method.Invoke(null,[doc,"127.0.0.1:65535",parent,"离线",root])!;
        JObject Saved()
        {
            var copy=(JObject)build.DeepClone();
            UmaWorkflowLibraryModel.CaptureV2(copy,"direct_career",library.ReadSelectedDocument());
            return JObject.Parse(copy.ToString());
        }
        JObject Reopen(JObject copy)=>UmaWorkflowLibraryModel.CompileV2(copy,"direct_career");
        var saved=Saved();
        var reopened=Reopen(saved);
        var ace=Project(reopened);
        var settings=ace["uaf_advanced"]!;
        Check((int?)settings.SelectToken("consultation.max_per_turn")==1 &&
              (bool?)settings.SelectToken("consultation.allow_double_311")==false &&
              (decimal?)settings.SelectToken("color.camp_red")==1.2m &&
              (int?)settings.SelectToken("energy.camp_target")==80 &&
              (int?)settings.SelectToken("race.max_extra")==3 &&
              (decimal?)settings.SelectToken("race.aggressiveness")==1.15m &&
              (bool?)settings.SelectToken("race.allow_consecutive")==false &&
              settings.SelectToken("race.allowed_grades")!.Count()==2 && settings.SelectToken("race.enabled")==null,
              "all four groups persist and reach the launch request");
        JObject ExportImport(JObject copy)
        {
            var json=PacerConfigTransfer.CreateExportEnvelope(copy).ToString();
            var tpl=PacerConfigTransfer.ExtractBuildsFromJson(json).Single();
            return UmaWorkflowLibraryModel.CreateBuildFromTemplate(tpl,"离线导入",null);
        }
        Check(JToken.DeepEquals(Project(Reopen(ExportImport(saved)))["uaf_advanced"],settings),
              "template import and export keep the settings");
        var intensity=Find<NumericUpDown>(key+"_aggressiveness");
        Check(weight.Maximum==4 && intensity.Maximum==4 && weight.Minimum==0 && intensity.Minimum==0,
              "Pt and elective bounds match");
        weight.Value=4;intensity.Value=4;Flush();
        var highDoc=Reopen(ExportImport(Saved()));
        var highRequest=Project(highDoc);
        Check((double?)highRequest["pt_weight"]==4 &&
              (decimal?)highRequest.SelectToken("uaf_advanced.race.aggressiveness")==4 &&
              (bool?)highRequest["extra_races"]==true && (int?)highRequest["pt_target"]==4000,
              "both 4.0 values survive save, export, import and launch projection");
        intensity.Value=0;Flush();
        Check((decimal?)Project(Reopen(Saved())).SelectToken("uaf_advanced.race.aggressiveness")==0,
              "explicit zero survives at maximum Pt priority");
        weight.Value=3.7;intensity.Value=2.65m;extra.IsChecked=false;Flush();
        var disabled=Project(Reopen(ExportImport(Saved())));
        Check(disabled["extra_races"]==null && (double?)disabled["pt_weight"]==3.7 &&
              (decimal?)disabled.SelectToken("uaf_advanced.race.aggressiveness")==2.65m,
              "raising a priority never enables a disabled switch");
        weight.Value=2;intensity.Value=4;extra.IsChecked=true;Flush();
        var samples=new JArray(highRequest);
        picker.SelectedIndex=0;Flush();
        advanceTabs=Find<TabControl>(key+"_Tabs");PageAt(3);
        var other=Project(library.ReadSelectedDocument());
        Check(Find<CheckBox>(key+"_enabled").IsVisible && !Find<StackPanel>(key+"_RaceFields").IsEnabled &&
              other["extra_races"]==null && other.SelectToken("uaf_advanced.race.enabled")==null,
              "an N1 switch cannot authorize other strategies");
        Find<CheckBox>(key+"_enabled").IsChecked=true;Flush();
        var r3=Project(Reopen(ExportImport(Saved())));
        Check((bool?)r3.SelectToken("uaf_advanced.race.enabled")==true &&
              (decimal?)r3.SelectToken("uaf_advanced.race.aggressiveness")==4,
              "explicit regular elective switch and high priority survive transfer");
        samples.Add(r3);
        picker.SelectedIndex=1;Flush();
        Check(Project(library.ReadSelectedDocument()).SelectToken("uaf_advanced.race.enabled")==null,
              "changing the active strategy clears elective permission");
        foreach(var sid in new[]{"uaf.r3.vote","uaf.w2.regular","uaf.r5.reserve","uaf.n1p0.gauge_ue"})
        {
            var d=(JObject)highDoc.DeepClone();
            var o=(JObject)d.SelectToken("policies.default.career_options")!;
            o["uaf_strategy_id"]=sid;
            o["uaf_advanced"]!["race"]!["enabled"]=true;
            var projected=Project(d,sid=="uaf.n1p0.gauge_ue");
            Check((string?)projected["strategy_id"]==sid && (bool?)projected.SelectToken("uaf_advanced.race.enabled")==true &&
                  (decimal?)projected.SelectToken("uaf_advanced.race.aggressiveness")==4 &&
                  projected["extra_races"]==null && projected["pt_weight"]==null,"separate elective request for "+sid);
            samples.Add(projected);
        }
        var broken=(JObject)reopened.DeepClone();
        broken.SelectToken(configPath+"uaf_advanced.energy")!["camp_target"]=121;
        bool rejected=false;
        try { Project(broken); } catch(TargetInvocationException ex) when(ex.InnerException is InvalidDataException) { rejected=true; }
        Check(rejected,"out-of-range values rejected before launch");
        picker.SelectedIndex=titles.IndexOf("战马 N1");Flush();
        Click(key+"_Reset");
        var restored=Project(library.ReadSelectedDocument());
        Check(JToken.DeepEquals(restored,packet) && frozen==packet.ToString() &&
            saved.SelectToken("recipe.extra_options.uaf_advanced")!=null,"reset leaves Pt, targets, other plans and existing requests alone");
        File.WriteAllText(Path.Combine(output,"uaf-requests.json"),samples.ToString());
        if(args.Contains("--uaf-tuning"))
        {
            const string tune="Plan_default_UafAdvanced_";
            void Snapshot(string name)
            {
                if(!args.Contains("--render"))return;
                for(int i=0;i<4;i++){AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);Flush();}
                Thread.Sleep(380);
                AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);Flush();
                using var shot=window.CaptureRenderedFrame()!;
                shot.Save(Path.Combine(output,name+".png"));
            }
            void OpenTools()
            {
                Click("Nav_策略与权重");
                Check(Find<TabControl>(tune+"Tabs").IsEffectivelyVisible &&
                      Find<TextBlock>("UafTuningPlanName").Text==library.SelectedConfigurationLabel,
                      "Tools directly edits the selected UAF plan");
            }
            void OpenTargets()
            {
                Click("Nav_育成配置");
                Click("PacerConfigTabStrategy");
            }
            var baseline=library.ReadSelectedDocument().DeepClone();
            OpenTools();
            Check(JToken.DeepEquals(baseline,library.ReadSelectedDocument()),"Navigation does not dirty the plan");
            var tab=Find<TabControl>(tune+"Tabs");
            Check(tab.Items.OfType<TabItem>().Select(x=>x.Header?.ToString()).SequenceEqual(
                new[]{"商量","颜色","体力","自主加赛"}),"All four tuning groups visible without a second navigation");
            tab.SelectedIndex=3;Flush();
            var aceRace=Find<CheckBox>(tune+"AceExtraRaces");
            Check(aceRace.IsChecked==true && Find<StackPanel>(tune+"RaceFields").IsEnabled,
                "N1 reads the active Pt switch");
            aceRace.IsChecked=false;Flush();
            Check(!Find<StackPanel>(tune+"RaceFields").IsEnabled &&
                library.ReadSelectedDocument().SelectToken(configPath+"uaf_advanced.race.enabled")==null,
                "N1 does not create a second race permission");
            OpenTargets();
            Check(Find<CheckBox>(ptPrefix+"UafExtraRaces").IsChecked==false,"Target page sees the tool change");
            Find<ComboBox>(ptPrefix+"UafStrategyCombo").SelectedIndex=0;Flush();
            OpenTools();
            Check(Find<TextBlock>("UafTuningStrategy").Text!.Contains("Reserve"),"Tools follow strategy changes");
            foreach(var width in new[]{1000,1250,1320,1480})
            {
                window.Width=width;Flush();
                var manager=Find<Button>("WorkflowManageConfigurations");
                var left=planPicker.TranslatePoint(default,layout)!.Value;
                var right=manager.TranslatePoint(default,layout)!.Value;
                Check(Math.Abs(left.Y-right.Y)<5 && right.X>=left.X+planPicker.Bounds.Width-1 &&
                      right.X+manager.Bounds.Width<=layout.Bounds.Width,"Plan selector and manage action fit together at "+width);
            }
            window.Width=1250;Flush();
            Snapshot("uaf-tuning-consult");
            Find<ComboBox>(tune+"max_per_turn").SelectedIndex=1;
            tab=Find<TabControl>(tune+"Tabs");
            tab.SelectedIndex=1;Flush();
            Find<NumericUpDown>(tune+"camp_red").Value=1.3m;
            tab.SelectedIndex=2;Flush();
            Find<NumericUpDown>(tune+"rest").Value=.9m;
            tab.SelectedIndex=3;Flush();
            Check(!Find<StackPanel>(tune+"RaceFields").IsEnabled,"R3 elective races start disabled");
            Find<CheckBox>(tune+"enabled").IsChecked=true;Flush();
            Find<NumericUpDown>(tune+"aggressiveness").Value=1.3m;Flush();
            Snapshot("uaf-tuning-race");
            var tuned=Project(Reopen(ExportImport(Saved())));
            Check((int?)tuned.SelectToken("uaf_advanced.consultation.max_per_turn")==1 &&
                  (decimal?)tuned.SelectToken("uaf_advanced.color.camp_red")==1.3m &&
                  (decimal?)tuned.SelectToken("uaf_advanced.energy.rest")==.9m &&
                  (bool?)tuned.SelectToken("uaf_advanced.race.enabled")==true &&
                  (decimal?)tuned.SelectToken("uaf_advanced.race.aggressiveness")==1.3m,
                  "Standalone edits persist through save, export and reimport");
            OpenTargets();
            Find<Expander>(key).IsExpanded=true;Flush();
            Check(Find<ComboBox>(key+"_max_per_turn").SelectedIndex==1,"Shared plan survives switching pages");
            Find<ComboBox>(key+"_max_per_turn").SelectedIndex=0;Flush();
            OpenTools();
            Check(Find<ComboBox>(tune+"max_per_turn").SelectedIndex==0,"Tools see changes from the inline editor");
            Click(tune+"Reset");
            Check(Project(library.ReadSelectedDocument())["uaf_advanced"]==null && packet.ToString()==frozen,
                "Reset does not alter the previously compiled request");
            var parentFixture=(JObject)parentBuild.DeepClone();
            parentFixture["scenario_id"]="uaf";
            parentFixture["recipe"]!["extra_options"]=new JObject{["uaf_strategy_id"]="uaf.n1p0.gauge_ue"};
            library.LoadLibrary(new JObject {
                ["schema_version"]=UmaWorkflowLibraryModel.SchemaV2,["revision"]=0,
                ["builds"]=new JArray(build.DeepClone(),parentFixture),
                ["selected_build_id"]=parentFixture["id"]!.DeepClone(),["selected_mode_id"]="parent_career"
            },new JObject());
            Flush();
            Check(Find<TextBlock>("UafTuningPlanName").Text==library.SelectedConfigurationLabel &&
                  Find<TextBlock>("UafTuningStrategy").Text!.Contains("历战种马 N1") &&
                  Find<ComboBox>(tune+"max_per_turn").SelectedIndex==2,
                  "Parent plan refreshes the visible tool without inheriting another plan's edits");
            Find<TabControl>(tune+"Tabs").SelectedIndex=3;Flush();
            Check(Find<CheckBox>(tune+"enabled").IsChecked==false &&
                !Find<StackPanel>(tune+"RaceFields").IsEnabled,"Parent races require a separate opt-in");
        }
    }
    window.Close();
    return;
}
if (args.Contains("--tour-0846"))
{
    const BindingFlags Static = BindingFlags.Static|BindingFlags.NonPublic;
    var shellType=typeof(MFAAvalonia.Views.Mobile.RootViewContent);
    var gate=shellType.GetMethod("IsInteractiveLaunch",Static)!;
    bool Manual(bool auto=false,bool quit=false,bool global=false,bool suppress=false,string before="None") =>
        (bool)gate.Invoke(null,[auto,quit,global,suppress,before])!;
    Check(Manual() && !Manual(auto:true) && !Manual(quit:true) && !Manual(global:true)
        && !Manual(before:"StartupScriptOnly") && !Manual(before:"StartupSoftwareAndScript")
        && Manual(global:true,suppress:true) && !Manual(auto:true,suppress:true),"manual, CLI and configured startup gates");
    Check((string?)shellType.GetField("TourKey",Static)!.GetRawConstantValue()=="MaaUma.Tour.0846","upgrade marker independent of MFA guide");
    scenarioPicker.SelectedIndex=1;Flush();
    planPicker.SelectedItem=planPicker.Items.Cast<object>().First(p=>p.ToString()!.StartsWith("〔种马〕"));Flush();
    Check((string?)library.ReadSelectedDocument()["purpose_id"]=="parent_career" &&
          (string?)library.ReadSelectedDocument()["scenario_id"]=="uaf","UAF parent fixture");
    var originalTourDraft=library.ReadLibraryDraft().DeepClone();
    var show=(Action<string>)layoutType.GetProperty("ShowTourSection",Private)!.GetValue(layout)!;
    var route="";
    var outside=new HashSet<string>{"Daily","Settings","Planning"};
    Action<string> go=page=>{route=page;if(!outside.Contains(page))show(page);};
    Func<string,Control?> lookup=name=>layout.GetVisualDescendants().OfType<Control>()
        .FirstOrDefault(c=>c.Name==name && c.IsEffectivelyVisible && c.Bounds.Width>0);
    var steps=(List<MFAAvalonia.Views.UserControls.TutorialStep>)shellType.GetMethod("TourSteps",Static)!.Invoke(null,[go,layout])!;
    Check(steps.Count>=12 && steps.All(s=>s.Title.Length>0 && s.Description.Length>0),"guided steps include copy");
    var tip=tourOverlay!;
    Button ActionButton(string id)=>tip.FindControl<Button>(id)!;
    void Press(string id){ActionButton(id).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));Flush();}
    void Shot(string filename){
        if(!args.Contains("--render"))return;
        for(var i=0;i<4;i++){AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);Flush();}
        using var warm=window.CaptureRenderedFrame();
        Flush();
        using var shot=window.CaptureRenderedFrame()!;
        shot.Save(Path.Combine(output,filename+".png"));
    }
    int completed=0;
    bool busy=true;
    void Start(bool required=true){tip.StartTutorial(steps,required,()=>completed++,()=>busy);Flush();}
    Start();
    Check(!tip.IsRunning && completed==0,"active task bypasses without completion");
    busy=false;Start();
    Check(tip.IsRunning && !ActionButton("CloseButton").IsVisible && !ActionButton("PrevButton").IsVisible &&
          route=="Settings","mandatory first page with no skip");
    Press("CloseButton");
    Check(tip.IsRunning && stepVisible(),"unavailable anchor leaves usable next button");
    bool stepVisible(){
        var card=tip.FindControl<Border>("TipBorder")!;
        var pos=card.TranslatePoint(new Point(),window);
        return pos.HasValue && pos.Value.X>=0 && pos.Value.Y>=0 &&
            pos.Value.X+card.Bounds.Width<=window.Bounds.Width+1 && pos.Value.Y+card.Bounds.Height<=window.Bounds.Height+1;
    }
    Press("NextButton");Press("PrevButton");
    Check(route=="Settings","previous goes back to first page");
    busy=true;Press("NextButton");busy=false;
    Check(!tip.IsRunning && completed==0,"automation interrupts without completing");
    Start();tip.AbortTutorial();Flush();
    Check(!tip.IsRunning && completed==0,"aborted tour reopens");
    Start();
    for (int i=0;i<steps.Count;i++){
        var step=steps[i];
        Check(tip.IsRunning && stepVisible() && tip.FindControl<TextBlock>("TipTitle")!.Text!.Contains(step.Title),
            "tour step "+(i+1)+" "+route);
        if(!outside.Contains(route))Check(step.FindTarget!()!=null,"live anchor "+route);
        if(route=="Skills"){
            Check(step.FindTarget!()?.Name=="ArcTerminalImportAndUse","tour points at the list import action");
            Check(lookup("WorkflowConfig_default_career_FactorSettingCard")!=null && lookup("WorkflowConfig_default_career_SkillTimingCard")!=null,
                "skill plan and rerolls share the UAF page");
            Shot("tour-skills");
        }
        if(route=="Races"){
            Check(step.FindTarget!()?.Name?.EndsWith("_RaceRetryCard")==true,"tour points at clock settings");
            Check(lookup("WorkflowConfig_default_career_RaceRetryCard")!=null && lookup("WorkflowConfig_default_career_RaceCalendar")!=null,
                "clock and calendar share the UAF page");
            Shot("tour-races");
        }
        Press("NextButton");
    }
    Check(!tip.IsRunning && completed==1 && route=="Overview","only final action completes once");
    Check(JToken.DeepEquals(originalTourDraft,library.ReadLibraryDraft()),"walkthrough did not edit plan");
    window.Width=955;window.Height=705;Flush();
    Start(false);Check(ActionButton("CloseButton").IsVisible,"replay dismissible");
    Check(stepVisible() && tip.FindControl<Border>("TipBorder")!.Background is not null,"narrow replay has a solid card");
    Press("CloseButton");Check(completed==1 && !tip.IsRunning,"closing replay keeps completion");
    window.Width=1320;window.Height=1170;Flush();
    show("Skills");Flush();
    Find<ComboBox>("WorkflowConfig_default_career_terminal_skills").SelectedIndex=1;Flush();
    var terminalChoice=Find<ComboBox>("SharedSkills_terminal_List");
    if(terminalChoice.ItemCount>1)terminalChoice.SelectedIndex=1;
    Flush();
    var factors=Find<Control>("WorkflowConfig_default_career_FactorSettingCard");
    factors.BringIntoView();Flush();
    Check(terminalChoice.IsEffectivelyVisible && factors.IsEffectivelyVisible,"active terminal list and factor picker available together");
    Shot("grouped-skills");
    window.Height=900;Flush();
    show("Races");Flush();Shot("grouped-races");
    var retry=Find<Expander>("WorkflowConfig_default_career_RaceRetry");
    retry.IsExpanded=true;Flush();Shot("grouped-clock");
    window.Close();return;
}
if (args.Contains("--guide-skills"))
{
    scenarioPicker.SelectedIndex=1;Flush();
    Check((string?)library.ReadSelectedDocument()["scenario_id"]=="uaf","UAF guide scenario ready");
    Click("PacerGettingStartedTopBtn");
    Click("PacerGuideNavSkills");
    var useButton=Find<Button>("ArcTerminalImportAndUse");
    Check(useButton.IsEffectivelyVisible && useButton.IsEffectivelyEnabled, "Guide displays import and use for the current plan");
    if(args.Contains("--render")){
        // The ordinary embedded connection panel is a placeholder in this
        // navigation fixture. Render the configured-device view.
        typeof(UmaPacerView).GetMethod("SetConnectionHelp",Private)!.Invoke(runtime,new object[]{false});
        Flush();
        using var firstShot=window.CaptureRenderedFrame();
        Flush();
        using var currentShot=window.CaptureRenderedFrame()!;
        currentShot.Save(Path.Combine(output,"guide-skills.png"));
    }
    window.Close();
    return;
}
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
Check(!layout.GetLogicalDescendants().OfType<Control>().Any(c=>c.Name?.EndsWith("FactorSettingCard")==true && c.IsEffectivelyVisible),"No duplicate rerolls on cycle page");
Click("PacerConfigTabSkills");
Check(Find<ComboBox>("WorkflowConfig_default_career_FactorProfile").IsEffectivelyVisible, "Parent factor settings beside terminal skills");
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
