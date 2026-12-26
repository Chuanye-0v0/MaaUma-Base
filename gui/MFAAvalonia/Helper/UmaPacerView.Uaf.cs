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
    private readonly Button discardUafRun = new() { Name = "PacerDiscardUafRun", Content = "放弃本轮重配", IsVisible = false };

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
        // Automatically retire any older unfinished local folders on this device (matching L'Arc UX).
        if (Directory.Exists(UafRunsHome))
        {
            var oldKey = device.Split(':').Last();
            foreach (var oldDir in Directory.EnumerateDirectories(UafRunsHome, $"{oldKey}-*"))
            {
                try
                {
                    if (CareerRunProgress.Pending(oldDir))
                        File.WriteAllText(Path.Combine(oldDir, "discarded.flag"), DateTime.Now.ToString("O"), Encoding.UTF8);
                }
                catch (IOException) { }
            }
        }

        var lib = workflowLibrary!;
        var parent = lib.SelectedModeId == "parent_career";
        var request = UafRunOptions.BuildRequest(doc, device, parent, lib.SelectedConfigurationLabel, AppContext.BaseDirectory);
        Directory.CreateDirectory(UafRunsHome);
        var endpointKey = device.Split(':').Last();
        var runDir = Path.Combine(UafRunsHome, $"{endpointKey}-{DateTime.Now:yyyyMMdd-HHmmss-fff}");
        Directory.CreateDirectory(runDir);
        await using (var fs = new FileStream(Path.Combine(runDir, "request.json"), FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            await fs.WriteAsync(Encoding.UTF8.GetBytes(request.ToString()));
        }
        LaunchUafProcess(runDir, device, adb, resume: false);
    }

    private Task ResumeUafFromOverviewAsync()
    {
        if (uafProcess != null) return Task.CompletedTask;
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
        if (!hasPending || dir == null) return Task.CompletedTask;
        if (!File.Exists(adb) || !File.Exists(UafPythonPath) || !File.Exists(UafScriptPath))
        {
            hint.Text = "未找到 ADB 或 UAF 运行文件，请检查安装。";
            Render(current);
            return Task.CompletedTask;
        }
        var flag = Path.Combine(dir, "pause.flag");
        if (File.Exists(flag)) File.Delete(flag);
        LaunchUafProcess(dir, device, adb, resume: true);
        return Task.CompletedTask;
    }

    private void LaunchUafProcess(string runDir, string device, string adb, bool resume)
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

        var proc = new Process { StartInfo = args, EnableRaisingEvents = true };
        uafProcess = proc;
        uafActiveRun = runDir;
        uafPauseRequested = false;
        uafStopRequested = false;
        uafLiveLine = resume ? "正在读取上一局进度…" : "正在核对模拟器和育成方案…";
        commandError = null;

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

        proc.Start();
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
                    uafPauseRequested = false;
                    uafStopRequested = false;
                    if (exitCode == 0)
                        uafLiveLine = "本轮已完成，可在记录目录查看详情。";
                    else if (!string.IsNullOrWhiteSpace(detail))
                        uafLiveLine = "本局已暂停，诊断信息已保存到记录目录。";
                    Render(context());
                });
            }
        });
    }

    private void PauseUafFromOverview()
    {
        if (uafProcess == null || string.IsNullOrEmpty(uafActiveRun)) return;
        Directory.CreateDirectory(uafActiveRun);
        File.WriteAllText(Path.Combine(uafActiveRun, "pause.flag"), "user");
        uafPauseRequested = true;
        uafLiveLine = "正在暂停，保留当前育成…";
        Render(context());
    }

    private async Task StopUafFromOverviewAsync()
    {
        var proc = uafProcess;
        if (proc == null) return;
        if (!string.IsNullOrEmpty(uafActiveRun))
        {
            Directory.CreateDirectory(uafActiveRun);
            File.WriteAllText(Path.Combine(uafActiveRun, "pause.flag"), "user");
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

    private void DiscardPendingUafRun()
    {
        if (uafProcess != null) return;
        var dir = FindUafRun(context().Endpoint, out var hasPending);
        if (!hasPending || dir == null || !Directory.Exists(dir)) return;
        try
        {
            // Mark in-place instead of Directory.Move so open Explorer/analysis handles never throw IOException.
            File.WriteAllText(Path.Combine(dir, "discarded.flag"), DateTime.Now.ToString("O"), Encoding.UTF8);
            uafActiveRun = null;
            uafLiveLine = "";
            hint.Text = "已归档未完成的 UAF 记录（原目录保留供复盘），现在可按当前配置开始新一轮。";
            Render(context());
        }
        catch (Exception ex)
        {
            commandError = ex.Message;
            hint.Text = "归档失败：" + ex.Message;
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
        var uafState = running ? (uafStopRequested ? "stop_requested" : uafPauseRequested ? "pause_requested" : "running")
            : hasPending ? "paused" : "idle";

        stateText.Text = running ? (uafStopRequested ? "正在停止" : uafPauseRequested ? "正在暂停" : "运行中")
            : hasPending ? "已暂停" : "待开始";
        overviewProgress.Text = dir == null ? "UAF · 本轮尚未开始"
            : (!running && !hasPending && done) ? "UAF · 上局已完成 · 可开始新一轮"
            : (!running && !hasPending && discarded) ? "UAF · 上局已归档 · 可开始新一轮"
            : $"UAF · 第 {index} / {maximum} 局 · " + (done ? "已完成" : finishing ? "收尾中" : running ? "运行中" : "已保留");

        if (planObj != null)
        {
            var strat = (string?)planObj["strategy"] ?? "";
            var stratId = (string?)planObj["strategy_id"] ?? "";
            career.IsVisible = true;
            career.Text = $"UAF · {planObj["name"]} {planObj["outfit"]} · {(string.IsNullOrEmpty(strat) ? stratId : strat)}";
            overviewEquipment.IsVisible = true;
            overviewEquipment.Text = $"失败率上限 {planObj["max_risk"]}% · {planObj["label"]}";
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

        // Replace L'Arc's luck card values with UAF Meet wins while viewing UAF.
        realtimeLuckTitle.Text = "UAF 大赛胜场";
        realtimeLuckStateBadge.IsVisible = true;
        realtimeLuckStateTag.Text = wins.Length == 0 ? "未开赛" : $"{wins.Length}/5 届";
        realtimeLuckCardScore.Text = wins.Length == 0 ? "—" : $"{wins.Sum()} 胜";
        realtimeLuckCardCoverage.Text = wins.Length == 0 ? "每届满分 15 项（5 届共 75 项）" : $"分届：{string.Join(" / ", wins)}";
        realtimeLuckCardJudgment.Text = "UAF 暂不计算凯旋门胡度";
        realtimeLuckRecentBadge.IsVisible = false;
        realtimeLuckBubble.Text = running ? "稳稳推进中～" : hasPending ? "等你回来继续" : done ? "本局辛苦啦！" : "还没开局哦～";
        UpdateThermometerVisuals(wins.Length == 0 ? 0 : (wins.Sum() - wins.Length * 12) * 2.0);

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
        if (stateObj?.Value<bool>("skills_started") == true && stateObj?.Value<bool>("skills_done") != true && !string.IsNullOrEmpty(roundDir))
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
        var canOperate = endpointAllowed(current.Endpoint) && !submitting && !presetBusy && !foreignBusy && !dailyPending && !current.DailyRunning;

        resumeRecord.IsVisible = continueFound.IsVisible = resumeManualHandoff.IsVisible =
            newCareerAfterHandoff.IsVisible = manualHandoffStatus.IsVisible =
            continuationStatus.IsVisible = continuationResults.IsVisible = false;

        resumeWorkflowSnapshot.IsVisible = hasPending && !running;
        resumeWorkflowSnapshot.Content = maximum > 1 ? "继续本轮" : "继续原局";
        resumeWorkflowSnapshot.IsEnabled = canOperate && hasPending && !running;
        ToolTip.SetTip(resumeWorkflowSnapshot, "沿用当前未完成 UAF 记录的原方案与进度继续运行。");

        discardUafRun.IsVisible = false;
        discardUafRun.IsEnabled = false;

        start.Content = "开始新一轮";
        start.IsVisible = true;
        start.IsEnabled = canOperate && !running && workflowLibrary?.LibraryReady == true;
        pause.Content = "暂停";
        pause.IsEnabled = running && !uafPauseRequested && !uafStopRequested;
        stop.Content = "停止脚本";
        stop.IsEnabled = running;

        UpdateOverviewStatus(current, uafState, running, foreignBusy, dailyPending, workflowLibrary?.LibraryReady == true);
        if (hasPending && !running && canOperate)
            DisplayStartReason("可点「继续原局」接着跑，或直接点「开始新一轮」按当前配置重开（自动归档旧记录）");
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
