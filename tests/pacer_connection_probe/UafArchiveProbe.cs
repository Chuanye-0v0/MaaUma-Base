// Synthetic journals and headless controls only. No child, ADB or account access.
using System.Diagnostics;
using System.Reflection;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

internal sealed class UafArchiveProbe : IUmaPacerBridge
{
    public Task<JObject> Request(JObject request) => throw new InvalidOperationException("unexpected IPC");

    private static void Check(bool ok, string title)
    {
        if (!ok) throw new InvalidOperationException(title);
        Console.WriteLine("PASS " + title);
    }

    internal static void Run()
    {
        var temp = Directory.CreateTempSubdirectory("uaf-archive-");
        var prior = AppContext.BaseDirectory;
        try
        {
            AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY", temp.FullName + Path.DirectorySeparatorChar);
            new UafArchiveProbe().Verify(temp);
        }
        finally
        {
            AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY", prior);
            temp.Delete(recursive:true);
        }
    }

    private void Verify(DirectoryInfo temp)
    {
        const string serial = "127.0.0.1:65534", id = "65534-20261229-160000-000";
        var current = new UmaPacerContext(serial, false, false);
        var root = temp.CreateSubdirectory("pacer/runs/uaf-cn/" + id).FullName;
        var folder = Directory.CreateDirectory(Path.Combine(root, "round-0002")).FullName;
        var key = new string('b',64);
        var row = new JObject { ["status"]="running", ["run_id"]="round-0002" };
        var batch = new JObject { ["started"]=2, ["completed"]=1, ["max_careers"]=3,
            ["current_run_id"]="round-0002", ["runs"]=new JArray(new JObject {["run_id"]=id,["status"]="completed"},row) };
        var series = new JObject { ["schema"]="maauma.career.series.v1", ["endpoint"]=serial, ["plan_key"]=key, ["career_batch"]=batch };
        string FileIn(string n) => Path.Combine(root,n);
        void Save() => File.WriteAllText(FileIn("series.json"),series.ToString());
        Save();
        File.WriteAllText(Path.Combine(folder,"state.json"),"""{"entered":true,"turn":77,"skills_started":true}""");

        var view = new UmaPacerView(this, () => current, standaloneCutProfiles:true, pacerCenter:true);
        const BindingFlags fields = BindingFlags.Instance|BindingFlags.NonPublic;
        var type = typeof(UmaPacerView);
        T Get<T>(string k) => (T)type.GetField(k,fields)!.GetValue(view)!;
        void Set(string k, object? v) => type.GetField(k,fields)!.SetValue(view,v);
        void Render() => type.GetMethod("ApplyUafOverviewRender",fields)!.Invoke(view,[current]);
        // Exercise the full polling render. Calling the UAF renderer alone
        // cannot detect transient writes from the shared career renderer.
        void CheckSteadyActions(string phase)
        {
            var tick=type.GetMethod("Render",fields)!;
            void RefreshOnce()=>tick.Invoke(view,[current]);
            RefreshOnce();
            var changes=new List<string>();
            var names=new[]{"start","pause","afterHome","endUaf","stop","resumeWorkflowSnapshot"};
            var buttons=names.Select(Get<Button>).Append(view.GetLogicalDescendants().OfType<Button>()
                .First(b=>b.Name=="OpenBatchDetails")).ToArray();
            void Watch(object? sender,Avalonia.AvaloniaPropertyChangedEventArgs e)
            {
                if(e.Property.Name is "Content" or "IsVisible" or "IsEnabled" or "Background" or "Foreground"
                    or "BorderBrush" or "FontWeight" or "Padding" or "MinWidth")
                {
                    var index=Array.IndexOf(buttons,(Button)sender!);
                    changes.Add((index<names.Length?names[index]:"inspect")+"."+e.Property.Name);
                }
            }
            foreach(var b in buttons)b.PropertyChanged+=Watch;
            var states=new List<(string Label,bool Ready,bool Active)>();
            void Published(string label,bool ready,bool active)=>states.Add((label,ready,active));
            view.PrimaryRunStateChanged+=Published;
            try
            {
                for(var i=0;i<5;i++) RefreshOnce();
            }
            finally
            {
                view.PrimaryRunStateChanged-=Published;
                foreach(var b in buttons)b.PropertyChanged-=Watch;
            }
            Console.WriteLine($"{phase} 5 polls: {changes.Count} button changes, {states.Count} notifications; "+
                string.Join(", ",changes.GroupBy(k=>k).Select(group=>$"{group.Key}={group.Count()}")));
            Check(changes.Count==0 && states.Count==5 && states.Distinct().Count()==1 &&
                  states[0].Active==(Get<Process?>("uafProcess")!=null),
                  phase+" keeps action state stable between polls");
        }
        var stop = Get<Button>("stop");
        var pause = Get<Button>("pause");
        var action = Get<TextBlock>("action");
        view.SeparateSettingsPages();
        var selected = UmaWorkflowLibraryModel.CreateBlankBuild("离线",null);
        selected["purpose_id"]="direct_career";selected["scenario_id"]="uaf";
        selected["recipe"]!["setup"]!["character_id"]="101001";
        Get<UmaWorkflowLibraryView>("workflowLibrary").LoadLibrary(new JObject {
            ["schema_version"]=UmaWorkflowLibraryModel.SchemaV2, ["revision"]=0, ["builds"]=new JArray(selected),
            ["selected_build_id"]=selected["id"]!.DeepClone(), ["selected_mode_id"]="direct_career"
        }, new JObject());
        Set("submitting",true);
        var host = new Window { Content=view, Width=1100, Height=720 };
        host.Show();
        Dispatcher.UIThread.RunJobs();
        Get<DispatcherTimer>("timer").Stop();
        Set("submitting",false);
        using var inert = new Process();
        Set("uafActiveRun",root);
        Set("uafProcess",inert);
        Set("uafLiveLine","旧日志");
        Render();
        Check(stop.IsEnabled && (string?)stop.Content=="停止脚本" && pause.IsEnabled,"running control labels");
        Set("snapshot",JObject.Parse("""{"control":{"state":"idle"}}"""));
        CheckSteadyActions("UAF running");
        view.Submit("pause").GetAwaiter().GetResult();
        Check(File.Exists(FileIn("pause.flag")) && !pause.IsEnabled && stop.IsEnabled &&
            action.Text!.Contains("等当前步骤结束"),"pause pending overrides skill progress and allows stop");
        view.Submit("stop").GetAwaiter().GetResult();
        Check(File.Exists(FileIn("stop-after.flag")) && !stop.IsEnabled && action.Text!.Contains("正在停止"),
            "stop still available after pause, repeat submission disabled");
        Set("uafProcess",null); Set("uafPauseRequested",false); Set("uafStopRequested",false);
        Render();
        Check(stop.IsEnabled && (string?)stop.Content=="结束本轮" && !pause.IsEnabled,
            "orphaned running row can end without ADB");
        row["status"]="stopped"; Save(); Render();
        Check(stop.IsEnabled,"stopped row can end directly");
        CheckSteadyActions("UAF between runs");
        int calls=0;
        var pending = new TaskCompletionSource<bool>();
        Task<bool> Fake(ProcessStartInfo info)
        {
            calls++;
            Check(info.ArgumentList.Skip(4).SequenceEqual(["--serial",serial,"--run",id,"--round","2","--plan-key",key]) &&
                info.ArgumentList[0]=="-IB" && Path.GetFileName(info.ArgumentList[3])=="archive_uaf_run.py",
                "archive-only helper arguments");
            return pending.Task;
        }
        Task Archive() => (Task)type.GetMethod("ArchivePendingUafAsync",fields)!.Invoke(view,
            [new Func<ProcessStartInfo,Task<bool>>(Fake)])!;
        void Answer(bool yes)
        {
            var dialog=host.OwnedWindows.Single();
            var button=dialog.GetLogicalDescendants().OfType<Button>().Single(b=>(string?)b.Content==(yes?"确认结束本轮":"取消"));
            button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Dispatcher.UIThread.RunJobs();
        }
        var attempt=Archive(); Archive();
        Check(!stop.IsEnabled && !Get<Button>("resumeWorkflowSnapshot").IsEnabled && !Get<Button>("start").IsEnabled,
            "no concurrent continue, start or duplicate dialog");
        Answer(false);
        Check(attempt.IsCompletedSuccessfully && calls==0 && stop.IsEnabled,"cancel has no effect");
        attempt=Archive();series["plan_key"]=new string('c',64);Save();Answer(true);
        Check(calls==0 && attempt.IsCompletedSuccessfully,"plan changed during confirmation");
        series["plan_key"]=key;Save();Render();
        attempt=Archive();current=new UmaPacerContext("127.0.0.1:65533",false,false);Answer(true);
        Check(calls==0 && attempt.IsCompletedSuccessfully,"device switch cancels");
        current=new UmaPacerContext(serial,false,false);Render();
        attempt=Archive();current=new UmaPacerContext(serial,true,false);Answer(true);
        Check(calls==0 && attempt.IsCompletedSuccessfully && !stop.IsEnabled,"daily occupancy cancels");
        current=new UmaPacerContext(serial,false,false);Render();
        attempt=Archive();Answer(true);Archive();
        Check(calls==1 && !attempt.IsCompleted && !stop.IsEnabled,"pending archive is exclusive");
        pending.SetResult(false); Dispatcher.UIThread.RunJobs();
        Check(attempt.IsCompletedSuccessfully && stop.IsEnabled && action.Text!.Contains("未确认归档成功"),"failure stays recoverable");
        pending=new TaskCompletionSource<bool>();attempt=Archive();Answer(true);
        File.WriteAllText(FileIn("discarded.flag"),"test");
        pending.SetResult(true);Dispatcher.UIThread.RunJobs();
        Check(attempt.IsCompletedSuccessfully && calls==2 && !stop.IsEnabled && !Get<Button>("resumeWorkflowSnapshot").IsVisible
            && action.Text!.Contains("本轮已结束"),"successful archive hides pending actions");
        Check(JToken.DeepEquals(series,JObject.Parse(File.ReadAllText(FileIn("series.json")))) &&
            File.Exists(FileIn("pause.flag")) && File.Exists(FileIn("stop-after.flag")) &&
            File.Exists(Path.Combine(folder,"state.json")) && !Directory.Exists(FileIn("round-0003")),
            "preserve evidence, no completion or new round");
        host.Close();
    }
}
