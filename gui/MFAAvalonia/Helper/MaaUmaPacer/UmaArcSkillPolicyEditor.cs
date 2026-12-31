using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Edits the user-selected L’Arc skill list and its three independent stages.</summary>
public sealed partial class UmaArcSkillPolicyEditor : StackPanel
{
    private sealed record ChoiceItem(string? Key, string Label);
    private sealed record SkillOption(string SkillId, string Name, string Type, string Rarity, int BaseCost, string DbId)
    {
        public string DisplayLabel =>
            string.IsNullOrEmpty(Rarity) && BaseCost <= 0
                ? Name
                : $"{Name}  [{Type}/{Rarity} · {BaseCost}Pt]";
    }

    private sealed record LadderItemRow(int Index, string Entry, string Label)
    {
        public override string ToString() => $"{Index + 1}. {Label}";
    }

    private sealed record BucketDescriptor(int Id, string Title, bool IsTier, int TierIndex);

    private static readonly ChoiceItem[] WithinTierOrders =
    {
        new("discount_cost_first", "优先高折扣 / 便宜"),
        new("strict_order", "严格按列表顺序"),
    };

    private static readonly ChoiceItem[] ClassicStageModes =
    {
        new("allowlist", "按清单学习"),
        new("skip", "跳过"),
        new("stat_rescue", "属性不足时救急"),
    };

    private static readonly ChoiceItem[] SeniorStageModes =
    {
        new("t0_only", "仅必学组"),
        new("skip", "跳过"),
        new("full", "按完整清单学习"),
        new("speed_only", "仅速度技能"),
    };
    private const int DefaultSeniorModeIndex = 3;

    private static readonly ChoiceItem[] EvolutionBranches =
    {
        new("original", "优先第一个分支"),
        new("scenario", "优先第二个分支"),
        new("skip", "不进化"),
    };

    private static readonly (string Id, string Label)[] DefaultTierDefs =
    {
        ("T0", "最优先"),
        ("T1", "次优先"),
        ("T2", "可选"),
        ("T3", "优先级 4"),
    };

    private static readonly BucketDescriptor[] Buckets =
    {
        new(0, "必学", true, 0),
        new(1, "优先", true, 1),
        new(2, "备选", true, 2),
        new(3, "补充", true, 3),
        new(4, "不买", false, -1),
        new(5, "回复优先", false, -1),
        new(6, "绿技优先", false, -1),
        new(7, "绿技备选", false, -1),
    };

    private readonly ContentControl courseHost = new() { HorizontalContentAlignment = HorizontalAlignment.Stretch };
    internal bool CourseHasOwnPage { get; set; }
    private UmaCourseTargetEditor? inlineCourse;

    private readonly Expander ladderDetails=new() { Name="ArcInlineLadder",HorizontalContentAlignment=HorizontalAlignment.Stretch };
    private readonly StackPanel ladderPanel = new() { Spacing = 10 };
    private readonly StackPanel legacyListTools = new() { Name="ArcLegacyListTools",Spacing=8 };

    // Strategy pack preset loader
    private readonly ComboBox packPresetPicker = new()
    {
        Name = "ArcLadderPackPreset",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        MinWidth = 240,
    };
    private readonly Button loadPackPresetBtn = new()
    {
        Name = "ArcLadderLoadPreset",
        Content = "载入预设",
        Padding = new Thickness(12, 5),
    };
    private readonly TextBlock packPresetSummary = Note("");
    private readonly StackPanel packPresetBar = new() { Spacing = 6 };
    private readonly TextBlock noPackNotice = Note("暂无预设。可直接搜索技能，手动加入清单。");

    // Multi-bucket skill editor
    private readonly WrapPanel bucketTabs = new() { Orientation = Orientation.Horizontal };
    private readonly Button[] bucketTabButtons = new Button[Buckets.Length];
    private readonly TextBox skillSearch = new()
    {
        Name = "ArcLadderSkillSearch",
        Watermark = "搜索技能名、简称/黑话或技能编号（或直接点“按输入名添加”）",
    };
    private readonly ListBox skillResults = new() { Name = "ArcLadderSkillResults", MaxHeight = 150, IsVisible = false };
    private readonly TextBlock skillSearchStatus = Note("");
    private readonly ListBox bucketItemsList = new() { Name = "ArcLadderBucketItems", MinHeight = 96, MaxHeight = 190 };
    private readonly Button addSelectedBtn = ActionBtn("ArcLadderAddSelected", "添加到当前组");
    private readonly Button addTypedBtn = ActionBtn("ArcLadderAddTyped", "按输入名添加");
    private readonly Button moveUpBtn = ActionBtn("ArcLadderMoveUp", "上移");
    private readonly Button moveDownBtn = ActionBtn("ArcLadderMoveDown", "下移");
    private readonly Button promoteTierBtn = ActionBtn("ArcLadderPromoteTier", "升一档");
    private readonly Button demoteTierBtn = ActionBtn("ArcLadderDemoteTier", "降一档");
    private readonly Button removeItemBtn = ActionBtn("ArcLadderRemoveItem", "移除");
    private readonly Button clearBucketBtn = ActionBtn("ArcLadderClearBucket", "清空本组");

    // Ladder rule controls
    private readonly ComboBox withinOrderPicker = new()
    {
        Name = "ArcLadderWithinOrder",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = WithinTierOrders.Select(o => o.Label).ToArray(),
        SelectedIndex = 0,
        MinWidth = 200,
    };
    private readonly CheckBox gwEnabled = new() { Name = "ArcLadderGwEnabled", Content = "逃马凑齐打基础 / 磐石触发条件后再买（可选，默认关闭）", IsChecked = false };
    private readonly NumericUpDown gwMinSources = IntBox("ArcLadderGwMinSources", 1, 6, 1, 3);
    private readonly CheckBox gwReliablePair = new()
    {
        Name = "ArcLadderGwReliablePair",
        Content = "优先 3 稳定绿或 2 绿 + 2 主动开局",
    };

    private readonly CheckBox staBoostEnabled = new() { Name = "ArcLadderStaBoostEnabled", Content = "耐力不足时优先买清单中的回复技能" };
    private readonly NumericUpDown staBoostMin = IntBox("ArcLadderStaBoostMin", 0, 3000, 50, 1150);
    private readonly CheckBox staBoostHpGate = new() { Name = "ArcLadderStaBoostHpGate", Content = "结合体力消耗自动判断", IsChecked = true };

    private readonly CheckBox greenQuotaEnabled = new() { Name = "ArcLadderGreenQuotaEnabled", Content = "优先学习清单中的绿技能" };
    private readonly NumericUpDown greenQuotaMinCount = IntBox("ArcLadderGreenQuotaMin", 1, 12, 1, 6);

    // Stage & evolution controls
    private readonly ComboBox classicModePicker = new()
    {
        Name = "ArcLadderClassicMode",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = ClassicStageModes.Select(o => o.Label).ToArray(),
        SelectedIndex = 1,
        MinWidth = 220,
    };
    private readonly NumericUpDown classicReservePt = IntBox("ArcLadderClassicReserve", 0, 2000, 20, 360);
    private readonly NumericUpDown classicMinDiscount = IntBox("ArcLadderClassicDiscount", 0, 60, 5, 20);
    private readonly CheckBox classicAllowRecovery = new()
    {
        Name = "ArcLadderClassicAllowRecovery",
        Content = "允许学习回复技能",
        IsChecked = true,
    };

    private readonly ComboBox seniorModePicker = new()
    {
        Name = "ArcLadderSeniorMode",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = SeniorStageModes.Select(o => o.Label).ToArray(),
        SelectedIndex = 1,
        MinWidth = 220,
    };
    private readonly NumericUpDown seniorMaxSkills = IntBox("ArcLadderSeniorMaxSkills", 1, 10, 1, 8);
    private readonly NumericUpDown seniorReservePt = IntBox("ArcLadderSeniorReserve", 0, 2000, 20, 400);
    private readonly CheckBox seniorAllowRecovery = new()
    {
        Name = "ArcLadderSeniorAllowRecovery",
        Content = "允许学习回复技能",
        IsChecked = false,
    };
    private readonly TextBlock seniorScopeNote = Note("");

    private readonly CheckBox evoEnabled = new() { Name = "ArcLadderEvoEnabled", Content = "自动进化", IsChecked = true };
    private readonly ComboBox evoBranchPicker = new()
    {
        Name = "ArcLadderEvoBranch",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = EvolutionBranches.Select(o => o.Label).ToArray(),
        PlaceholderText = "未识别的分支（保留原设置）",
        SelectedIndex = 0,
        MinWidth = 220,
    };

    // Advanced JSON & preserved lossless structures
    private readonly TextBlock preservedRulesSummary = Note("");
    private readonly TextBox jsonBox = new()
    {
        Name = "ArcLadderJsonBox",
        AcceptsReturn = true,
        TextWrapping = TextWrapping.Wrap,
        MinHeight = 140,
        MaxHeight = 280,
        FontFamily = new FontFamily("Consolas, Courier New, monospace"),
        FontSize = 12,
    };
    private readonly Button refreshJsonBtn = ActionBtn("ArcLadderJsonRefresh", "从上方表单刷新 JSON");
    private readonly Button applyJsonBtn = ActionBtn("ArcLadderJsonApply", "应用 JSON 到表单");
    private readonly TextBlock jsonStatus = Note("");

    private readonly TextBlock status = Note("");

    private IReadOnlyList<SkillOption> skillCatalog = Array.Empty<SkillOption>();
    private Dictionary<string, SkillOption> skillByKey = new(StringComparer.Ordinal);
    private HashSet<string> duplicateSkillNames = new(StringComparer.Ordinal);
    private IReadOnlyList<SkillLadderPresetEntry> packPresets = Array.Empty<SkillLadderPresetEntry>();

    private readonly List<List<string>> tierLists = new() { new(), new(), new(), new() };
    private readonly List<string> avoidList = new();
    private readonly List<string> staminaPromoList = new();
    private readonly List<string> greenPrimaryList = new();
    private readonly List<string> greenLastResortList = new();
    private readonly List<JObject> preservedExtraTiers = new();
    private readonly JObject[] preservedTierMeta = new JObject[4];
    private JArray preservedComboPromotions = new();
    private JArray preservedAccelGroupCaps = new();
    private bool preservedClassicPreferWhite = true;
    private readonly NumericUpDown classicMaxSkills = IntBox("ArcLadderClassicMaxSkills", 1, 5, 1, 2);
    private int preservedClassicSpeedThreshold = 900;
    private int preservedClassicStaminaThreshold = 600;
    private JArray preservedClassicAllowedTiers = new("T0", "T1");
    private JArray preservedSeniorAllowedTiers = new("T0", "T1", "T2", "T3");
    private bool preservedSeniorAllowedTiersExplicit;
    // Optional settings belong to the selected ladder only. Keep fields that
    // have no dedicated form control, without adding them to older presets.
    private JToken? preservedSeniorSkillAllowlist;
    private JToken? preservedSeniorMaxSpendPt;

    private int activeBucketId;
    private bool loading;
    private JObject loaded = new();

    public event Action? Changed;

    private string ClassicModeKey => ClassicStageModes[Math.Clamp(classicModePicker.SelectedIndex, 0, ClassicStageModes.Length - 1)].Key!;

    private string SeniorModeKey => SeniorStageModes[Math.Clamp(seniorModePicker.SelectedIndex, 0, SeniorStageModes.Length - 1)].Key!;

    private JArray SeniorAllowedTiers => preservedSeniorAllowedTiersExplicit
        ? (JArray)preservedSeniorAllowedTiers.DeepClone()
        : SeniorModeKey == "speed_only" ? new JArray("T0", "T1", "T2", "T3") : new JArray("T0");

    private JToken SeniorSpeedSpendCap => preservedSeniorMaxSpendPt == null
        ? new JValue(1200)
        : preservedSeniorMaxSpendPt.Type == JTokenType.Integer && (long)preservedSeniorMaxSpendPt > 1200
            ? new JValue(1200)
            : preservedSeniorMaxSpendPt.DeepClone();

    private void ApplySeniorModeBounds()
    {
        var speedOnly = SeniorModeKey == "speed_only";
        seniorMaxSkills.Maximum = speedOnly ? 8 : 10;
        seniorReservePt.Minimum = speedOnly ? 400 : 0;
        if (speedOnly)
        {
            if (seniorMaxSkills.Value > 8) seniorMaxSkills.Value = 8;
            if (seniorReservePt.Value < 400) seniorReservePt.Value = 400;
        }
    }

    public UmaArcSkillPolicyEditor()
    {
        Name = "PacerArcSkillPolicy";
        Spacing = 10;
        PacerPolishTheme.Install(this);
        for (int i = 0; i < preservedTierMeta.Length; i++)
            preservedTierMeta[i] = new JObject();

        LoadSkillCatalog();
        RefreshPackPresetCatalog();

        BuildStageRows();
        BuildEvolutionPanel();
        BuildLadderPanel();
        advanced.Children.Add(ladderPanel);
        ladderDetails.Content=advanced;
        PacerPolishTheme.StyleContentExpander(ladderDetails,"更多学习设置");
        Children.Add(ladderDetails);

        WireEvents();
        RefreshBucketTabs();
        RenderBucketItems(-1);
        FilterSearch();
        RefreshUiState();
    }
}
