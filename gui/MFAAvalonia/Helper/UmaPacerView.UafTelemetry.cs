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
    private const string UafDailyLuckSchema = "uma.uaf_realtime_luck_daily.v2";

    private sealed record UafBoardLuckSample(
        int Turn,
        double ColObs,
        double ColExp,
        double ColVar,
        double RbObs,
        double RbExp,
        double RbVar,
        double SynObs,
        double SynExp,
        double SynVar,
        double PresObs,
        double PresExp,
        double PresVar,
        bool HasRyoka,
        bool RyokaUnlocked,
        int? HudStatSum,
        int ActionRiskPercent,
        int ActionExpectedGain);

    private static readonly (int Level, string Key)[] UafEffectLevelKeys =
    [
        (0, "init"), (5, "limit_lv5"), (10, "limit_lv10"), (15, "limit_lv15"),
        (20, "limit_lv20"), (25, "limit_lv25"), (30, "limit_lv30"), (35, "limit_lv35"),
        (40, "limit_lv40"), (45, "limit_lv45"), (50, "limit_lv50"),
    ];

    private static readonly int[] UafMeetTurns = [24, 36, 48, 60, 72];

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
    private Dictionary<int, JObject>? uafSupportCatalog;
    private readonly Dictionary<(int CardId, int LimitBreak), double> uafSpecialtyCache = new();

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

    private static string UafDailyRunId(string roundDir)
    {
        if (string.IsNullOrEmpty(roundDir)) return "";
        var name = Path.GetFileName(roundDir.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
        if (name.StartsWith("round-", StringComparison.OrdinalIgnoreCase))
        {
            var parent = Path.GetFileName(Path.GetDirectoryName(roundDir.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)) ?? "");
            if (!string.IsNullOrEmpty(parent))
                return $"{parent}/{name}";
        }
        return name;
    }

    private static double EvaluateUafEffectAtLevel(JObject eff, int level)
    {
        var anchors = new List<(int Level, double Value)>(UafEffectLevelKeys.Length);
        foreach (var (lv, key) in UafEffectLevelKeys)
        {
            var tok = eff[key];
            if (tok?.Type is JTokenType.Integer or JTokenType.Float)
            {
                var val = tok.Value<double>();
                if (val >= 0) anchors.Add((lv, val));
            }
        }
        if (anchors.Count == 0 || level < anchors[0].Level) return 0.0;
        for (int i = 0; i < anchors.Count; i++)
        {
            var (l1, v1) = anchors[i];
            if (l1 == level) return v1;
            if (l1 > level)
            {
                var (l0, v0) = anchors[i - 1];
                return v0 + (v1 - v0) * (level - l0) / (l1 - l0);
            }
        }
        return anchors[^1].Value;
    }

    private double GetUafCardSpecialtyPriority(int cardId, int limitBreak)
    {
        int clampedLb = Math.Clamp(limitBreak, 0, 4);
        var key = (cardId, clampedLb);
        if (uafSpecialtyCache.TryGetValue(key, out var cached))
            return cached;

        if (uafSupportCatalog == null)
        {
            var map = new Dictionary<int, JObject>();
            try
            {
                foreach (var entry in UmaUafPreviewCatalog.Entries(AppContext.BaseDirectory, "supports.json"))
                {
                    var idTok = entry["card_id"];
                    if (idTok != null && int.TryParse(idTok.ToString(), out var cid))
                        map[cid] = entry;
                }
            }
            catch (Exception) { }
            uafSupportCatalog = map;
        }

        double sp = 50.0;
        if (uafSupportCatalog.TryGetValue(cardId, out var row))
        {
            var rarity = ((string?)row["rarity"] ?? "SSR").ToUpperInvariant();
            int baseLv = rarity == "SSR" ? 30 : rarity == "SR" ? 25 : 20;
            int lv = baseLv + clampedLb * 5;
            sp = 0.0;
            if (row["effects"] is JArray effects)
            {
                foreach (var eff in effects.OfType<JObject>())
                {
                    if ((int?)eff["type"] == 19)
                        sp += EvaluateUafEffectAtLevel(eff, lv);
                }
            }
            if (row["unique"] is JObject uniq && lv >= ((int?)uniq["lv"] ?? 999))
            {
                if ((int?)uniq["type_0"] == 19) sp += (double?)uniq["value_0"] ?? 0.0;
                if ((int?)uniq["type_1"] == 19) sp += (double?)uniq["value_1"] ?? 0.0;
            }
        }

        uafSpecialtyCache[key] = sp;
        return sp;
    }

    private static int? ParseHudStatSum(JObject root)
    {
        if (root["hud"]?["stats"] is not JArray stats || stats.Count < 5)
            return null;
        int sum = 0;
        for (int i = 0; i < 5; i++)
        {
            if (stats[i].Type != JTokenType.Integer) return null;
            sum += stats[i].Value<int>();
        }
        return sum;
    }

    private static int[] ReadStateWins(string roundDir)
    {
        var st = ReadJsonShared(Path.Combine(roundDir, "state.json"));
        if (st?["wins"] is not JArray arr) return [];
        var list = new List<int>(arr.Count);
        foreach (var item in arr)
        {
            if (item.Type == JTokenType.Integer) list.Add(item.Value<int>());
        }
        return [.. list];
    }

    private UafBoardLuckSample? GetBoardLuckSample(string boardPath)
    {
        if (uafBoardLuckCache.TryGetValue(boardPath, out var cached))
            return cached;

        var root = ReadJsonShared(boardPath);
        var board = root?["board"] as JObject;
        if (root == null || board == null) return null;

        var turnToken = board["turn"];
        var trainings = board["trainings"] as JArray;
        if (turnToken?.Type != JTokenType.Integer || trainings == null || trainings.Count != 5)
            return null;

        int turn = turnToken.Value<int>();
        var cards = board["cards"] as JArray;
        var supTypes = root["decision"]?["support_types"] as JArray;

        int cRed = 0, cBlue = 0, cYellow = 0;
        var slotColors = new string?[5];
        for (int s = 0; s < 5; s++)
        {
            var col = (string?)trainings[s]?["color"];
            slotColors[s] = col;
            switch (col)
            {
                case "red": cRed++; break;
                case "blue": cBlue++; break;
                case "yellow": cYellow++; break;
            }
        }
        bool colorsValid = cRed + cBlue + cYellow == 5;
        double colObs = 0, colExp = 0, colVar = 0;
        if (colorsValid)
        {
            colObs = Math.Max(cRed, Math.Max(cBlue, cYellow));
            colExp = 25.0 / 9.0;
            colVar = 40.0 / 81.0;
        }

        double rbObs = 0, rbExp = 0, rbVar = 0;
        double synObs = 0, synExp = 0, synVar = 0;
        double presObs = 0, presExp = 0, presVar = 0;
        bool hasRyoka = false;
        bool ryokaUnlocked = (bool?)board["ryoka_unlocked"] == true;

        bool isSummer = turn is 36 or 37 or 38 or 39 or 60 or 61 or 62 or 63;
        double absWeight = isSummer ? 20.0 : 35.0;
        double pFriend = isSummer ? 0.918 : 0.870;

        var slotRbCount = new int[5];
        var slotRbProbs = new List<double>[5];
        for (int s = 0; s < 5; s++) slotRbProbs[s] = [];

        if (cards != null)
        {
            int count = Math.Min(6, cards.Count);
            for (int i = 0; i < count; i++)
            {
                if (cards[i] is not JObject card) continue;
                int cardId = (int?)card["card_id"] ?? 0;
                int limitBreak = (int?)card["limit_break"] ?? 4;
                int ctype;
                if (supTypes != null && i < supTypes.Count && supTypes[i]?.Type == JTokenType.Integer)
                    ctype = supTypes[i]!.Value<int>();
                else
                    ctype = cardId == 30188 ? 5 : 0;

                var cTrs = card["trainings"] as JArray;
                var cShining = card["shining_trainings"] as JArray;
                double present = cTrs?.Count > 0 ? 1.0 : 0.0;

                if (ctype == 5 || cardId == 30188)
                {
                    hasRyoka = true;
                    presObs += present;
                    presExp += pFriend;
                    presVar += pFriend * (1.0 - pFriend);
                }
                else if (ctype is >= 0 and <= 4)
                {
                    double sp = GetUafCardSpecialtyPriority(cardId, limitBreak);
                    double denom = 500.0 + absWeight + sp;
                    double pHome = (100.0 + sp) / denom;
                    double pPres = (500.0 + sp) / denom;

                    presObs += present;
                    presExp += pPres;
                    presVar += pPres * (1.0 - pPres);

                    bool inHome = cShining?.Count > 0
                        || (cTrs != null && cTrs.Any(t => t.Type == JTokenType.Integer && t.Value<int>() == ctype));
                    int bond = (int?)card["bond"] ?? 0;
                    if (bond >= 80 || cShining?.Count > 0)
                    {
                        rbObs += inHome ? 1.0 : 0.0;
                        rbExp += pHome;
                        rbVar += pHome * (1.0 - pHome);
                        slotRbProbs[ctype].Add(pHome);
                        if (inHome)
                        {
                            slotRbCount[ctype]++;
                            if (colorsValid && slotColors[ctype] is "red" or "blue" or "yellow")
                            {
                                int linkSize = slotColors[ctype] == "red" ? cRed : slotColors[ctype] == "blue" ? cBlue : cYellow;
                                synObs += linkSize;
                                synExp += 7.0 / 3.0;
                                synVar += 8.0 / 9.0;
                            }
                        }
                    }
                    else
                    {
                        const double w = 0.35;
                        rbObs += w * (inHome ? 1.0 : 0.0);
                        rbExp += w * pHome;
                        rbVar += (w * w) * pHome * (1.0 - pHome);
                    }
                }
            }
        }

        for (int s = 0; s < 5; s++)
        {
            var ps = slotRbProbs[s];
            if (ps.Count < 2) continue;
            int k = slotRbCount[s];
            double obsPairs = k * (k - 1) / 2.0;
            double expPairs = 0.0;
            for (int a = 0; a < ps.Count; a++)
                for (int b = a + 1; b < ps.Count; b++)
                    expPairs += ps[a] * ps[b];
            synObs += 1.5 * obsPairs;
            synExp += 1.5 * expPairs;
            synVar += 2.25 * Math.Max(0.02, expPairs * (1.0 - Math.Min(0.95, expPairs)));
        }

        int actionRisk = 0;
        int actionExpectedGain = 0;
        var act = (string?)root["decision"]?["action"] ?? "";
        var trainPos = act.LastIndexOf("train:", StringComparison.Ordinal);
        if (trainPos >= 0 && int.TryParse(act[(trainPos + 6)..], out var slotIdx) && slotIdx is >= 0 and <= 4)
        {
            if (trainings[slotIdx] is JObject chosen)
            {
                actionRisk = (int?)chosen["failure_rate"] ?? 0;
                if (chosen["gains"] is JArray gains)
                {
                    for (int g = 0; g < Math.Min(5, gains.Count); g++)
                        if (gains[g].Type == JTokenType.Integer)
                            actionExpectedGain += gains[g].Value<int>();
                }
            }
        }

        var sample = new UafBoardLuckSample(
            turn, colObs, colExp, colVar, rbObs, rbExp, rbVar,
            synObs, synExp, synVar, presObs, presExp, presVar,
            hasRyoka, ryokaUnlocked, ParseHudStatSum(root), actionRisk, actionExpectedGain);
        if (uafBoardLuckCache.Count > 500)
            uafBoardLuckCache.Clear();
        uafBoardLuckCache[boardPath] = sample;
        return sample;
    }

    private (int Count, double Score, double? RecentDelta) ComputeUafRunLuck(string roundDir, int[]? winsOverride = null, List<(int Turn,double Value)>? curve=null)
    {
        if (string.IsNullOrEmpty(roundDir) || !Directory.Exists(roundDir))
            return (0, 0.0, null);

        string[] files;
        try { files = Directory.EnumerateFiles(roundDir, "board-*.json").ToArray(); }
        catch (IOException) { return (0, 0.0, null); }

        var samples = new List<UafBoardLuckSample>(files.Length);
        var byTurn = new Dictionary<int, UafBoardLuckSample>(files.Length);
        foreach (var path in files)
        {
            var sample = GetBoardLuckSample(path);
            if (sample == null) continue;
            samples.Add(sample);
            byTurn[sample.Turn] = sample;
        }
        if (samples.Count == 0)
            return (0, 0.0, null);
        samples.Sort((a, b) => a.Turn.CompareTo(b.Turn));

        var wins = winsOverride ?? ReadStateWins(roundDir);
        double colObs = 0, colExp = 0, colVar = 0;
        double rbObs = 0, rbExp = 0, rbVar = 0;
        double synObs = 0, synExp = 0, synVar = 0;
        double presObs = 0, presExp = 0, presVar = 0;
        double riskZSum = 0;
        int riskN = 0;
        bool hasRyoka = false;
        int? ryokaUnlockTurn = null;
        var scores = new List<double>(samples.Count);

        for (int idx = 0; idx < samples.Count; idx++)
        {
            var sample = samples[idx];
            colObs += sample.ColObs; colExp += sample.ColExp; colVar += sample.ColVar;
            rbObs += sample.RbObs; rbExp += sample.RbExp; rbVar += sample.RbVar;
            synObs += sample.SynObs; synExp += sample.SynExp; synVar += sample.SynVar;
            presObs += sample.PresObs; presExp += sample.PresExp; presVar += sample.PresVar;
            hasRyoka |= sample.HasRyoka;
            if (sample.RyokaUnlocked && !ryokaUnlockTurn.HasValue)
                ryokaUnlockTurn = sample.Turn;

            if (sample.ActionRiskPercent >= 3 && sample.HudStatSum.HasValue
                && byTurn.TryGetValue(sample.Turn + 1, out var next) && next.HudStatSum.HasValue)
            {
                int delta = next.HudStatSum.Value - sample.HudStatSum.Value;
                bool failed = delta <= 0 || (sample.ActionExpectedGain >= 25 && delta < 0.35 * sample.ActionExpectedGain);
                double pf = Math.Clamp(sample.ActionRiskPercent / 100.0, 0.01, 0.99);
                riskZSum += (pf - (failed ? 1.0 : 0.0)) / Math.Sqrt(Math.Max(pf * (1.0 - pf), 0.035));
                riskN++;
            }

            double zRb = rbVar > 0.05 ? (rbObs - rbExp) / Math.Sqrt(Math.Max(0.25, rbVar)) : 0.0;
            double zCol = colVar > 0.05 ? (colObs - colExp) / Math.Sqrt(Math.Max(0.25, colVar)) : 0.0;
            double zSyn = synVar > 0.10 ? (synObs - synExp) / Math.Sqrt(Math.Max(0.50, synVar)) : 0.0;
            double zPres = presVar > 0.05 ? (presObs - presExp) / Math.Sqrt(Math.Max(0.25, presVar)) : 0.0;
            double zRisk = riskN > 0 ? riskZSum / Math.Sqrt(riskN) : 0.0;

            double zRyoka = 0.0;
            if (hasRyoka)
            {
                if (ryokaUnlockTurn.HasValue)
                    zRyoka = Math.Clamp((12.0 - ryokaUnlockTurn.Value) / 10.0, -1.5, 1.0);
                else if (sample.Turn >= 14)
                    zRyoka = Math.Max(-1.5, (12.0 - sample.Turn) / 12.0);
            }

            double zWins = 0.0;
            if (wins.Length > 0)
            {
                bool isFinal = idx == samples.Count - 1;
                double diffSum = 0.0;
                int used = 0;
                for (int m = 0; m < wins.Length && m < UafMeetTurns.Length; m++)
                {
                    if (isFinal || sample.Turn >= UafMeetTurns[m])
                    {
                        diffSum += wins[m] - 14.5;
                        used++;
                    }
                }
                if (used > 0)
                    zWins = Math.Clamp(diffSum * 0.35, -2.0, 1.0);
            }

            double z = 0.65 * zRb + 0.38 * zSyn + 0.35 * zCol + 0.18 * zPres
                + 0.38 * zRisk + 0.30 * zRyoka + 0.38 * zWins;
            scores.Add(Math.Round(30.0 * Math.Tanh(z / 2.35), 1));
            curve?.Add((sample.Turn+1,scores[^1]));
        }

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
        if (saved != null
            && (string?)saved["schema"] == UafDailyLuckSchema
            && (string?)saved["date"] == today)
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
                changed |= ApplyUafDailyExtrema(UafDailyRunId(dir), count, score);

            IEnumerable<string> rounds;
            try { rounds = Directory.EnumerateDirectories(dir, "round-*"); }
            catch (IOException) { continue; }
            foreach (var round in rounds)
            {
                var (rc, rs, _) = ComputeUafRunLuck(round);
                if (rc >= 5)
                    changed |= ApplyUafDailyExtrema(UafDailyRunId(round), rc, rs);
            }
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
                ["schema"] = UafDailyLuckSchema,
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

        liveScores.Clear();
        var (scoredCount, score, recentDelta) = ComputeUafRunLuck(roundDir, wins,liveScores);
        if (scoredCount >= 5 && !string.IsNullOrEmpty(roundDir))
        {
            if (ApplyUafDailyExtrema(UafDailyRunId(roundDir), scoredCount, score))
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
                ? $"综合胡度（彩圈/同色/成败/凉花） · {scoredCount} 手 · 大赛待开赛"
                : $"综合胡度（彩圈/同色/成败/凉花） · {scoredCount} 手 · 分届 {string.Join("/", wins)}";
            realtimeLuckCardJudgment.IsVisible = false;
            UpdateThermometerVisuals(score);
            UpdateLuckBubble(uafState, score);
        }

        SetRealtimeLuckVisible(true);
        RenderRealtimeLuckMascot(realtimeLuckCard?.IsVisible == true);
    }
}
