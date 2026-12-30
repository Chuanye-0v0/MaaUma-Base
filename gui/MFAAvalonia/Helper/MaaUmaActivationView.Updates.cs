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
    private const string CheckingIdle = "正在检查运行状态…";
    private const string UnknownIdle = "暂时无法确认任务状态，面板会自动重试。";
    private string? idleBlock = CheckingIdle;
    private bool checkingIdle;
    private int idleRevision;

    private async Task UpdateIdle()
    {
        if (busy || checkingIdle) return;
        checkingIdle = true;
        recheck.IsEnabled=false;
        try { await CheckIdleAsync(); }
        finally { checkingIdle = false; Buttons(); }
    }

    private async Task<bool> CheckIdleAsync()
    {
        var revision = ++idleRevision;
        string? reason;
        try
        {
            reason = idleOverride == null
                ? await RuntimeBlockForRoot(root)
                : await idleOverride() ? null : "还有任务在运行或暂停中，请先停止任务。";
        }
        catch (Exception) { reason = UnknownIdle; }
        // A timer tick started before a request must not replace a newer check.
        if (revision != idleRevision) return false;
        idleBlock = reason;
        currentIdle = reason == null;
        Buttons();
        return currentIdle;
    }

    internal static bool HasLockedDeviceOccupancyFile(string packageRoot, bool includeGlobalLocks = true) =>
        DeviceBlock(packageRoot, includeGlobalLocks) != null;

    private static string? DeviceBlock(string packageRoot, bool includeGlobalLocks = true)
    {
        if (string.IsNullOrWhiteSpace(packageRoot)) return null;
        var folders = new System.Collections.Generic.List<string>
        {
            Path.Combine(packageRoot,"backend","runs","device-occupancy"),
            Path.Combine(packageRoot,"pacer","backend","runs","device-occupancy"),
            Path.Combine(packageRoot,"temp","UmaSuite","device-locks"),
        };
        if (includeGlobalLocks)
        {
            var lockBase = Environment.GetEnvironmentVariable("UMA_PUBLIC_LOCK_ROOT");
            if (string.IsNullOrWhiteSpace(lockBase))
                lockBase = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!string.IsNullOrWhiteSpace(lockBase))
                folders.Add(Path.Combine(lockBase,"UmaSuite","device-locks"));
        }
        const string inaccessible = "无法读取设备占用状态，请检查安装目录和本地数据目录的读写权限。";
        foreach (var folder in folders)
        {
            string[] locks;
            try { locks = Directory.GetFiles(folder,"*.lock"); }
            catch (DirectoryNotFoundException) { continue; }
            catch (UnauthorizedAccessException) { return inaccessible; }
            catch (IOException) { return inaccessible; }
            foreach (var file in locks)
            {
                // The lock files persist between tasks. Only a live lease blocks the update.
                try
                {
                    using var fs = new FileStream(file,FileMode.Open,FileAccess.ReadWrite,FileShare.ReadWrite);
#pragma warning disable CA1416
                    if (fs.Length>0) { fs.Lock(0,1); fs.Unlock(0,1); }
#pragma warning restore CA1416
                }
                catch (FileNotFoundException) { }
                catch (DirectoryNotFoundException) { }
                catch (UnauthorizedAccessException) { return inaccessible; }
                catch (IOException)
                {
                    var target = Path.GetFileNameWithoutExtension(file);
                    var device = target.StartsWith("127.0.0.1_", StringComparison.Ordinal)
                        && ushort.TryParse(target["127.0.0.1_".Length..], out var port) ? $"端口 {port} " : "";
                    return $"模拟器{device}仍被占用，请检查本机其他面板或后台任务。";
                }
            }
        }
        return null;
    }

    private static async Task<string?> RuntimeBlockForRoot(string packageRoot)
    {
        var tab = Instances.InstanceTabBarViewModel.Tabs.FirstOrDefault(
            x=>x.IsRunning || x.TaskQueueViewModel?.IsRunning==true);
        if (tab != null)
            return $"实例「{tab.Name}」还有任务正在运行或排队，请等待完成或停止任务。";
        if (await UmaPacerBridge.ActiveUpdateBlockAsync() is { } pacer) return pacer;
        if (AdditionalIdleCheck is { } extra && !await extra())
            return "育成任务还未停止，请在运行总览中查看。";
        return DeviceBlock(packageRoot);
    }

    public async Task RefreshInfo()
    {
        if(busy)return;Busy(true);
        cacheCleanupStatus.Text="更新缓存：正在检查旧更新暂存…";cacheCleanupStatus.IsVisible=true;
        try {
            var result=await request(new JObject {["action"]="info",["maintenance"]=true});ApplyInfo(result);
        }catch{mirrorAvailable=false;message.Text="版本信息读取未完成，可以重试；当前程序与任务未修改。";cacheCleanupStatus.Text="更新缓存：未取得本次清理结果，是否完成尚未确认。";}
        finally{Busy(false);await UpdateIdle();}
    }
    public async Task Configure()
    {
        if(busy)return;Busy(true);
        try {
            var result=await request(new JObject {["action"]="configure",["base_url"]=(address.Text??"").Trim(),["channel"]=SelectedChannel,["download_source"]=SelectedDownloadSource});
            Apply(result);
            if((bool?)result["ok"]==true)ApplyInfo(await request(new JObject {["action"]="info"}));
        }
        catch{mirrorAvailable=false;message.Text="设置保存未确认，请检查后重试。";}finally{Busy(false);await UpdateIdle();}
    }
    public async Task CheckConnectivity()
    {
        if(busy||!SettingsSaved)return;Busy(true);
        message.Text="正在检查版本服务与下载连接；不会修改设置或安装。";
        try {message.Text=MaaUmaUpdateConnectivity.DiagnosticText(await request(new JObject {["action"]="check_update_connectivity"}));}
        catch {message.Text="网络检查未完成；当前设置和安装未修改。";}
        finally {Busy(false);}
    }
    public async Task PrepareUpdate()
    {
        if(StrategyPackCatalog.IsSessionLaunch || busy || !SettingsSaved)return;
        Busy(true);
        SetPrepared(null,null);
        preparedMissing=false;
        message.Text="正在准备更新，可切换到其它页面。";
        var input=new JObject {["action"]="prepare_update"};
        bool requestedMirror=false, unreadable=false;
        if(mirrorAvailable && mirrorOption.IsVisible && SelectedDownloadSource=="auto"){
            var code=mirrorOption.IsExpanded?mirrorCdk.Text?.Trim():null;
            if(string.IsNullOrEmpty(code) && useSavedMirror.IsVisible && useSavedMirror.IsChecked==true){
                code=mirrorStore.Load();
                unreadable=code==null;
            }
            if(!string.IsNullOrEmpty(code)){
                input["mirrorchyan_cdk"]=code;
                requestedMirror=true;
                if(mirrorOption.IsExpanded){
                    if(mirrorIncremental.IsChecked==true)input["mirrorchyan_prefer_incremental"]=true;
                    else if(mirrorFull.IsChecked==true)input["mirrorchyan_prefer_full"]=true;
                }
            }
        }
        ClearMirrorSelection();
        try
        {
            var result=await RequestPreparation(input);
            Apply(result);
            if(requestedMirror && mirrorOption.IsVisible && result["ok"] is JValue {Value:true})
                ShowMirrorResult(result);
            else if(unreadable && mirrorOption.IsVisible){
                mirrorNotice.Text="无法读取已保存的 CDK，本次使用免费渠道。可重新保存或清除。";
                mirrorNotice.IsVisible=true;
            }
        }
        catch{message.Text="更新准备未确认，可以重试；当前安装未被替换。";}
        finally{input.Remove("mirrorchyan_cdk");Busy(false);await UpdateIdle();}
    }

    private void ShowMirrorResult(JObject result)
    {
        mirrorNotice.Text=result.Str("mirrorchyan_status") switch {
            "used"=>result.Str("mirrorchyan_update_type") switch {
                "incremental"=>"已通过 Mirror 酱下载并校验增量包。",
                "full"=>"已通过 Mirror 酱下载并校验完整包。",
                _=>"已通过 Mirror 酱下载并校验更新包。"
            },
            "not_needed"=>"本次已是最新版、复用缓存或使用免费增量，未使用 Mirror 酱。",
            "fallback"=>result.Str("mirrorchyan_reason") switch {
                "credential"=>"Mirror 酱 CDK 无效或已过期，已切回免费渠道。",
                "limit"=>"Mirror 酱下载次数已用完，已切回免费渠道。",
                "mismatch"=>"Mirror 酱更新包与当前版本要求不符，已切回免费渠道。",
                _=>"Mirror 酱暂不可用，已切回免费渠道。"
            },
            _=>null
        };
        mirrorNotice.IsVisible=mirrorNotice.Text!=null;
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
    public Task Install()=>InstallTicket(ticket);

    private async Task InstallTicket(string? selectedTicket)
    {
        if(StrategyPackCatalog.IsSessionLaunch || busy || string.IsNullOrWhiteSpace(selectedTicket)
            || !SettingsSaved || !string.IsNullOrWhiteSpace(pendingRollbackTicket))return;
        Busy(true);
        message.Text="";
        try {
            if(!await CheckIdleAsync())return;
            var result=await request(new JObject {["action"]="install",["ticket"]=selectedTicket,["parent_pid"]=Environment.ProcessId});
            if((bool?)result["ok"]!=true)
            {
                var code=result.Str("code");
                if(code is "device_busy" or "device_lock_unknown" or "application_running" or "installer_already_prepared")
                {
                    currentIdle=false;
                    idleBlock=code switch {
                        "device_busy"=>"模拟器仍有任务在运行，请等待任务结束。",
                        "device_lock_unknown"=>"未能确认模拟器占用，请检查连接设置后重试。",
                        "application_running"=>"请先关闭同目录的其他面板。",
                        _=>"安装助手仍在运行，请稍后刷新状态。"
                    };
                }
                else if(code is "invalid_update_ticket" or "invalid_update_ticket_path")
                {
                    SetPrepared(null,null);
                    retryableTicket=null;
                    preparedMissing=true;
                    downloadProgress.Clear();
                }
                else message.Text="安装准备未完成，请刷新状态后重试。当前程序未修改。";
                return;
            }
            if(!await CheckIdleAsync())return;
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
            if(!await UmaPacerBridge.StopAllForUpdateAsync(TimeSpan.FromSeconds(10)))
            {
                message.Text="育成后台尚未退出，未开始安装。请稍后重试。";
                return;
            }
            launch(info);if(TopLevel.GetTopLevel(this) is Window window)window.IsEnabled=false;exit();
        }catch{message.Text="独立安装助手尚未确认，当前程序没有退出或替换。";}
        finally{Busy(false);}
    }

    public async Task RepairRollback()
    {
        if(StrategyPackCatalog.IsSessionLaunch || busy || string.IsNullOrWhiteSpace(pendingRollbackTicket) || !SettingsSaved)return;
        Busy(true);
        message.Text="正在恢复未完成的更新状态，请稍候…";
        try {
            if(!await CheckIdleAsync()){message.Text="已暂停修复，请先处理上方提示。";return;}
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
                    LoggerHelper.Warning($"Could not refresh update status after rollback: {failure.GetType().Name}");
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
            RequestCore(input,(string?)input["action"] is "prepare_update"?progress:null);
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
                input.Remove("mirrorchyan_cdk"); // No need to retain the value while the worker downloads.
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
