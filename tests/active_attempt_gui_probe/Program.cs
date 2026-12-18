using System.Security.Cryptography;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

static void Check(bool ok, string label)
{
    if (!ok) throw new InvalidOperationException("FAILED " + label);
    Console.WriteLine("PASS " + label);
}
static T Named<T>(Control view, string name) where T : Control =>
    view.GetLogicalDescendants().OfType<T>().Single(c => c.Name == name);
static void Click(Button button) => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
static bool HasInspector(Control view) =>
    view.GetLogicalDescendants().OfType<Button>().Any(b => b.Name=="MaaUmaInspectPublicAttempt");

AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
var root=Directory.CreateTempSubdirectory("daily-attempt-probe-");
var env=new[]{"MAAUMA_SESSION_CATALOG","MAAUMA_SESSION_SHA256"}.ToDictionary(k=>k,Environment.GetEnvironmentVariable);
try
{
    foreach(var key in env.Keys) Environment.SetEnvironmentVariable(key,null);
    StrategyPackCatalog.Reload();
    var marker=Path.Combine(root.FullName,"maauma-edition.json");
    var idle=true;
    var active=JObject.Parse("""
        {"ok":true,"status":"active","task":"champions_race","task_label":"大赛出赛",
         "endpoint":"127.0.0.1:5555","started_at":"2026-12-18 10:20","pending":true,
         "reason":"manual_review","can_archive":true,"token":"sample-token",
         "hint":"先核对上次比赛结果。"}
        """);
    var response=active;
    var sent=new List<JObject>();
    Task<JObject> Request(JObject request)
    {
        sent.Add(request);
        return Task.FromResult(response);
    }
    MaaUmaActivationView View()=>new(root.FullName, Request, ()=>Task.FromResult(idle));

    File.WriteAllText(marker,"""{"edition":"enhanced"}""");
    Check(!HasInspector(View()),"legacy edition has no public recovery controls");
    File.WriteAllText(marker,"""{"edition":"community"}""");
    var view=View();
    var inspect=Named<Button>(view,"MaaUmaInspectPublicAttempt");
    var summary=Named<TextBlock>(view,"MaaUmaPublicAttemptSummary");
    var hint=Named<TextBlock>(view,"MaaUmaPublicAttemptHint");
    var confirm=Named<CheckBox>(view,"MaaUmaPublicAttemptHandled");
    var archive=Named<Button>(view,"MaaUmaArchivePublicAttempt");
    Check(sent.Count==0 && inspect.IsEnabled && !archive.IsEnabled,"initial view has no side effects");
    Click(inspect);
    Check(sent.Count==1 && JToken.DeepEquals(sent[0],new JObject { ["action"]="inspect_public_attempt" }),
          "view requests inspection only");
    Check(new[]{"大赛出赛","127.0.0.1:5555","2026-12-18 10:20","manual_review","待核实操作  有"}
          .All(s=>summary.Text!.Contains(s)) && hint.Text=="先核对上次比赛结果。" &&
          !summary.Text!.Contains("sample-token"),"task, endpoint, time, reason, pending and guidance");
    Click(archive);
    Check(sent.Count==1 && !archive.IsEnabled,"no archive before explicit confirmation");
    confirm.IsChecked=true;
    Check(archive.IsEnabled,"confirmation unlocks archive");
    idle=false;
    Click(archive);
    Check(sent.Count==1 && !archive.IsEnabled && summary.Text!.Contains("未归档"),"task starting during confirmation blocks archive");
    Click(inspect);
    Check(!confirm.IsEnabled && !archive.IsEnabled,"running task can be inspected but not archived");
    idle=true;
    Click(inspect);
    confirm.IsChecked=true;
    response=new JObject { ["ok"]=true, ["status"]="changed" };
    Click(archive);
    Check(JToken.DeepEquals(sent[^1],JObject.Parse("""{"action":"archive_public_attempt","confirmed":true,"token":"sample-token"}"""))
          && summary.Text!.Contains("已变化") && !archive.IsEnabled,"stale token invalidates confirmation");
    var count=sent.Count;
    Click(archive);
    Check(sent.Count==count,"no duplicate submission");
    response=JObject.Parse("""{"ok":true,"status":"active","task_label":"社团日活","can_resume":true,"can_archive":false}""");
    Click(inspect);
    Check(hint.Text!.Contains("单独启动") && !archive.IsEnabled && summary.Text!.Contains("待核实操作  未知"),
          "resumable task shows guidance and respects denied archive");
    response=active;
    Click(inspect);
    confirm.IsChecked=true;
    Click(inspect);
    Check(!archive.IsEnabled && confirm.IsChecked==false,"reinspection clears a prior confirmation");
    confirm.IsChecked=true;
    response=new JObject { ["ok"]=true,["status"]="archived" };
    Click(archive);
    Check(summary.Text!.Contains("已解除") && !archive.IsEnabled && confirm.IsChecked==false,"successful archive clears controls");
    foreach (var (status,expected) in new[]{("idle","没有"),("busy","正在运行"),("unreadable","无法读取"),("unavailable","暂时无法")})
    {
        response=new JObject { ["ok"]=true, ["status"]=status };
        Click(inspect);
        Check(summary.Text!.Contains(expected) && !archive.IsEnabled,status+" state");
    }
    response=JObject.Parse("""{"ok":true,"status":"idle","hint":"当前没有待处理的日活占用。"}""");
    Click(inspect);
    Check(summary.Text==(string?)response["hint"] && !hint.IsVisible,"do not duplicate service guidance");
    response=JObject.Parse("""{"ok":true,"status":"busy","task":"jjc","task_label":"竞技场","endpoint":"127.0.0.1:5555","hint":"请等待任务结束。"}""");
    Click(inspect);
    Check(summary.Text!.Contains("竞技场") && hint.IsVisible && !archive.IsEnabled,"display current owner without release controls");
    var file=Path.Combine(root.FullName,"manifest.json");
    File.WriteAllText(file,"""{"schema_version":"maauma.strategy_pack.v1","pack_id":"probe"}""");
    Environment.SetEnvironmentVariable("MAAUMA_SESSION_CATALOG",root.FullName);
    Environment.SetEnvironmentVariable("MAAUMA_SESSION_SHA256",Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))));
    StrategyPackCatalog.Reload();
    Check(!HasInspector(View()),"session launch has no public recovery controls");
}
finally
{
    foreach(var pair in env) Environment.SetEnvironmentVariable(pair.Key,pair.Value);
    root.Delete(recursive:true);
}
