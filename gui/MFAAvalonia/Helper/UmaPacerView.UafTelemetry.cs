using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private const string UafDailyLuckFileName = "_uaf_realtime_luck_daily.json";

    private sealed record UafBoardLuckSample(
        int Turn,
        double ColObs,
        double ColExp,
        double ColVar,
        double RbObs,
        double RbExp,
        double RbVar,
        double PresObs,
        double PresExp,
        double PresVar);

    private sealed record UafRunTraceSummary(
        long TraceLength,
        long TraceTicks,
        DateTime? FirstAt,
        DateTime? LastAt,
        double PausedSeconds,
        string? CaptureBackend,
        string? CaptureMessage);

    private readonly Dictionary<string, UafBoardLuckSample> uafBoardLuckCache = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, UafRunTraceSummary> uafTraceCache = new(StringComparer.OrdinalIgnoreCase);

    private bool uafClockHasRun;
    private bool uafClockRunning;
    private bool uafClockPending;
    private double uafClockBaseActive;
    private double uafClockBasePaused;
    private DateTime uafClockAnchorUtc = DateTime.UtcNow;

    private string? uafLuckDailyDate;
    private JObject? uafDailyBest;
    private JObject? uafDailyWorst;

    private static DateTime? ParseTraceTime(JObject ev)
    {
        var raw = (string?)ev["at"];
        if (string.IsNullOrWhiteSpace(raw)) return null;
        return DateTime.TryParseExact(
            raw.Trim(),
            "yyyy-MM-dd HH:mm:ss",
            CultureInfo.InvariantCulture,
            DateTimeStyles.AssumeLocal,
            out var dt)
            ? dt
            : null;
    }

    private UafRunTraceSummary ReadUafTraceSummary(string runDir)
    {
        var tracePath = Path.Combine(runDir, "trace.jsonl");
        if (!File.Exists(tracePath))
            return new UafRunTraceSummary(0, 0, null, null, 0, null, null);

        FileInfo fi;
        try { fi = new FileInfo(tracePath); }
        catch (IOException) { return new UafRunTraceSummary(0, 0, null, null, 0, null, null); }

        if (uafTraceCache.TryGetValue(tracePath, out var cached)
            && cached.TraceLength == fi.Length
            && cached.TraceTicks == fi.LastWriteTimeUtc.Ticks)
        {
            return cached;
        }

        DateTime? firstAt = null;
        DateTime? lastAt = null;
        DateTime? pauseStart = null;
        double pausedSec = 0;
        string? captureBackend = null;
        string? captureMessage = null;

        try
        {
            using var fs = new FileStream(tracePath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            using var sr = new StreamReader(fs, Encoding.UTF8);
            string? line;
            while ((line = sr.ReadLine()) != null)
            {
                if (string.IsNullOrWhiteSpace(line)) continue;
                JObject ev;
                try { ev = JObject.Parse(line); }
                catch (Newtonsoft.Json.JsonException) { continue; }

                var kind = (string?)ev["kind"];
                if (captureBackend == null && kind == "capture-backend")
                {
                    captureBackend = (string?)ev["backend"] ?? "";
                    captureMessage = (string?)ev["message"];
                }

                var at = ParseTraceTime(ev);
                if (!at.HasValue) continue;
                firstAt ??= at.Value;
                if (pauseStart.HasValue && at.Value >= pauseStart.Value)
                {
                    pausedSec += (at.Value - pauseStart.Value).TotalSeconds;
                    pauseStart = null;
                }
                if (kind == "pause")
                    pauseStart = at.Value;
                lastAt = at.Value;
            }
        }
        catch (IOException)
        {
            return cached ?? new UafRunTraceSummary(0, 0, null, null, 0, null, null);
        }

        var summary = new UafRunTraceSummary(fi.Length, fi.LastWriteTimeUtc.Ticks, firstAt, lastAt, pausedSec, captureBackend, captureMessage);
        if (uafTraceCache.Count > 128)
            uafTraceCache.Clear();
        uafTraceCache[tracePath] = summary;
        return summary;
    }

    private void ObserveUafRuntimeClock(string? seriesDir, string roundDir, bool running, bool hasPending, bool done, bool discarded)
    {
        if (string.IsNullOrEmpty(roundDir) || !Directory.Exists(roundDir))
        {
            if (running)
            {
                uafClockHasRun = true;
                uafClockRunning = true;
                uafClockPending = true;
                uafClockBaseActive = 0;
                uafClockBasePaused = 0;
                uafClockAnchorUtc = DateTime.UtcNow;
            }
            else
            {
                uafClockHasRun = false;
                uafClockRunning = false;
                uafClockPending = false;
            }
            RefreshUafRuntimeClock();
            return;
        }

        var runDirs = new List<string>();
        var rootForSeries = string.IsNullOrEmpty(seriesDir) ? roundDir : seriesDir;
        var seriesObj = ReadJsonShared(Path.Combine(rootForSeries, "series.json"));
        if (seriesObj?["runs"] is JArray runsArr && runsArr.Count > 0)
        {
            foreach (var item in runsArr.OfType<JObject>())
            {
                var rpath = (string?)item["run_root"];
                if (!string.IsNullOrWhiteSpace(rpath) && Directory.Exists(rpath))
                    runDirs.Add(Path.GetFullPath(rpath));
            }
        }
        var fullRound = Path.GetFullPath(roundDir);
        if (!runDirs.Contains(fullRound, StringComparer.OrdinalIgnoreCase))
            runDirs.Add(fullRound);

        double priorActive = 0;
        double priorPaused = 0;
        bool anyTrace = false;
        UafRunTraceSummary? currentSummary = null;

        for (int i = 0; i < runDirs.Count; i++)
        {
            var s = ReadUafTraceSummary(runDirs[i]);
            if (i == runDirs.Count - 1 && string.Equals(runDirs[i], fullRound, StringComparison.OrdinalIgnoreCase))
            {
                currentSummary = s;
                break;
            }
            if (s.FirstAt.HasValue && s.LastAt.HasValue)
            {
                anyTrace = true;
                var span = Math.Max(0, (s.LastAt.Value - s.FirstAt.Value).TotalSeconds);
                priorPaused += s.PausedSeconds;
                priorActive += Math.Max(0, span - s.PausedSeconds);
            }
        }

        currentSummary ??= ReadUafTraceSummary(roundDir);
        uafClockAnchorUtc = DateTime.UtcNow;
        uafClockRunning = running;
        uafClockPending = hasPending && !done && !discarded;

        if (!currentSummary.FirstAt.HasValue)
        {
            if (running || anyTrace)
            {
                uafClockHasRun = true;
                uafClockBaseActive = priorActive;
                uafClockBasePaused = priorPaused;
            }
            else
            {
                uafClockHasRun = false;
            }
            RefreshUafRuntimeClock();
            return;
        }

        uafClockHasRun = true;
        var now = DateTime.Now;
        var firstAt = currentSummary.FirstAt.Value;
        var lastAt = currentSummary.LastAt ?? firstAt;

        if (running)
        {
            var elapsedNow = Math.Max(0, (now - firstAt).TotalSeconds);
            uafClockBasePaused = priorPaused + currentSummary.PausedSeconds;
            uafClockBaseActive = priorActive + Math.Max(0, elapsedNow - currentSummary.PausedSeconds);
        }
        else if (uafClockPending)
        {
            var activeSpan = Math.Max(0, (lastAt - firstAt).TotalSeconds - currentSummary.PausedSeconds);
            uafClockBaseActive = priorActive + activeSpan;
            uafClockBasePaused = priorPaused + currentSummary.PausedSeconds + Math.Max(0, (now - lastAt).TotalSeconds);
        }
        else
        {
            var activeSpan = Math.Max(0, (lastAt - firstAt).TotalSeconds - currentSummary.PausedSeconds);
            uafClockBaseActive = priorActive + activeSpan;
            uafClockBasePaused = priorPaused + currentSummary.PausedSeconds;
        }

        RefreshUafRuntimeClock();
    }

    private void RefreshUafRuntimeClock()
    {
        if (!uafClockHasRun)
        {
            timing.Text = "本次运行 —   暂停 —   墙钟 —";
            return;
        }
        var dt = Math.Max(0, (DateTime.UtcNow - uafClockAnchorUtc).TotalSeconds);
        double active = uafClockBaseActive;
        double paused = uafClockBasePaused;
        if (uafClockRunning)
            active += dt;
        else if (uafClockPending)
            paused += dt;
        double elapsed = active + paused;
        timing.Text = $"本次运行 {ClockDuration(active)}   暂停 {ClockDuration(paused)}   墙钟 {ClockDuration(elapsed)}";
    }

    private void RenderUafCaptureStatus(UmaPacerContext current, string roundDir, bool running)
    {
        probeCaptureButton.IsEnabled = !running && !submitting && !presetBusy && !probeCaptureBusy
            && !string.IsNullOrWhiteSpace(current.Endpoint);

        if (probeCaptureBusy)
        {
            SetCaptureBadge(
                "截图通道：检测中…",
                "正在检测模拟器截图通道与延迟，不启动育成。",
                PacerPolishTheme.Panel2,
                PacerPolishTheme.Line,
                PacerPolishTheme.Mute);
            return;
        }

        if (!string.IsNullOrEmpty(roundDir))
        {
            var trace = ReadUafTraceSummary(roundDir);
            if (!string.IsNullOrEmpty(trace.CaptureBackend))
            {
                var backend = trace.CaptureBackend!;
                var msg = string.IsNullOrWhiteSpace(trace.CaptureMessage) ? $"截图通道 · {backend}" : trace.CaptureMessage!;
                var isFast = backend.Contains("ipc", StringComparison.OrdinalIgnoreCase)
                    || backend.Contains("native", StringComparison.OrdinalIgnoreCase)
                    || backend.Contains("nemu", StringComparison.OrdinalIgnoreCase);
                SetCaptureBadge(
                    msg,
                    isFast
                        ? "UAF 实时使用模拟器原生共享内存直读画面（毫秒级采样，零落盘开销）。"
                        : "当前回退至 ADB 兼容截图通道；建议检查 MuMu 12 原生权限以提速。",
                    isFast ? PacerPolishTheme.OkSoft : PacerPolishTheme.WarnSoft,
                    isFast ? PacerPolishTheme.Ok : PacerPolishTheme.Warn,
                    isFast ? PacerPolishTheme.Ok : PacerPolishTheme.Warn);
                return;
            }
        }

        if (!running && preferManualProbeDisplay && (probeCaptureResult != null || !string.IsNullOrEmpty(probeCaptureError)))
        {
            RenderCaptureLatency(current, null);
            return;
        }

        SetCaptureBadge(
            running ? "截图通道：等待本局初始化" : "截图通道：尚未检测",
            running ? "开始采集训练画面后会自动显示当前截图通道。" : "可点击右侧测速，不启动育成。",
            PacerPolishTheme.Panel2,
            PacerPolishTheme.Line,
            PacerPolishTheme.Mute);
    }

    private static double UafStageBond80Prob(int turn)
    {
        if (turn <= 8) return 0.0;
        if (turn <= 12) return 0.03 * (turn - 8);
        if (turn <= 19) return 0.14 + 0.42 * (turn - 13) / 6.0;
        if (turn <= 27) return 0.60 + 0.25 * (turn - 20) / 7.0;
        if (turn <= 38) return 0.87 + 0.07 * (turn - 28) / 10.0;
        return 0.94;
    }

    private UafBoardLuckSample? GetBoardLuckSample(string boardPath)
    {
        if (uafBoardLuckCache.TryGetValue(boardPath, out var cached))
            return cached;

        var root = ReadJsonShared(boardPath);
        var board = root?["board"] as JObject;
        if (board == null) return null;

        var turnToken = board["turn"];
        var trainings = board["trainings"] as JArray;
        if (turnToken?.Type != JTokenType.Integer || trainings == null || trainings.Count != 5)
            return null;

        int turn = turnToken.Value<int>();
        var cards = board["cards"] as JArray;
        var supTypes = root?["decision"]?["support_types"] as JArray;

        int cRed = 0, cBlue = 0, cYellow = 0;
        foreach (var tr in trainings.OfType<JObject>())
        {
            switch ((string?)tr["color"])
            {
                case "red": cRed++; break;
                case "blue": cBlue++; break;
                case "yellow": cYellow++; break;
            }
        }
        double colObs = 0, colExp = 0, colVar = 0;
        if (cRed + cBlue + cYellow == 5)
        {
            colObs = Math.Max(cRed, Math.Max(cBlue, cYellow));
            colExp = 25.0 / 9.0;
            colVar = 40.0 / 81.0;
        }

        double rbObs = 0, rbExp = 0, rbVar = 0;
        double presObs = 0, presExp = 0, presVar = 0;
        const double sp = 65.0;
        double pHome = (100.0 + sp) / (550.0 + sp);
        double pPresStat = (500.0 + sp) / (550.0 + sp);
        double pBond = UafStageBond80Prob(turn);

        if (cards != null)
        {
            int count = Math.Min(6, cards.Count);
            for (int i = 0; i < count; i++)
            {
                if (cards[i] is not JObject card) continue;
                int ctype;
                if (supTypes != null && i < supTypes.Count && supTypes[i]?.Type == JTokenType.Integer)
                    ctype = supTypes[i]!.Value<int>();
                else
                    ctype = (int?)card["card_id"] == 30188 ? 5 : 0;

                double present = (card["trainings"] as JArray)?.Count > 0 ? 1.0 : 0.0;
                if (ctype is >= 0 and <= 4)
                {
                    presObs += present;
                    presExp += pPresStat;
                    presVar += pPresStat * (1.0 - pPresStat);

                    double pRb = pHome * pBond;
                    double isRb = (card["shining_trainings"] as JArray)?.Count > 0 ? 1.0 : 0.0;
                    rbObs += isRb;
                    rbExp += pRb;
                    rbVar += pRb * (1.0 - pRb);
                }
                else
                {
                    const double pPresFriend = 0.935;
                    presObs += present;
                    presExp += pPresFriend;
                    presVar += pPresFriend * (1.0 - pPresFriend);
                }
            }
        }

        var sample = new UafBoardLuckSample(turn, colObs, colExp, colVar, rbObs, rbExp, rbVar, presObs, presExp, presVar);
        if (uafBoardLuckCache.Count > 500)
            uafBoardLuckCache.Clear();
        uafBoardLuckCache[boardPath] = sample;
        return sample;
    }

    private (int Count, double Score, double? RecentDelta) ComputeUafRunLuck(string roundDir)
    {
        if (string.IsNullOrEmpty(roundDir) || !Directory.Exists(roundDir))
            return (0, 0.0, null);

        string[] files;
        try { files = Directory.EnumerateFiles(roundDir, "board-*.json").OrderBy(x => x, StringComparer.OrdinalIgnoreCase).ToArray(); }
        catch (IOException) { return (0, 0.0, null); }

        double colObs = 0, colExp = 0, colVar = 0;
        double rbObs = 0, rbExp = 0, rbVar = 0;
        double presObs = 0, presExp = 0, presVar = 0;
        var scores = new List<double>(files.Length);

        foreach (var path in files)
        {
            var sample = GetBoardLuckSample(path);
            if (sample == null) continue;
            colObs += sample.ColObs; colExp += sample.ColExp; colVar += sample.ColVar;
            rbObs += sample.RbObs; rbExp += sample.RbExp; rbVar += sample.RbVar;
            presObs += sample.PresObs; presExp += sample.PresExp; presVar += sample.PresVar;

            double zRb = rbVar > 0.05 ? (rbObs - rbExp) / Math.Sqrt(Math.Max(0.25, rbVar)) : 0.0;
            double zCol = colVar > 0.05 ? (colObs - colExp) / Math.Sqrt(Math.Max(0.25, colVar)) : 0.0;
            double zPres = presVar > 0.05 ? (presObs - presExp) / Math.Sqrt(Math.Max(0.25, presVar)) : 0.0;
            double z = rbVar > 0.15
                ? (0.76 * zRb + 0.52 * zCol + 0.39 * zPres)
                : (0.80 * zCol + 0.60 * zPres);
            scores.Add(Math.Round(30.0 * Math.Tanh(z / 2.65), 1));
        }

        if (scores.Count == 0)
            return (0, 0.0, null);
        double latest = scores[^1];
        double? recentDelta = scores.Count >= 2
            ? Math.Round(latest - (scores.Count > 5 ? scores[^6] : 0.0), 1)
            : null;
        return (scores.Count, latest, recentDelta);
    }

    private void EnsureUafDailyLuckLoaded(string today)
    {
        if (uafLuckDailyDate == today) return;
        uafLuckDailyDate = today;
        uafDailyBest = null;
        uafDailyWorst = null;

        var dailyPath = Path.Combine(UafRunsHome, UafDailyLuckFileName);
        var saved = ReadJsonShared(dailyPath);
        if (saved != null && (string?)saved["date"] == today)
        {
            uafDailyBest = saved["best"] as JObject;
            uafDailyWorst = saved["worst"] as JObject;
            return;
        }

        if (!Directory.Exists(UafRunsHome)) return;
        var compactDate = today.Replace("-", "");
        bool changed = false;
        foreach (var dir in Directory.EnumerateDirectories(UafRunsHome, $"*-{compactDate}-*"))
        {
            var (count, score, _) = ComputeUafRunLuck(dir);
            if (count >= 5)
                changed |= ApplyUafDailyExtrema(Path.GetFileName(dir), count, score);
        }
        if (changed)
            PersistUafDailyLuck(today);
    }

    private bool ApplyUafDailyExtrema(string runId, int count, double score)
    {
        bool changed = false;
        var bestScore = LuckNumber(uafDailyBest?["score"]);
        if (!bestScore.HasValue || score > bestScore.Value)
        {
            uafDailyBest = new JObject { ["run_id"] = runId, ["score"] = score, ["scored_dates"] = count };
            changed = true;
        }
        var worstScore = LuckNumber(uafDailyWorst?["score"]);
        if (!worstScore.HasValue || score < worstScore.Value)
        {
            uafDailyWorst = new JObject { ["run_id"] = runId, ["score"] = score, ["scored_dates"] = count };
            changed = true;
        }
        return changed;
    }

    private void PersistUafDailyLuck(string today)
    {
        try
        {
            Directory.CreateDirectory(UafRunsHome);
            var target = Path.Combine(UafRunsHome, UafDailyLuckFileName);
            var tmp = target + ".tmp";
            var payload = new JObject
            {
                ["date"] = today,
                ["best"] = uafDailyBest,
                ["worst"] = uafDailyWorst,
            };
            File.WriteAllText(tmp, payload.ToString(Newtonsoft.Json.Formatting.None), Encoding.UTF8);
            File.Move(tmp, target, overwrite: true);
        }
        catch (IOException) { }
    }

    private void RenderUafRealtimeLuck(string roundDir, string uafState, bool running, bool hasPending, bool done, int[] wins)
    {
        var today = DateTime.Now.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
        EnsureUafDailyLuckLoaded(today);

        var (scoredCount, score, recentDelta) = ComputeUafRunLuck(roundDir);
        if (scoredCount >= 5 && !string.IsNullOrEmpty(roundDir))
        {
            if (ApplyUafDailyExtrema(Path.GetFileName(roundDir), scoredCount, score))
                PersistUafDailyLuck(today);
        }
        RenderDailyExtrema(uafDailyBest, uafDailyWorst);

        if (scoredCount == 0)
        {
            realtimeLuckTitle.Text = "本局胡度";
            realtimeLuckCardScore.Text = "0.0";
            realtimeLuckStateBadge.IsVisible = wins.Length > 0;
            realtimeLuckStateTag.Text = wins.Length > 0 ? $"大赛 {wins.Sum()} 胜" : "";
            realtimeLuckRecentBadge.IsVisible = false;
            realtimeLuckCardCoverage.Text = running ? "开局准备中 · 0.0 为配卡理论期望均线" : "待开局 · 0.0 为配卡理论期望均线";
            realtimeLuckCardJudgment.IsVisible = false;
            UpdateThermometerVisuals(0.0);
            UpdateLuckBubble(uafState, null);
        }
        else
        {
            bool isHistorical = !running && !hasPending;
            realtimeLuckTitle.Text = isHistorical ? "上局胡度" : "本局胡度";
            realtimeLuckCardScore.Text = score.ToString("+0.0;-0.0;0.0");
            realtimeLuckStateBadge.IsVisible = isHistorical || wins.Length > 0;
            realtimeLuckStateTag.Text = wins.Length > 0
                ? $"大赛 {wins.Sum()}/{wins.Length * 15} 胜"
                : (done ? "完赛定格" : "本局定格");
            realtimeLuckRecentBadge.IsVisible = recentDelta.HasValue;
            realtimeLuckRecentTag.Text = recentDelta.HasValue ? $"近5手 {recentDelta.Value:+0.0;-0.0;0.0}" : "";
            realtimeLuckCardCoverage.Text = wins.Length == 0
                ? $"彩圈/同色较期望 · {scoredCount} 手 · 大赛待开赛"
                : $"彩圈/同色较期望 · {scoredCount} 手 · 分届 {string.Join("/", wins)}";
            realtimeLuckCardJudgment.IsVisible = false;
            UpdateThermometerVisuals(score);
            UpdateLuckBubble(uafState, score);
        }

        SetRealtimeLuckVisible(true);
        RenderRealtimeLuckMascot(realtimeLuckCard?.IsVisible == true);
    }
}
