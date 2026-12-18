// Offline only. All library rows, photos and requests are in memory.
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using System.Reflection;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using Model = MFAAvalonia.Helper.UmaWorkflowLibraryModel;
using Editor = MFAAvalonia.Helper.UmaWorkflowRunConfigurationEditor;

static void Check(bool ok, string label)
{
    if (!ok) throw new Exception(label);
    Console.WriteLine("PASS " + label);
}

var inventory=Path.Combine(AppContext.BaseDirectory,"demo-parent-accounts");
Directory.CreateDirectory(inventory);
AppContext.SetData("MaaUma.DeckInventoryRoot",inventory);
void SetProfile(string key,bool notify=true)
{
    var records=new JObject {["offline"]=new JObject(),["another"]=new JObject()};
    File.WriteAllText(Path.Combine(inventory,"accounts.json"),new JObject{
        ["active_account"]=key,["accounts"]=records
    }.ToString());
    if (notify)typeof(Editor).Assembly.GetType("MFAAvalonia.Helper.UmaProfileContext")!
        .GetMethod("Notify",BindingFlags.Static|BindingFlags.NonPublic)!.Invoke(null,null);
}
SetProfile("offline",false);
static void ParentReader(Editor editor,Func<JObject,Task<JObject>> reader)=>
    typeof(Editor).GetField("readParentData",BindingFlags.NonPublic|BindingFlags.Instance)!.SetValue(editor,reader);
static void Paint(Window w)
{
    Avalonia.Threading.Dispatcher.UIThread.RunJobs();
    w.UpdateLayout();
    Avalonia.Threading.Dispatcher.UIThread.RunJobs();
    w.UpdateLayout();
}
bool render=args.Contains("--render");
var app=AppBuilder.Configure<Application>();
app.UseSkia().UseHeadless(new AvaloniaHeadlessPlatformOptions{UseHeadlessDrawing=false}).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
void Snapshot(Window window,string name)
{
    if(!render)return;
    Avalonia.Threading.Dispatcher.UIThread.RunJobs();
    // Loaded restores the account-scoped pictures asynchronously.
    using var first=window.CaptureRenderedFrame() ?? throw new Exception("No initial frame");
    Paint(window);
    using var frame=window.CaptureRenderedFrame() ?? throw new Exception("No headless frame");
    frame.Save(Path.Combine(AppContext.BaseDirectory,name+".png"));
}

JObject MakeRow(string id,int score,string grand) => new()
{
    ["entry_id"]=id, ["character_name"]="大树快车", ["variant_name"]="狂野前线", ["score"]=score,
    ["trained_on"]="2026/12/16", ["nickname"]="private-note", ["owner_account_id"]="private-profile",
    ["self"]=JObject.Parse("""{"factors":[{"kind":"blue","factor_key":"blue:speed","stars":3,"sources":[{"screenshot":"localfile"}]},{"kind":"red","raw_name":"短距离","stars":2}]}"""),
    ["parents"]=new JArray(new JObject{["character_name"]=grand,["variant_name"]=grand=="丸善斯基"?"绯红方程式":"无声无瑕"},JValue.CreateNull())
};
var a=MakeRow("horse-A",23100,"无声铃鹿");
var b=MakeRow("horse-B",24500,"丸善斯基");
var type=typeof(Editor).GetNestedType("FinishedHorsePicker",BindingFlags.NonPublic)!;
var flags=BindingFlags.NonPublic|BindingFlags.Instance;
var targetMaker=typeof(Editor).GetMethod("FinishedParentTarget",BindingFlags.NonPublic|BindingFlags.Static)!;
var target=(JObject)targetMaker.Invoke(null,[a])!;
Check((int?)target["score"]==23100 && target["parents"]![1]!.Type==JTokenType.Null && !target.ToString().Contains("private-")
    && !target.ToString().Contains("localfile") && (int?)target["factors"]![0]!["stars"]==3,"minimal evidence and one unknown ancestor");

var plan=new JObject{["left"]=target};
foreach(var mode in new[]{"direct_career","cut_preserve","cut_then_career","ss_sieve_cycle","ace_career_cycle"})
{
    var build=Model.CreateBlankBuild("测试成品",null);
    build["recipe"]!["setup"]!["character_id"]="104602";
    build["recipe"]!["setup"]!["parent_selection"]=plan.DeepClone();
    var doc=Model.CompileV2(build,mode);
    var cut=mode.StartsWith("cut_");
    var owner=doc["policies"]!["default"]![cut?"cut_options":"career_options"]![cut?"cut":"setup"]!;
    Check(JToken.DeepEquals(owner["parent_selection"],plan), mode+" delivery");
    Model.CaptureV2(build,mode,doc,cut?"cut":"career");
    Check(JToken.DeepEquals(build["recipe"]!["setup"]!["parent_selection"],plan),mode+" save");
    if(mode!="direct_career")continue;
    build["mode_settings"]!["direct_career"]!["grow_overrides"]=new JObject{["parent_selection"]=plan.DeepClone()};
    var shared=PacerConfigTransfer.CreateExportEnvelope(build);
    Check(!shared.ToString().Contains("horse-A") && !shared.ToString().Contains("parent_selection") &&
        (string?)build["recipe"]!["setup"]!["parent_selection"]!["left"]!["entry_id"]=="horse-A","shared exports do not contain private selections");
    JObject? change=null;
    var editor=new Editor(doc,x=>change=x,section:"deck");
    var clear=editor.GetLogicalDescendants().OfType<Button>().Single(x=>x.Name?.EndsWith("ClearParent_left")==true);
    Check(clear.IsVisible && change==null,"opening settings never changes selection");
    clear.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Check(change!=null && change["policies"]!["default"]!["career_options"]!["setup"]!["parent_selection"]==null,"clear returns to game defaults");
}

bool changed=false;
{
    ((JArray)b["self"]!["factors"]!).Add(new JObject{["kind"]="green",["factor_key"]="green:固有",["stars"]=2});
    b["parents"]![0]!["factors"]=JArray.Parse("""[{"kind":"blue","factor_key":"blue:speed","stars":3},{"kind":"red","factor_key":"red:mile","stars":2}]""");
    b["parents"]![1]=new JObject{["character_name"]="小栗帽",["variant_name"]="星光跃动",
        ["factors"]=JArray.Parse("""[{"kind":"blue","factor_key":"blue:power","stars":3},{"kind":"red","factor_key":"red:sprint","stars":3}]""")};
}
if (render && args.Length>1)
{
    var left=(JObject)targetMaker.Invoke(null,[b])!;
    var right=(JObject)left.DeepClone();
    right["entry_id"]="horse-E";right["score"]=22670;
    right["character_name"]="樱花进王";right["variant_name"]="樱花，前进！";
    right["factors"]![0]!["factor_key"]="blue:power";
    right["parents"]![0]!["character_name"]="气槽";right["parents"]![0]!["variant_name"]="女帝之路";
    right["parents"]![1]!["character_name"]="无声铃鹿";right["parents"]![1]!["variant_name"]="无声无瑕";
    var setup=new JObject { ["parent_selection"]=new JObject { ["left"]=left,["right"]=right } };
    var editor=new Editor(new JObject(),_=>{},section:"deck");
    var catalog=UmaTraineePicker.Load(Path.GetFullPath(Path.Combine(args[1],"..",".."))).ToArray();
    typeof(Editor).GetField("characters",flags)!.SetValue(editor,catalog);
    ParentReader(editor,request=>Task.FromResult(new JObject{["account_id"]="offline",
        ["entry"]=((string?)request["entry_id"]=="horse-B"?left:right).DeepClone()}));
    var panel=(Control)typeof(Editor).GetMethod("ParentSelection",flags)!.Invoke(editor,[setup,"probe"])!;
    var staged=new Window { Width=588, Height=253,Content=new Border{Padding=new Thickness(14), Child=panel} };
    UmaCutPanel.PacerPolishTheme.Install(staged);
    staged.Show();
    Snapshot(staged,"selected-parents");
    Check(panel.DesiredSize.Height<=225,"560px card stays within the requested height");
    staged.RequestedThemeVariant=Avalonia.Styling.ThemeVariant.Dark;
    Snapshot(staged,"selected-dark");
    staged.RequestedThemeVariant=Avalonia.Styling.ThemeVariant.Light;
    Check(staged.GetLogicalDescendants().OfType<Image>().Count(x=>x.Source!=null)==6,"all six portraits resolved by exact outfit or ID");
    staged.Width=840;staged.Height=282;
    Snapshot(staged,"selected-wide");
    staged.Width=438;staged.Height=452;
    Snapshot(staged,"selected-narrow");
    staged.Close();
}
var rows = new JArray(a,b);
Task<JObject> Read(JObject request)
{
    JObject reply=new(){["account_id"]="offline"};
    if ((string?)request["action"]=="parent_library_picker_snapshot")
        reply["snapshot"]=new JObject{["entries"]=rows.DeepClone(),["revision"]=10};
    else
    {
        Check((string?)request["action"]=="parent_library_get" && (string?)request["expected_account_id"]=="offline","account-scoped detail read");
        reply["entry"]=rows.OfType<JObject>().First(x=>(string?)x["entry_id"]==(string?)request["entry_id"]).DeepClone();
        reply["version"]=changed?11:10;
        if(render && args.Length>1) {
            var pictures=new JObject();
            var first=(string?)reply["entry"]!["parents"]![0]!["character_name"]=="无声铃鹿"?"100201":"100401";
            foreach(var (name,id) in new[]{("self","101001"),("parent_1",first),("parent_2","100601")})
            {
                if(name=="parent_2" && reply["entry"]!["parents"]![1]!.Type==JTokenType.Null)continue;
                pictures[name]=new JObject{["png_base64"]=Convert.ToBase64String(File.ReadAllBytes(Path.Combine(args[1],id+".png")))};
            }
            reply["portraits"]=pictures;
        }
    }
    return Task.FromResult(reply);
}
var win=(Window)Activator.CreateInstance(type,flags,null,["right",null,target,new Func<JObject,Task<JObject>>(Read)],null)!;
win.Show();
Avalonia.Threading.Dispatcher.UIThread.RunJobs();
var list=win.GetLogicalDescendants().OfType<ListBox>().Single(x=>x.Name=="ParentCandidates");
var confirm=win.GetLogicalDescendants().OfType<Button>().Single(x=>x.Name=="ParentConfirm");
Check(list.ItemCount==2 && !confirm.IsEnabled,"same outfit remains two distinct records");
list.SelectedIndex=0;
Check(!confirm.IsEnabled,"already selected on the other side");
list.SelectedIndex=1;
Check(confirm.IsEnabled && (string?)((JObject?)type.GetField("pending",flags)!.GetValue(win))?["entry_id"]=="horse-B","exact finished horse selected");
var labels=win.GetLogicalDescendants().OfType<TextBlock>().Select(x=>x.Text??"").ToArray();
Check(labels.Count(t=>t=="固")==1 && labels.Any(t=>t.StartsWith("已读蓝红合计") && t.Contains("速度 ★6") && t.Contains("力量 ★3") && t.Contains("短距离 ★5")),"green only on the known node, branch totals separate");
Snapshot(win,"parent-picker");
var search=win.GetLogicalDescendants().OfType<TextBox>().Single(x=>x.Name=="ParentFind");
search.Text="24500 丸善斯基";
Avalonia.Threading.Dispatcher.UIThread.RunJobs();
Check(list.ItemCount==1 && (string?)((JObject)list.Items[0]!)["entry_id"]=="horse-B","score + ancestor search");
changed=true;list.SelectedIndex=-1;list.SelectedIndex=0;
Check(!confirm.IsEnabled,"library change invalidates stale selection");
win.Close();
changed=false;
var duplicate=MakeRow("horse-C",24500,"无声铃鹿");
var manual=MakeRow("horse-D",22001,"无声铃鹿");manual.Remove("score");
rows=new JArray(b,duplicate,manual);
var second=(Window)Activator.CreateInstance(type,flags,null,["left",null,null,new Func<JObject,Task<JObject>>(Read)],null)!;
second.Show();
Avalonia.Threading.Dispatcher.UIThread.RunJobs();
var choices=second.GetLogicalDescendants().OfType<ListBox>().Single(x=>x.Name=="ParentCandidates");
var button=second.GetLogicalDescendants().OfType<Button>().Single(x=>x.Name=="ParentConfirm");
choices.SelectedIndex=0;
Check(!button.IsEnabled,"same costume and score requires manual choice");
choices.SelectedIndex=2;
Check(!button.IsEnabled,"missing score waits for user input");
Snapshot(second,"missing-score");
var field=second.GetLogicalDescendants().OfType<TextBox>().Single(x=>x.Name=="ParentManualScore");
field.Text="24500";
Avalonia.Threading.Dispatcher.UIThread.RunJobs();
Check(!button.IsEnabled,"manual value cannot bypass duplicate identity");
field.Text="25900";
Avalonia.Threading.Dispatcher.UIThread.RunJobs();
Check(button.IsEnabled && manual["score"]==null && (int?)((JObject?)type.GetField("pending",flags)!.GetValue(second))!["score"]==25900,
    "manual value belongs to the workflow, not the library");
second.Close();
// Request full rows only for the two selected IDs. No read of an installed profile or a real account.
var lineA=(JObject)targetMaker.Invoke(null,[b])!;
var lineB=(JObject)lineA.DeepClone();
lineB["entry_id"]="horse-Z";lineB["character_name"]="樱花进王";lineB["variant_name"]="樱花，前进！";
lineB["score"]=29218;
lineB["factors"]![0]!["factor_key"]="blue:power";
lineB["parents"]![0]!["character_name"]="气槽";lineB["parents"]![1]!["character_name"]="无声铃鹿";
var picked=new[]{lineA,lineB};
var readCount=0;
Task<JObject> Detailed(JObject request)
{
    readCount++;
    Check((string?)request["action"]=="parent_library_picker_snapshot" && (string?)request["expected_account_id"]=="offline"
        && JToken.DeepEquals(request["entry_ids"],new JArray("horse-B","horse-Z")),"details request scoped to two IDs and selected library");
    var rows=new JArray();
    foreach(var item in picked.Reverse())
    {
        var row=(JObject)item.DeepClone();
        row["self"]=new JObject{["factors"]=row["factors"]!.DeepClone(),["status"]="complete"};
        row.Remove("factors");
        var own=(JArray)row["self"]!["factors"]!;
        var first=(JArray)row["parents"]![0]!["factors"]!;
        var second=(JArray)row["parents"]![1]!["factors"]!;
        JObject White(string name,int? stars,bool scenario=false)=>new() {
            ["kind"]="white",["display_name"]=name,["stars"]=stars,["is_scenario"]=scenario
        };
        own.Add(White("弯道能手",3));
        first.Add(White("弯道能手",2));
        first.Add(White("弯道能手",2)); // repeated scanner row, one appearance
        second.Add(White("凯旋门",3,true));
        if((string?)item["entry_id"]=="horse-B") {
            own.Add(White("短距离直线",null));
            own.Add(White("下坡灵巧",2));own.Add(White("下坡灵巧",3));
        }
        else {
            own.Add(White("短距离直线",3));
            own.Add(White("紧咬不放",2));
            own.Add(White("速度",1)); // same Chinese label, different kind
        }
        rows.Add(row);
    }
    return Task.FromResult(new JObject{
        ["account_id"]="offline", ["snapshot"]=new JObject { ["revision"]=10,["entries"]=rows }
    });
}
var panelType=typeof(Editor).GetNestedType("ParentFactorDetails",BindingFlags.NonPublic)!;
var details=(Window)Activator.CreateInstance(panelType,flags,null,[picked,new[]{"offline","offline"},new Func<JObject,Task<JObject>>(Detailed)],null)!;
details.Show();Avalonia.Threading.Dispatcher.UIThread.RunJobs();
var table=details.GetLogicalDescendants().OfType<ListBox>().Single(t=>t.Name=="ParentFactorTable");
var rowsInTable=table.Items.Cast<object>().ToArray();
string Field(object row,string key)=>(string)row.GetType().GetProperty(key)!.GetValue(row)!;
int?[] Values(object row,string key)=>(int?[])row.GetType().GetProperty(key)!.GetValue(row)!;
object Factor(string name)=>rowsInTable.Single(r=>Field(r,"Name")==name);
var corner=Factor("弯道能手");
Check(Values(corner,"Left").Length==2 && Values(corner,"Right").Length==2 && Values(corner,"All").Sum()==10,
    "one occurrence per node and separate columns for each parent");
Check(Field(Factor("凯旋门"),"Kind")=="scenario" && Values(Factor("凯旋门"),"All").Sum()==6,
    "scenario appears only once");
Check(Values(Factor("下坡灵巧"),"All").SequenceEqual(new int?[]{null})
    && Values(Factor("短距离直线"),"Left")[0]==null && Values(Factor("短距离直线"),"Right")[0]==3,
    "unknown and conflicting stars are not zeroes");
Check(rowsInTable.Count(r=>Field(r,"Name")=="速度")==2,"factor colours keep their identity");
Snapshot(details,"combined-factors");
details.RequestedThemeVariant=Avalonia.Styling.ThemeVariant.Dark;
Snapshot(details,"combined-factors-dark");
var factorFilter=details.GetLogicalDescendants().OfType<ComboBox>().Single(x=>x.Name=="ParentFactorKind");
factorFilter.SelectedItem="剧本";
Avalonia.Threading.Dispatcher.UIThread.RunJobs();
Check(table.ItemCount==1 && readCount==1,"local filtering does not re-read library");
details.Close();

var lost=(Window)Activator.CreateInstance(panelType,flags,null,
    [new JObject?[]{lineA,null},new string?[]{"offline",null},new Func<JObject,Task<JObject>>(r=>Task.FromResult(new JObject{
        ["account_id"]="different",["snapshot"]=new JObject{["entries"]=new JArray(lineB)}
    }))],null)!;
lost.Show();
Avalonia.Threading.Dispatcher.UIThread.RunJobs();
var fallbackRows=lost.GetLogicalDescendants().OfType<ListBox>().Single(t=>t.Name=="ParentFactorTable")
    .Items.Cast<object>().ToList();
Check(fallbackRows.Count>0 && fallbackRows.All(r=>Values(r,"Right").Length==0)
    && fallbackRows.Any(r=>Field(r,"Name")=="速度" && Values(r,"Left").Sum()==6),
    "missing or changed account uses only the saved branch");
lost.Close();


// Choosing a scan and loading a workflow are separate paths. This entry has
// two anonymous ancestors, as in scans whose only known identity is a crop.
{
    var scan=MakeRow("scan-X",17495,"");
    scan["character_name"]="稻荷一";
    scan["variant_name"]="【稻荷因缘江户紫］";
    scan["parents"]=new JArray(
        JObject.Parse("""{"factors":[{"kind":"blue","factor_key":"blue:power","stars":2}]}"""),
        JObject.Parse("""{"factors":[{"kind":"blue","factor_key":"blue:stamina","stars":3}]}"""));
    var scanTarget=(JObject)targetMaker.Invoke(null,[scan])!;
    string Picture(string id)
    {
        if(render&&args.Length>1)return Convert.ToBase64String(File.ReadAllBytes(Path.Combine(args[1],id+".png")));
        using var tile=new Avalonia.Media.Imaging.RenderTargetBitmap(new PixelSize(16,16));
        using var bytes=new MemoryStream();
        tile.Save(bytes);
        return Convert.ToBase64String(bytes.ToArray());
    }
    var photos=new JObject();
    foreach(var (role,id) in new[]{("self","103401"),("parent_1","101001"),("parent_2","100601")})
        photos[role]=new JObject {["png_base64"]=Picture(id)};
    var reply=new JObject {["account_id"]="offline",["version"]=1,["entry"]=scan,
        ["score"]=17495,["portraits"]=photos};
    var invocations=0;
    bool defer=false;
    var oldRequest=new TaskCompletionSource<JObject>();
    Task<JObject> GetScan(JObject request)
    {
        if((string?)request["action"]=="parent_library_picker_snapshot")
            return Task.FromResult(new JObject{["account_id"]="offline",["snapshot"]=new JObject{
                ["revision"]=1, ["entries"]=new JArray(scan.DeepClone())}});
        invocations++;
        if((string?)request["entry_id"]!="scan-X") throw new Exception("unexpected id");
        return (string?)request["expected_account_id"] switch {
            "offline" => defer ? oldRequest.Task : Task.FromResult((JObject)reply.DeepClone()),
            "another" => Task.FromResult(new JObject{["account_id"]="another",["score"]=29000,["entry"]=scan.DeepClone(),
                ["portraits"]=photos.DeepClone()}),
            _=>throw new Exception("unbound request"),
        };
    }
    (Editor editor,Control view) MakeView(JObject value,Action<JObject> change)
    {
        var build=Model.CreateBlankBuild("probe",null);
        build["recipe"]!["setup"]!["character_id"]="104602";
        build["recipe"]!["setup"]!["parent_selection"]=value.DeepClone();
        var doc=Model.CompileV2(build,"direct_career");
        var editor=new Editor(doc,change,section:"deck");
        ParentReader(editor,GetScan);
        var view=editor.GetLogicalDescendants().OfType<Border>().Single(n=>n.Name?.EndsWith("ParentSelection")==true);
        return(editor,view);
    }
    int VisibleFaces(Control root) => root.GetLogicalDescendants().OfType<Image>().Count(i=>i.Source!=null);
    bool Mismatch(Control root) => root.GetLogicalDescendants().OfType<TextBlock>()
        .Single(n=>n.Name?.EndsWith("ParentLibraryMismatch")==true).IsVisible;
    var saves=0;
    JObject? saved=null;
    var (editor,card)=MakeView(new JObject(),x=>{saves++;saved=x;});
    var host=new Window {Width=1160,Height=800,Content=editor};
    host.Show();Paint(host);
    Check(invocations==0,"no parent selection causes no lookup");
    card.GetLogicalDescendants().OfType<Button>().Single(x=>x.Name?.EndsWith("PickParent_left")==true)
        .RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Paint(host);
    var picker=host.OwnedWindows.Single();
    Paint(picker);
    picker.GetLogicalDescendants().OfType<ListBox>().Single(n=>n.Name=="ParentCandidates").SelectedIndex=0;
    Paint(picker);
    Check(VisibleFaces(picker)==3,"selected entry has three scan thumbnails");
    picker.GetLogicalDescendants().OfType<Button>().Single(n=>n.Name=="ParentConfirm")
        .RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Paint(host);
    Check(saves==1 && saved!=null && VisibleFaces(card)==3,"confirmed scan photos stay on the main card");
    var stored=saved!["policies"]!["default"]!["career_options"]!["setup"]!["parent_selection"]!;
    Check(stored.ToString().Contains("scan-X") && !stored.ToString().Contains("png_base64") &&
        !stored.ToString().Contains("offline"),"no picture or profile id in saved selection");
    var before=stored.ToString();
    host.Content=null;Paint(host);
    host.Content=editor;Paint(host);
    Check(VisibleFaces(card)==3 && invocations==2,"reattaching a tab recovers both anonymous ancestors");
    host.Content=null;Paint(host);
    var (reloaded,restored)=MakeView(JObject.Parse(before),_=>saves++);
    host.Content=reloaded;Paint(host);
    Check(VisibleFaces(restored)==3 && invocations==3 && !Mismatch(restored),"reopening a saved workflow rebinds scan photos");
    var stars=restored.GetLogicalDescendants().OfType<TextBlock>().Where(x=>x.Text=="★★★").ToArray();
    Check(stars.Length>0 && stars.All(x=>x.TextTrimming==Avalonia.Media.TextTrimming.None),"three stars never turn into an ellipsis");
    defer=true; SetProfile("offline");Paint(host);
    SetProfile("another");Paint(host);
    Check(VisibleFaces(restored)==0 && Mismatch(restored),"a different record with the same id cannot supply photos");
    oldRequest.SetResult((JObject)reply.DeepClone());
    Paint(host);
    Check(VisibleFaces(restored)==0,"late account response cannot replace the current selection");
    defer=false;SetProfile("offline");Paint(host);
    Check(VisibleFaces(restored)==3 && !Mismatch(restored) && saves==1 && before==stored.ToString(),
        "switching back restores photos without another write");
    host.Close();
    if(render&&args.Length>1)
    {
        var catalog=UmaTraineePicker.Load(Path.GetFullPath(Path.Combine(args[1],"..",".."))).ToArray();
        var lookup=typeof(Editor).GetMethod("ParentTrainee",BindingFlags.NonPublic|BindingFlags.Static)!;
        string? Find(string name,string? outfit)
        {
            var row=new JObject{["character_name"]=name,["variant_name"]=outfit};
            return ((UmaTraineeChoice?)lookup.Invoke(null,[row,catalog]))?.CardId;
        }
        Check(Find("稻荷一","【稻荷因缘江户紫］")=="103401" && Find("大树快车","[BubblegumMemories]")=="101002"
            && Find("醒目飞鹰","【黄昏三人组】")=="104602" && Find("樱花桂冠","[Saisir le reve]")=="107601"
            && Find("小栗帽",null)==null,"mixed bracket, OCR, alias and missing outfit fallbacks");
        var demo=new Editor(new JObject(),_=>{},section:"deck");
        ParentReader(demo,GetScan);
        typeof(Editor).GetField("characters",flags)!.SetValue(demo,catalog);
        var small=(Control)typeof(Editor).GetMethod("ParentSelection",flags)!
            .Invoke(demo,[new JObject{["parent_selection"]=stored.DeepClone()},"probeScan"])!;
        var panel=new Window { Width=594,Height=263,Content=new Border{Padding=new Thickness(14),Child=small} };
        UmaCutPanel.PacerPolishTheme.Install(panel);
        panel.Show();Paint(panel);Snapshot(panel,"restored-scan");
        panel.RequestedThemeVariant=Avalonia.Styling.ThemeVariant.Dark;
        Paint(panel);Snapshot(panel,"restored-scan-dark");
        panel.Close();
    }
}
