// Headless controls, fake IPC and stand-in preflight children. No panel or ADB.
using System.Diagnostics;
using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

if (args is ["--guard", var mode, var signal])
{
    File.WriteAllText(signal, Environment.ProcessId.ToString());
    if (mode == "hang") Thread.Sleep(12000);
    return mode == "mismatch" ? 78 : 0;
}

if (args is ["--public-selftest"])
{
    PublicSelfTestProbe.Run();
    return 0;
}

if (args is ["--update-probe-host"])
    return UpdateIdleProbe.Host();
if (args is ["--update-idle"])
{
    await UpdateIdleProbe.Run();
    return 0;
}

static void Check(bool pass, string name)
{
    if (!pass) throw new InvalidOperationException(name);
    Console.WriteLine("PASS " + name);
}

const string endpoint = "127.0.0.1:16416";
const BindingFlags fields = BindingFlags.Instance | BindingFlags.NonPublic;
AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
if (args is ["--adb-selection"])
{
    AdbSelectionProbe.Run();
    return 0;
}
if (args is ["--schema-retry"])
{
    SchemaRetryProbe.Run();
    return 0;
}
if (args is ["--manual-handoff"])
{
    ManualHandoffProbe.Run();
    return 0;
}
if (args is ["--runtime-layout"])
{
    RuntimeLayoutProbe.Run();
    return 0;
}
var context = new UmaPacerContext(endpoint, false, false);
var view = new UmaPacerView(new NoDevice(), () => context, standaloneCutProfiles:true, pacerCenter:true);
var type = typeof(UmaPacerView);
T Get<T>(string key) => (T)type.GetField(key,fields)!.GetValue(view)!;
var start = Get<Button>("start");
void Show(string state, string? evidence=null, double age=0, string target=endpoint,
          bool daily=false, bool pending=false, bool checkedEarlier=false)
{
    bool active = state is "running" or "starting" or "unresponsive" or "paused";
    var current = new UmaPacerContext(endpoint,daily,checkedEarlier);
    var runtime = new JObject();
    if (evidence != null)
        runtime["device_link"] = new JObject { ["endpoint"]=target, ["state"]=evidence, ["age"]=age };
    var snap = new JObject {
        ["control"]=new JObject { ["state"]=state, ["runtime"]=runtime }, ["endpoint"]=endpoint,
        ["daily_pending"]=pending, ["record"]=new JObject { ["actions_completed"]=42 },
        ["device_owner"]=active ? new JObject { ["owner"]="pacer" } : null
    };
    type.GetField("snapshot",fields)!.SetValue(view,snap);
    start.IsEnabled=!active&&!daily&&!pending;
    type.GetMethod("RenderCaptureLatency",fields)!.Invoke(view,[current,snap]);
    type.GetMethod("UpdateOverviewStatus",fields)!.Invoke(view,[current,state,active,false,pending,true]);
    Check(start.IsEnabled==(!active&&!daily&&!pending),"presentation preserves action state "+state);
}
string Device() => Get<TextBlock>("device").Text!;
bool Link() => Get<Button>("overviewGoConnection").IsVisible;
Show("idle");
Check(Device().Contains("待检测")&&!Link(),"unprobed is neutral");
Show("running","frame");
Check(Device().EndsWith("已连接")&&!Link()&&!Get<TextBlock>("overviewWarning").IsVisible,"live frame without manual probe");
Check(Get<TextBlock>("captureStatusText").Text!.Contains("采样"),"awaiting first full training report");
Show("running","connected");
Check(Device().EndsWith("已连接"),"direct connection");
Show("running","offline",checkedEarlier:true);
Check(Device().Contains("连接异常")&&Link(),"explicit failure beats prior probe");
Show("running","frame",age:46);
Check(Device().Contains("待确认")&&!Link(),"stale evidence");
Show("running","frame",target:"127.0.0.1:16384");
Check(Device().Contains("待确认"),"wrong endpoint");
Show("running",checkedEarlier:true);
Check(Device().Contains("待确认")&&!Link(),"old record and lease alone do not prove connection");
Show("unresponsive","frame");
Check(!Device().EndsWith("已连接"),"unresponsive control");
Show("paused","frame");
Check(!Device().EndsWith("已连接")&&!Link(),"paused");
Show("stopped","frame");
Check(Device().Contains("待检测"),"stopped run is not live");
Show("idle",daily:true);
Check(Get<TextBlock>("owner").Text!.Contains("日活任务处理中"),"daily queue is not labelled idle");
Show("idle",pending:true);
Check(Get<TextBlock>("owner").Text!.Contains("待核实"),"pending daily record");

// Run on a worker so the headless UI thread does not need a message pump.
Task.Run(async () =>
{
    var runner = typeof(MaaProcessor).GetMethod("RunPreTaskProcessAsync", BindingFlags.NonPublic|BindingFlags.Static)!;
    var folder = Directory.CreateTempSubdirectory("fake-guard-");
    try
    {
        foreach (var scenario in new[] { "ok", "mismatch", "cancel", "timeout" })
        {
            var marker = Path.Combine(folder.FullName,scenario);
            var info = new ProcessStartInfo(Environment.ProcessPath!) { UseShellExecute=false,CreateNoWindow=true };
            if (Path.GetFileNameWithoutExtension(info.FileName).Equals("dotnet",StringComparison.OrdinalIgnoreCase))
                info.ArgumentList.Add(Assembly.GetExecutingAssembly().Location);
            info.ArgumentList.Add("--guard");
            info.ArgumentList.Add(scenario is "cancel" or "timeout" ? "hang" : scenario);
            info.ArgumentList.Add(marker);
            using var stop=new CancellationTokenSource();
            var limit=TimeSpan.FromSeconds(scenario=="timeout" ? 2 : 8);
            var task=(Task)runner.Invoke(null,[info,"D1LocalPreflight",stop.Token,limit])!;
            if(scenario=="cancel")
            {
                while(!File.Exists(marker)&&!task.IsCompleted) await Task.Delay(20);
                stop.Cancel();
            }
            string outcome;
            try { await task; outcome="ok"; }
            catch(OperationCanceledException) when(stop.IsCancellationRequested) { outcome="cancel"; }
            catch(TimeoutException) { outcome="timeout"; }
            catch(InvalidOperationException ex) when(ex.Message.Contains("不匹配")) { outcome="mismatch"; }
            Check(outcome==scenario,"preflight "+scenario);
            int pid=int.Parse(File.ReadAllText(marker));
            try { using var child=Process.GetProcessById(pid); Check(child.HasExited,"no remaining guard"); }
            catch(ArgumentException) { /* process already reaped */ }
        }
    }
    finally { folder.Delete(recursive:true); }
}).GetAwaiter().GetResult();
return 0;

sealed class NoDevice : IUmaPacerBridge
{
    public Task<JObject> Request(JObject request) => throw new InvalidOperationException("unexpected IPC");
}
