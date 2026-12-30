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
        await MirrorOptions(root);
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

    private static async Task MirrorOptions(string root)
    {
        const string sample = "offline-fixture";
        const string field = "mirrorchyan_cdk";
        const string preferFull = "mirrorchyan_prefer_full";
        const string preferIncremental = "mirrorchyan_prefer_incremental";
        static bool DefaultOrder(JObject payload) =>
            !payload.ContainsKey(preferFull) && !payload.ContainsKey(preferIncremental);
        var info = new JObject {
            ["ok"]=true, ["status"]="service_info", ["channel"]="preview", ["download_source"]="auto"
        };
        var response = new JObject { ["ok"]=true, ["status"]="current" };
        var diagnostics = new JObject { ["checks"]=new JArray {
            new JObject { ["phase"]="public_catalog", ["route"]="system", ["ok"]=true },
            new JObject { ["phase"]="public_github_download", ["route"]="system", ["ok"]=false, ["cause"]="timeout", ["url"]=sample },
            new JObject { ["phase"]="public_cos_download", ["route"]="direct", ["ok"]=true },
            new JObject { ["phase"]=sample, ["route"]="system", ["ok"]=false }
        }};
        var received = new List<JObject>();
        Task<JObject> Service(JObject request)
        {
            received.Add((JObject)request.DeepClone());
            return Task.FromResult((string?)request["action"] switch {
                "info"=>info,
                "configure"=>new JObject { ["ok"]=true, ["status"]="configured" },
                "check_update_connectivity"=>diagnostics,
                "prepare_update"=>response,
                _=>throw new InvalidOperationException("Unexpected request")
            });
        }

        var view = new MaaUmaActivationView(root,Service,()=>Task.FromResult(true));
        var source = Named<ComboBox>(view,"MaaUmaDownloadSource");
        Expect(source.ItemCount==3 && source.SelectedIndex==0 &&
               (string?)source.SelectedItem=="自动（GitHub 优先，COS 备用）","community defaults to GitHub with COS fallback");
        var other = new MaaUmaActivationView(Path.Combine(root,"non-community"),Service,()=>Task.FromResult(true));
        Expect((string?)Named<ComboBox>(other,"MaaUmaDownloadSource").SelectedItem=="自动（国内优先）" &&
               !other.GetLogicalDescendants().OfType<Expander>().Any(c=>c.Name=="MaaUmaMirrorOption"),
               "other editions keep their original routes and have no Mirror input");
        var option = Named<Expander>(view,"MaaUmaMirrorOption");
        var cdk = Named<TextBox>(view,"MaaUmaMirrorCdk");
        var oneTime = Named<CheckBox>(view,"MaaUmaMirrorFull");
        var incremental = Named<CheckBox>(view,"MaaUmaMirrorIncremental");
        Expect(incremental.IsChecked!=true && !incremental.IsEnabled &&
               incremental.Content is TextBlock {Text: {} wording} && wording.Contains("消耗下载次数") && wording.Contains("完整包"),
               "incremental mode defaults off and warns about full downloads and quota");
        Expect(oneTime.IsChecked!=true && !oneTime.IsEnabled, "full download defaults off");
        Expect((string?)option.Header=="Mirror 酱下载加速（可选）" && cdk.MaxLength==256
               && cdk.Watermark!.Contains("免费更新"), "Mirror CDK is optional and scoped to downloads");
        var notice = Named<TextBlock>(view,"MaaUmaMirrorNotice");
        await view.RefreshInfo();
        Expect(!option.IsVisible && !notice.IsVisible,"no optional download entry without a configured service");
        info["mirrorchyan_available"]=true;
        await view.RefreshInfo();
        Expect(option.IsVisible && !option.IsExpanded && cdk.PasswordChar!='\0' && !cdk.IsUndoEnabled,
            "optional download input is collapsed, masked and has no undo history");
        option.IsExpanded=true;
        cdk.Text=sample;
        incremental.IsChecked=true;
        option.IsExpanded=false;
        Expect(string.IsNullOrEmpty(cdk.Text) && incremental.IsChecked!=true,"collapsing discards temporary input and priority");
        option.IsExpanded=true;
        cdk.Text="  ";
        await view.PrepareUpdate();
        Expect(!received.Last().ContainsKey(field) && DefaultOrder(received.Last()) && !notice.IsVisible,
               "blank entry keeps ordinary updates");
        option.IsExpanded=true;
        cdk.Text=sample;
        await view.CheckConnectivity();
        var report=Named<TextBlock>(view,"MaaUmaUpdateStatus").Text!;
        Expect(report.Contains("GitHub 文件：连接超时") && report.Contains("腾讯云文件：可用") &&
               report.Contains("单项失败") && !report.Contains(sample) && !received.Last().ContainsKey(field),
               "diagnostics distinguish GitHub timeout from reachable COS without secrets or raw URLs");
        var safe=new JObject();
        MaaUmaUpdateConnectivity.CopyProgress(new JObject {["network_phase"]="public_github_download",
            ["network_status"]="requesting",["url"]=sample},safe);
        Expect(MaaUmaUpdateConnectivity.ProgressText(safe).Contains("GitHub") && !safe.ContainsKey("url"),
               "GitHub connection progress is named without exposing the signed link");
        await view.Configure();
        Expect(!received.Any(r=>r.ContainsKey(field)),"saving settings and refreshing do not send a download code");
        option.IsExpanded=true;
        cdk.Text=" "+sample+" ";
        incremental.IsChecked=true;
        oneTime.IsChecked=true;
        Expect(incremental.IsChecked==false,"selecting a full package cancels incremental priority");
        response=new JObject { ["ok"]=true, ["status"]="prepared", ["mirrorchyan_status"]="used",
                               ["mirrorchyan_update_type"]="full", ["ticket"]="fixture" };
        await view.PrepareUpdate();
        Expect((string?)received.Last()["action"]=="prepare_update" && (string?)received.Last()[field]==sample &&
               (bool?)received.Last()[preferFull]==true && !received.Last().ContainsKey(preferIncremental) && oneTime.IsChecked!=true &&
               string.IsNullOrEmpty(cdk.Text) && !option.IsExpanded && notice.IsVisible &&
               notice.Text!.Contains("完整包") && !notice.Text.Contains(sample),
            "one explicit update passes the trimmed code and clears the field");
        await view.PrepareUpdate();
        Expect(!received.Last().ContainsKey(field) && DefaultOrder(received.Last())
               && !notice.IsVisible,"retry neither reuses the code nor retains the previous result");
        foreach(var (type,label) in new[]{("incremental","增量包"), ("full","完整包"), (sample,"更新包")})
        {
            option.IsExpanded=true;
            cdk.Text=sample;
            oneTime.IsChecked=true;
            incremental.IsChecked=true;
            Expect(oneTime.IsChecked==false,"selecting incremental priority cancels a full package request");
            response["mirrorchyan_update_type"]=type;
            await view.PrepareUpdate();
            Expect((string?)received.Last()[field]==sample && (bool?)received.Last()[preferIncremental]==true &&
                   !received.Last().ContainsKey(preferFull) && incremental.IsChecked!=true && string.IsNullOrEmpty(cdk.Text)
                   && notice.IsVisible && notice.Text!.Contains(label) && !notice.Text.Contains(sample),
                   "one-shot Mirror priority reports only the actual verified package type: "+label);
        }
        foreach (var (status,reason,copy) in new[] {
            ("not_needed","","未使用"), ("fallback","credential","CDK"), ("fallback","limit","次数"),
            ("fallback","mismatch","不符"), ("fallback","unavailable","免费渠道") })
        {
            option.IsExpanded=true;
            cdk.Text=sample;
            incremental.IsChecked=true;
            response["mirrorchyan_status"]=status;
            response["mirrorchyan_reason"]=reason;
            await view.PrepareUpdate();
            Expect(notice.IsVisible && notice.Text!.Contains(copy) && !notice.Text.Contains(sample),
                   "optional download result "+status+" "+reason);
        }
        option.IsExpanded=true;
        cdk.Text=sample;
        incremental.IsChecked=true;
        response=new JObject { ["ok"]=false, ["mirrorchyan_status"]="fallback" };
        await view.PrepareUpdate();
        Expect(string.IsNullOrEmpty(cdk.Text) && incremental.IsChecked!=true && !notice.IsVisible &&
            !string.IsNullOrEmpty(Named<TextBlock>(view,"MaaUmaUpdateStatus").Text),
            "preparation errors remain visible without a stale acceleration result");
        option.IsExpanded=true;
        cdk.Text=sample;
        info["mirrorchyan_available"]=false;
        await view.RefreshInfo();
        Expect(!option.IsVisible && string.IsNullOrEmpty(cdk.Text),"unavailable capability discards pending input");
        info["mirrorchyan_available"]=true;
        foreach(var (index,id) in new[]{(1,"cos"),(2,"origin"),(0,"auto")}){
            source.SelectedIndex=index;
            info["download_source"]=id;
            await view.Configure();
            Expect((string?)received[^2]["download_source"]==id && source.SelectedIndex==index && option.IsVisible==(id=="auto"),
                   "saved source round-trips without overriding "+id);
        }
        if (!OperatingSystem.IsWindows()) return;
        info["download_source"]="auto";
        await view.RefreshInfo();
        option.IsExpanded=true;
        cdk.Text="  "+sample+"  ";
        var beforeSave=received.Count;
        Named<Button>(view,"MaaUmaMirrorSave").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        var path=Path.Combine(root,"mock-user","MaaUma","Updates","mirror-v1.dat");
        var bytes=File.ReadAllBytes(path);
        Expect(bytes.Length>sample.Length && !System.Text.Encoding.ASCII.GetString(bytes).Contains(sample)
            && received.Count==beforeSave && string.IsNullOrEmpty(cdk.Text),
            "explicit encrypted save clears text without a network request");
        var reopened=new MaaUmaActivationView(root,Service,()=>Task.FromResult(true));
        await reopened.RefreshInfo();
        var stored=Named<CheckBox>(reopened,"MaaUmaMirrorUseSaved");
        var expanded=Named<Expander>(reopened,"MaaUmaMirrorOption");
        var input=Named<TextBox>(reopened,"MaaUmaMirrorCdk");
        var full=Named<CheckBox>(reopened,"MaaUmaMirrorFull");
        var delta=Named<CheckBox>(reopened,"MaaUmaMirrorIncremental");
        response=new JObject {["ok"]=true,["status"]="current",["mirrorchyan_status"]="not_needed"};
        Expect(stored.IsChecked==true && !expanded.IsExpanded && string.IsNullOrEmpty(input.Text)
               && !received.Last().ContainsKey(field),"remembered code stays out of the UI and info request");
        await reopened.PrepareUpdate();
        Expect((string?)received.Last()[field]==sample && DefaultOrder(received.Last()),
            "reopened view keeps the saved code and prioritizes free patches");
        expanded.IsExpanded=true;
        Expect(delta.IsEnabled && !delta.IsChecked.GetValueOrDefault(),"stored subscription allows explicit incremental priority");
        delta.IsChecked=true;
        await reopened.PrepareUpdate();
        Expect((string?)received.Last()[field]==sample && (bool?)received.Last()[preferIncremental]==true &&
               !received.Last().ContainsKey(preferFull) && delta.IsChecked==false,"saved subscription priority applies once");
        await reopened.PrepareUpdate();
        Expect((string?)received.Last()[field]==sample && DefaultOrder(received.Last()),"retry returns to free patch priority");
        expanded.IsExpanded=true;
        input.Text="temporary";
        full.IsChecked=true;
        await reopened.PrepareUpdate();
        Expect((string?)received.Last()[field]=="temporary" && (bool?)received.Last()["mirrorchyan_prefer_full"]==true,
            "one-shot input overrides remembered value");
        await reopened.PrepareUpdate();
        Expect((string?)received.Last()[field]==sample && full.IsChecked!=true
            && !received.Last().ContainsKey("mirrorchyan_prefer_full"),"one-shot code and full preference expire together");
        expanded.IsExpanded=true;
        delta.IsChecked=true;
        stored.IsChecked=false;
        await reopened.PrepareUpdate();
        Expect(!received.Last().ContainsKey(field) && DefaultOrder(received.Last()) && File.Exists(path),
               "unchecking the saved subscription cancels priority without deleting the code");
        stored.IsChecked=true;
        expanded.IsExpanded=true;
        input.Text="invalid key";
        Named<Button>(reopened,"MaaUmaMirrorSave").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Expect(File.ReadAllBytes(path).SequenceEqual(bytes),"invalid replacement preserves old subscription");
        input.Text="replacement";
        Named<Button>(reopened,"MaaUmaMirrorSave").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        await reopened.PrepareUpdate();
        Expect((string?)received.Last()[field]=="replacement","replacement persists without exposing old value");
        info["download_source"]="cos";
        await reopened.RefreshInfo();
        await reopened.PrepareUpdate();
        Expect(!received.Last().ContainsKey(field),"an explicit free route never receives a remembered code");
        info["download_source"]="auto";
        info["mirrorchyan_available"]=false;
        await reopened.RefreshInfo();
        await reopened.PrepareUpdate();
        Expect(!received.Last().ContainsKey(field),"unavailable mirror never receives a remembered code");
        info["mirrorchyan_available"]=true;
        await reopened.RefreshInfo();
        File.WriteAllBytes(path, new byte[]{1,2,3});
        expanded.IsExpanded=true;
        delta.IsChecked=true;
        await reopened.PrepareUpdate();
        Expect(!received.Last().ContainsKey(field) && DefaultOrder(received.Last()) && Named<TextBlock>(reopened,"MaaUmaMirrorNotice").IsVisible,
            "unreadable ciphertext falls back without passing data");
        expanded.IsExpanded=true;
        Named<Button>(reopened,"MaaUmaMirrorForget").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        await reopened.PrepareUpdate();
        Expect(!File.Exists(path) && !stored.IsVisible && !received.Last().ContainsKey(field),
            "forget restores the ordinary update path");
        Expect(received.All(r=>(!r.ContainsKey(field) && DefaultOrder(r)) ||
               (r.ContainsKey(field) && (string?)r["action"]=="prepare_update" &&
               !(r.ContainsKey(preferFull) && r.ContainsKey(preferIncremental)))),
            "subscription and at most one priority can only appear on prepare_update with a code");
    }
}
