using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using MFAAvalonia.Extensions.MaaFW;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public static class UmaPublicRuntime
{
    private static FileStream? applicationLock;
    public static void AcquireApplicationLock()
    {
        if(applicationLock!=null)return;
        var folder=Path.Combine(AppContext.BaseDirectory,"updates");Directory.CreateDirectory(folder);
        var lockPath=Path.Combine(folder,"application.lock");
        for(int attempt=0;;attempt++)
        {
            FileStream? stream=null;
            try {
                stream=new FileStream(lockPath,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.Read);
                if(stream.Length==0){stream.WriteByte(0);stream.Flush();}
#pragma warning disable CA1416 // Startup must fail if the platform cannot acquire this byte-range lock.
                stream.Lock(0,1);
#pragma warning restore CA1416
                applicationLock=stream;
                AppDomain.CurrentDomain.ProcessExit+=(_,_)=>{applicationLock?.Dispose();applicationLock=null;};
                return;
            } catch(IOException error) {
                stream?.Dispose();
                if(attempt>=7)
                    throw new IOException("另一窗口或更新正在使用此安装目录，请稍后再打开。",error);
                System.Threading.Thread.Sleep(250);
            }
        }
    }
    public static string BackendRoot => Path.Combine(AppContext.BaseDirectory, "backend");

    internal sealed class DailyRuntimeDirectoryException : IOException
    {
        internal string FailureCode { get; }
        internal string Scope { get; }
        internal DailyRuntimeDirectoryException(string scope, Exception error)
            : base($"任务运行目录不可写（{scope}）。请退出程序后从正常桌面打开 MaaUma.exe；如果仍失败，请使用当前用户可写的完整解压目录并检查目录权限。", error)
        {
            Scope=scope;
            FailureCode=error is UnauthorizedAccessException ? "daily_runtime_access_denied" : "daily_runtime_io_error";
        }
    }

    // Provision the ordinary portable run directory without modifying ACLs or
    // changing the process identity. No marker/generation is changed by a probe.
    internal static string RequireWritableDailyRuns(string? packageRoot=null)
    {
        var runs=Path.Combine(packageRoot ?? AppContext.BaseDirectory,"runs");
        var scope="runs";
        string? probe=null;
        bool created=false;
        try {
            Directory.CreateDirectory(runs);
            probe=Path.Combine(runs,".maauma-write-probe-"+Guid.NewGuid().ToString("N"));
            using(var stream=new FileStream(probe,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                created=true;stream.WriteByte(0);stream.Flush();
            }
            scope="runs/queue-generation.txt";
            var marker=Path.Combine(runs,"queue-generation.txt");
            try {using var stream=new FileStream(marker,FileMode.Open,FileAccess.Write,FileShare.ReadWrite);}
            catch(FileNotFoundException) { /* The real queue marker is created only when starting a task. */ }
            return runs;
        } catch(Exception error) when(error is IOException or UnauthorizedAccessException) {
            throw new DailyRuntimeDirectoryException(scope,error);
        } finally {
            // A missing delete right must not become a new gate for an otherwise
            // writable directory. Never remove user data or an unrelated file.
            if (created && probe != null)
                try
                {
                    File.Delete(probe);
                }
                catch (IOException failure)
                {
                    LoggerHelper.Warning($"Could not remove the runtime directory write probe: {failure.Message}");
                }
                catch (UnauthorizedAccessException failure)
                {
                    LoggerHelper.Warning($"Access denied removing the runtime directory write probe: {failure.Message}");
                }
        }
    }

    internal static void TryProvisionDailyRuns(string? packageRoot=null)
    {
        try {RequireWritableDailyRuns(packageRoot);}catch(DailyRuntimeDirectoryException) {
            // Leave the panel usable so the task-start path can explain/report
            // the failure. No relaunch/elevation or directory ACL changes.
        }
    }

    // Use a distinct pre-worker schema, not a fabricated job. Contains only
    // fixed diagnostic fields; no account, hardware ID, paths, or full log.
    private static readonly object DailyRuntimeFailureLock=new();
    internal static bool WriteDailyLaunchFailure(JObject pointer, string folder)
    {
        lock(DailyRuntimeFailureLock) {
            try {
                Directory.CreateDirectory(folder);
                var path=Path.Combine(folder,"latest-launch.json");
                // No rename/delete right is required. In particular, never
                // replace the real worker's latest.json. The exclusive handle
                // prevents a reader seeing the ordinary in-progress write.
                var raw=new UTF8Encoding(false).GetBytes(pointer.ToString(Formatting.None));
                using(var stream=new FileStream(path,FileMode.Create,FileAccess.Write,FileShare.None)) {
                    stream.Write(raw);stream.Flush(true);
                }
                return File.ReadAllBytes(path).SequenceEqual(raw);
            }catch(IOException){return false;}catch(UnauthorizedAccessException){return false;}
        }
    }

    public static string NormalizeAddress(string? address)
    {
        var local=System.Text.RegularExpressions.Regex.Match(address ?? "", @"^127\.0\.0\.1:([0-9]{1,5})$");
        if(local.Success && int.TryParse(local.Groups[1].Value,out var port) && port>=1 && port<=65535)
            return "127.0.0.1:"+port;
        var emulator=System.Text.RegularExpressions.Regex.Match(address ?? "", @"^emulator-([0-9]{1,5})$");
        if(emulator.Success && int.TryParse(emulator.Groups[1].Value,out var console)
            && console>=1 && console<65535 && console%2==0)
            return "127.0.0.1:"+(console+1);
        throw new InvalidOperationException("请选择本机模拟器的 127.0.0.1:端口 或 emulator-串号。");
    }
    private static bool PreviousSeedUnverified(string? error) =>
        error?.Contains("seed_new_start_previous_transaction_unverified",StringComparison.Ordinal)==true
            || error?.Contains("seed_new_start_previous_owner_unverified",StringComparison.Ordinal)==true
            || error?.Contains("seed_new_start_previous_journal_unverified",StringComparison.Ordinal)==true
            || error?.Contains("seed_journal_scope_invalid",StringComparison.Ordinal)==true
            || error?.Contains("上次",StringComparison.Ordinal)==true;

    internal const string PreviousSeedHelp =
        "上次开种尚未结束。请到「开种 → 上次育成」点「继续原任务」或「重新检测游戏状态」。已手动处理完的，可回游戏主页归档旧记录。";

    internal static string SeedStartPreflightBlockedMessage(string? error)
        => PreviousSeedUnverified(error)
            ? PreviousSeedHelp
            : "开种检查失败。请核对模拟器连接，或到「开种 → 上次育成」重新检测。";

    // A seed journal only owns a new plant on the same endpoint. Explicit
    // resume is separately bound to the original batch inside UmaSeedCycle.
    internal static async Task FilterSeedStart(List<MaaProcessor.NodeAndParam> nodes, bool resume,
        Func<Task<JArray>> check, Action<string>? warn)
    {
        static bool IsPlant(MaaProcessor.NodeAndParam node) => node.Entry is "UmaPlant" or "UmaSeedCycle";
        if (resume || !nodes.Any(IsPlant)) return;
        string help;
        try
        {
            var proof = await check();
            if (proof.FirstOrDefault().Bool("ready") == true) return;
            help = PreviousSeedHelp;
        }
        catch (Exception error) when (error is InvalidOperationException or IOException or TimeoutException
            or UnauthorizedAccessException or JsonException or System.ComponentModel.Win32Exception)
        {
            help = SeedStartPreflightBlockedMessage(error.Message);
        }
        if (nodes.All(IsPlant)) throw new InvalidOperationException(help);
        nodes.RemoveAll(IsPlant);
        warn?.Invoke("本次已跳过开种，其他日活继续执行。" + help);
    }

    public static Task Prepare(List<MaaProcessor.NodeAndParam> nodes, string adbPath, string address, string instanceId = "default")
        => PrepareQueue(nodes, adbPath, address, instanceId);

    internal static bool IsQueueStopped(string? generation)
    {
        if (string.IsNullOrEmpty(generation)) return false;
        try {
            var marker = Path.Combine(AppContext.BaseDirectory, "runs", "queue-stopped.txt");
            return File.Exists(marker) && File.ReadAllText(marker).Trim() == generation;
        } catch (Exception error) when (error is IOException or UnauthorizedAccessException) {
            // Older agents and read failures retain the existing queue behavior.
            return false;
        }
    }

    internal static Task<string> PrepareQueue(List<MaaProcessor.NodeAndParam> nodes, string adbPath, string address, string instanceId, DailyFailureAttempt? attempt = null)
        => PrepareDailyQueue(nodes,adbPath,address,instanceId,attempt,null);

    internal static async Task<string> PrepareDailyQueue(List<MaaProcessor.NodeAndParam> nodes, string adbPath, string address, string instanceId, DailyFailureAttempt? attempt, Action<string>? warn)
    {
        attempt?.At("task_options_failed");
        RequireLiveTaskSelection(nodes);
        attempt?.At("device_selection_failed");
        var endpoint=NormalizeAddress(address);
        attempt?.At("adb_not_found");
        if (!File.Exists(adbPath))
            throw new InvalidOperationException("请在设备连接设置中选择本机模拟器的 ADB 设备。");
        var runs = RequireWritableDailyRuns();
        var resumeCycle = UmaSeedCycle.IsResumeRequested(instanceId);
        try
        {
            await FilterSeedStart(nodes, resumeCycle, () => {
                attempt?.At("seed_preflight_failed");
                return Request(new JObject {
                    ["action"]="preflight_start",
                    ["connection"]=new JObject { ["endpoint"]=endpoint, ["adb_path"]=adbPath }
                }, "desktop.umaa_seed_cycle");
            }, warn);
        }
        catch (InvalidOperationException error)
        {
            attempt?.At(error.Message == PreviousSeedHelp ? "seed_previous_unverified" : "seed_preflight_failed", error);
            throw;
        }
        attempt?.At("connection_save_failed");
        var config = Path.Combine(AppContext.BaseDirectory, "config");
        Directory.CreateDirectory(config);
        var target = Path.Combine(config, "public-connection.json");
        var temporary = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
        File.WriteAllText(temporary, new JObject { ["endpoint"]=endpoint, ["adb_path"]=adbPath }.ToString());
        File.Move(temporary, target, true);
        attempt?.At("task_options_failed");
        UmaSeedCycle.NormalizeLegacySelection(nodes);
        if (!resumeCycle) {
            UmaHarvestPresets.Apply(nodes);
            if (nodes.Any(n=>n.Entry=="UmaPlant")) UmaPublicPlant.Apply(nodes);
        }
        UmaSeedCycle.Apply(nodes, instanceId, warn);
        try {
            var generation = attempt?.Generation ?? Guid.NewGuid().ToString("N");
            File.WriteAllText(Path.Combine(runs, "queue-generation.txt"), generation);
            return generation;
        }catch(Exception error) when(error is IOException or UnauthorizedAccessException) {
            throw new DailyRuntimeDirectoryException("runs/queue-generation.txt",error);
        }
    }

    public static async Task<JArray> Request(JObject request, string module)
    {
        AppRuntime.EnsureWritableProcessEnvironment();
        if (module != "desktop.skill_once" && module != "desktop.umaa_public_presets" && module != "desktop.umaa_public_plant"
            && module != "desktop.umaa_seed_cycle" && module != "desktop.parent_library_api" && module != "desktop.parent_planning_api" && module != "desktop.parent_compatibility_api" && module != "desktop.parent_planner_api") throw new InvalidOperationException("公开编辑接口不可用。");
        var python = Path.Combine(AppContext.BaseDirectory, "runtime", "python.exe");
        var info = new ProcessStartInfo(python) {
            WorkingDirectory=BackendRoot, UseShellExecute=false, CreateNoWindow=true,
            RedirectStandardInput=true, RedirectStandardOutput=true, RedirectStandardError=true,
            StandardInputEncoding=new UTF8Encoding(false), StandardOutputEncoding=Encoding.UTF8,
            StandardErrorEncoding=Encoding.UTF8
        };
        foreach (var argument in new[] {"-B", "-X", "utf8", "-m", module}) info.ArgumentList.Add(argument);
        var temporary = Path.Combine(AppContext.BaseDirectory, "temp"); Directory.CreateDirectory(temporary);
        info.Environment["TEMP"]=temporary; info.Environment["TMP"]=temporary;
        if (module=="desktop.skill_once")
        {
            request=(JObject)request.DeepClone();
            request["parent_pid"]=Environment.ProcessId;
            if (string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("UMA_PUBLIC_LOCK_ROOT"))
                && string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("LOCALAPPDATA")))
                info.Environment["UMA_PUBLIC_LOCK_ROOT"]=temporary;
        }
        if (((string?)request["action"])?.StartsWith("parent_planning_ai_", StringComparison.Ordinal) == true)
            info.Environment["MAAUMA_PARENT_AI_HOME"] = Path.Combine(AppContext.BaseDirectory, "pacer");
        using var process = Process.Start(info) ?? throw new IOException("未能启动本地方案编辑接口。");
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteAsync(request.ToString(Formatting.None));
        process.StandardInput.Close();
        var requestTimeout = (string?)request["action"] is "parent_planning_ai_team_propose" or "parent_planning_ai_team_member_seed" ? 90 : 30;
        // Never abandon a submitted purchase when the ordinary editor timeout expires.
        if (module == "desktop.skill_once") await process.WaitForExitAsync();
        else await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(requestTimeout));
        var response = await output;
        var diagnostic = await errors;
        if (process.ExitCode != 0) {
            var detail = diagnostic.Split(new[]{'\r','\n'}, StringSplitOptions.RemoveEmptyEntries).LastOrDefault() ?? "";
            if (detail.Length > 300) detail = detail[..300];
            throw new InvalidOperationException($"本地设置进程失败（退出码 {process.ExitCode}）：{detail}");
        }
        if (string.IsNullOrWhiteSpace(response))
            throw new InvalidOperationException("本地设置进程未返回内容，请导出日志确认是否保存。");
        JObject result;
        try { result = JObject.Parse(response); }
        catch (JsonException error) {
            throw new InvalidOperationException("本地设置进程返回格式错误，请导出日志。", error);
        }
        if ((bool?)result["ok"] != true)
            throw new InvalidOperationException((string?)result["message"] ?? (result["error"]?.Type==JTokenType.String?(string?)result["error"]:null) ?? "方案读写失败。");
        return result["results"] as JArray ?? throw new InvalidOperationException("本地设置进程缺少设置内容。");
    }

    public static void RequireLiveTaskSelection(IEnumerable<MaaProcessor.NodeAndParam> nodes)
    {
        // Removed task-preview snapshots stay rejected; never promote their intent.
        var oldActions = new HashSet<string>(new[] {
            "UmaHarvestBackend", "UmaPlantBackend", "UmaJjcBackend", "UmaActivitiesBackend",
            "UmaDailyLegendBackend", "UmaStoryEventBackend", "UmaGuildDailyBackend", "UmaDailyRewardsBackend",
            "UmaLimitedLegendBackend", "UmaChampionsRegistrationBackend", "UmaChampionsRaceBackend",
            "UmaLohBackend", "UmaStrongestTeamBackend", "UmaRacingCarnivalBackend",
            "UmaMonthlyMatchBackend", "UmaSeedCycleBackend", "UmaCleanupBackend"
        }, StringComparer.Ordinal);
        void Check(JToken? token)
        {
            if (token is JObject obj) {
                foreach (var property in obj.Properties()) {
                    var value = property.Value;
                    if (value == null) continue;
                    if ((property.Name == "custom_action" && value.Type == JTokenType.String
                            && oldActions.Contains((string?)value ?? ""))
                        || (property.Name == "_execute" && value.Type == JTokenType.Boolean
                            && (bool)value == false))
                        throw new InvalidOperationException("旧预演任务已停用，请重新选择本次任务后再开始；未执行游戏操作。");
                    Check(value);
                }
            }
            else if (token is JArray array) foreach (var child in array) Check(child);
        }
        foreach (var node in nodes) Check(JToken.Parse(node.Param ?? "[]"));
    }

    // Pacer ships in the public desktop assembly. Its presence does not grant
    // access to other applications or authorize multi-account tasks.
    private static void CheckPublicExtensions(IEnumerable<Type> types, JObject? suite, JObject payload)
    {
        var allowed = new HashSet<string>(StringComparer.Ordinal)
        {
            "UmaHarvestPresets", "UmaIconRendering", "UmaKnowledgeToolsClient",
            "UmaKnowledgeToolsContext", "UmaKnowledgeToolsLauncher", "UmaParentCompatibilityView",
            "UmaParentLibraryPage", "UmaParentLibraryView", "UmaParentPlannerBrowser",
            "UmaParentPlannerPage", "UmaParentPlannerView", "UmaPublicPlant",
            "UmaPublicRuntime", "UmaPublicUpdateView", "UmaSeedCycle",
            "UmaSkillReferenceView", "UmaSupportChoice", "UmaSupportPicker",
            "UmaTraineeChoice", "UmaTraineePicker",
        };
        var pacerSuite = (string?)suite?["component_id"] == "pacer"
            && (string?)suite?["component_product_id"] == "uma-cut";
        var communitySuite = (string?)suite?["edition"] == "community"
            && suite?["strategy_api"]?.Type == JTokenType.Integer && (int?)suite["strategy_api"] == 1;
        if ((string?)suite?["schema_version"] == "maauma.suite.v1"
            && (string?)suite?["base_product_id"] == "umaa-public"
            && (communitySuite || pacerSuite))
        {
            allowed.UnionWith(new[]
            {
                "UmaAccountChoice", "UmaAccountManageDialog", "UmaAiOptions",
                "UmaProfileContext", "UmaPacerProfileButton",
                "UmaArcSkillPolicyEditor", "UmaAttributeGoalEditor", "UmaCareerPauseDates",
                "UmaCareerWorkflowEditor", "UmaContinuationOptions", "UmaCustomRaceCalendarEditor",
                "UmaCourseTargetEditor", "UmaUafPreviewCatalog", "UmaUafReferenceView",
                "UmaCustomRaceEntry", "UmaDecisionPreferences", "UmaKnowledgeToolsPage",
                "UmaPacerBridge", "UmaPacerContext", "UmaPacerView",
                "UmaParentWorkspacePage", "UmaRaceSchedulePreset", "UmaScoreEditor",
                "UmaSpecialRaceTarget", "UmaStrategySheetModel", "UmaSupportBoxScanDialog",
                "UmaSupportDeckCardChoice", "UmaSupportDeckInputEditor", "UmaUmaBoxScanDialog",
                "UmaWeightCanvasSections", "UmaWeightGraphEditor", "UmaWeightGraphModel",
                "UmaWeightScorePreview", "UmaWeightTheme", "UmaWeightTimelineEditor",
                "UmaWorkflowLibraryModel", "UmaWorkflowLibraryView", "UmaWorkflowRunConfigurationEditor",
            });
        }
        foreach (var type in types)
            if (type.Name.StartsWith("Uma", StringComparison.Ordinal)
                && (type.FullName != "MFAAvalonia.Helper." + type.Name || !allowed.Contains(type.Name)))
                throw new Exception($"公开 GUI 包含未登记的扩展类型 {type.FullName}。");
        if (payload.RequireArr("task").Any(task => task.Str("entry") == "UmaBatch"))
            throw new Exception("包含多账号入口");
    }

    public static int SelfTest()
    {
        UmaSeedCycle.SelfTest();
        foreach(var pair in new[]{("emulator-5554","127.0.0.1:5555"),("emulator-5556","127.0.0.1:5557"),
                                 ("127.0.0.1:16416","127.0.0.1:16416")})
            if(NormalizeAddress(pair.Item1)!=pair.Item2)throw new Exception("模拟器串号映射错误");
        foreach(var value in new[]{"192.168.1.1:5555","emulator-5555","emulator-65535","serial-anything"}) {
            try {NormalizeAddress(value);} catch(InvalidOperationException) {continue;}
            throw new Exception("接受了无效或非本机模拟器地址");
        }
        var suitePath = Path.Combine(AppContext.BaseDirectory, "maauma-suite.json");
        var suite = File.Exists(suitePath) ? JObject.Parse(File.ReadAllText(suitePath)) : null;
        var payload = JObject.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "interface.json")));
        CheckPublicExtensions(typeof(UmaPublicRuntime).Assembly.GetTypes(), suite, payload);
        Console.WriteLine("UMAA public GUI assembly and task interface verified; no device discovery or connection.");
        return 0;
    }
}
