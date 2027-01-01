using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Avalonia.Controls;
using Avalonia.Threading;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

// Run UAF careers natively inside the shared ▶ 运行总览 dashboard instead of a popup window.
public sealed partial class UmaPacerView
{
    private Process? uafProcess;
    private string? uafActiveRun;
    private (string Run,int Round,string Stamp)? uafReportTarget;
    private string uafLiveLine = "";
    private bool uafPauseRequested;
    private bool uafStopRequested;
    private readonly DispatcherTimer uafRefreshWakeTimer = new() { Interval = TimeSpan.FromSeconds(15) };
    private DateTime uafLastAutoWakeAttemptUtc = DateTime.MinValue;
    private readonly Button manualUafFinish = new() { Name = "PacerManualUafFinish", Content = "已手动收尾", IsVisible = false };
    private bool confirmingUafFinish;
    private sealed record UafFinishTarget(string Root, string Device, int Round, int Total, string Key, string PlanKey, bool StopAfter);
    private sealed record UafRefreshWakeTarget(string Root, string Device, string PlanKey, double WaitUntil);
    private const double MinValidRefreshUnix = 1577836800.0; // 2020-01-01T00:00:00Z
    private const double MaxValidRefreshUnix = 4102444800.0; // 2100-01-01T00:00:00Z

    internal bool IsUafScenario => pacerCenter && (uafProcess != null || workflowLibrary?.IsUaf == true);

    private static string UafPacerRoot => Path.Combine(AppContext.BaseDirectory, "pacer");
    private static string UafRunsHome => Path.Combine(UafPacerRoot, "runs", "uaf-cn");
    private static string UafPythonPath => Path.Combine(UafPacerRoot, "runtime", "python.exe");
    private static string UafScriptPath => Path.Combine(UafPacerRoot, "backend", "scripts", "career_session.py");

    private static JObject? ReadJsonShared(string path)
    {
        if (!File.Exists(path)) return null;
        try
        {
            using var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            using var sr = new StreamReader(fs, Encoding.UTF8);
            var text = sr.ReadToEnd();
            return string.IsNullOrWhiteSpace(text) ? null : JObject.Parse(text);
        }
        catch (IOException) { return null; }
        catch (Newtonsoft.Json.JsonException) { return null; }
    }

    private static string[] ReadTailLinesShared(string path, int maxLines)
    {
        if (!File.Exists(path)) return [];
        try
        {
            using var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            using var sr = new StreamReader(fs, Encoding.UTF8);
            var lines = new List<string>();
            string? line;
            while ((line = sr.ReadLine()) != null)
            {
                if (!string.IsNullOrWhiteSpace(line)) lines.Add(line);
            }
            return lines.Count <= maxLines ? [.. lines] : [.. lines.TakeLast(maxLines)];
        }
        catch (IOException) { return []; }
    }

    private static string SkillProgress(string career)
    {
        var root = Path.GetFullPath(Path.Combine(career, "learn")) + Path.DirectorySeparatorChar;
        var session = Path.Combine(root, "session", "terminal_skills.json");
        var marker = ReadJsonShared(session);
        if (marker == null) return "正在核对马娘和剩余技能点";
        var path = (string?)marker["worker_report_path"];
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path) ||
            !Path.GetFullPath(path).StartsWith(root, StringComparison.OrdinalIgnoreCase) ||
            Path.GetFileName(path) != "worker_report.json")
            return "正在准备学技";
        var worker = ReadJsonShared(path);
        if (worker == null) return "正在准备学技";
        var tx = Path.Combine(Path.GetDirectoryName(path)!, "transaction");
        var balance = (int?)worker.SelectToken("before.current_skill_points");
        var left = (int?)worker.SelectToken("after.current_skill_points");
        if (worker.Value<bool>("ok") && left != null) return $"已核对购买结果，剩余 {left} Pt";
        if (worker.Value<bool?>("returned_after_unconfirmed_selection") == true)
            return "本批未确认购买，已返回核对剩余 Pt";
        if (File.Exists(Path.Combine(tx, "confirmation", "final_confirmation_report.json")))
            return "正在核对购买回执和剩余 Pt";
        string phase = balance == null ? "核对马娘和余额" : $"本批开始时 {balance} Pt";
        var planFile = Path.Combine(tx, "race_preference", "skill_batch.plan.json");
        var plan = ReadJsonShared(planFile);
        if (plan == null)
        {
            var dir = Path.Combine(tx, "prepare", "capture");
            var pages = Directory.Exists(dir) ? Directory.EnumerateFiles(dir, "page_*.png").Count() : 0;
            return pages > 0 ? $"{phase}    已扫描 {pages} 页，正在核对清单" : phase;
        }
        var count = (plan["selected_action_ids"] as JArray)?.Count ?? 0;
        if (count == 0) return $"{phase}    暂无可购买项，正在返回";
        var check = Path.Combine(tx, "selection", "selection_checkpoint.json");
        var receipt = ReadJsonShared(check);
        if (receipt == null) return $"{phase}    计划购买 {count} 项，正在定位技能";
        var checkedCount = (receipt["selected_action_ids"] as JArray)?.Count ?? 0;
        return $"{phase}    已勾选 {checkedCount}/{count} 项，待确认";
    }

    private string? FindUafRun(string? endpoint, out bool pending)
    {
        if (uafProcess != null && !string.IsNullOrEmpty(uafActiveRun) && Directory.Exists(uafActiveRun))
        {
            pending = true;
            return uafActiveRun;
        }
        pending = false;
        if (!Directory.Exists(UafRunsHome)) return null;
        var endpointKey = endpoint?.Split(':').LastOrDefault() ?? "";
        if (!int.TryParse(endpointKey, out int port) || port is <= 0 or > 65535) return null;
        var candidates = Directory.EnumerateDirectories(UafRunsHome, $"{endpointKey}-*")
            .Where(x => Regex.IsMatch(Path.GetFileName(x), @"^[0-9]+-[0-9]{8}-[0-9]{6}-[0-9]{3}$"))
            .OrderByDescending(x => x)
            .ToArray();
        foreach (var dir in candidates)
        {
            try
            {
                if (CareerRunProgress.Pending(dir))
                {
                    pending = true;
                    return dir;
                }
            }
            catch (IOException) { }
            catch (InvalidDataException) { }
            catch (Newtonsoft.Json.JsonException) { }
        }
        return candidates.FirstOrDefault();
    }

    private static (string? Endpoint, string? AdbPath, string? Error) ReadUafConnection(UmaPacerContext current)
    {
        try
        {
            var selected = MaaUmaSharedConnection.ReadActive();
            if (!MaaUmaSharedConnection.SameSerial(selected.Endpoint, current.Endpoint))
                return (null, null, "控制器已变化，请确认模拟器选择。");
            return (selected.Endpoint, selected.AdbPath, null);
        }
        catch (InvalidOperationException)
        {
            return (null, null, "请先在系统设置或日活页选择本机模拟器。");
        }
    }

    private async Task StartUafFromOverviewAsync(JObject doc)
    {
        if (archivingUaf || creatingUaf) throw new InvalidOperationException("正在处理本轮记录，请稍候。");
        OverviewSettingsRequested?.Invoke();
        if (uafProcess != null)
            throw new InvalidOperationException("UAF 育成正在运行中。");
        var current = context();
        var (device, adb, connErr) = ReadUafConnection(current);
        if (connErr != null || device == null || adb == null)
            throw new InvalidOperationException(connErr ?? "尚未选择可用模拟器。");
        if (current.DailyRunning || Active.Contains(snapshot.Obj("control").Str("state") ?? "idle") ||
            snapshot?["daily_pending"]?.Value<bool>() == true || snapshot?["device_owner"] is JObject)
            throw new InvalidOperationException("当前有其他任务占用设备，请先完成或停止该任务。");
        if (!File.Exists(adb) || !File.Exists(UafPythonPath) || !File.Exists(UafScriptPath))
            throw new InvalidOperationException("未找到 ADB 或 UAF 运行文件，请检查安装。");
        var existing=FindUafRun(device,out bool pending);
        if(pending && existing!=null)
        {
            if(TopLevel.GetTopLevel(this) is not Window window ||
                !await SharedSkillWorkspace.Confirm(window,"另开一轮 UAF？",
                    "当前设备有未完成的批次。若要保留原方案、局数和剩余补给，请取消并在运行总览点「继续本轮」。另开后原批将归档，不删除游戏存档。","另开一轮"))return;
            var refreshed=context();
            if(!IsUafScenario || uafProcess!=null || !MaaUmaSharedConnection.SameSerial(device,refreshed.Endpoint)
                || refreshed.DailyRunning || snapshot?["device_owner"] is JObject || FindUafRun(device,out bool stillPending)!=existing||!stillPending)
                throw new InvalidOperationException("设备或原批状态有变化，请重新核对。");
        }
        // career_session archives prior runs under the device lock after creating the new series.
        var lib = workflowLibrary!;
        var parent = lib.SelectedModeId == "parent_career";
        var request = UafRunOptions.BuildRequest(doc, device, parent, lib.SelectedConfigurationLabel, AppContext.BaseDirectory);
        Directory.CreateDirectory(UafRunsHome);
        var endpointKey = device.Split(':').Last();
        var runDir = Path.Combine(UafRunsHome, $"{endpointKey}-{DateTime.Now:yyyyMMdd-HHmmss-fff}");
        Directory.CreateDirectory(runDir);
        creatingUaf = true;
        try
        {
            await using (var fs = new FileStream(Path.Combine(runDir, "request.json"), FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                await fs.WriteAsync(Encoding.UTF8.GetBytes(request.ToString()));
            }
            LaunchUafProcess(runDir, device, adb, resume: false);
        }
        finally { creatingUaf = false; }
    }

    private Task ResumeUafFromOverviewAsync(UafFinishTarget? approved = null)
    {
        if (archivingUaf || creatingUaf || uafProcess != null || (confirmingUafFinish && approved == null)) return Task.CompletedTask;
        var current = context();
        var (device, adb, connErr) = ReadUafConnection(current);
        if (connErr != null || device == null || adb == null)
        {
            hint.Text = connErr ?? "尚未选择可用模拟器。";
            Render(current);
            return Task.CompletedTask;
        }
        if (current.DailyRunning || Active.Contains(snapshot.Obj("control").Str("state") ?? "idle") ||
            snapshot?["daily_pending"]?.Value<bool>() == true || snapshot?["device_owner"] is JObject)
        {
            hint.Text = "当前有其他任务占用设备，请先完成或停止该任务。";
            Render(current);
            return Task.CompletedTask;
        }
        var dir = FindUafRun(device, out var hasPending);
        if (approved != null && (!IsUafScenario || submitting || presetBusy || !endpointAllowed(device)
            || !hasPending || dir == null || ReadUafFinishTarget(dir, device) != approved))
            throw new InvalidOperationException("设备或暂停记录已变化，请重新核对当前局。");
        if (!hasPending || dir == null) return Task.CompletedTask;
        if (!File.Exists(adb) || !File.Exists(UafPythonPath) || !File.Exists(UafScriptPath))
        {
            hint.Text = "未找到 ADB 或 UAF 运行文件，请检查安装。";
            Render(current);
            return Task.CompletedTask;
        }
        var flag = Path.Combine(dir, "pause.flag");
        if (File.Exists(flag)) File.Delete(flag);
        LaunchUafProcess(dir, device, adb, resume: true, approved: approved);
        return Task.CompletedTask;
    }

    private static ProcessStartInfo UafLaunchInfo(string runDir, string device, string adb, bool resume, UafFinishTarget? approved, UafRefreshWakeTarget? autoWake = null)
    {
        var args = new ProcessStartInfo(UafPythonPath)
        {
            WorkingDirectory = Path.GetDirectoryName(UafScriptPath)!,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var arg in new[] { "-B", "-u", "-X", "utf8", UafScriptPath, "--scenario", "uaf", "--adb", adb, "--serial", device, "--run", Path.GetFileName(runDir)!, resume ? "--resume" : "--start" })
            args.ArgumentList.Add(arg);

        if (approved != null)
        {
            if (!resume || autoWake != null || approved.Root != runDir || approved.Device != device)
                throw new InvalidOperationException("手动收尾只能用于原设备的当前局。");
            args.ArgumentList.Add("--manual-finish-round");
            args.ArgumentList.Add(approved.Round.ToString(System.Globalization.CultureInfo.InvariantCulture));
            args.ArgumentList.Add("--manual-finish-key");
            args.ArgumentList.Add(approved.Key);
        }
        if (autoWake != null)
        {
            if (!resume || approved != null || autoWake.Root != runDir || autoWake.Device != device)
                throw new InvalidOperationException("自动唤醒续跑参数与目标记录不匹配。");
            args.ArgumentList.Add("--auto-refresh-wake");
            args.ArgumentList.Add("--expected-refresh-until");
            args.ArgumentList.Add(autoWake.WaitUntil.ToString("R", System.Globalization.CultureInfo.InvariantCulture));
            args.ArgumentList.Add("--expected-plan-key");
            args.ArgumentList.Add(autoWake.PlanKey);
        }
        return args;
    }

    private void LaunchUafProcess(string runDir, string device, string adb, bool resume, UafFinishTarget? approved = null, UafRefreshWakeTarget? autoWake = null)
    {
        var args = UafLaunchInfo(runDir, device, adb, resume, approved, autoWake);
        var proc = new Process { StartInfo = args, EnableRaisingEvents = true };
        proc.OutputDataReceived += (_, e) =>
        {
            if (string.IsNullOrWhiteSpace(e.Data)) return;
            var line = e.Data.Trim();
            Dispatcher.UIThread.Post(() =>
            {
                uafLiveLine = line;
                if (line.Contains("检查点通知", StringComparison.Ordinal))
                {
                    hint.Text = line;
                    (TopLevel.GetTopLevel(this) as Window)?.Activate();
                }
                Render(context());
            });
        };

        try
        {
            if (!proc.Start()) throw new InvalidOperationException("未能启动 UAF 运行进程。");
        }
        catch
        {
            proc.Dispose();
            throw;
        }
        uafStopNotice = uafStopNoticeRun = null;
        uafProcess = proc;
        uafActiveRun = runDir;
        uafPauseRequested = false;
        uafStopRequested = false;
        uafLiveLine = resume ? "正在读取上一局进度…" : "正在核对模拟器和育成方案…";
        commandError = null;
        proc.BeginOutputReadLine();
        var stderrTask = proc.StandardError.ReadToEndAsync();
        Render(context());

        _ = Task.Run(async () =>
        {
            string detail = "";
            try
            {
                await proc.WaitForExitAsync();
                detail = await stderrTask;
                if (!string.IsNullOrWhiteSpace(detail))
                    File.WriteAllText(Path.Combine(runDir, "diagnostics.txt"), detail, Encoding.UTF8);
            }
            catch (Exception ex)
            {
                detail = ex.Message;
            }
            finally
            {
                var exitCode = 1;
                try { exitCode = proc.ExitCode; } catch (InvalidOperationException) { }
                proc.Dispose();
                Dispatcher.UIThread.Post(() =>
                {
                    uafProcess = null;
                    if (exitCode != 0 && (uafPauseRequested || uafStopRequested))
                    {
                        uafStopNoticeRun = runDir;
                        uafStopNotice = uafStopRequested ? "脚本已停止，当前局及批次已保留。" : "已暂停，当前局及批次已保留。";
                    }
                    uafPauseRequested = false;
                    uafStopRequested = false;
                    if (exitCode == 0)
                    {
                        var waitUntil = ReadUafWaitingRefreshUntil(runDir);
                        uafLiveLine = waitUntil != null
                            ? $"今日借用已用完，已释放设备，等待 {FormatBeijingRefreshTime(waitUntil.Value)} 刷新后自动续跑。"
                            : "本轮已完成，可在记录目录查看详情。";
                    }
                    else if (!string.IsNullOrWhiteSpace(detail))
                        uafLiveLine = "本局已暂停，诊断信息已保存到记录目录。";
                    Render(context());
                });
            }
        });
    }

    private sealed record UafArchiveTarget(string Root, string Serial, int Round, int Total, string PlanKey);
    private bool archivingUaf, creatingUaf;
    private string? uafStopNotice;
    private string? uafStopNoticeRun;

    private static UafArchiveTarget? ArchiveTarget(string dir, string endpoint)
    {
        // A killed worker may leave the row as "running". The archive helper rechecks
        // this exact journal under the device lock without opening an ADB connection.
        var series = ReadJsonShared(Path.Combine(dir, "series.json"));
        var batch = series.Obj("career_batch");
        if (series.Str("schema") != "maauma.career.series.v1" || series.Str("endpoint") is not string serial
            || !MaaUmaSharedConnection.SameSerial(serial, endpoint)
            || !Regex.IsMatch(serial, @"\A127\.0\.0\.1:[0-9]{1,5}\z")
            || !Path.GetFileName(dir).StartsWith(serial.Split(':')[1] + "-", StringComparison.Ordinal)
            || series["plan_key"] is not JValue { Value: string key } || !Regex.IsMatch(key, @"\A[0-9a-f]{64}\z")
            || batch?["started"] is not JValue { Value: long n } || n is < 1 or > 1000
            || batch["max_careers"] is not JValue { Value: long total } || total < n || total > 1000
            || batch["completed"] is not JValue { Value: long completed } || completed < 0 || completed >= total
            || batch.Val("stopped_after") != null || File.Exists(Path.Combine(dir, "discarded.flag")))
            return null;
        return new(dir, serial, (int)n, (int)total, key);
    }

    private bool ArchiveIdle(UmaPacerContext current) =>
        IsUafScenario && !confirmingUafFinish && uafProcess == null && !creatingUaf && !current.DailyRunning && !submitting && !presetBusy
        && snapshot.Bool("daily_pending") != true && snapshot.Val("device_owner") == null
        && !Active.Contains(snapshot.Obj("control").Str("state") ?? "idle")
        && snapshot.Obj("control").Bool("tap_in_flight") != true;

    private static ProcessStartInfo ArchiveInfo(UafArchiveTarget target)
    {
        var directory = Path.GetDirectoryName(UafScriptPath)!;
        var info = new ProcessStartInfo(UafPythonPath)
        {
            WorkingDirectory = directory, UseShellExecute = false, CreateNoWindow = true
        };
        foreach (var arg in new[] { "-IB", "-X", "utf8", Path.Combine(directory, "archive_uaf_run.py"),
            "--serial", target.Serial, "--run", Path.GetFileName(target.Root), "--round",
            target.Round.ToString(System.Globalization.CultureInfo.InvariantCulture), "--plan-key", target.PlanKey })
            info.ArgumentList.Add(arg);
        return info;
    }

    private static async Task<bool> RunArchiveAsync(ProcessStartInfo info)
    {
        using var worker = Process.Start(info);
        if (worker == null) return false;
        await worker.WaitForExitAsync();
        return worker.ExitCode == 0;
    }

    private Task ArchivePendingUafAsync(Func<ProcessStartInfo, Task<bool>> archive) =>
        ArchiveVerifiedBatch(archive,null);
    private async Task ArchiveVerifiedBatch(Func<ProcessStartInfo, Task<bool>> archive,UafArchiveTarget? approved)
    {
        if (archivingUaf || !ArchiveIdle(context()) || stop.Tag is not UafArchiveTarget target
            || TopLevel.GetTopLevel(this) is not Window owner) return;
        archivingUaf = true;
        try
        {
            Render(context());
            if(approved!=null && approved!=target)return;
            if (approved==null && !await SharedSkillWorkspace.Confirm(owner, "结束本轮 UAF？",
                $"设备 {target.Serial} 的第 {target.Round} / {target.Total} 局已保留。仅归档本机当前批次，之后不能再从面板继续本轮。\n\n"
                + "不会删除游戏存档，不会把本局计为完成，也不会开启下一局。已有复盘记录会保留。", "确认结束本轮")) return;
            var current = context();
            var latest = FindUafRun(current.Endpoint, out var pending);
            if (!ArchiveIdle(current) || !pending || latest != target.Root || ArchiveTarget(latest, current.Endpoint) != target)
            {
                uafStopNoticeRun = target.Root;
                hint.Text = uafStopNotice = "任务、设备或批次已变化，本次未归档。请重新核对。";
                return;
            }
            uafStopNoticeRun = target.Root;
            if (!await archive(ArchiveInfo(target)) || !File.Exists(Path.Combine(target.Root, "discarded.flag")))
            {
                uafStopNotice = "未确认归档成功，请检查是否仍有任务占用，刷新后重试。";
                return;
            }
            uafActiveRun = null;
            uafLiveLine = "";
            uafStopNotice = "本轮已结束，记录保留供复盘。游戏存档未改动。";
        }
        catch (Exception)
        {
            uafStopNoticeRun = target.Root;
            uafStopNotice = "未确认归档成功，请刷新记录并检查本地运行文件。";
        }
        finally
        {
            archivingUaf = false;
            Render(context());
        }
    }

    private void PauseUafFromOverview()
    {
        if (uafPauseRequested || uafStopRequested || uafProcess == null || string.IsNullOrEmpty(uafActiveRun)) return;
        Directory.CreateDirectory(uafActiveRun);
        File.WriteAllText(Path.Combine(uafActiveRun, "pause.flag"), "user");
        uafPauseRequested = true;
        uafLiveLine = "已请求暂停，等当前步骤结束。";
        Render(context());
    }

    private async Task StopUafFromOverviewAsync()
    {
        if (archivingUaf || uafStopRequested) return;
        var proc = uafProcess;
        if (proc == null)
        {
            await ArchivePendingUafAsync(RunArchiveAsync);
            return;
        }
        if (!string.IsNullOrEmpty(uafActiveRun))
        {
            Directory.CreateDirectory(uafActiveRun);
            if (!uafPauseRequested) File.WriteAllText(Path.Combine(uafActiveRun, "pause.flag"), "user");
            File.WriteAllText(Path.Combine(uafActiveRun, "stop-after.flag"), "user");
        }
        uafStopRequested = true;
        uafLiveLine = "正在停止脚本…";
        Render(context());
        try
        {
            var waitTask = proc.WaitForExitAsync();
            var finished = await Task.WhenAny(waitTask, Task.Delay(3000));
            if (finished != waitTask && !proc.HasExited)
                proc.Kill(entireProcessTree: true);
        }
        catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception) { }
    }

    private static UafFinishTarget? ReadUafFinishTarget(string dir, string endpoint)
    {
        // Use the owner's round folder, never a path supplied in a journal.
        try
        {
            if (File.Exists(Path.Combine(dir, "discarded.flag"))) return null;
            var (folder, round, total) = CareerRunProgress.Location(dir);
            var series = ReadJsonShared(Path.Combine(dir, "series.json"));
            var batch = series.Obj("career_batch");
            var id = Path.GetFileName(folder);
            if (series.Str("schema") != "maauma.career.series.v1" || series.Str("endpoint") is not string serial
                || !MaaUmaSharedConnection.SameSerial(serial, endpoint)
                || series.Str("plan_key") is not string planKey || batch.Arr("runs") is not JArray rows
                || rows.Count != round || batch.Str("current_run_id") != id || rows[round - 1].Str("run_id") != id
                || rows[round - 1].Str("status") != "stopped" || (int?)batch["completed"] != round - 1
                || batch.Val("stopped_after") != null || File.Exists(Path.Combine(folder, "complete.json")))
                return null;
            var state = ReadJsonShared(Path.Combine(folder, "state.json"));
            if (state == null || state.Str("scenario") != "uaf" || state["entered"] is not JValue { Value: true }
                || state["finishing"] is not JValue { Value: true } || state["done"] is JValue { Value: true }
                || state["turn"]?.Type != JTokenType.Integer || (int?)state["turn"] != 77
                || state["key"] is not JValue { Value: string key } || !Regex.IsMatch(key, @"\A[0-9a-f]{64}\z"))
                return null;
            return new(dir, serial, round, total, key, planKey, File.Exists(Path.Combine(dir, "stop-after.flag")));
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException
            or Newtonsoft.Json.JsonException or FormatException or InvalidCastException or OverflowException or ArgumentException)
        {
            return null;
        }
    }

    private async Task ConfirmUafFinishAsync()
    {
        if (archivingUaf || confirmingUafFinish || !IsUafScenario || uafProcess != null || !manualUafFinish.IsEnabled
            || manualUafFinish.Tag is not UafFinishTarget target || TopLevel.GetTopLevel(this) is not Window owner)
            return;
        confirmingUafFinish = true;
        try
        {
            var last = target.Round == target.Total || target.StopAfter;
            var next = last ? "核对后仅标记本局完成，本轮结束，不会再开局。"
                : $"核对后标记本局完成，按原方案继续剩余 {target.Total - target.Round} 局，沿用本轮剩余额度，不重置预算。";
            if (await SharedSkillWorkspace.Confirm(owner, $"UAF · 第 {target.Round} / {target.Total} 局手动收尾",
                $"请确认设备 {target.Device} 仍是同一账号，已在游戏内手动完成本局的因子选择和奖励结算，并已回到主页。\n\n{next}",
                last ? "核对并结束本轮" : "核对并继续本轮"))
                await ResumeUafFromOverviewAsync(target);
        }
        catch (Exception ex)
        {
            hint.Text = "手动收尾未能启动，请核对本轮记录。" + ex.Message;
            DisplayStartReason(hint.Text);
        }
        finally { confirmingUafFinish = false; }
    }

    private static UafRefreshWakeTarget? ReadUafRefreshWakeTarget(string? dir, string? endpoint)
    {
        try
        {
            if (string.IsNullOrEmpty(dir)
                || File.Exists(Path.Combine(dir, "discarded.flag"))
                || File.Exists(Path.Combine(dir, "pause.flag"))
                || File.Exists(Path.Combine(dir, "stop-after.flag")))
                return null;
            var series = ReadJsonShared(Path.Combine(dir, "series.json"));
            var batch = series.Obj("career_batch");
            if (series == null || batch == null
                || series.Str("schema") != "maauma.career.series.v1"
                || batch.Val("stopped_after") != null)
                return null;
            var serial = series.Str("endpoint");
            if (string.IsNullOrEmpty(serial)) return null;
            if (!string.IsNullOrEmpty(endpoint) && !MaaUmaSharedConnection.SameSerial(serial, endpoint))
                return null;
            var planKey = series.Str("plan_key");
            if (string.IsNullOrEmpty(planKey) || !Regex.IsMatch(planKey, @"\A[0-9a-f]{64}\z"))
                return null;
            var completed = (int?)batch["completed"] ?? 0;
            var maxCareers = (int?)batch["max_careers"] ?? 0;
            if (maxCareers <= 0 || completed < 0 || completed >= maxCareers)
                return null;
            var token = series.SelectToken("parent_rotation.waiting_refresh_until");
            if (token?.Type is JTokenType.Float or JTokenType.Integer)
            {
                var value = token.Value<double>();
                if (double.IsFinite(value) && value >= MinValidRefreshUnix && value <= MaxValidRefreshUnix)
                    return new UafRefreshWakeTarget(dir, serial, planKey, value);
            }
            return null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or Newtonsoft.Json.JsonException
            or ArgumentException or FormatException or InvalidCastException or OverflowException)
        {
            return null;
        }
    }

    private static double? ReadUafWaitingRefreshUntil(string? dir) =>
        ReadUafRefreshWakeTarget(dir, null)?.WaitUntil;

    private static string FormatBeijingRefreshTime(double unixSeconds)
    {
        if (!double.IsFinite(unixSeconds) || unixSeconds < MinValidRefreshUnix || unixSeconds > MaxValidRefreshUnix)
            return "05:00";
        return DateTimeOffset.FromUnixTimeSeconds((long)unixSeconds).ToOffset(TimeSpan.FromHours(8)).ToString("MM-dd HH:mm");
    }

    private void AutoResumeUafWaitingRefresh(UafRefreshWakeTarget target, string adb)
    {
        if (uafProcess != null || archivingUaf || creatingUaf || confirmingUafFinish)
            return;
        if (File.Exists(Path.Combine(target.Root, "pause.flag"))
            || File.Exists(Path.Combine(target.Root, "stop-after.flag"))
            || File.Exists(Path.Combine(target.Root, "discarded.flag")))
            return;
        if (!File.Exists(adb) || !File.Exists(UafPythonPath) || !File.Exists(UafScriptPath))
            return;
        LaunchUafProcess(target.Root, target.Device, adb, resume: true, approved: null, autoWake: target);
    }

    private void UafRefreshWakeTimerTick(object? sender, EventArgs args)
    {
        try
        {
            if (!pacerCenter || uafProcess != null || archivingUaf || creatingUaf
                || confirmingUafFinish || submitting || presetBusy)
                return;
            var current = context();
            if (!endpointAllowed(current.Endpoint) || current.DailyRunning
                || Active.Contains(snapshot.Obj("control").Str("state") ?? "idle")
                || snapshot?["daily_pending"]?.Value<bool>() == true
                || snapshot?["device_owner"] is JObject)
                return;
            var dir = FindUafRun(current.Endpoint, out var hasPending);
            if (!hasPending || dir == null) return;
            var target = ReadUafRefreshWakeTarget(dir, current.Endpoint);
            if (target == null) return;
            if (DateTimeOffset.UtcNow.ToUnixTimeSeconds() < target.WaitUntil) return;
            if ((DateTime.UtcNow - uafLastAutoWakeAttemptUtc).TotalSeconds < 30) return;
            var (device, adb, connErr) = ReadUafConnection(current);
            if (connErr != null || device == null || adb == null) return;
            if (!MaaUmaSharedConnection.SameSerial(target.Device, device)) return;
            uafLastAutoWakeAttemptUtc = DateTime.UtcNow;
            uafLiveLine = "已到北京时间 05:00 借用刷新时间，正在自动续跑本轮…";
            AutoResumeUafWaitingRefresh(target, adb);
        }
        catch (Exception)
        {
            uafLastAutoWakeAttemptUtc = DateTime.UtcNow;
        }
    }

    private void ApplyUafOverviewRender(UmaPacerContext current)
    {
        var running = uafProcess != null;
        var dir = FindUafRun(current.Endpoint, out var hasPending);
        string roundDir = dir ?? "";
        int index = 1, maximum = 1;
        if (dir != null)
        {
            try { (roundDir, index, maximum) = CareerRunProgress.Location(dir); }
            catch (IOException) { }
            catch (InvalidDataException) { }
            catch (Newtonsoft.Json.JsonException) { }
        }
        runRoot = !string.IsNullOrEmpty(roundDir) ? roundDir : UafRunsHome;

        var stateObj = string.IsNullOrEmpty(roundDir) ? null : ReadJsonShared(Path.Combine(roundDir, "state.json"));
        var planObj = string.IsNullOrEmpty(roundDir) ? null : ReadJsonShared(Path.Combine(roundDir, "plan.json"));
        string? latestBoardPath = !string.IsNullOrEmpty(roundDir) && Directory.Exists(roundDir)
            ? Directory.EnumerateFiles(roundDir, "board-*.json").OrderByDescending(x => x).FirstOrDefault()
            : null;
        var boardObj = latestBoardPath == null ? null : ReadJsonShared(latestBoardPath);

        var turn = (int?)stateObj?["turn"] ?? 0;
        var wins = stateObj?["wins"]?.Values<int>().ToArray() ?? [];
        var outings = (int?)stateObj?["outings"] ?? 0;
        var done = stateObj?.Value<bool>("done") == true;
        var finishing = stateObj?.Value<bool>("finishing") == true;
        var discarded = dir != null && File.Exists(Path.Combine(dir, "discarded.flag"));
        var waitUntil = (!running && hasPending && dir != null) ? ReadUafWaitingRefreshUntil(dir) : null;
        var uafState = running ? (uafStopRequested ? "stop_requested" : uafPauseRequested ? "pause_requested" : "running")
            : hasPending ? "paused" : "idle";

        stateText.Text = running ? (uafStopRequested ? "正在停止" : uafPauseRequested ? "正在暂停" : "运行中")
            : waitUntil != null ? "等待刷新"
            : hasPending ? "已暂停" : "待开始";
        overviewProgress.Text = dir == null ? "UAF · 本轮尚未开始"
            : (!running && !hasPending && done) ? "UAF · 上局已完成 · 可开始新一轮"
            : (!running && !hasPending && discarded) ? "UAF · 上局已归档 · 可开始新一轮"
            : waitUntil != null ? $"UAF · 第 {index} / {maximum} 局 · 等待 {FormatBeijingRefreshTime(waitUntil.Value)} 自动续跑"
            : $"UAF · 第 {index} / {maximum} 局 · " + (done ? "已完成" : finishing ? "收尾中" : running ? "运行中" : "已保留");

        if (planObj != null)
        {
            var strat = (string?)planObj["strategy"] ?? "";
            var stratId = (string?)planObj["strategy_id"] ?? "";
            career.IsVisible = true;
            career.Text = $"UAF · {planObj["name"]} {planObj["outfit"]} · {UafRunOptions.DisplayStrategy(stratId, string.IsNullOrEmpty(strat) ? stratId : strat)}";
            overviewEquipment.IsVisible = true;
            var lastBet = planObj.Str("mode") == "parent" ? UafLastBet.EnabledCaption(planObj) : null;
            overviewEquipment.Text = lastBet == null
                ? $"失败率上限 {planObj["max_risk"]}% · {planObj["label"]}"
                : $"平时失败率上限 {planObj["max_risk"]}% · 末练{lastBet}，最高 50% · {planObj["label"]}";
        }
        else
        {
            career.IsVisible = true;
            career.Text = "UAF · 等待开始";
            overviewEquipment.IsVisible = false;
        }

        var hp = (int?)boardObj?.SelectToken("board.vital");
        var pt = (int?)boardObj?.SelectToken("board.skill_pt");
        var winsText = wins.Length == 0 ? "待开赛" : string.Join("/", wins);
        date.Text = $"第 {Math.Min(78, turn + 1)}/78 回合 · 凉花 {outings}/5 · 大赛 {winsText}"
            + (hp != null ? $" · 体力 {hp}" : "")
            + (pt != null ? $" · {pt} Pt" : "");
        currentStep.IsVisible = false;

        var boardStats = boardObj?.SelectToken("board.stats")?.Values<int>().ToArray() ?? [];
        var currentStats = boardStats.Length == 5
            ? new JObject
            {
                ["speed"] = boardStats[0],
                ["stamina"] = boardStats[1],
                ["power"] = boardStats[2],
                ["guts"] = boardStats[3],
                ["wisdom"] = boardStats[4]
            }
            : null;
        var synthRecord = new JObject
        {
            ["next_turn"] = done ? 78 : Math.Min(78, turn + (running || hasPending ? 0 : 0)),
            ["total_turns"] = 78
        };
        UpdateOverviewProgressBars(synthRecord, null, currentStats);

        ObserveUafRuntimeClock(dir, roundDir, running, hasPending, done, discarded);
        RenderUafCaptureStatus(current, roundDir, running);
        RenderUafRealtimeLuck(roundDir, uafState, running, hasPending, done, wins);


        var tracePath = string.IsNullOrEmpty(roundDir) ? "" : Path.Combine(roundDir, "trace.jsonl");
        var tailLines = string.IsNullOrEmpty(tracePath) ? [] : ReadTailLinesShared(tracePath, 35);
        var formatted = new List<string>();
        string? latestMsg = null;
        uafReportTarget = null;
        foreach (var raw in tailLines)
        {
            try
            {
                var ev = JObject.Parse(raw);
                var at = ((string?)ev["at"] ?? "");
                if (!running && !done && !discarded && dir!=null && raw==tailLines[^1]
                    && (string?)ev["kind"]=="pause" && at.Length==19)
                    uafReportTarget=(Path.GetFileName(dir),index,at);
                if (at.Length >= 19) at = at[11..19];
                var msg = (string?)ev["message"];
                if (!string.IsNullOrWhiteSpace(msg))
                {
                    latestMsg = msg;
                    formatted.Add($"{at} {msg}");
                }
            }
            catch (Newtonsoft.Json.JsonException) { }
        }

        stopReportAvailable=uafReportTarget.HasValue;
        submitStopReport.IsEnabled=stopReportAvailable&&!stopReportBusy;
        if (!running && archivingUaf)
            action.Text = "正在核对本轮记录…";
        else if (!running && dir != null && dir == uafStopNoticeRun && uafStopNotice != null)
            action.Text = uafStopNotice;
        else if (!running && discarded)
            action.Text = "本轮已归档，记录保留供复盘。";
        else if (running && (uafPauseRequested || uafStopRequested))
            action.Text = uafStopRequested ? "正在停止脚本…" : "已请求暂停，等当前步骤结束。";
        else if (stateObj?.Value<bool>("skills_started") == true && stateObj?.Value<bool>("skills_done") != true && !string.IsNullOrEmpty(roundDir))
            action.Text = SkillProgress(roundDir);
        else if (running && !string.IsNullOrWhiteSpace(uafLiveLine))
            action.Text = uafLiveLine;
        else if (!string.IsNullOrWhiteSpace(latestMsg))
            action.Text = latestMsg;
        else if (done)
            action.Text = "本局已完成。";
        else
            action.Text = "等待本局运行记录";

        log.Text = dir == null
            ? "尚无 UAF 运行记录。"
            : $"局号：{Path.GetFileName(roundDir)}\n状态：{stateText.Text}\n" + (formatted.Count == 0 ? "暂无文字日志" : string.Join("\n", formatted));

        var foreignBusy = (snapshot?["device_owner"] is JObject occ && (string?)occ["owner"] != "pacer")
            || Active.Contains(snapshot.Obj("control").Str("state") ?? "idle");
        var dailyPending = (bool?)snapshot?["daily_pending"] == true;
        var canOperate = !archivingUaf && !creatingUaf && endpointAllowed(current.Endpoint) && !submitting && !presetBusy && !foreignBusy && !dailyPending && !current.DailyRunning;

        resumeRecord.IsVisible = continueFound.IsVisible = resumeManualHandoff.IsVisible =
            newCareerAfterHandoff.IsVisible = manualHandoffStatus.IsVisible =
            continuationStatus.IsVisible = continuationResults.IsVisible = false;

        resumeWorkflowSnapshot.IsVisible = hasPending && !running;
        resumeWorkflowSnapshot.Content = maximum > 1 ? "继续本轮" : "继续原局";
        resumeWorkflowSnapshot.IsEnabled = !endingFromRun && canOperate && hasPending && !running;
        ToolTip.SetTip(resumeWorkflowSnapshot, "沿用当前未完成 UAF 记录的原方案与进度继续运行。");

        manualUafFinish.Tag = hasPending && !running && finishing && !done && !discarded && dir != null
            ? ReadUafFinishTarget(dir, current.Endpoint) : null;
        manualUafFinish.IsVisible = manualUafFinish.Tag != null;
        manualUafFinish.IsEnabled = manualUafFinish.IsVisible && canOperate && snapshot?["device_owner"] is not JObject;

        start.Content = hasPending && !running ? "另开新一轮…" : "开始新一轮";
        start.IsVisible = true;
        start.IsEnabled = !endingFromRun && canOperate && !running && workflowLibrary?.LibraryReady == true;
        pause.IsVisible=running;
        pause.Content = "暂停本轮";
        afterHome.IsVisible=running && maximum>1 && index<maximum;
        afterHome.IsEnabled=running && !done && !uafPauseRequested && !uafStopRequested && !endingFromRun;
        string? marker=running && uafActiveRun!=null?BoundaryMarker(uafActiveRun,index):null;
        afterHome.Content=marker!=null && File.Exists(marker)?"取消局间暂停":"本局后暂停";
        ToolTip.SetTip(afterHome,"结算并回到主页后暂停。保留剩余局数，稍后可继续。");
        endUaf.IsVisible=running;
        endUaf.IsEnabled=running && !uafStopRequested && !endingFromRun;
        ToolTip.SetTip(endUaf,"停止并归档此批次，保留游戏存档和复盘。");
        pause.IsEnabled = running && !uafPauseRequested && !uafStopRequested;
        var pendingArchive = !running && hasPending && dir != null;
        stop.Tag = pendingArchive ? ArchiveTarget(dir!, current.Endpoint) : null;
        stop.IsVisible=!pacerCenter || pendingArchive;
        stop.Content = pendingArchive ? "结束本轮" : "停止脚本";
        stop.IsEnabled = running ? !uafStopRequested : !endingFromRun && !archivingUaf && stop.Tag != null && ArchiveIdle(current);
        ToolTip.SetTip(stop, pendingArchive ? "仅归档本轮记录，不删除游戏存档，不会开下一局。" : "停止脚本会保留当前育成。");

        UpdateOverviewStatus(current, uafState, running, foreignBusy, dailyPending, workflowLibrary?.LibraryReady == true);
        if (hasPending && !running && canOperate && (waitUntil!=null || manualUafFinish.IsVisible))
            DisplayStartReason(waitUntil != null
                ? (DateTimeOffset.UtcNow.ToUnixTimeSeconds() >= waitUntil.Value
                    ? "已到 05:00 刷新时间，将自动续跑（也可直接点「继续本轮」）。"
                    : $"今日借用已用完，已释放设备；将在 {FormatBeijingRefreshTime(waitUntil.Value)} 刷新且设备空闲时自动续跑。")
                : manualUafFinish.IsVisible
                    ? $"仍在结算中请点「{resumeWorkflowSnapshot.Content}」。已结算回主页可点「已手动收尾」。仅归档请点「结束本轮」。"
                    : "沿用原进度请点继续。仅归档本轮请点「结束本轮」，无需先恢复游戏。");
        RenderUafDashboard(dir,roundDir,index,maximum,running,hasPending,done,discarded,planObj,stateObj,boardObj,formatted,wins,outings,turn,hp,pt);
        PrimaryRunStateChanged?.Invoke(start.Content?.ToString() ?? "开始新一轮", start.IsEnabled, running);
    }

    internal static List<string> ReadNames(JObject? list)
    {
        var tiers = (list?["tiers"] as JArray)?.OfType<JObject>().ToArray() ?? [];
        int cutoff = (int?)list?["through"] ?? 0;
        if (cutoff < 1 || cutoff > tiers.Length) return [];
        var avoid = (list?["avoid"] as JArray)?.Values<string>().Where(x => x != null).ToHashSet() ?? [];
        return tiers.Take(cutoff).SelectMany(t => (t["skills"] as JArray ?? new JArray()).Values<string>())
            .Where(s => !string.IsNullOrWhiteSpace(s) && !avoid.Contains(s)).Select(s => s!).Distinct().ToList();
    }
}
