using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Avalonia.Controls;
using Avalonia.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class MaaUmaActivationView
{
    private async Task UpdateIdle(){try{currentIdle=await idle();}catch{currentIdle=false;}Buttons();}
    internal static bool HasLockedDeviceOccupancyFile(string packageRoot, bool includeGlobalLocks = true)
    {
        if(string.IsNullOrWhiteSpace(packageRoot))return false;
        var folders=new System.Collections.Generic.List<string>
        {
            Path.Combine(packageRoot,"backend","runs","device-occupancy"),
            Path.Combine(packageRoot,"pacer","backend","runs","device-occupancy"),
            Path.Combine(packageRoot,"temp","UmaSuite","device-locks"),
        };
        if(includeGlobalLocks)
        {
            var lockBase=Environment.GetEnvironmentVariable("UMA_PUBLIC_LOCK_ROOT");
            if(string.IsNullOrWhiteSpace(lockBase))
                lockBase=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if(!string.IsNullOrWhiteSpace(lockBase))
                folders.Add(Path.Combine(lockBase,"UmaSuite","device-locks"));
        }
        foreach(var folder in folders)
        {
            if(!Directory.Exists(folder))continue;
            string[] locks;
            try{locks=Directory.GetFiles(folder,"*.lock");}
            catch{continue;}
            foreach(var file in locks)
            {
                try
                {
                    using var fs=new FileStream(file,FileMode.Open,FileAccess.ReadWrite,FileShare.ReadWrite);
#pragma warning disable CA1416 // An unsupported byte-range lock is treated as occupied by the catch below.
                    if(fs.Length>0){fs.Lock(0,1);fs.Unlock(0,1);}
#pragma warning restore CA1416
                }
                catch (FileNotFoundException)
                {
                    // The owner removed this lock after it was enumerated.
                }
                catch (DirectoryNotFoundException)
                {
                    // The lock directory disappeared before it could be checked.
                }
                catch(IOException){return true;}
                catch{return true;}
            }
        }
        return false;
    }

    private static Task<bool> RuntimeIdle()=>RuntimeIdleForRoot(AppContext.BaseDirectory);
    private static async Task<bool> RuntimeIdleForRoot(string packageRoot)
    {
        try {
            if(HasLockedDeviceOccupancyFile(packageRoot))return false;
            if(Instances.InstanceTabBarViewModel.Tabs.Any(x=>x.IsRunning || x.TaskQueueViewModel?.IsRunning==true))return false;
            if(AdditionalIdleCheck!=null)return await AdditionalIdleCheck();
            return await UmaPacerBridge.AreAllActiveIdleAsync();
        }catch{return false;}
    }
    public static async Task RefreshNotificationCapabilities()
    {
        if(!Directory.Exists(Path.Combine(AppContext.BaseDirectory,"pacer")))return;
        if(!await NotificationCapabilityFlight.WaitAsync(0))return;
        try {
            // Capability inspection only; unlike RefreshInfo this cannot prepare
            // or download a component while the notification page is opened.
            var result=await new SuiteClient(AppContext.BaseDirectory).Request(new JObject {["action"]="info"});
            var products=result["products"];
            var authorized=products is JArray list&&list.Values<string>().Contains("uma-cut")
                ||products is JObject map&&map["uma-cut"] is JToken right&&right.Type is not (JTokenType.Null or JTokenType.Boolean)
                ||products is JObject flags&&flags["uma-cut"]?.Type==JTokenType.Boolean&&(bool)flags["uma-cut"]!;
            var modules=result["installed_modules"]??result.Obj("modules").Val("components");
            var installed=modules is JArray entries&&entries.Values<string>().Any(x=>x is "pacer" or "uma-cut")
                ||modules is JObject installedMap&&installedMap["pacer"] is JToken entry&&entry.Type is not (JTokenType.Null or JTokenType.Boolean)
                ||modules is JObject booleanMap&&booleanMap["pacer"]?.Type==JTokenType.Boolean&&(bool)booleanMap["pacer"]!;
            PrivateEventsAvailable=(bool?)result["ok"]!=false&&authorized&&installed;
            CapabilitiesChanged?.Invoke();
        }catch {PrivateEventsAvailable=false;CapabilitiesChanged?.Invoke();}
        finally {NotificationCapabilityFlight.Release();}
    }

    public async Task RefreshInfo()
    {
        if(busy)return;var allowAutomaticPrepare=SettingsSaved;Busy(true);
        cacheCleanupStatus.Text="更新缓存：正在检查旧更新暂存…";cacheCleanupStatus.IsVisible=true;
        try {
            var result=await request(new JObject {["action"]="info",["maintenance"]=true});Apply(result);
            if(allowAutomaticPrepare && (bool?)result["ok"]==true && SettingsSaved && pacerAuthorized && !pacerInstalled && ticket==null && !autoPrepared){
                autoPrepared=true;Apply(await RequestPreparation(new JObject {["action"]="prepare_pacer"}));
            }
        }catch{message.Text="版本信息读取未完成，可以重试；当前程序与任务未修改。";cacheCleanupStatus.Text="更新缓存：未取得本次清理结果，是否完成尚未确认。";}
        finally{Busy(false);await UpdateIdle();}
    }
    public async Task Configure()
    {
        if(busy)return;Busy(true);ticket=null;
        try {
            var result=await request(new JObject {["action"]="configure",["base_url"]=(address.Text??"").Trim(),["channel"]=SelectedChannel,["download_source"]=SelectedDownloadSource});
            Apply(result);autoPrepared=false;
            if((bool?)result["ok"]==true)Apply(await request(new JObject {["action"]="info"}));
        }
        catch{message.Text="设置保存未确认，请检查后重试。";}finally{Busy(false);await UpdateIdle();}
    }
    public async Task Activate()
    {
        if(busy || !SettingsSaved || string.IsNullOrWhiteSpace(code.Text) || !ActivationFlight.Wait(0))return;
        Busy(true);autoPrepared=true;ticket=null;
        var input=new JObject {["action"]="activate",["invite_code"]=(code.Text??"").Trim()};code.Text="";
        message.Text="正在确认激活并准备内容，请稍候。";
        try {
            var result=await RequestPreparation(input);Apply(result,displayMessage:false);
            // Never display an activation response that could echo a personal code.
            message.Text=(bool?)result["ok"]==true ? ticket!=null ? "激活已完成，内容已准备；停止任务后可安装并重开。"
                : result.Obj("component").Bool("ok")==false ? "激活已完成，下载未完成；可用“检查并准备更新”重试。" : "激活已完成，状态已更新。"
                : MaaUmaUpdateConnectivity.FailureText(result) is { Length:>0 } failure ? failure
                : "激活未完成，请检查激活码或更新设置后重试。";
        }catch{message.Text="激活结果未确认，请先刷新状态；不会自动重复提交激活码。";}
        finally{input.Remove("invite_code");ActivationFlight.Release();Busy(false);await UpdateIdle();}
    }
    public async Task CheckConnectivity()
    {
        if(busy||!SettingsSaved)return;Busy(true);
        message.Text="正在检查版本服务与下载连接；不会修改设置、授权或安装。";
        try {message.Text=MaaUmaUpdateConnectivity.DiagnosticText(await request(new JObject {["action"]="check_update_connectivity"}));}
        catch {message.Text="网络检查未完成；当前设置、授权和安装未修改。";}
        finally {Busy(false);}
    }
    public async Task PrepareUpdate()
    {
        if(busy || !SettingsSaved)return;Busy(true);ticket=null;
        message.Text="正在准备更新，可切换到其它页面。";
        try {Apply(await RequestPreparation(new JObject {["action"]="prepare_update"}));}
        catch{message.Text="更新准备未确认，可以重试；当前安装未被替换。";}finally{Busy(false);await UpdateIdle();}
    }
    private void DrainPreparationProgress()
    {
        while(preparationEvents.TryDequeue(out var item)) {
            try {downloadProgress.Accept(item.Invocation,item.Event);}
            catch (Exception)
            {
                // One failed progress display must not discard later updates.
            }
        }
        try {Buttons();}
        catch (Exception)
        {
            // The next refresh reapplies the button state.
        }
    }
    private async Task<JObject> RequestPreparation(JObject input)
    {
        var invocation=Guid.NewGuid();
        try {downloadProgress.Begin(invocation);Buttons();}
        catch (Exception)
        {
            // The preparation request can start even if its progress display is unavailable.
        }
        void Receive(JObject value)
        {
            try
            {
                preparationEvents.Enqueue((invocation, (JObject)value.DeepClone()));
                Dispatcher.UIThread.Post(DrainPreparationProgress);
            }
            catch (Exception)
            {
                // Progress delivery is optional while the dispatcher is shutting down.
            }
        }
        try {
            var result=progressRequest==null?await request(input):await progressRequest(input,Receive);
            try {DrainPreparationProgress();downloadProgress.End(invocation,result);Buttons();}
            catch (Exception)
            {
                // The backend result is authoritative even if the final repaint fails.
            }
            return result;
        }
        catch
        {
            try
            {
                DrainPreparationProgress();
                downloadProgress.Fail(invocation);
                Buttons();
            }
            catch (Exception)
            {
                // Preserve the original preparation exception if painting its failure also fails.
            }

            throw;
        }
    }

    private string OwnedPath(JObject result,string name)
    {
        var text=(string?)result[name];if(string.IsNullOrWhiteSpace(text))throw new IOException();
        var path=Path.GetFullPath(text);var prefix=root.TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar)+Path.DirectorySeparatorChar;
        if(!path.StartsWith(prefix,StringComparison.OrdinalIgnoreCase) || !File.Exists(path))throw new IOException();
        return path;
    }
    public async Task Install()
    {
        if(busy || ticket==null || !SettingsSaved)return;Busy(true);
        try {
            if(!await idle()){message.Text="仍有任务运行或状态未确认，请全部停止后安装。";return;}
            var result=await request(new JObject {["action"]="install",["ticket"]=ticket,["parent_pid"]=Environment.ProcessId});
            if((bool?)result["ok"]!=true){message.Text="安装准备未确认，当前程序仍保留。";return;}
            if(!await idle()){message.Text="任务状态发生变化，尚未启动安装助手；请停止全部任务后重试。";return;}
            await UmaPacerBridge.StopAllForUpdateAsync(TimeSpan.FromSeconds(10));
            if(result["helper_arguments"] is not JArray arguments || arguments.Any(x=>x.Type!=JTokenType.String))throw new IOException();
            var executable=OwnedPath(result,"helper_executable");
            var script=(string?)result["helper_script"] ?? arguments.Values<string>().FirstOrDefault(x=>x?.EndsWith(".py",StringComparison.OrdinalIgnoreCase)==true);
            _=OwnedPath(new JObject {["script"]=script},"script");
            var working=root;
            if((string?)result["helper_working_directory"] is string directory) {
                working=Path.GetFullPath(directory);
                if(!working.StartsWith(root.TrimEnd(Path.DirectorySeparatorChar)+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase) || !Directory.Exists(working))throw new IOException();
            }
            var info=new ProcessStartInfo(executable){WorkingDirectory=working,UseShellExecute=false,CreateNoWindow=true};
            foreach(var argument in arguments.Values<string>())info.ArgumentList.Add(argument!);
            info.Environment["DOTNET_ROOT"]=Path.Combine(root,"dotnet");
            launch(info);if(TopLevel.GetTopLevel(this) is Window window)window.IsEnabled=false;exit();
        }catch{message.Text="独立安装助手尚未确认，当前程序没有退出或替换。";}
        finally{Busy(false);}
    }

    public async Task RepairRollback()
    {
        if(busy || string.IsNullOrWhiteSpace(pendingRollbackTicket) || !SettingsSaved)return;
        Busy(true);
        message.Text="正在恢复未完成的更新状态，请稍候…";
        try {
            if(!await idle()){message.Text="仍有任务运行或状态未确认，请全部停止后修复。";return;}
            var result=await request(new JObject {["action"]="rollback",["ticket"]=pendingRollbackTicket});
            if((bool?)result["ok"]==true) {
                pendingRollbackTicket=null;
                message.Text="已恢复更新前的稳定状态，可以重新检查更新。";
                try {
                    var info=await request(new JObject {["action"]="info",["maintenance"]=false});
                    Apply(info, displayMessage:false);
                }
                catch (Exception failure)
                {
                    LoggerHelper.Warning($"Could not refresh activation status after rollback: {failure.GetType().Name}");
                }
            } else {
                message.Text=MaaUmaUpdateConnectivity.FailureText(result) is { Length:>0 } failure ? failure : "更新状态恢复未完成，请停止全部任务后重试。";
            }
        }catch{message.Text="更新状态恢复失败，请先停止所有任务后重试。";}
        finally{Busy(false);await UpdateIdle();}
    }

    private sealed class SuiteClient(string root)
    {
        private readonly SemaphoreSlim gate=new(1,1);
        public Task<JObject> Request(JObject input)=>RequestCore(input,null);
        public Task<JObject> RequestWithProgress(JObject input,Action<JObject> progress)=>
            RequestCore(input,(string?)input["action"] is "activate" or "prepare_update" or "prepare_pacer"?progress:null);
        private async Task<JObject> RequestCore(JObject input,Action<JObject>? progress)
        {
            await gate.WaitAsync();
            try {
                var python=Path.Combine(root,"runtime","python.exe");var script=Path.Combine(root,"backend","scripts","maauma_service.py");
                var info=new ProcessStartInfo(python){WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardInputEncoding=new UTF8Encoding(false),StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
                foreach(var arg in new[]{"-B","-X","utf8",script,"--root",root})info.ArgumentList.Add(arg);
                if(progress!=null)info.ArgumentList.Add("--progress-jsonl");
                info.Environment["DOTNET_ROOT"]=Path.Combine(root,"dotnet");
                using var process=Process.Start(info) ?? throw new IOException();
                using var timeout=new CancellationTokenSource(TimeSpan.FromHours(2));
                var response=MaaUmaUpdateProgressPipe.ReadResponseAsync(process.StandardOutput,process.StandardError,progress,timeout.Token);
                await process.StandardInput.WriteAsync(input.ToString(Formatting.None));process.StandardInput.Close();
                input.Remove("invite_code");
                try
                {
                    await process.WaitForExitAsync(timeout.Token);
                }
                catch (OperationCanceledException)
                {
                    try
                    {
                        process.Kill(true);
                    }
                    catch (Exception failure)
                    {
                        LoggerHelper.Warning($"Could not terminate the timed-out update service: {failure.Message}");
                    }

                    throw new IOException();
                }
                return await response;
            }finally{gate.Release();}
        }
    }
}
