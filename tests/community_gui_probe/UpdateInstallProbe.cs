using System.Reflection;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

// Exercise the panel and the restart handoff without a network, device or real helper.
internal static class UpdateInstallProbe
{
    private static T Named<T>(Control root, string name) where T : Control =>
        root.GetLogicalDescendants().OfType<T>().Single(c => c.Name == name);

    private static void Expect(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
        Console.WriteLine("PASS " + message);
    }

    public static async Task Run(string root)
    {
        var ready = false;
        var running = true;
        var offline = false;
        var restart = false;
        var close = false;
        var downloads = 0;
        var installs = 0;
        var ticket = Path.Combine(root,"ticket.json");
        var helper = Path.Combine(root,"simulated-helper");
        File.WriteAllText(helper, "");
        var info = new JObject {
            ["ok"]=true, ["status"]="service_info", ["channel"]="preview",
            ["base_url"]=MaaUmaActivationView.DefaultServiceUrl,
            ["download_source"]="auto", ["retryable_ticket"]=null, ["pending_rollback_ticket"]=null
        };
        Task<JObject> Service(JObject request)
        {
            switch ((string?)request["action"])
            {
                case "info":
                    info["prepared_ticket"]=ready?ticket:null;
                    info["prepared_version"]=ready?"0.8.9":null;
                    return Task.FromResult(info);
                case "prepare_update":
                    downloads++;
                    ready=true;
                    return Task.FromResult(new JObject {
                        ["ok"]=true, ["status"]="prepared", ["ticket"]=ticket, ["version"]="0.8.9"
                    });
                case "install":
                    Expect((string?)request["ticket"]==ticket,"install receives the restored ticket");
                    if (++installs==1) running=true; // Another task starts before the restart.
                    return Task.FromResult(new JObject {
                        ["ok"]=true, ["helper_executable"]=helper, ["helper_script"]=helper,
                        ["helper_arguments"]=new JArray(helper)
                    });
                default: throw new InvalidOperationException("Unexpected service call");
            }
        }

        MaaUmaActivationView Create()=>new(root,Service,
            ()=>offline?Task.FromException<bool>(new IOException()):Task.FromResult(!running),
            _=>restart=true, ()=>close=true);
        var view=Create();
        var install=Named<Button>(view,"MaaUmaInstallUpdate");
        var notice=Named<Border>(view,"MaaUmaInstallNotice");
        var reason=Named<TextBlock>(view,"MaaUmaInstallReason");
        var recheck=Named<Button>(view,"MaaUmaRecheckIdle");
        var tick=typeof(MaaUmaActivationView).GetMethod("UpdateIdle",BindingFlags.Instance|BindingFlags.NonPublic)!;
        await view.RefreshInfo();
        Expect(!notice.IsVisible && !install.IsEnabled,"no prepared download at startup");
        await view.PrepareUpdate();
        Expect(notice.IsVisible && reason.Text!.Contains("任务") && recheck.IsEnabled && !install.IsEnabled,
            "download complete displays the task blocker");
        await view.Install();
        Expect(installs==0 && !restart,"no helper while a task is active");
        offline=true;
        recheck.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Expect(!install.IsEnabled && reason.Text!.Contains("无法确认"),"state read failure is visible");
        offline=false;
        running=false;
        await (Task)tick.Invoke(view,null)!;
        Expect(install.IsEnabled && !recheck.IsVisible && downloads==1 && !restart,
            "idle tick enables install without downloading or restarting");

        view=Create();
        install=Named<Button>(view,"MaaUmaInstallUpdate");
        await view.RefreshInfo();
        Expect(install.IsEnabled && Named<TextBlock>(view,"MaaUmaInstallState").Text!.Contains("0.8.9")
            && downloads==1,"reopening the panel restores the prepared update");
        var source=Named<ComboBox>(view,"MaaUmaDownloadSource");
        source.SelectedIndex=1;
        Expect(!install.IsEnabled && Named<TextBlock>(view,"MaaUmaInstallReason").Text!.Contains("保存"),
            "dirty update settings explain the blocked install");
        source.SelectedIndex=0;
        Expect(install.IsEnabled,"reverting settings keeps the ticket");
        await view.Install();
        Expect(!restart && !close && !install.IsEnabled && installs==1,"new task blocks restart after helper preparation");
        running=false;
        await (Task)tick.Invoke(view,null)!;
        await view.Install();
        Expect(restart && close && downloads==1 && installs==2,"explicit retry launches helper and closes panel");

        view=Create();
        await view.RefreshInfo();
        ready=false;
        await view.RefreshInfo();
        Expect(!Named<Button>(view,"MaaUmaInstallUpdate").IsEnabled
            && Named<TextBlock>(view,"MaaUmaInstallReason").Text!.Contains("重新获取"),
            "expired ticket offers a new check");
        info["pending_rollback_ticket"]="rollback";
        ready=true;
        await view.RefreshInfo();
        Expect(!Named<Button>(view,"MaaUmaInstallUpdate").IsEnabled
            && Named<Button>(view,"MaaUmaRepairUpdateState").IsEnabled,"pending rollback has priority");

        var locks=Path.Combine(root,"backend","runs","device-occupancy");
        Directory.CreateDirectory(locks);
        var path=Path.Combine(locks,"127.0.0.1_16416.lock");
        File.WriteAllText(path,"0");
        var deviceBlock=typeof(MaaUmaActivationView).GetMethod("DeviceBlock",BindingFlags.NonPublic|BindingFlags.Static)!;
        string? ReadLock()=>(string?)deviceBlock.Invoke(null,new object[]{root,false});
        using (File.Open(path,FileMode.Open,FileAccess.ReadWrite,FileShare.None))
            Expect(ReadLock()?.Contains("16416")==true,"lock notice names the occupied port");
        Expect(ReadLock()==null,"unlocked leftover files do not block install");
    }
}
