using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Rectangle = Avalonia.Controls.Shapes.Rectangle;
using Shape = Avalonia.Controls.Shapes.Shape;
using Avalonia.Collections;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed record UmaCustomRaceEntry(
    string RaceId,
    string NameZhCn,
    string ShortNameZhCn,
    string PrimaryAliasZh,
    string DisplayNameZh,
    string[] Aliases,
    string Grade,
    string Surface,
    string SurfaceZh,
    int DistanceM,
    string DistanceCategory,
    string DistanceCategoryZh,
    string VenueZh,
    int FanRequirement,
    int YearIndex,
    string YearZh,
    int Month,
    string Half,
    string DateLabelZh,
    int LarcOrdinal,
    bool LarcSelectable,
    string? LarcConflictReason,
    string SearchHaystack,
    string Direction = "",
    string DirectionZh = "");

public sealed record UmaRaceSchedulePreset(
    string PresetId,
    string TitleZh,
    string TagZh,
    string DescriptionZh,
    string RecommendedAptitudeZh,
    string[] RaceIds);

public sealed record UmaSpecialRaceTarget(
    string Id,
    string LabelZh,
    string ShortZh,
    string HintZh);

public sealed partial class UmaCustomRaceCalendarEditor : StackPanel
{
    public const int MaxCustomRaces = 24;

    public static readonly (string Id, string Label, string ShortLabel)[] RunningStyles =
    {
        ("keep", "保持游戏当前（默认）", "保持当前"),
        ("leader", "领跑（逃）", "领跑（逃）"),
        ("front", "跟前（先）", "跟前（先）"),
        ("middle", "居中（差）", "居中（差）"),
        ("back", "后追（追）", "后追（追）"),
    };

    public static readonly (string Id, string Label, string CompactLabel)[] PerRaceRunningStyles =
    {
        ("inherit", "跟随默认跑法", "默认"),
        ("leader", "领跑（逃）", "逃"),
        ("front", "跟前（先）", "先"),
        ("middle", "居中（差）", "差"),
        ("back", "后追（追）", "追"),
        ("keep", "保持游戏当前", "不改"),
    };

    private sealed record LarcFixedGoal(
        string Title,
        string Grade,
        string Subtitle,
        string SpecialKey,
        string AccentStartHex,
        string AccentEndHex,
        string? ImageCode = null,
        bool CanSetStyle = true);

    private static readonly Dictionary<int, LarcFixedGoal> LarcFixedGoals = new()
    {
        [33] = new("全国德比", "G1", "东京 草地 2400米（中距离）· 左", "scenario.derby", "#991B1B", "#DC2626", "1010"),
        [40] = new("尼尔锦标", "G2", "隆尚 草地 2400米（中距离）· 右", "scenario.overseas", "#6B21A8", "#9333EA"),
        [42] = new("凯旋门奖", "G1", "隆尚 草地 2400米（中距离）· 右", "scenario.overseas", "#92400E", "#D97706"),
        [59] = new("宝塚纪念", "G1", "阪神 草地 2200米（中距离）· 右", "scenario.takarazuka", "#9F1239", "#E11D48", "1012"),
        [64] = new("福伊锦标", "G2", "隆尚 草地 2400米（中距离）· 右", "scenario.overseas", "#6B21A8", "#9333EA"),
        [66] = new("凯旋门奖", "G1", "隆尚 草地 2400米（最终决战）· 右", "scenario.overseas", "#92400E", "#D97706"),
    };

    private static readonly HashSet<int> OverseasLockedOrdinals = new()
    {
        36, 37, 38, 39, 41,
        60, 61, 62, 63, 65,
    };

    private static readonly string[] JuniorPreDebutLabels =
    {
        "4月 上半月", "4月 上半月", "4月 下半月", "4月 下半月",
        "5月 上半月", "5月 上半月", "5月 下半月", "5月 下半月",
        "6月 上半月", "6月 上半月", "6月 下半月", "6月 下半月",
    };

    private static readonly object CatalogLock = new();
    private static UmaCustomRaceEntry[]? cachedEntries;
    private static Dictionary<string, UmaCustomRaceEntry>? cachedById;
    private static UmaRaceSchedulePreset[]? cachedPresets;
    private static UmaSpecialRaceTarget[]? cachedSpecialTargets;

    // Palette
    private static readonly IBrush HeaderGrad = HorizontalGrad("#4D7C0F", "#65A30D");
    private static readonly IBrush UmaGreenBrush = new SolidColorBrush(Color.Parse("#84CC16"));
    private static readonly IBrush UmaGreenDeepBrush = new SolidColorBrush(Color.Parse("#4D7C0F"));
    private static readonly IBrush UmaGreenBrightBrush = new SolidColorBrush(Color.Parse("#A3E635"));
    private static readonly IBrush ActiveRingBrush = new SolidColorBrush(Color.Parse("#84CC16"));
    private static readonly IBrush CardSurfaceBg = new SolidColorBrush(Color.FromArgb(24, 148, 163, 184));
    private static readonly IBrush CardSurfaceBorder = new SolidColorBrush(Color.FromArgb(62, 148, 163, 184));
    private static readonly IBrush CalendarCardBorder = new SolidColorBrush(Color.FromArgb(145, 101, 163, 13));
    private static readonly IBrush SlotEmptyBg = new SolidColorBrush(Color.FromArgb(34, 255, 255, 255));
    private static readonly IBrush SlotMutedBg = new SolidColorBrush(Color.FromArgb(18, 100, 116, 139));
    private static readonly IBrush SlotOverseasBg = new SolidColorBrush(Color.FromArgb(36, 79, 70, 229));
    private static readonly IBrush SlotBorder = new SolidColorBrush(Color.FromArgb(72, 148, 163, 184));
    private static readonly IBrush SelectedCardBg = new SolidColorBrush(Color.FromArgb(40, 37, 99, 235));
    private static readonly IBrush SelectedCardBorder = new SolidColorBrush(Color.FromArgb(165, 59, 130, 246));
    private static readonly IBrush PresetPanelBg = new SolidColorBrush(Color.FromArgb(24, 56, 189, 248));
    private static readonly IBrush PresetPanelBorder = new SolidColorBrush(Color.FromArgb(85, 56, 189, 248));
    private static readonly IBrush PillTrackBg = new SolidColorBrush(Color.FromArgb(36, 15, 23, 42));
    private static readonly IBrush ConflictWarningBrush = new SolidColorBrush(Color.Parse("#F59E0B"));
    private static readonly IBrush StreakOkBrush = new SolidColorBrush(Color.Parse("#4ADE80"));
    private static readonly IBrush StreakWarnBrush = new SolidColorBrush(Color.Parse("#FBBF24"));
    private static readonly IBrush TagBorder = new SolidColorBrush(Color.FromArgb(95, 217, 119, 6));
    private static readonly IBrush TagBg = new SolidColorBrush(Color.FromArgb(26, 245, 158, 11));
    private static readonly IBrush StarTint = new SolidColorBrush(Color.Parse("#FBBF24"));
    private static readonly IBrush G1HintBg = new SolidColorBrush(Color.FromArgb(170, 30, 64, 175));
    private static readonly IBrush G1HintFg = new SolidColorBrush(Color.Parse("#DBEAFE"));
    private static readonly IBrush GoalTagBg = new SolidColorBrush(Color.Parse("#DC2626"));
    private static readonly IBrush StyleTagBg = new SolidColorBrush(Color.Parse("#D97706"));
    private static readonly IBrush StreakBadgeBg = new SolidColorBrush(Color.Parse("#EF4444"));
    private static readonly IBrush SlotRemoveBg = new SolidColorBrush(Color.FromArgb(175, 15, 23, 42));

    // Grade Banner & Pill Colors (In-Game Screenshot 4 fidelity)
    private static readonly IBrush G1PillBrush = new SolidColorBrush(Color.Parse("#2563EB"));
    private static readonly IBrush G2PillBrush = new SolidColorBrush(Color.Parse("#EC4899"));
    private static readonly IBrush G3PillBrush = new SolidColorBrush(Color.Parse("#16A34A"));
    private static readonly IBrush G1BannerBrush = HorizontalGrad("#24407A", "#305493");
    private static readonly IBrush G2BannerBrush = HorizontalGrad("#4D3278", "#6B428A");
    private static readonly IBrush G3BannerBrush = HorizontalGrad("#684423", "#7A4A1E");

    private readonly JObject options;
    private readonly string kind;
    private readonly string prefix;
    private readonly Action onChanged;
    private readonly bool uaf;
    private readonly Dictionary<int,LarcFixedGoal> fixedGoals;
    private readonly UmaCustomRaceEntry[] catalog;
    private readonly Dictionary<string, UmaCustomRaceEntry> byId;
    private readonly Dictionary<int, UmaCustomRaceEntry[]> byOrdinal;
    private readonly int[] navigableOrdinals;
    private readonly UmaRaceSchedulePreset[] presets;
    private readonly UmaSpecialRaceTarget[] specialTargets;
    private readonly List<string> selectedRaceIds = new();
    private readonly Dictionary<string, string> raceRunningStyles = new(StringComparer.Ordinal);
    private readonly Dictionary<string, ComboBox> specialCombos = new(StringComparer.Ordinal);

    private int activeYear = 2;      // 1=初级, 2=经典级, 3=高级
    private int activeOrdinal = 30;  // 经典级 4月上半月
    private int rightMode;           // 0=参赛设定, 1=我的参赛计划, 2=全局搜赛

    private readonly ComboBox styleCombo;
    private readonly ComboBox? presetCombo;
    private readonly TextBlock? selectedCountBadge;
    private readonly TextBlock? streakBadge;
    private readonly Button? clearAllButton;
    private readonly Button[] yearTabButtons = new Button[3];
    private readonly Dictionary<Button, (bool Active, IDisposable[] Bindings)> tabStyles = new();
    private IDisposable? streakTone;
    private readonly UniformGrid? calGrid;

    private readonly Button? rightTabTurnBtn;
    private readonly Button? rightTabSelectedBtn;
    private readonly Button? rightTabSearchBtn;
    private readonly ContentControl? rightBodyHost;

    // View 1: 参赛设定
    private readonly StackPanel? turnViewPanel;
    private readonly Button? prevYearTurnBtn;
    private readonly Button? prevTurnBtn;
    private readonly Button? nextTurnBtn;
    private readonly Button? nextYearTurnBtn;
    private readonly TextBlock? activeTurnTitle;
    private readonly TextBlock? activeTurnSubText;
    private readonly CheckBox? showTurnConflictsCheck;
    private readonly StackPanel? activeTurnListPanel;

    // View 2: 我的参赛计划
    private readonly StackPanel? myPlanViewPanel;
    private readonly StackPanel? myPlanListPanel;

    // View 3: 全局搜赛
    private readonly StackPanel? searchViewPanel;
    private readonly TextBox? searchBox;
    private readonly ComboBox? yearFilter;
    private readonly ComboBox? gradeFilter;
    private readonly ComboBox? surfaceFilter;
    private readonly ComboBox? distanceFilter;
    private readonly CheckBox? showConflictsCheck;
    private readonly TextBlock? filterSummaryText;
    private readonly StackPanel? raceListPanel;

    private readonly TextBlock statusNote;
    private bool suppressEvents;

    public IReadOnlyList<string> SelectedRaceIds => selectedRaceIds;

    // UAF goal keys identify a day in one trainee's schedule, not a race across trainees.
    internal static void ClearUafGoalStyles(JObject options)
    {
        if (options["race_running_styles"] is not JObject map) return;
        foreach (var key in map.Properties().Where(p => p.Name.StartsWith("goal.", StringComparison.Ordinal)).ToArray())
            key.Remove();
        if (!map.HasValues) options.Remove("race_running_styles");
    }

    private bool ActiveStyleKey(string key) => uaf
        ? selectedRaceIds.Contains(key) || fixedGoals.Values.Any(goal => goal.CanSetStyle && goal.SpecialKey == key)
        : kind != "career" || key.StartsWith("scenario.", StringComparison.Ordinal) || selectedRaceIds.Contains(key);

    private void LoadStateFromOptions()
    {
        selectedRaceIds.Clear();
        selectedRaceIds.AddRange(ReadNormalizedRaceIds(options, byId, fixedGoals.Keys));

        raceRunningStyles.Clear();
        if (options["race_running_styles"] is JObject styleMap)
        {
            foreach (var prop in styleMap.Properties())
            {
                var norm = NormalizeRunningStyle(prop.Value?.ToString());
                if (norm != null && (!uaf || ActiveStyleKey(prop.Name)))
                    raceRunningStyles[prop.Name] = norm;
            }
        }
    }

    private void PickInitialActiveLocation()
    {
        activeYear = 2;
        activeOrdinal = 30; // 经典级 4月上半月
        if (selectedRaceIds.Count == 0) return;
        var classicFirst = selectedRaceIds
            .Select(id => byId.TryGetValue(id, out var e) ? e : null)
            .FirstOrDefault(e => e != null && e.YearIndex == 2);
        if (classicFirst != null)
        {
            activeYear = 2;
            activeOrdinal = classicFirst.LarcOrdinal;
            return;
        }
        if (byId.TryGetValue(selectedRaceIds[0], out var anyFirst))
        {
            activeYear = anyFirst.YearIndex;
            activeOrdinal = anyFirst.LarcOrdinal;
        }
    }

    private void EnsureActiveOrdinalMatchesYear()
    {
        if (YearFromOrdinal(activeOrdinal) == activeYear) return;
        var scheduledInYear = selectedRaceIds
            .Select(id => byId.TryGetValue(id, out var e) ? e : null)
            .FirstOrDefault(e => e != null && e.YearIndex == activeYear);
        if (scheduledInYear != null)
        {
            activeOrdinal = scheduledInYear.LarcOrdinal;
            return;
        }
        activeOrdinal = activeYear switch
        {
            1 => 22, // 初级 12月上半月
            2 => 30, // 经典级 4月上半月
            _ => 52, // 高级 3月上半月
        };
    }

    private void WriteStateToOptions(bool scheduleChanged = true)
    {
        if (kind == "career" && scheduleChanged)
        {
            var ordered = selectedRaceIds
                .Where(id => byId.ContainsKey(id))
                .OrderBy(id => byId[id].LarcOrdinal)
                .ToList();
            selectedRaceIds.Clear();
            selectedRaceIds.AddRange(ordered);
            var arr = new JArray();
            foreach (var id in selectedRaceIds)
                arr.Add(id);
            options["custom_races"] = arr;
        }

        foreach (var key in raceRunningStyles.Keys.ToArray())
        {
            if (!ActiveStyleKey(key))
                raceRunningStyles.Remove(key);
        }

        if (raceRunningStyles.Count == 0)
        {
            options.Remove("race_running_styles");
        }
        else
        {
            var map = new JObject();
            foreach (var kv in raceRunningStyles.OrderBy(k => k.Key, StringComparer.Ordinal))
                map[kv.Key] = kv.Value;
            options["race_running_styles"] = map;
        }
    }

    private void SyncSpecialStyleCombos()
    {
        suppressEvents = true;
        try
        {
            foreach (var kv in specialCombos)
            {
                var cur = raceRunningStyles.TryGetValue(kv.Key, out var ov) ? ov : "inherit";
                var idx = Math.Max(0, Array.FindIndex(PerRaceRunningStyles, p => p.Id == cur));
                if (kv.Value.SelectedIndex != idx)
                    kv.Value.SelectedIndex = idx;
            }
        }
        finally
        {
            suppressEvents = false;
        }
    }

    private void SetPerRaceRunningStyle(string raceKey, string pickedStyleId, string displayTitle)
    {
        var norm = NormalizeRunningStyle(pickedStyleId);
        if (norm == null)
            raceRunningStyles.Remove(raceKey);
        else
            raceRunningStyles[raceKey] = norm;

        // Absent custom_races can enable the UAF fan-race suggestion. A style edit must preserve that.
        WriteStateToOptions(scheduleChanged: !uaf);
        SyncSpecialStyleCombos();
        var styleText = PerRaceRunningStyles.FirstOrDefault(p => p.Id == (norm ?? "inherit")).Label ?? "跟随默认跑法";
        SetStatus($"「{displayTitle}」跑法已设为：{styleText}（请保存配置）。");
        RefreshCalendar();
        RefreshRightPane();
        onChanged();
    }

    private void ApplySchedulePreset(UmaRaceSchedulePreset preset)
    {
        if (uaf && preset.PresetId == "uaf_junior_dirt_mile")
        {
            var additions=preset.RaceIds.Where(rid=>!selectedRaceIds.Contains(rid)).ToArray();
            var occupied=selectedRaceIds.Where(byId.ContainsKey).Select(rid=>byId[rid].LarcOrdinal).ToHashSet();
            if (additions.Any(rid=>!byId.TryGetValue(rid,out var e) || !e.LarcSelectable || occupied.Contains(e.LarcOrdinal)))
            {
                SetStatus("初级年 10 月上半或 11 月下半已有其他赛事。请手动调整，原赛程已保留。");
                return;
            }
            if(selectedRaceIds.Count+additions.Length>MaxCustomRaces)
            {
                SetStatus($"加赛最多 {MaxCustomRaces} 场，请先腾出 {selectedRaceIds.Count+additions.Length-MaxCustomRaces} 个位置。");
                return;
            }
            selectedRaceIds.AddRange(additions);
            WriteStateToOptions();
            activeOrdinal = byId[preset.RaceIds[0]].LarcOrdinal;
            activeYear = 1;
            SetStatus("已安排初级年两场东京泥地 1600 米。其他赛程保持不变。");
            RefreshAll();
            if(additions.Length>0)onChanged();
            return;
        }
        selectedRaceIds.Clear();
        foreach (var rid in preset.RaceIds)
        {
            if (byId.TryGetValue(rid, out var entry) && entry.LarcSelectable && selectedRaceIds.Count < MaxCustomRaces)
                selectedRaceIds.Add(rid);
        }
        WriteStateToOptions();
        PickInitialActiveLocation();
        SetStatus($"已套用攻略赛程「{preset.TitleZh}」（自选加赛 {selectedRaceIds.Count} 场），可在右侧网格或清单中继续微调。");
        RefreshAll();
        onChanged();
    }

    private async Task PasteSchedulePresetAsync()
    {
        var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
        if (clipboard == null)
        {
            SetStatus("当前窗口剪贴板不可用，请检查权限后重试。");
            return;
        }
        string? raw;
        try
        {
            raw = await clipboard.TryGetTextAsync();
        }
        catch
        {
            SetStatus("读取剪贴板失败，请重新复制赛程 JSON 后再试。");
            return;
        }
        if (string.IsNullOrWhiteSpace(raw))
        {
            SetStatus("剪贴板为空，请先在种马规划器中点击“复制 Pacer 参赛预设”。");
            return;
        }
        JObject parsed;
        try
        {
            parsed = JObject.Parse(raw);
        }
        catch
        {
            SetStatus("剪贴板内容不是有效的 JSON 赛程预设。");
            return;
        }
        var preset = parsed["pacer_preset"] as JObject ?? parsed;
        if (preset["custom_races"] is not JArray raceArr)
        {
            SetStatus("剪贴板 JSON 缺少 custom_races 赛程列表。");
            return;
        }

        var nextIds = new List<string>();
        var seenTurns = new HashSet<int>();
        var skipped = 0;
        foreach (var tok in raceArr)
        {
            var rid = tok.Type == JTokenType.Object ? (string?)tok["race_id"] : tok.ToString();
            rid = rid?.Trim() ?? "";
            if (rid.Length == 0) continue;
            if (byId.TryGetValue(rid, out var entry) && entry.LarcSelectable && seenTurns.Add(entry.LarcOrdinal) && nextIds.Count < MaxCustomRaces)
                nextIds.Add(entry.RaceId);
            else
                skipped++;
        }

        selectedRaceIds.Clear();
        selectedRaceIds.AddRange(nextIds);

        if (!uaf && NormalizeRunningStyle((string?)preset["running_style"]) is string normStyle)
        {
            var styleIdx = Array.FindIndex(RunningStyles, s => s.Id == normStyle);
            if (styleIdx >= 0)
            {
                suppressEvents = true;
                try
                {
                    styleCombo.SelectedIndex = styleIdx;
                    options["running_style"] = normStyle;
                }
                finally
                {
                    suppressEvents = false;
                }
            }
        }

        if (!uaf && preset["race_running_styles"] is JObject styleMap)
        {
            foreach (var prop in styleMap.Properties())
            {
                var norm = NormalizeRunningStyle(prop.Value?.ToString());
                if (norm == null) raceRunningStyles.Remove(prop.Name);
                else raceRunningStyles[prop.Name] = norm;
            }
            SyncSpecialStyleCombos();
        }

        WriteStateToOptions();
        PickInitialActiveLocation();
        var titleText = ((string?)preset["title"])?.Trim();
        var titlePrefix = string.IsNullOrEmpty(titleText) ? "" : $"「{titleText}」";
        var skipNote = skipped > 0 ? $"（已略过 {skipped} 场剧本冲突或超出上限项）" : "";
        SetStatus($"已从剪贴板导入种马赛程{titlePrefix}：自选加赛 {selectedRaceIds.Count} 场{skipNote}，请保存配置。");
        RefreshAll();
        onChanged();
    }

    private void ToggleOrReplaceRace(UmaCustomRaceEntry entry, bool jumpCalendar = true)
    {
        if (!entry.LarcSelectable)
            return;

        if (selectedRaceIds.Contains(entry.RaceId))
        {
            selectedRaceIds.Remove(entry.RaceId);
            raceRunningStyles.Remove(entry.RaceId);
            WriteStateToOptions();
            SetStatus("已取消加赛：" + entry.DateLabelZh + " · " + entry.ShortNameZhCn + "（请保存配置）。");
            if (jumpCalendar)
            {
                activeYear = entry.YearIndex;
                activeOrdinal = entry.LarcOrdinal;
            }
            RefreshAll();
            onChanged();
            return;
        }

        var existingSameTurnId = selectedRaceIds.FirstOrDefault(id => byId.TryGetValue(id, out var other) && other.LarcOrdinal == entry.LarcOrdinal);
        if (existingSameTurnId != null)
        {
            var prevName = byId[existingSameTurnId].ShortNameZhCn;
            selectedRaceIds.Remove(existingSameTurnId);
            raceRunningStyles.Remove(existingSameTurnId);
            selectedRaceIds.Add(entry.RaceId);
            WriteStateToOptions();
            SetStatus(entry.DateLabelZh + " 已由「" + prevName + "」替换为「" + entry.ShortNameZhCn + "」（请保存配置）。");
            if (jumpCalendar)
            {
                activeYear = entry.YearIndex;
                activeOrdinal = entry.LarcOrdinal;
            }
            RefreshAll();
            onChanged();
            return;
        }

        if (selectedRaceIds.Count >= MaxCustomRaces)
        {
            SetStatus("单局最多可安排 " + MaxCustomRaces + " 场自定义加赛，请先移除部分场次。");
            return;
        }

        selectedRaceIds.Add(entry.RaceId);
        WriteStateToOptions();
        SetStatus("已排入加赛：" + entry.DateLabelZh + " · " + entry.ShortNameZhCn + "（请保存配置）。");
        if (jumpCalendar)
        {
            activeYear = entry.YearIndex;
            activeOrdinal = entry.LarcOrdinal;
        }
        RefreshAll();
        onChanged();
    }

    private void JumpToTurn(int ordinal)
    {
        activeYear = YearFromOrdinal(ordinal);
        activeOrdinal = ordinal;
        rightMode = 0;
        RefreshAll();
    }

    private void StepTurn(int delta)
    {
        if (navigableOrdinals.Length == 0) return;
        var idx = Array.IndexOf(navigableOrdinals, activeOrdinal);
        if (idx < 0)
        {
            idx = delta >= 0
                ? Array.FindIndex(navigableOrdinals, o => o > activeOrdinal)
                : Array.FindLastIndex(navigableOrdinals, o => o < activeOrdinal);
            if (idx < 0) idx = delta >= 0 ? 0 : navigableOrdinals.Length - 1;
        }
        else
        {
            idx = Math.Clamp(idx + delta, 0, navigableOrdinals.Length - 1);
        }
        JumpToTurn(navigableOrdinals[idx]);
    }

    private void StepYear(int delta)
    {
        var targetYear = Math.Clamp(activeYear + delta, 1, 3);
        if (targetYear == activeYear)
        {
            targetYear = delta < 0 ? 1 : 3;
        }
        activeYear = targetYear;
        activeOrdinal = targetYear switch
        {
            1 => 13, // 初级 7月下半月（首场可加赛重赏）
            2 => 24, // 经典级 1月上半月
            _ => 48, // 高级 1月上半月
        };
        rightMode = 0;
        RefreshAll();
    }

    private void RefreshAll()
    {
        RefreshCalendar();
        RefreshRightPane();
    }

    private HashSet<int> ComputeThreeRaceStreakOrdinals()
    {
        var occupied = new HashSet<int>(fixedGoals.Keys);
        foreach (var id in selectedRaceIds)
        {
            if (byId.TryGetValue(id, out var e))
                occupied.Add(e.LarcOrdinal);
        }
        var streak = new HashSet<int>();
        foreach (var o in occupied)
        {
            if ((occupied.Contains(o - 2) && occupied.Contains(o - 1))
                || (occupied.Contains(o - 1) && occupied.Contains(o + 1))
                || (occupied.Contains(o + 1) && occupied.Contains(o + 2)))
            {
                streak.Add(o);
            }
        }
        return streak;
    }

    private static int YearFromOrdinal(int ordinal) =>
        ordinal < 24 ? 1 : ordinal < 48 ? 2 : 3;

    private void SetStatus(string text)
    {
        statusNote.Text = text;
        statusNote.IsVisible = !string.IsNullOrWhiteSpace(text);
    }
}
