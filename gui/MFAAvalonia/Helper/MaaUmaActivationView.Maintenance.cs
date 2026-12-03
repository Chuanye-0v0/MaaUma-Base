using System;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Avalonia.Controls;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class MaaUmaActivationView
{
    private static long? CleanupCount(JToken? value)
    {
        if(value?.Type!=JTokenType.Integer)return null;
        var text=value.ToString(Formatting.None);
        return text.Length<=19 && long.TryParse(text,System.Globalization.NumberStyles.None,
            System.Globalization.CultureInfo.InvariantCulture,out var count) && count>=0 ? count : null;
    }
    private static string? CleanupCode(JToken? value)=>value?.Type==JTokenType.String ? (string?)value : null;
    private static string CleanupProtectedReason(JToken? value)=>CleanupCode(value) switch {
        "current_rollback"=>"当前回退备份",
        "live_helper" or "active_download_owner"=>"仍在使用的更新或下载",
        "unfinished_or_failed_transaction"=>"未完成或失败的更新",
        "current_or_future_prepared_update"=>"当前或待安装更新",
        "uncommitted_program_backup"=>"尚未提交的程序备份",
        "unrecognized_stage_content" or "unrecognized_download_content"=>"内容未识别",
        "unreadable_stage_metadata" or "linked_or_unreadable_stage"=>"包含链接或无法读取的暂存",
        "no_installed_history_guard"=>"安装历史尚未确认",
        "download_owner_unidentified" or "unidentified_or_current_download" or "invalid_download_marker"=>"版本或下载归属尚未确认",
        "owner_query_unavailable"=>"下载进程状态暂时无法确认",
        "remove_failed"=>"未能删除的暂存",
        _=>"原因尚未确认的暂存"
    };
    private static string? CleanupDiagnosticToken(JToken? value)
    {
        var token=CleanupCode(value);
        return token is {Length:>0 and <=80} && System.Text.RegularExpressions.Regex.IsMatch(token,@"\A[A-Za-z_][A-Za-z0-9_]*\z") ? token : null;
    }
    private static string? CleanupDiagnosticPhase(JToken? value)
    {
        var phase=CleanupDiagnosticToken(value);
        return phase is "validate_application_root" or "read_installation_manifest" or "acquire_maintenance_lock"
            or "read_current_state" or "read_current_ticket" or "read_current_journal" or "check_live_helpers"
            or "snapshot_transaction_state" or "enumerate_stages" or "inspect_stage" or "recheck_transaction_state"
            or "remove_stage" or "release_maintenance_lock" ? phase : null;
    }
    private static string? CleanupNativeError(JToken? value)
    {
        if(value?.Type!=JTokenType.Integer)return null;
        var number=value.ToString(Formatting.None);
        return number.Length<=11 && int.TryParse(number,System.Globalization.NumberStyles.AllowLeadingSign,
            System.Globalization.CultureInfo.InvariantCulture,out _) ? number : null;
    }
    private static string CleanupDiagnostics(JObject result)
    {
        var fields=new System.Collections.Generic.List<string>();
        if(CleanupDiagnosticToken(result["error_code"]) is string code)fields.Add("代码 "+code);
        if(CleanupDiagnosticPhase(result["phase"]) is string phase)fields.Add("阶段 "+phase);
        if(CleanupDiagnosticToken(result["error_type"]) is string type)fields.Add("类型 "+type);
        if(CleanupNativeError(result["errno"]) is string errno)fields.Add("errno "+errno);
        if(CleanupNativeError(result["winerror"]) is string winerror)fields.Add("winerror "+winerror);
        return fields.Count>0 ? " 诊断："+string.Join("，",fields)+"。" : " 未返回可用的错误代码或阶段。";
    }
    private static string CacheCleanupSummary(JToken? value)
    {
        if(value is not JObject result)return "更新缓存：未取得清理结果，是否完成尚未确认。";
        if(result["dry_run"]?.Type==JTokenType.Boolean && (bool)result["dry_run"]!)return "更新缓存：本次仅检查，未执行清理。";
        var removed=CleanupCount(result["removed_stages"]);
        var text=removed>0 ? $"更新缓存：已清理 {removed} 个旧更新暂存。"
            : removed==0 ? "更新缓存：本次未删除旧更新暂存。" : "更新缓存：未返回有效的清理数量，是否完成尚未确认。";
        var status=CleanupCode(result["status"]);
        text+=status switch {
            null or ""=>"",
            "process_check_unavailable"=>" 更新助手状态暂时无法确认，缓存已保留。",
            "cleanup_unavailable"=>" 本次缓存整理未完成。",
            "cleanup_busy"=>MaintenanceRetry(result) ? " 另一项缓存整理正在进行，已标记待重试。" : " 另一项缓存整理正在进行，本次已跳过。",
            "source_tree_not_a_client"=>" 当前是源码工作区，已跳过整理。",
            "linked_application_root" or "linked_update_state"=>" 安装或更新目录包含链接，已跳过整理。",
            _=>" 返回了未识别的整理状态，尚不能确认已完成。"
        };
        if(status=="cleanup_unavailable")text+=CleanupDiagnostics(result);
        if(result["budget_exhausted"]?.Type==JTokenType.Boolean && (bool)result["budget_exhausted"]!)
            text+=" 本次整理已达到时间预算，仍可能有旧缓存待处理。";
        if(result["protected"] is JArray entries && entries.Count>0) {
            var reasons=entries.OfType<JObject>().Select(item=>CleanupProtectedReason(item["reason"])).GroupBy(reason=>reason).Take(3).Select(group=>$"{group.Count()} 项{group.Key}").ToArray();
            text+=reasons.Length>0 ? " 保留："+string.Join("、",reasons)+"等内容。" : " 部分暂存已保留，原因未能读取。";
        }
        return text;
    }
    private static bool MaintenanceBudget(JToken? value)=>value is JObject result && result["budget_exhausted"]?.Type==JTokenType.Boolean && (bool)result["budget_exhausted"]!;
    private static bool MaintenanceRetry(JToken? value)=>value is JObject result && CleanupCode(result["status"])=="cleanup_busy"
        && result["retry_pending"]?.Type==JTokenType.Boolean && (bool)result["retry_pending"]!;
    private static bool JsonCompressionPending(JToken? value)=>value is JObject result
        && (CleanupCode(result["status"]) is "started" or "busy" || MaintenanceBudget(result));
    private static bool JsonCompressionIssue(JToken? value)
    {
        if(value is not JObject result)return true;
        var status=CleanupCode(result["status"]);
        if(status is not ("started" or "busy" or "recent_sweep" or "completed" or "no_runs"))return true;
        if(result.Property("errors")!=null && CleanupCount(result["errors"])==null)return true;
        if(CleanupCount(result["errors"])>0)return true;
        return (status is "completed" or "recent_sweep") &&
            (CleanupCount(result["compressed_files_total"])==null || CleanupCount(result["allocated_bytes_saved_total"])==null
                || CleanupCount(result["logical_bytes_total"])==null);
    }
    private static string JsonCompressionSummary(JToken? value)
    {
        if(value is not JObject result)return " 日志压缩：未取得整理结果，是否完成尚未确认。";
        var status=CleanupCode(result["status"]);
        if(status=="no_runs")return " 日志压缩：当前没有可整理的日志。";
        if(status is not ("started" or "busy" or "recent_sweep" or "completed"))return status switch {
            "launch_failed" or "worker_failed"=>" 日志后台整理未完成，文件已保留。",
            "unsupported" or "module_unavailable"=>" 日志压缩暂不可用，文件已保留。",
            "invalid_path"=>" 日志目录范围暂时无法确认，文件已保留。",
            _=>" 日志压缩状态尚未确认，文件已保留。"
        };
        var text=status is "started" or "busy" ? " 日志正在后台整理。" : "";
        if(result.Property("errors")!=null && CleanupCount(result["errors"])==null)
            return text+" 日志整理结果尚未确认，文件已保留。";
        if(CleanupCount(result["errors"]) is long errors && errors>0)
            return text+$" 日志有 {errors} 项整理未完成，文件已保留。";
        var count=CleanupCount(result["compressed_files_total"]);
        var allocated=CleanupCount(result["allocated_bytes_saved_total"]);
        var logical=CleanupCount(result["logical_bytes_total"]);
        if(count is long files && allocated is long bytes && logical is not null) {
            var mib=((decimal)bytes/1048576m).ToString("0.######",System.Globalization.CultureInfo.InvariantCulture);
            text+=$" 日志累计压缩 {files} 项，实际磁盘占用减少 {mib} MiB；JSON 内容与逻辑大小保持不变，原路径可读。";
        }
        else text+=" 日志累计压缩数量或实际磁盘占用变化尚未确认。";
        if(MaintenanceBudget(result))text+=" 本轮日志整理已达到时间预算，稍后继续。";
        return text;
    }
    private static long AddMaintenanceCount(long total,JToken? value)
    {
        var next=CleanupCount(value);return next is long count && count<=long.MaxValue-total ? total+count : total;
    }
    private static string RetentionLabel(long minutes)=>minutes==30 ? "30 分钟" : "2 小时";
    private static bool ValidStoragePolicy(JToken? value)=>value is JObject policy
        && CleanupCode(policy["schema_version"])=="maauma.pacer_storage_policy.v1"
        && CleanupCount(policy["retention_minutes"]) is 30 or 120
        && CleanupCode(policy["status"]) is "default" or "saved";
    private void ApplyStoragePolicy(JToken? value,bool saved=false)
    {
        storagePolicyAvailable=ValidStoragePolicy(value);
        if(!storagePolicyAvailable) {
            storagePolicyStatus.Text=value==null ? "当前基础组件未返回保留设置，请更新基础组件后再保存。" : "保留设置未能读取，未改写本地配置。";
            Buttons();return;
        }
        var minutes=CleanupCount(value!["retention_minutes"])!.Value;
        if(saved||!storagePolicyDirty) {
            applyingStoragePolicy=true;storageRetention.SelectedIndex=minutes==30 ? 1 : 0;applyingStoragePolicy=false;
            storagePolicyDirty=false;
        }
        storagePolicyStatus.Text=saved ? $"已保存并生效：旧育成记录保留 {RetentionLabel(minutes)}。"
            : CleanupCode(value["status"])=="default" ? "当前使用默认保留时限：2 小时。"
            : $"当前已保存保留时限：{RetentionLabel(minutes)}。";
        Buttons();
    }
    public async Task SaveStoragePolicy()
    {
        if(busy||!storagePolicyAvailable)return;
        Busy(true);
        try {
            var result=await request(new JObject {["action"]="pacer_storage_policy",["retention_minutes"]=storageRetention.SelectedIndex==1 ? 30 : 120});
            if((bool?)result["ok"]!=true||!ValidStoragePolicy(result["pacer_storage_policy"])) {
                storagePolicyStatus.Text=CleanupCode(result["code"])=="invalid_retention_minutes"
                    ? "未保存：请选择 2 小时或 30 分钟。" : "保留设置未保存，请检查配置目录是否可写后重试。";
                return;
            }
            ApplyStoragePolicy(result["pacer_storage_policy"],saved:true);
            try {
                var maintained=await request(new JObject {["action"]="info",["maintenance"]=true});
                ApplyMaintenanceResult(maintained,true);
                if(ValidStoragePolicy(maintained["pacer_storage_policy"]))ApplyStoragePolicy(maintained["pacer_storage_policy"],saved:true);
                else storagePolicyStatus.Text+=" 后续维护结果尚未确认，可刷新状态重试。";
            }catch {storagePolicyStatus.Text+=" 本轮整理未完成，可刷新状态继续。";}
            RestartStartupMaintenanceAfterSave();
        }catch {storagePolicyStatus.Text="保留设置保存结果尚未确认，请刷新状态后重试。";}
        finally {Busy(false);}
    }
    private static string? RetentionReason(JObject result)
    {
        var value=CleanupCode(result["cause"])??CleanupCode(result["reason"]);
        return value is not null&&System.Text.RegularExpressions.Regex.IsMatch(value,@"\A[a-z][a-z0-9_:-]{0,63}\z") ? value : null;
    }
    private static string RunRetentionSummary(JObject result)
    {
        var runs=CleanupCount(result["removed_runs"]);var files=CleanupCount(result["removed_files"]);
        var bytes=CleanupCount(result["removed_bytes"]);
        var text=runs is long count&&files is long fileCount ? $"旧育成记录：本次回收 {count} 局、{fileCount} 个临时文件（截图、JSON、日志）。"
            : "旧育成记录：回收数量未确认，文件已保留。";
        text+=CleanupCode(result["status"]) switch {
            "completed"=>" 本轮检查完成。",
            "partial"=>" 本轮尚有内容待整理。",
            "busy"=>" 正被其他维护使用，本轮暂未完成。",
            "unavailable"=>" 本轮自动清理不可用，文件已保留。",
            "no_runs"=>" 当前没有可回收的旧育成记录。",
            "dry_run"=>" 本次仅检查，未执行回收。",
            _=>" 本轮状态未确认，不能确认已完成。"
        };
        if(RetentionReason(result)is string reason)text+=$" 原因：{reason}。";
        if(bytes is long logicalBytes)text+=$" 文件逻辑大小合计 {((decimal)logicalBytes/1048576m).ToString("0.##",System.Globalization.CultureInfo.InvariantCulture)} MiB。";
        if(CleanupCount(result["retention_minutes"]) is 30 or 120)text+=$" 保留时限：{RetentionLabel(CleanupCount(result["retention_minutes"])!.Value)}。";
        if(CleanupCount(result["protected_current_runs"]) is long current&&current>0)text+=$" {current} 局当前运行现场保留。";
        if(CleanupCount(result["protected_manual_runs"]) is long manual&&manual>0)text+=$" {manual} 局明确待手动续跑的现场保留。";
        if(CleanupCount(result["protected_busy_runs"]) is long active&&active>0)text+=$" {active} 局仍被任务使用，暂时保留。";
        text+=" 账号配置、技能清单和导出复盘保留。";
        if(CleanupCount(result["errors"]) is long errors&&errors>0)text+=$" 有 {errors} 项整理未完成。";
        if(MaintenanceBudget(result))text+=" 本轮已达到时间预算，稍后继续。";
        if(RunRetentionWatch(result))text+=" 自动清理已开启，约一分钟后检查。";
        return text;
    }
    private static string PacerCleanupSummary(JToken? value)
    {
        if(value is not JObject result)return "过程图：当前后台未返回维护结果，是否完成尚未确认。";
        var skipped=CleanupCode(result["skipped"]);
        if(skipped=="not_installed")return "过程图：未安装 Pacer，无需整理。";
        if(result["dry_run"]?.Type==JTokenType.Boolean && (bool)result["dry_run"]!)return "过程图：本次仅检查，未执行删除。";
        if(result["run_retention"] is JObject retention)return RunRetentionSummary(retention);
        var removed=CleanupCount(result["removed"]);
        var text=removed>0 ? $"过程图：已删除 {removed} 张确认过期的过程图。"
            : removed==0 ? "过程图：本次未删除过程图。" : "过程图：未返回有效的维护数量，是否完成尚未确认。";
        text+=skipped switch {
            null or ""=>"",
            "recent_sweep"=>" 近期已检查，本次跳过。",
            "module_unavailable"=>" 维护模块暂不可用，文件已保留。",
            "maintenance_unavailable"=>" 本次整理未完成，文件已保留。",
            "source_tree_not_a_client" or "not_packaged_backend"=>" 当前不是可维护的客户端目录，已跳过。",
            "linked_backend_path" or "linked_maintenance_state" or "linked_completed_run" or "run_outside_backend"=>" 目录范围暂时无法确认，文件已保留。",
            _=>" 返回了未识别的维护状态，尚不能确认已完成。"
        };
        if(CleanupCount(result["protected_runs"]) is long protectedRuns && protectedRuns>0)text+=$" {protectedRuns} 局有当前动作或续跑现场受保护。";
        var policy=result["policy"] as JObject;
        var ordinaryHours=CleanupCount(policy?["ordinary_hours"]);var failureHours=CleanupCount(policy?["failure_hours"]);
        if(ordinaryHours is >0 && failureHours is >0)
            text+=$" 回收时限：普通过程图 {ordinaryHours} 小时，失败图 {failureHours} 小时；当前现场、续跑资料、JSON和导出复盘保留。";
        else text+=" 本次按当前组件规则整理，回收时限尚未返回。";
        if(policy?["legacy_keep_exempt"]?.Type==JTokenType.Boolean && (bool)policy["legacy_keep_exempt"]! == false)
            text+=" 过去选择详细留图的记录也适用该时限。";
        if(CleanupCount(result["errors"]) is long errors && errors>0)text+=$" 有 {errors} 项整理未完成。";
        if(MaintenanceBudget(result))text+=" 本轮整理已达到时间预算，仍有内容待检查。";
        if(result.Property("json_compression")!=null)text+=JsonCompressionSummary(result["json_compression"]);
        return text;
    }
    private void ApplyMaintenanceResult(JObject result,bool infoResult)
    {
        if(result.Property("pacer_storage_policy")!=null||infoResult)ApplyStoragePolicy(result["pacer_storage_policy"]);
        if(result.Property("cache_cleanup")!=null) { cacheCleanupStatus.Text=CacheCleanupSummary(result["cache_cleanup"]);cacheCleanupStatus.IsVisible=true; }
        else if(infoResult) { cacheCleanupStatus.Text="更新缓存：当前后台未返回清理结果，是否完成尚未确认。";cacheCleanupStatus.IsVisible=true; }
        if(result.Property("pacer_cleanup")!=null) { pacerCleanupStatus.Text=PacerCleanupSummary(result["pacer_cleanup"]);pacerCleanupStatus.IsVisible=true; }
        else if(infoResult) { pacerCleanupStatus.Text="过程图：当前后台未返回维护结果，是否完成尚未确认。";pacerCleanupStatus.IsVisible=true; }
    }
    private static bool MaintenanceIssue(JObject result)
    {
        if((bool?)result["ok"]!=true || result["cache_cleanup"] is not JObject cache || result["pacer_cleanup"] is not JObject pacer)return true;
        if(CleanupCount(cache["removed_stages"])==null || CleanupCode(cache["status"]) is not (null or "" or "cleanup_busy"))return true;
        if(cache["protected"] is JArray entries && entries.OfType<JObject>().Any(item=>CleanupCode(item["reason"]) is not ("current_rollback" or "current_or_future_prepared_update")))return true;
        var skipped=CleanupCode(pacer["skipped"]);
        return skipped is not (null or "" or "not_installed" or "recent_sweep") || CleanupCount(pacer["errors"])>0
            || pacer["run_retention"]is JObject retention&&CleanupCode(retention["status"])is not("completed"or"partial"or"busy"or"no_runs"or"dry_run")
            || pacer["run_retention"]is JObject failed&&CleanupCount(failed["errors"])>0
            || pacer.Property("json_compression")!=null && JsonCompressionIssue(pacer["json_compression"]);
    }
    private static void MaintenanceNotice(Action<string>? notice,string text)
    {
        try { notice?.Invoke(text); }catch { /* A notification cannot stop normal startup. */ }
    }
    private static bool RunRetentionWatch(JToken? value)=>value is JObject result
        && result["watch_enabled"]?.Type==JTokenType.Boolean&&(bool)result["watch_enabled"]!;
    private void RestartStartupMaintenanceAfterSave()
    {
        if(!hasStartupMaintenance||startupMaintenanceStopped.IsCancellationRequested)return;
        _=RunStartupMaintenanceOnceAsync(startupMaintenanceStopped,startupMaintenanceNotice,startupMaintenanceWait,restartCompleted:true);
    }
    public Task RunStartupMaintenanceOnceAsync(CancellationToken stopped=default,Action<string>? notice=null,
        Func<TimeSpan,CancellationToken,Task>? wait=null,bool restartCompleted=false)
    {
        lock(startupMaintenanceGate) {
            if(startupMaintenanceTask is not null&&(!restartCompleted||!startupMaintenanceTask.IsCompleted))return startupMaintenanceTask;
            hasStartupMaintenance=true;startupMaintenanceStopped=stopped;startupMaintenanceNotice=notice;
            startupMaintenanceWait=wait??((duration,token)=>Task.Delay(duration,token));
            return startupMaintenanceTask=RunStartupMaintenanceAsync(stopped,notice,startupMaintenanceWait);
        }
    }
    private async Task RunStartupMaintenanceAsync(CancellationToken stopped,Action<string>? notice,Func<TimeSpan,CancellationToken,Task> wait)
    {
        long cacheTotal=0,imagesTotal=0,runsTotal=0,filesTotal=0;bool notified=false,hasRunRetention=false;
        while(!stopped.IsCancellationRequested) {
            startupMaintenanceStatus.Text="本次启动自动整理：正在检查旧更新缓存和过期育成记录…";startupMaintenanceStatus.IsVisible=true;
            try {
                // This is an independent suite-info request, never the Pacer control channel.
                // Closing stops future passes, but does not kill an in-flight directory deletion.
                var result=await request(new JObject {["action"]="info",["maintenance"]=true});
                if(stopped.IsCancellationRequested)return;
                ApplyMaintenanceResult(result,true);
                cacheTotal=AddMaintenanceCount(cacheTotal,result.Obj("cache_cleanup").Val("removed_stages"));
                var pacerCleanup=result.Obj("pacer_cleanup");
                var retention=pacerCleanup.Obj("run_retention");
                imagesTotal=AddMaintenanceCount(imagesTotal,pacerCleanup.Val("removed"));
                if(retention!=null) {
                    hasRunRetention=true;runsTotal=AddMaintenanceCount(runsTotal,retention["removed_runs"]);
                    filesTotal=AddMaintenanceCount(filesTotal,retention["removed_files"]);
                }
                bool more=(bool?)result["ok"]==true && (MaintenanceBudget(result["cache_cleanup"]) || MaintenanceBudget(result["pacer_cleanup"])
                    || MaintenanceRetry(result["cache_cleanup"]) || JsonCompressionPending(pacerCleanup.Obj("json_compression")));
                bool watch=(bool?)result["ok"]==true&&RunRetentionWatch(retention);
                bool issue=MaintenanceIssue(result);
                startupMaintenanceStatus.Text=(hasRunRetention
                    ? $"本次启动自动整理累计：{cacheTotal} 个旧更新暂存，{runsTotal} 局旧育成记录、{filesTotal} 个临时文件。"+(imagesTotal>0 ? $" 另有 {imagesTotal} 张过期过程图。" : "")
                    : $"本次启动自动整理累计：{cacheTotal} 个旧更新暂存，{imagesTotal} 张过期过程图。")
                    +(more?" 约一分钟后继续整理。":issue?" 部分结果未确认或内容已保留，请查看维护说明。":watch?" 自动清理已开启，约一分钟后检查。":" 本轮检查已结束，保留项不受影响。");
                if(issue&&!notified){MaintenanceNotice(notice,"自动整理有未完成或保留内容，可在更新／反馈查看原因。");notified=true;}
                if(!more&&!watch) {
                    if(!notified&&(cacheTotal>0||imagesTotal>0||runsTotal>0||filesTotal>0))MaintenanceNotice(notice,startupMaintenanceStatus.Text);
                    return;
                }
                await wait(TimeSpan.FromSeconds(65),stopped);
            }catch(OperationCanceledException) when(stopped.IsCancellationRequested){return;}
            catch {
                if(stopped.IsCancellationRequested)return;
                startupMaintenanceStatus.Text="本次启动自动整理未完成，不影响程序使用；可在更新／反馈重新检查。";
                cacheCleanupStatus.Text="更新缓存：本轮清理结果未确认。";cacheCleanupStatus.IsVisible=true;
                pacerCleanupStatus.Text="过程图：本轮维护结果未确认。";pacerCleanupStatus.IsVisible=true;
                MaintenanceNotice(notice,"自动整理暂未完成，不影响启动；可在更新／反馈查看。");return;
            }
        }
    }
    public static void AttachStartupMaintenance(Window window,Func<MaaUmaActivationView> resolve,Action<string>? notice=null,
        Func<TimeSpan,CancellationToken,Task>? wait=null)
    {
        var lifetime=new CancellationTokenSource();var stopped=lifetime.Token;bool opened=false;
        window.Opened+=(_,_)=>{if(opened)return;opened=true;_=Start();};
        window.Closed+=(_,_)=>{lifetime.Cancel();lifetime.Dispose();};
        async Task Start() {
            try {await resolve().RunStartupMaintenanceOnceAsync(stopped,notice,wait);}
            catch (OperationCanceledException) when(stopped.IsCancellationRequested)
            {
                // Closing the maintenance window cancels its startup task.
            }
            catch {if(!stopped.IsCancellationRequested)MaintenanceNotice(notice,"自动整理未能启动，不影响程序使用；可在更新／反馈重新检查。");}
        }
    }
}
