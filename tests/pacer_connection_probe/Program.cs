// Headless controls, fake IPC and stand-in preflight children. No panel or ADB.
using System.Diagnostics;
using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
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

if (args is ["--agent-paths"])
{
    // Resolve synthetic roots only. Never initialize the GUI or start an Agent.
    const string baseKey = "APP_CONTEXT_BASE_DIRECTORY";
    var original = AppContext.BaseDirectory;
    try
    {
        var volume = Path.GetPathRoot(original)!;
        AppContext.SetData(baseKey, volume);
        Check(Path.GetFullPath("./runtime/python.exe", AppPaths.DataRoot) == Path.Combine(volume, "runtime", "python.exe")
            && Path.GetFullPath("./agent/connection_bootstrap.py", AppPaths.DataRoot) == Path.Combine(volume, "agent", "connection_bootstrap.py")
            && AppPaths.DataRoot == volume, "Agent executable, script and working directory at volume root");

        var backups = typeof(AppPaths).GetMethod("EnumerateBackupFiles", BindingFlags.Static | BindingFlags.NonPublic)!
            .CreateDelegate<Func<string, SearchOption, IEnumerable<string>>>();
        Check(!backups(volume, SearchOption.AllDirectories).Any()
            && !backups(volume, SearchOption.TopDirectoryOnly).Any(), "skip backup scans and cleanup at volume root");
        foreach (var folder in new[] { "MaaUma", "奇宝 测试" })
        {
            var directory = Path.Combine(original, folder);
            AppContext.SetData(baseKey, directory + Path.DirectorySeparatorChar);
            Check(AppPaths.InstallRoot == directory
                && Path.GetFullPath("./runtime/python.exe", AppPaths.InstallRoot) == Path.Combine(directory, "runtime", "python.exe")
                && Path.GetFullPath("./agent/connection_bootstrap.py", AppPaths.InstallRoot) == Path.Combine(directory, "agent", "connection_bootstrap.py"),
                "Agent paths under " + folder);
        }
    }
    finally { AppContext.SetData(baseKey, original); }
    return 0;
}

const string endpoint = "127.0.0.1:16416";
const BindingFlags fields = BindingFlags.Instance | BindingFlags.NonPublic;
AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
if (args is ["--uaf-archive"])
{
    UafArchiveProbe.Run();
    return 0;
}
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
if (args is ["--uaf-manual-finish"])
{
    // Resolve only synthetic journals and prepare arguments. Never invoke a worker.
    const BindingFlags methods = BindingFlags.NonPublic | BindingFlags.Static;
    var read = type.GetMethod("ReadUafFinishTarget", methods)!;
    var launch = type.GetMethod("UafLaunchInfo", methods)!;
    var manual = Get<Button>("manualUafFinish");
    var buttons = Get<WrapPanel>("footerButtons").Children;
    Check(!manual.IsVisible && buttons.IndexOf(manual) == buttons.IndexOf(Get<Button>("resumeWorkflowSnapshot")) + 1,
        "manual finish initially hidden next to ordinary resume");
    var temp = Directory.CreateTempSubdirectory("manual-finish-");
    try
    {
        var root = temp.CreateSubdirectory("16416-20261229-010000-000");
        var id = root.Name;
        var key = new string('b', 64);
        var row = new JObject { ["status"]="stopped", ["run_id"]=id };
        var batch = new JObject { ["max_careers"]=2, ["started"]=1, ["completed"]=0,
            ["current_run_id"]=id, ["runs"]=new JArray(row) };
        var series = new JObject { ["schema"]="maauma.career.series.v1", ["endpoint"]=endpoint,
            ["plan_key"]=new string('a', 64), ["career_batch"]=batch };
        var state = new JObject { ["key"]=key, ["scenario"]="uaf", ["entered"]=true, ["finishing"]=true, ["turn"]=77 };
        void Write(string name, JObject obj) => File.WriteAllText(Path.Combine(root.FullName, name), obj.ToString());
        object? Target(string device=endpoint) => read.Invoke(null, [root.FullName, device]);
        string[] Tail(bool resume, object? approval) =>
            ((ProcessStartInfo)launch.Invoke(null,[root.FullName, endpoint, "offline", resume, approval, null])!)
                .ArgumentList.SkipWhile(x=>x!=id).Skip(1).ToArray();
        Write("series.json",series);Write("state.json",state);
        var first = Target() ?? throw new InvalidOperationException("missing paused round");
        view.SeparateSettingsPages();
        var build = UmaWorkflowLibraryModel.CreateBlankBuild("手动收尾测试", new JObject());
        build["purpose_id"]="direct_career";build["scenario_id"]="uaf";
        build["recipe"]!["setup"]!["character_id"]="101001";
        Get<UmaWorkflowLibraryView>("workflowLibrary").LoadLibrary(new JObject {
            ["schema_version"]=UmaWorkflowLibraryModel.SchemaV2, ["revision"]=0, ["builds"]=new JArray(build),
            ["selected_build_id"]=build["id"]!.DeepClone(), ["selected_mode_id"]="direct_career"
        }, new JObject());
        type.GetField("submitting",fields)!.SetValue(view,true); // Suppress polling in the synthetic window.
        var owner=new Window { Content=view, Width=1100, Height=720 };
        owner.Show();
        void Cancel(object target, bool ends)
        {
            manual.Tag=target;manual.IsVisible=manual.IsEnabled=true;
            void Click(Button button) => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Click(manual);Click(manual);
            var dialog=owner.OwnedWindows.Single();
            var body=dialog.GetLogicalDescendants().OfType<TextBlock>().Single(t=>t.Text?.Contains("同一账号")==true);
            Check(body.Text!.Contains("回到主页") && body.Text.Contains(ends?"不会再开局":"剩余 1 局")
                && dialog.Title!.Contains("手动收尾"),"manual dialog and duplicate protection, ends="+ends);
            Click(dialog.GetLogicalDescendants().OfType<Button>().Single(b=>(string?)b.Content=="取消"));
            Avalonia.Threading.Dispatcher.UIThread.RunJobs();
            Check(!owner.OwnedWindows.Any() && !(bool)type.GetField("confirmingUafFinish",fields)!.GetValue(view)!
                && Equals(target,Target()), "cancel leaves series unchanged");
        }
        Cancel(first,false);

        Check(Tail(true,first).SequenceEqual(["--resume","--manual-finish-round","1","--manual-finish-key",key]),
            "round 1 bound to its own key");
        Check(Tail(true,null).SequenceEqual(["--resume"]) && Tail(false,null).SequenceEqual(["--start"]),
            "ordinary resume and new start do not accept manual completion implicitly");
        Check(Target("127.0.0.1:16384")==null, "different device refused");
        foreach (var edit in new JObject { ["entered"]=false, ["finishing"]=false, ["turn"]=76, ["key"]="bad", ["done"]=true, ["scenario"]="larc" })
        {
            var bad = (JObject)state.DeepClone(); bad[edit.Key]=edit.Value;Write("state.json",bad);
            Check(Target()==null,"reject mismatched "+edit.Key);
        }
        state["key"]=new string('c',64);Write("state.json",state);
        Check(Target() is object changed && !first.Equals(changed), "key change invalidates confirmation");
        var flag=Path.Combine(root.FullName,"stop-after.flag");File.WriteAllText(flag,"");
        var stop=Target()!;
        Check((bool)stop.GetType().GetProperty("StopAfter")!.GetValue(stop)!, "stop after current is respected");
        Cancel(stop,true);
        File.Delete(flag);
        row["status"]="running";Write("series.json",series);
        Check(Target()==null,"running row refused");
        row["status"]="completed";
        batch["started"]=2;batch["completed"]=1;batch["current_run_id"]="round-0002";
        ((JArray)batch["runs"]!).Add(new JObject { ["status"]="stopped", ["run_id"]="round-0002" });
        Write("series.json",series);
        Check(Target()==null,"missing second round cannot reuse first state");
        root.CreateSubdirectory("round-0002");state["key"]=new string('d',64);Write("round-0002/state.json",state);
        var second=Target()!;
        Check(Tail(true,second).SequenceEqual(["--resume","--manual-finish-round","2","--manual-finish-key",new string('d',64)])
            && (int)second.GetType().GetProperty("Total")!.GetValue(second)! == 2, "final round uses child state and original limit");
        Cancel(second,true);owner.Close();
        File.WriteAllText(Path.Combine(root.FullName,"discarded.flag"),"");
        Check(Target()==null,"discarded series refused");
    }
    finally { temp.Delete(recursive:true); }
    return 0;
}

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
