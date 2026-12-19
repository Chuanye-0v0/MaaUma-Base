using System.Diagnostics;
using System.Reflection;
using MFAAvalonia.Helper;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

// Stand-in stdio peer. This process never loads a device or any player data.
internal static class UpdateIdleProbe
{
    private static void Check(bool ok, string label)
    {
        if (!ok) throw new InvalidOperationException(label);
        Console.WriteLine("PASS " + label);
    }

    public static int Host()
    {
        var state="idle";
        var checks=0;
        while (Console.ReadLine() is { } line)
        {
            var input=JObject.Parse(line);
            var action=(string?)input["action"];
            if (action=="set") state=(string)input["state"]!;
            var check=(bool?)input["update_check"]==true;
            if (check)
            {
                if (action!="snapshot" || input.ContainsKey("endpoint")) return 5;
                checks++;
                if (state=="delayed")
                {
                    File.WriteAllText("waiting","1");
                    if (!SpinWait.SpinUntil(()=>File.Exists("release"),TimeSpan.FromSeconds(10))) return 6;
                }
            }
            var reply=new JObject {
                ["ok"]=true, ["request_id"]=input["request_id"],
                ["result"]=new JObject {
                    ["mode"]=check?"cut":"career", ["check"]=check, ["count"]=checks,
                    ["control"]=new JObject { ["state"]=state=="tap"?"stopped":state, ["tap_in_flight"]=state=="tap" },
                    ["closing"]=state=="closing"
                }
            };
            Console.WriteLine(reply.ToString(Formatting.None));
            if (action=="exit") return 0;
        }
        return 0;
    }

    public static async Task Run()
    {
        var root=Directory.CreateTempSubdirectory("pacer-update-check-");
        int launches=0, notices=0;
        ProcessStartInfo Launch()
        {
            launches++;
            var child=new ProcessStartInfo(Environment.ProcessPath!);
            if (Path.GetFileNameWithoutExtension(child.FileName).Equals("dotnet",StringComparison.OrdinalIgnoreCase))
                child.ArgumentList.Add(Assembly.GetExecutingAssembly().Location);
            child.ArgumentList.Add("--update-probe-host");
            return child;
        }
        var bridge=new UmaPacerBridge(root.FullName,Launch,allowCareer:true);
        var wrapper=new MaaUmaSharedConnectionBridge(root.FullName,bridge,()=>throw new Exception("unexpected device selection"));
        bridge.SnapshotReceived+=_=>notices++;
        const BindingFlags flags=BindingFlags.NonPublic|BindingFlags.Instance;
        var proc=typeof(UmaPacerBridge).GetField("process",flags)!;
        Task<JObject> Set(string state)=>bridge.Request(new JObject {["action"]="set", ["state"]=state});
        try
        {
            File.WriteAllText(Path.Combine(root.FullName,"portable_config.json"),"{broken");
            Check(await wrapper.CheckRuntimeIdle() && await UmaPacerBridge.AreAllActiveIdleAsync() && launches==0,
                "no process, missing device and invalid config do not launch a host");
            await Set("idle");
            var child=(Process)proc.GetValue(bridge)!;
            Check(await UmaPacerBridge.ActiveUpdateBlockAsync()==null && await wrapper.CheckRuntimeIdle(),
                "idle host accepts checks without a device");
            Check(notices==1 && bridge.DefaultMode=="career" && wrapper.RuntimeState=="idle",
                "update queries preserve the selected mode and do not publish snapshots");
            foreach (var (state,text) in new[]{
                ("running","正在运行"),("starting","正在运行"),("resume_requested","正在运行"),
                ("paused","暂停"),("pause_requested","暂停"),("stop_requested","收尾"),("tap","收尾"),
                ("closing","收尾"),("unresponsive","响应"),("unknown","无法确认")})
            {
                await Set(state);
                Check((await UmaPacerBridge.ActiveUpdateBlockAsync())?.Contains(text)==true, state+" blocks with guidance");
            }
            await Set("stopped");
            Check(await UmaPacerBridge.AreAllActiveIdleAsync(),"stopped host allows updates");

            // Deliberately exceed one status timeout. Even the lowest normal
            // snapshot reset threshold must not turn this into a kill request.
            typeof(UmaPacerBridge).GetProperty("MaxConsecutiveSnapshotTimeouts",flags)!.SetValue(bridge,1);
            typeof(UmaPacerBridge).GetProperty("UpdateCheckTimeout",flags)!.SetValue(bridge,TimeSpan.FromMilliseconds(400));
            var before=await Set("delayed");
            var noticeCount=notices;
            var pending=UmaPacerBridge.ActiveUpdateBlockAsync();
            Check(await UmaPacerBridge.ActiveUpdateBlockAsync()!=null && !pending.IsCompleted,
                "overlapping polls do not wait behind the first request");
            Check((await pending)?.Contains("响应")==true && File.Exists(Path.Combine(root.FullName,"waiting")),
                "slow status check returns an actionable timeout");
            Check(!await UmaPacerBridge.AreAllActiveIdleAsync() && !child.HasExited && launches==1,
                "repeated checks leave the slow host running");
            File.WriteAllText(Path.Combine(root.FullName,"release"),"1");
            var ordinary=await bridge.Request(new JObject {["action"]="snapshot"});
            Check((bool?)ordinary["check"]==false && (int?)ordinary["count"]==(int?)before["count"]+1
                  && notices==noticeCount+1 && bridge.DefaultMode=="career",
                  "late reply drained exactly once before the normal UI snapshot");
            await Set("idle");
            Check(await wrapper.CheckRuntimeIdle() && launches==1,"responsive host recovers without restart");
            await bridge.Request(new JObject {["action"]="exit"});
            await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(5));
            Check(await wrapper.CheckRuntimeIdle() && launches==1,"exited host is never relaunched by maintenance");
        }
        finally
        {
            if (proc.GetValue(bridge) is Process child && !child.HasExited)
            {
                File.WriteAllText(Path.Combine(root.FullName,"release"),"1");
                child.StandardInput.Close();
                await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(5));
            }
            root.Delete(recursive:true);
        }
    }
}
