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

/// <summary>Edits skill_timing.arc_policy for CM auto-compilation and custom tiered skill ladders.</summary>
public sealed partial class UmaArcSkillPolicyEditor : StackPanel
{
    private sealed record PresetItem(string? Id, string Label, string? DistanceType);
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

    private static readonly PresetItem[] TrackPresets =
    {
        new(null, "自动识别（按距离）", null),
        new("longchamp_2400_turf", "隆尚 2400m · 草地（凯旋门 / 中距离）", "middle"),
        new("tokyo_2400_turf", "东京 2400m · 草地（日本德比 / 橡树）", "middle"),
        new("tokyo_1600_turf", "东京 1600m · 草地（安田 / 维多利亚英里）", "mile"),
        new("nakayama_2000_turf", "中山 2000m · 草地（皋月赏 / 紫苑）", "middle"),
        new("nakayama_2500_turf", "中山 2500m · 草地（有马纪念 / 长距离）", "long"),
        new("hanshin_2200_turf", "阪神 2200m · 草地（宝冢纪念）", "middle"),
        new("kyoto_3000_turf", "京都 3000m · 草地（菊花赏）", "long"),
        new("kyoto_3200_turf", "京都 3200m · 草地（天皇赏春）", "long"),
        new("chukyo_1200_turf", "中京 1200m · 草地（高松宫 / 短距离）", "short"),
        new("ooi_2000_dirt", "大井 2000m · 泥地（帝王赏 / 东京大赏典）", "middle"),
        new("kawasaki_2100_dirt_loh", "川崎 2100m · 泥地（LoH 12人 / 冬季）", "middle"),
    };

    private static readonly ChoiceItem[] PolicyModes =
    {
        new("auto_cm", "按赛道自动挑选"),
        new("tiered_ladder", "按技能清单学习（支持预设）"),
    };

    private static readonly ChoiceItem[] StyleChoices =
    {
        new(null, "不指定跑法（通用）"),
        new("leader", "领跑（逃马）"),
        new("front", "跟前（先行）"),
        new("betweener", "居中（差马）"),
        new("chaser", "后追（追马）"),
    };

    private static readonly ChoiceItem[] Distances =
    {
        new(null, "不指定 / 自动"),
        new("short", "短距离 (<1600m)"),
        new("mile", "英里 (1600~1800m)"),
        new("middle", "中距离 (2000~2400m)"),
        new("long", "长距离 (>2400m)"),
    };

    private static readonly ChoiceItem[] WithinTierOrders =
    {
        new("discount_cost_first", "优先高折扣 / 便宜"),
        new("strict_order", "严格按列表顺序"),
    };

    private static readonly ChoiceItem[] UnlistedPolicies =
    {
        new("skip", "清单外不买"),
        new("safe_cm_fallback", "清单外按赛道自动补充"),
    };

    private static readonly ChoiceItem[] ClassicStageModes =
    {
        new("stat_rescue", "属性落后时打折救急"),
        new("skip", "经典年赛前不买"),
        new("allowlist", "仅按经典年名单"),
    };

    private static readonly ChoiceItem[] SeniorStageModes =
    {
        new("t0_only", "只买必学并留点"),
        new("skip", "资深年赛前不买"),
        new("full", "按完整清单买"),
        new("speed_only", "只买速度技（默认）"),
    };
    private const int DefaultSeniorModeIndex = 3;

    private static readonly ChoiceItem[] EvolutionBranches =
    {
        new("original", "原版进化"),
        new("scenario", "剧本进化"),
        new("skip", "不进化"),
    };

    private static readonly string[] PresetDerivedTargetKeys =
    {
        "track_id", "distance_m", "surface", "rotation", "ground_condition", "season", "field_size",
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
        new(5, "缺耐补回", false, -1),
        new(6, "凑绿主池", false, -1),
        new(7, "凑绿垫底", false, -1),
    };

    private readonly ToggleSwitch enabled = new()
    {
        Name = "ArcPolicyEnabled",
        OnContent = "",
        OffContent = "",
        VerticalAlignment = VerticalAlignment.Center,
    };
    private readonly ComboBox modePicker = new()
    {
        Name = "ArcPolicyMode",
        Width = 360,
        MinWidth = 360,
        MaxWidth = 360,
        Height = 36,
        MinHeight = 36,
        HorizontalAlignment = HorizontalAlignment.Left,
        ItemsSource = PolicyModes.Select(m => m.Label).ToArray(),
        SelectedIndex = 0,
    };
    private readonly CheckBox autoCm = new()
    {
        Name = "ArcPolicyAutoCm",
        Content = "结算前自动买完剩余技能点",
        IsChecked = true,
    };
    private readonly ComboBox presetPicker = new()
    {
        Name = "ArcPolicyPresetId",
        Width = 360,
        MinWidth = 360,
        MaxWidth = 360,
        Height = 36,
        MinHeight = 36,
        HorizontalAlignment = HorizontalAlignment.Left,
        ItemsSource = TrackPresets.Select(p => p.Label).ToArray(),
        SelectedIndex = 0,
    };
    private readonly ComboBox stylePicker = new()
    {
        Name = "ArcPolicyStyle",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = StyleChoices.Select(s => s.Label).ToArray(),
        SelectedIndex = 0,
        MinWidth = 175,
    };
    private readonly ComboBox distancePicker = new()
    {
        Name = "ArcPolicyDistanceType",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = Distances.Select(d => d.Label).ToArray(),
        SelectedIndex = 0,
        MinWidth = 165,
    };
    private readonly NumericUpDown midReserve = new()
    {
        Name = "ArcPolicyMidReservePt",
        Minimum = 0,
        Maximum = 2000,
        Increment = 20,
        FormatString = "0",
        Value = 360,
        MinWidth = 140,
    };
    private readonly NumericUpDown minMidDiscount = new()
    {
        Name = "ArcPolicyMinMidDiscount",
        Minimum = 0,
        Maximum = 60,
        Increment = 5,
        FormatString = "0",
        Value = 20,
        MinWidth = 140,
    };

    private readonly StackPanel details = new() { Spacing = 10 };
    private readonly Border childrenContainer = new()
    {
        Name = "ArcPolicyChildrenContainer",
        Margin = new Thickness(12, 2, 0, 0),
        BorderThickness = new Thickness(2, 0, 0, 0),
        Padding = new Thickness(14, 4, 0, 4),
    };
    private readonly Grid modeRow = new()
    {
        Name = "ArcPolicyModeRow",
        ColumnDefinitions = new("96,*"),
        ColumnSpacing = 12,
    };
    private readonly Grid presetRow = new()
    {
        Name = "ArcPolicyPresetRow",
        ColumnDefinitions = new("96,*"),
        ColumnSpacing = 12,
    };
    private readonly Expander advancedExpander = new()
    {
        Name = "ArcPolicyAdvancedExpander",
        IsExpanded = false,
        Margin = new Thickness(0, 2, 0, 0),
    };
    private readonly TextBlock advancedHeader = PacerPolishTheme.TextBlock("高级策略与跑法参数", 13.5, PacerPolishTheme.Sub);
    private readonly StackPanel autoCmSection = new() { Spacing = 8 };
    private readonly StackPanel ladderPanel = new() { Spacing = 10, IsVisible = false };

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
    private readonly TextBlock noPackNotice = Note("当前暂无攻略预设，可直接在下方搜索添加技能，或通过底部导入技能表。");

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
    private readonly ComboBox unlistedPolicyPicker = new()
    {
        Name = "ArcLadderUnlistedPolicy",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = UnlistedPolicies.Select(o => o.Label).ToArray(),
        SelectedIndex = 0,
        MinWidth = 220,
    };
    private readonly CheckBox allowLowerFallback = new()
    {
        Name = "ArcLadderAllowLowerFallback",
        Content = "没拿到金技能时自动买下位白技能",
        IsChecked = true,
    };

    private readonly CheckBox gwEnabled = new() { Name = "ArcLadderGwEnabled", Content = "逃马凑齐地固 / 磐石触发条件后再买", IsChecked = true };
    private readonly NumericUpDown gwMinSources = IntBox("ArcLadderGwMinSources", 1, 6, 1, 3);
    private readonly CheckBox gwReliablePair = new()
    {
        Name = "ArcLadderGwReliablePair",
        Content = "优先 3 稳定绿或 2 绿 + 2 主动开局",
    };

    private readonly CheckBox staBoostEnabled = new() { Name = "ArcLadderStaBoostEnabled", Content = "耐力不足时优先买回体技能" };
    private readonly NumericUpDown staBoostMin = IntBox("ArcLadderStaBoostMin", 0, 3000, 50, 1150);
    private readonly CheckBox staBoostHpGate = new() { Name = "ArcLadderStaBoostHpGate", Content = "结合体力消耗自动判断", IsChecked = true };

    private readonly CheckBox greenQuotaEnabled = new() { Name = "ArcLadderGreenQuotaEnabled", Content = "凑足固定数量绿技能" };
    private readonly NumericUpDown greenQuotaMinCount = IntBox("ArcLadderGreenQuotaMin", 1, 12, 1, 6);

    // Stage & evolution controls
    private readonly ComboBox classicModePicker = new()
    {
        Name = "ArcLadderClassicMode",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = ClassicStageModes.Select(o => o.Label).ToArray(),
        SelectedIndex = 0,
        MinWidth = 220,
    };
    private readonly NumericUpDown classicReservePt = IntBox("ArcLadderClassicReserve", 0, 2000, 20, 360);
    private readonly NumericUpDown classicMinDiscount = IntBox("ArcLadderClassicDiscount", 0, 60, 5, 20);
    private readonly CheckBox classicAllowRecovery = new()
    {
        Name = "ArcLadderClassicAllowRecovery",
        Content = "经典年凯旋门前允许买回复技能（关闭可避免提前买耐）",
        IsChecked = true,
    };

    private readonly ComboBox seniorModePicker = new()
    {
        Name = "ArcLadderSeniorMode",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = SeniorStageModes.Select(o => o.Label).ToArray(),
        SelectedIndex = DefaultSeniorModeIndex,
        MinWidth = 220,
    };
    private readonly NumericUpDown seniorMaxSkills = IntBox("ArcLadderSeniorMaxSkills", 1, 10, 1, 8);
    private readonly NumericUpDown seniorReservePt = IntBox("ArcLadderSeniorReserve", 0, 2000, 20, 400);
    private readonly CheckBox seniorAllowRecovery = new()
    {
        Name = "ArcLadderSeniorAllowRecovery",
        Content = "资深年凯旋门前允许买回复技能",
        IsChecked = false,
    };
    private readonly TextBlock seniorScopeNote = Note("");

    private readonly CheckBox evoEnabled = new() { Name = "ArcLadderEvoEnabled", Content = "启用结算自动技能进化", IsChecked = true };
    private readonly ComboBox evoBranchPicker = new()
    {
        Name = "ArcLadderEvoBranch",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        ItemsSource = EvolutionBranches.Select(o => o.Label).ToArray(),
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
    private JObject preservedEvoOverrides = new();
    private bool preservedClassicPreferWhite = true;
    private int preservedClassicMaxSkills = 2;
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
    private string? loadedPresetId;

    public event Action? Changed;

    public string Summary
    {
        get
        {
            if (enabled.IsChecked != true)
                return "凯旋门与结算自动学技能：未启用";
            var preset = SelectedPreset;
            var track = preset.Id == null ? SelectedDistance.Label.Split(' ')[0] : preset.Label.Split('·')[0].Trim();
            var style = SelectedStyle.Key == null ? "通用跑法" : SelectedStyle.Label.Split('（')[0].Split(' ')[0];
            if (IsTieredLadderMode)
            {
                return $"按技能清单学习：{track} · {style}（必学 {tierLists[0].Count} / 优先 {tierLists[1].Count} / 备选 {tierLists[2].Count} / 补充 {tierLists[3].Count}）";
            }
            if (autoCm.IsChecked != true)
                return "仅用经典年手选名单";
            return $"按赛道自动挑选：{track} · {style}";
        }
    }

    private bool IsTieredLadderMode => modePicker.SelectedIndex == 1;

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

    private PresetItem SelectedPreset =>
        presetPicker.SelectedIndex >= 0 && presetPicker.SelectedIndex < TrackPresets.Length
            ? TrackPresets[presetPicker.SelectedIndex]
            : TrackPresets[0];

    private ChoiceItem SelectedStyle =>
        stylePicker.SelectedIndex >= 0 && stylePicker.SelectedIndex < StyleChoices.Length
            ? StyleChoices[stylePicker.SelectedIndex]
            : StyleChoices[0];

    private ChoiceItem SelectedDistance =>
        distancePicker.SelectedIndex >= 0 && distancePicker.SelectedIndex < Distances.Length
            ? Distances[distancePicker.SelectedIndex]
            : Distances[0];

    public UmaArcSkillPolicyEditor()
    {
        Name = "PacerArcSkillPolicy";
        Spacing = 10;
        PacerPolishTheme.Install(this);
        for (int i = 0; i < preservedTierMeta.Length; i++)
            preservedTierMeta[i] = new JObject();

        LoadSkillCatalog();
        RefreshPackPresetCatalog();

        const string fullDescription = "在凯旋门赛前和育成结束前自动买技能；可按赛道自动挑，或载入攻略预设 / 自定义必学与不买清单。";
        var toggleTitle = PacerPolishTheme.TextBlock("凯旋门与结算自动学技能", 15);
        toggleTitle.FontWeight = FontWeight.SemiBold;
        var briefHint = PacerPolishTheme.TextBlock("凯旋门赛前和育成结束前，按预设或技能清单自动学技能", PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
        briefHint.Name = "ArcPolicyBriefHint";
        ToolTip.SetTip(briefHint, fullDescription);
        var toggleLabels = new StackPanel
        {
            Spacing = 3,
            VerticalAlignment = VerticalAlignment.Center,
            Children = { toggleTitle, briefHint }
        };
        var toggleRow = new Grid
        {
            Name = "ArcPolicyToggleRow",
            ColumnDefinitions = new("*,Auto"),
            ColumnSpacing = 16
        };
        toggleRow.Children.Add(toggleLabels);
        Grid.SetColumn(enabled, 1);
        toggleRow.Children.Add(enabled);
        ToolTip.SetTip(toggleRow, fullDescription);
        Children.Add(toggleRow);

        var modeLabel = PacerPolishTheme.TextBlock("学习方式", 14, PacerPolishTheme.Sub);
        modeLabel.VerticalAlignment = VerticalAlignment.Center;
        modeRow.Children.Add(modeLabel);
        Grid.SetColumn(modePicker, 1);
        modeRow.Children.Add(modePicker);

        var presetLabel = PacerPolishTheme.TextBlock("目标赛道", 14, PacerPolishTheme.Sub);
        presetLabel.VerticalAlignment = VerticalAlignment.Center;
        presetRow.Children.Add(presetLabel);
        Grid.SetColumn(presetPicker, 1);
        presetRow.Children.Add(presetPicker);

        details.Children.Add(modeRow);
        details.Children.Add(presetRow);

        var row = new WrapPanel();
        row.Children.Add(Field("目标跑法", stylePicker));
        row.Children.Add(Field("近似距离（未选赛道时使用）", distancePicker));

        autoCmSection.Children.Add(autoCm);
        var budgets = new WrapPanel();
        budgets.Children.Add(Field("经典年赛前保留 Pt（默认 360）", midReserve));
        budgets.Children.Add(Field("经典年最低折扣（% · 默认 20）", minMidDiscount));
        autoCmSection.Children.Add(budgets);

        BuildLadderPanel();
        details.Children.Add(ladderPanel);
        var advancedContent = new StackPanel
        {
            Spacing = 10,
            Children = { row, autoCmSection }
        };
        advancedExpander.Content = advancedContent;
        PacerPolishTheme.StyleContentExpander(advancedExpander, "更多学习设置（跑法与赛前留点）");
        details.Children.Add(advancedExpander);

        PacerPolishTheme.Bind(childrenContainer, Border.BorderBrushProperty, PacerPolishTheme.Line);
        childrenContainer.Child = details;
        Children.Add(childrenContainer);

        WireEvents();
        RefreshBucketTabs();
        RenderBucketItems(-1);
        FilterSearch();
        RefreshUiState();
    }
}
