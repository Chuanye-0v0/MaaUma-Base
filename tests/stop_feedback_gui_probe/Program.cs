// A real Avalonia panel, synthetic game frame, and in-memory report service.
using System.Security.Cryptography;
using System.Reflection;
using System.Diagnostics;
using System.Text;
using MFAAvalonia.Extensions.MaaFW;
using Avalonia;
using Avalonia.Input;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.LogicalTree;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using SkiaSharp;

AppBuilder.Configure<Application>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing=false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new SukiUI.SukiTheme {ThemeColor=SukiUI.Enums.SukiColor.Blue});
var output=Path.GetFullPath(args[0]);
var root=Path.Combine(output,"fixture-"+Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
File.WriteAllText(Path.Combine(root,"interface.json"),"""{"version":"0.8.18"}""");
File.WriteAllText(Path.Combine(root,"maauma-suite.json"),"""{"edition":"community"}""");
static T Find<T>(Control root,string name) where T:Control =>
    root.GetLogicalDescendants().OfType<T>().Single(x=>x.Name==name);
static void Check(bool ok,string what)
{
    if(!ok)throw new InvalidOperationException(what);
    Console.WriteLine("PASS "+what);
}
static void Render(Window window,string path)
{
    Dispatcher.UIThread.RunJobs();
    using var first=window.CaptureRenderedFrame();
    Dispatcher.UIThread.RunJobs();
    using var frame=window.CaptureRenderedFrame()??throw new InvalidOperationException("image unavailable");
    frame.Save(path);
}
using var source=new SKBitmap(360,640);
using(var canvas=new SKCanvas(source))
{
    canvas.Clear(new SKColor(221,235,252));
    using var fill=new SKPaint {Color=new SKColor(60,110,192)};
    canvas.DrawRect(0,0,360,58,fill);
    canvas.DrawRect(30,215,300,210,fill);
    fill.Color=SKColors.White;
    canvas.DrawRect(34,219,292,202,fill);
    fill.Color=new SKColor(57,153,100);
    canvas.DrawRect(90,356,180,45,fill);
}
using var encoded=source.Encode(SKEncodedImageFormat.Jpeg,85);
var raw=encoded.ToArray();
var hash=Convert.ToHexString(SHA256.HashData(raw)).ToLowerInvariant();
var image=new JObject {["width"]=360,["height"]=640,["media_type"]="image/jpeg",["sha256"]=hash,
    ["captured_at"]="2026-10-02T01:02:03Z",["data_base64"]=Convert.ToBase64String(raw)};
const string feedback="BF-12345678-1234-1234-1234-1234567890ab";
const string text="MaaUma 错误报告\n版本：0.8.18\n任务失败：连续育成\n最近操作：\n第 2/3 轮 · 开种\n异常详情：\n原因：task_entry_page_unverified:unknown";
var id=Guid.NewGuid().ToString("D");
var imageId=Guid.NewGuid().ToString("D");
JObject Preview(bool available)=>new() {["ok"]=true,["report_id"]=id,["preview_text"]=text,
    ["preview_sha256"]=hash,["image"]=available?image.DeepClone():null,["include_screenshot_default"]=true};
JObject Ack(int pictures)=>new() {["ok"]=true,["feedback_id"]=feedback,["submission_confirmed"]=true,
    ["screenshot_count"]=pictures};
var hint=new MaaUmaRecognitionFeedbackSettingsView(root,()=>true);
Check(Find<TextBlock>(hint,"MaaUmaManualStopReportHint").Text!.Contains("手动提交"),"community manual consent hint");
foreach(var mode in new[]{"daily","uaf","missing","invalid"})
{
    var calls=new List<JObject>();
    Task<JObject> Request(JObject req)
    {
        calls.Add(req);
        if((string?)req["action"]=="submit")
            return Task.FromResult(Ack((bool)req["include_screenshot"]!?1:0));
        var draft=Preview(mode!="missing");
        if(mode=="invalid")draft["image"]!["sha256"]=new string('0',64);
        return Task.FromResult(draft);
    }
    using var panel=new MaaUmaRuntimeStopReportPanel(root,Request);
    if(mode=="uaf")panel.SetUafFailure("12345-20261002-010203-123",2,"2026-10-02 01:02:03");
    else panel.SetDailyFailure();
    var window=panel.CreateWindow("日活 · 任务失败报告");
    window.Show();
    await panel.LoadEvidenceAsync();
    var check=Find<CheckBox>(panel,"StopIncludeScreenshot");
    var submit=Find<Button>(panel,"StopReportSubmit");
    var save=Find<Button>(panel,"StopSaveScreenshot");
    Check(calls.Count==1&&(string?)calls[0]["action"]==(mode=="uaf"?"prepare_uaf_failure":"prepare_task_failure")
          &&(string?)calls[0]["app_version"]=="0.8.18"&&check.IsChecked==false&&submit.IsEnabled,mode+" local only on open");
    var available=mode is "daily" or "uaf";
    Check(check.IsEnabled==available&&save.IsVisible==available,mode+" attachment availability");
    if(mode=="daily")
    {
        Render(window,Path.Combine(output,"daily-preview.png"));
        window.Width=540;
        Render(window,Path.Combine(output,"narrow-preview.png"));
        window.Width=856;
    }
    await panel.CopyCurrentAsync(body=>{Check(body==text&&calls.Count==1,mode+" copy is offline");return Task.CompletedTask;});
    if(mode=="daily")check.IsChecked=true;
    await panel.SubmitCurrentAsync();
    await panel.SubmitCurrentAsync();
    Check(calls.Count==2&&(bool?)calls[1]["include_screenshot"]==(mode=="daily")
          &&(string?)calls[1]["screenshot_sha256"]==(mode=="daily"?hash:null)
          &&(string?)calls[1]["report_id"]==id&&!submit.IsEnabled,mode+" one click exactly once");
    Check(Find<TextBox>(panel,"StopFeedbackId").Text==feedback&&Find<Button>(panel,"StopCopyFeedbackId").IsVisible,
          mode+" copyable receipt");
    if(mode=="daily")Render(window,Path.Combine(output,"daily-receipt.png"));
    window.Close();
}
foreach(var change in new[]{false,true})
{
    int reads=0,uploads=0;
    Task<JObject> Local(JObject input)
    {
        reads++;
        var ctx=new JObject {["frame_relation"]="at_stop",["frame_sha256"]=hash,["run_id"]="fixture"};
        if((string?)input["action"]=="runtime_stop_evidence")
            return Task.FromResult(new JObject {["ok"]=true,["status"]="available",["context"]=ctx,["image"]=image.DeepClone()});
        bool include=(bool)input["include_screenshot"]!;
        return Task.FromResult(new JObject {["ok"]=true,["report_id"]=include?imageId:id,
            ["preview_text"]=text,["screenshot_count"]=include?1:0,["screenshot_sha256"]=change?"wrong":hash});
    }
    Task<JObject> Upload(JObject input)
    {
        Check((string?)input["report_id"]==imageId&&(string?)input["action"]=="submit_runtime_stop_report",
              "Pacer submits only the frozen checked image");
        uploads++;
        return Task.FromResult(uploads==1?new JObject {["ok"]=true,["feedback_id"]="invalid"}:Ack(1));
    }
    using var panel=new MaaUmaRuntimeStopReportPanel(root,Local,Upload);
    panel.SetReport("career","fixture","stop","details");
    var window=panel.CreateWindow("Pacer · 育成停止报告");
    window.Show();
    await panel.LoadEvidenceAsync();
    var check=Find<CheckBox>(panel,"StopIncludeScreenshot");
    Check(check.IsEnabled&&check.IsChecked==false&&reads==2&&uploads==0,"Pacer initial consent off");
    check.IsChecked=true;
    await panel.SubmitCurrentAsync();
    Check(Find<Button>(panel,"StopReportSubmit").IsEnabled&&!Find<Button>(panel,"StopCopyFeedbackId").IsVisible,
          "Pacer no receipt on failure");
    if(change)Check(uploads==0,"changed frame prevents upload");
    else
    {
        await panel.SubmitCurrentAsync();
        Check(uploads==2&&reads==3&&Find<TextBox>(panel,"StopFeedbackId").Text==feedback,"Pacer retries same draft");
    }
    window.Close();
}

// Reproduce an exception before any worker exists and exercise the actual
// button states. Native controllers and the upload transport are never started.
const BindingFlags Hidden=BindingFlags.Instance|BindingFlags.NonPublic;
var attemptType=typeof(UmaPublicRuntime).Assembly.GetType("MFAAvalonia.Helper.DailyFailureAttempt",true)!;
var attempt=Activator.CreateInstance(attemptType,true)!;
var prepare=typeof(UmaPublicRuntime).GetMethod("PrepareQueue",BindingFlags.NonPublic|BindingFlags.Static)!;
JObject snapshot;
try {
    var nodes=new List<MaaProcessor.NodeAndParam>{new(){Param="{}"}};
    await (Task)prepare.Invoke(null,new object[]{nodes,Path.Combine(root,"private-test-adb.exe"),"127.0.0.1:12345","test",attempt})!;
    throw new Exception("a missing executable cannot be accepted");
} catch(InvalidOperationException e){
    Check(e.Message.Contains("ADB"),"missing ADB preflight reproduced");
    snapshot=(JObject)attemptType.GetMethod("Snapshot",Hidden)!.Invoke(attempt,new object[]{e})!;
}
Check((string?)snapshot["reason"]=="adb_not_found"&&!snapshot.ToString().Contains("private-test")&&!snapshot.ToString().Contains("12345"),
      "only an allowlisted launch code is recorded");
var select=typeof(MaaUmaRuntimeStopReportPanel).GetMethod("SetDailyFailure",Hidden)!;
foreach(var mode in new[]{"offline","local","no-storage"})
{
    if(mode!="offline"&&args.Length<3)continue;
    int reads=0,sends=0;
    string? prepared=null;
    Task<JObject> Route(JObject req)
    {
        if((string?)req["action"]=="submit"){
            Check(++sends==1&&prepared!=null&&(string?)req["report_id"]==prepared&&
                (bool?)req["include_screenshot"]==false&&req["screenshot_sha256"]==null,"one explicit text submission");
            Check((req["unsaved_launch"] is JObject)==(mode=="no-storage"),mode+" transient draft used only if storage failed");
            return Task.FromResult(Ack(0));
        }
        reads++;
        Check((string?)req["action"]=="prepare_task_failure"&&JToken.DeepEquals(snapshot,req["launch_context"]),"bound daily context");
        if(mode=="offline")throw new IOException("missing local reporter");
        // Real local Python preview called only when interpreter + script are provided.
        var info=new ProcessStartInfo(args[1]){UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardInputEncoding=new UTF8Encoding(false),StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
        foreach(var a in new[]{"-I","-B","-X","utf8",args[2],"--root",root})info.ArgumentList.Add(a);
        using var p=Process.Start(info)!;
        p.StandardInput.Write(req.ToString(Newtonsoft.Json.Formatting.None));p.StandardInput.Close();
        var textOut=p.StandardOutput.ReadToEnd();var err=p.StandardError.ReadToEnd();p.WaitForExit();
        if(p.ExitCode!=0)throw new Exception("offline preview "+textOut+" "+err);
        var answer=JObject.Parse(textOut);
        prepared=(string?)answer["report_id"];
        return Task.FromResult(answer);
    }
    // Simulate a previous failed job in this installation. It is not this stop.
    var folder=Path.Combine(root,"logs","task-failures");
    Directory.CreateDirectory(folder);
    File.WriteAllText(Path.Combine(folder,"latest.json"),new JObject{
        ["schema_version"]="maauma.task_failure_pointer.v1",["task"]="harvest",["job_id"]="job-stale",
        ["failed_at"]="2026-01-02T00:00:00Z",["fallback"]=new JObject{["reason"]="previous_failure"}
    }.ToString());
    if(mode=="no-storage"){
        var readonlyRoot=Path.Combine(root,"unwritable");
        Directory.CreateDirectory(readonlyRoot);
        File.Copy(Path.Combine(root,"interface.json"),Path.Combine(readonlyRoot,"interface.json"));
        // A file instead of a directory is deterministic even with elevated test permissions.
        File.WriteAllText(Path.Combine(readonlyRoot,"logs"),"blocked");
        root=readonlyRoot;
    }
    using var panel=new MaaUmaRuntimeStopReportPanel(root,Route);
    select.Invoke(panel,new object[]{snapshot});
    var win=panel.CreateWindow("日活 · 任务失败报告");win.Show();await panel.LoadEvidenceAsync();
    var submit=Find<Button>(panel,"StopReportSubmit");
    var preview=Find<TextBox>(panel,"PacerStopReportPreviewText").Text!;
    var attach=Find<CheckBox>(panel,"StopIncludeScreenshot");
    Check(preview.Contains("ADB")&&!preview.Contains("previous_failure")&&!preview.Contains("job-stale")&&
        !preview.Contains(root)&&!preview.Contains("private-test"),mode+" sanitized current cause, no stale job");
    Check(reads==1&&sends==0&&Find<Button>(panel,"PacerCopyStopReport").IsEnabled&&
        !attach.IsVisible&&!attach.IsEnabled&&submit.IsEnabled==(mode!="offline"),mode+" copy, submit and screenshot states");
    Dispatcher.UIThread.RunJobs();
    using(var first=win.CaptureRenderedFrame()) { }
    Thread.Sleep(340);
    Render(win,Path.Combine(output,"launch-"+mode+".png"));
    string? copied=null;
    await panel.CopyCurrentAsync(x=>{copied=x;return Task.CompletedTask;});
    Check(copied==preview,mode+" copies exactly the preview");
    var center=submit.TranslatePoint(new Point(submit.Bounds.Width/2,submit.Bounds.Height/2),win)!.Value;
    win.MouseMove(center,RawInputModifiers.None);
    win.MouseDown(center,MouseButton.Left,RawInputModifiers.LeftMouseButton);
    win.MouseUp(center,MouseButton.Left,RawInputModifiers.None);
    Dispatcher.UIThread.RunJobs();
    Check(sends==(mode=="offline"?0:1),mode+" submit by pointer click");
    await panel.SubmitCurrentAsync();
    Check(sends==(mode!="offline"?1:0)&&!submit.IsEnabled,mode+" no duplicate or hidden submission");
    if(mode!="offline")Check(Find<TextBox>(panel,"StopFeedbackId").Text==feedback,"text-only BF receipt");
    win.Close();
}
