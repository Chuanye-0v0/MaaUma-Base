using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaArcSkillPolicyEditor
{
    private readonly ComboBox terminalModePicker = new()
    {
        Name = "ArcTerminalMode",
        ItemsSource = new[] { "仅自动收尾", "按清单学习后收尾", "手动收尾" },
        SelectedIndex = 0,
        MinWidth = 220,
    };
    private readonly WrapPanel classicBudget = new();
    private readonly SharedSkillSelector classicList = new("classic_arc","使用此方案原有的首凯名单") {IsVisible=false};
    private readonly SharedSkillSelector seniorList = new("senior_arc","使用此方案原有清单") {IsVisible=false};
    private readonly SharedSkillSelector terminalList = new("terminal","使用此方案原有清单") {IsVisible=false};
    private bool useShared;
    internal void BindShared(JObject options, Action emit)
    {
        useShared=true;
        // Saved legacy ladders still round-trip, but the shared library owns editing.
        legacyListTools.IsVisible=false;
        void Bind(SharedSkillSelector field)
        {
            field.Load(options[SharedSkillUse.Field]?[field.Stage] as JObject);
            field.Changed+=value=>{
                SharedSkillUse.Set(options,field.Stage,value);
                RefreshUiState();
                emit();
            };
        }
        Bind(classicList);
        Bind(seniorList);
        Bind(terminalList);
        RefreshUiState();
    }
    private readonly WrapPanel seniorBudget = new();
    private readonly TextBlock classicNote = Note("");
    private readonly TextBlock seniorNote = Note("");
    private readonly TextBlock terminalNote = Note("");
    private readonly CheckBox terminalSpendDown = new() {
        Name="TerminalSpendDown", Content="用剩余 Pt 补技能", IsChecked=true
    };
    private readonly List<string> legacyClassic = new();
    private readonly TextBlock legacyNote = Note("");
    private readonly StackPanel legacyRow = new() { Spacing = 4 };
    private readonly Button mergeClassic = ActionBtn("ArcClassicMerge", "加入共用清单");
    private readonly Button clearClassic = ActionBtn("ArcClassicClear", "清除专用名单");

    public bool TerminalSkills => terminalModePicker.SelectedIndex != 2;
    internal ComboBox TerminalControl => terminalModePicker;
    private bool LearnAtFinish => terminalModePicker.SelectedIndex == 1;
    private bool AnyStageEnabled => ClassicModeKey != "skip" || SeniorModeKey != "skip" || LearnAtFinish;

    private string SkillKey(string value) => skillByKey.TryGetValue(value, out var skill) ? skill.SkillId : value;
    private IEnumerable<string> SharedEntries => tierLists.SelectMany(t => t)
        .Concat(preservedExtraTiers.SelectMany(t => (t["skills"] as JArray ?? new JArray()).Values<string>().OfType<string>()));

    private int BuyableCount(IEnumerable<string> entries) =>
        entries.Select(SkillKey).Except(avoidList.Select(SkillKey), StringComparer.Ordinal).Count();

    public string Summary
    {
        get
        {
            var count = BuyableCount(SharedEntries);
            var shared = count == 0 ? "共用清单为空或仅含禁买项，不购买" : $"共用清单 {count} 项";
            if (evolutionScenario == "uaf") return LearnAtFinish ? shared : "未启用终局学技";
            var classic = legacyClassic.Count > 0 ? $" · 首凯专用 {BuyableCount(legacyClassic)} 项" : "";
            return shared + classic + (count > 0 && !AnyStageEnabled ? " · 尚未开启赛前或终局学习" : "");
        }
    }

    private string TierNames(JArray tiers)
    {
        var names = tiers.Select(t =>
        {
            var id = t.ToString();
            var index = Array.FindIndex(preservedTierMeta, m => (string?)m["id"] == id);
            return index < 0 ? id : Buckets[index].Title;
        });
        return tiers.Count == 0 ? "无" : string.Join("、", names);
    }

    private static Grid StageRow(string title, TextBlock description, ComboBox picker)
    {
        var label = PacerPolishTheme.TextBlock(title, PacerPolishTheme.BodySize);
        label.FontWeight = FontWeight.SemiBold;
        var row = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 16 };
        row.Children.Add(new StackPanel { Spacing = 3, VerticalAlignment = VerticalAlignment.Center,
            Children = { label, description } });
        Grid.SetColumn(picker, 1);
        row.Children.Add(picker);
        return row;
    }

    private readonly StackPanel classicLegacy = new() { Spacing = 8 };
    private readonly StackPanel seniorLegacy = new() { Spacing = 8 };
    private readonly Expander legacyStages = new() {Name="ArcSavedRaceRules",HorizontalContentAlignment=HorizontalAlignment.Stretch};
    private readonly StackPanel advanced = new() { Spacing=10 };

    private void BuildStageRows()
    {
        foreach(var selector in new[]{classicList,seniorList,terminalList})
        {
            selector.Compact=true;
            selector.ShowManage=false;
        }
        // Existing race-only plans can be inspected or retired. New plans use the date editor.
        classicLegacy.Children.Add(StageRow("经典年 10 月上 · 首凯前",classicNote,classicModePicker));
        classicLegacy.Children.Add(classicList);
        classicBudget.Children.Add(Field("最多学习数", classicMaxSkills));
        classicBudget.Children.Add(Field("保留 Pt", classicReservePt));
        classicBudget.Children.Add(Field("最低折扣 %", classicMinDiscount));
        classicBudget.Children.Add(classicAllowRecovery);
        classicLegacy.Children.Add(classicBudget);
        legacyRow.Children.Add(legacyNote);
        legacyRow.Children.Add(new WrapPanel { Children = { mergeClassic, clearClassic } });
        classicLegacy.Children.Add(legacyRow);
        seniorLegacy.Children.Add(StageRow("资深年 10 月上 · 末凯前",seniorNote,seniorModePicker));
        seniorLegacy.Children.Add(seniorList);
        seniorBudget.Children.Add(Field("最多学习数", seniorMaxSkills));
        seniorBudget.Children.Add(Field("保留 Pt", seniorReservePt));
        seniorBudget.Children.Add(seniorAllowRecovery);
        seniorLegacy.Children.Add(seniorBudget);
        seniorLegacy.Children.Add(seniorScopeNote);
        legacyStages.Content=new StackPanel {Spacing=10,Children={
            PacerPolishTheme.TextBlock("同日已指定学习计划时优先使用日期清单。旧规则选择「跳过」后，保存配置即可停用。",13,PacerPolishTheme.Sub),
            classicLegacy,seniorLegacy }};
        PacerPolishTheme.StyleContentExpander(legacyStages,"旧方案赛前设置");
        Children.Add(legacyStages);
        Children.Add(StageRow("育成结束时",terminalNote,terminalModePicker));
        Children.Add(terminalList);
        Children.Add(terminalSpendDown);
        status.Name="ArcSkillListSummary";
        advanced.Children.Add(status);
        advanced.Children.Add(courseHost);
    }

    private void RefreshStages()
    {
        classicLegacy.IsVisible=evolutionScenario!="uaf" && ClassicModeKey!="skip";
        seniorLegacy.IsVisible=evolutionScenario!="uaf" && SeniorModeKey!="skip";
        legacyStages.IsVisible=classicLegacy.IsVisible||seniorLegacy.IsVisible;
        if(legacyStages.IsVisible)
        {
            var periods=new List<string>();
            if(classicLegacy.IsVisible)periods.Add("经典年 10 月上");
            if(seniorLegacy.IsVisible)periods.Add("资深年 10 月上");
            legacyStages.Header="旧方案仍启用赛前学习 · "+string.Join("、",periods);
        }
        classicBudget.IsVisible = ClassicModeKey != "skip";
        var rescue = $"速度低于 {preservedClassicSpeedThreshold} 或耐力低于 {preservedClassicStaminaThreshold} 时才救急。";
        classicList.IsVisible=useShared&&ClassicModeKey!="skip";
        seniorList.IsVisible=useShared&&SeniorModeKey!="skip";
        seniorList.LimitToFirst(SeniorModeKey=="t0_only");
        terminalList.IsVisible=useShared&&LearnAtFinish;
        terminalSpendDown.IsVisible=LearnAtFinish;
        var source = classicList.SelectedId != null ? "所选清单" : legacyClassic.Count > 0 ? "首凯专用名单" : $"方案内清单（{TierNames(preservedClassicAllowedTiers)}）";
        classicNote.Text = (ClassicModeKey == "stat_rescue" ? rescue : "") + $"只看{source}。";
        legacyRow.IsVisible = legacyClassic.Count > 0 && classicList.SelectedId==null;
        legacyNote.Text = "旧版首凯专用名单仅供第一次凯旋门使用。合并或清除后，首凯改用共用清单。\n"
            + string.Join("、", legacyClassic.Select(FormatSkillEntry));
        seniorBudget.IsVisible = SeniorModeKey != "skip";
        seniorNote.Text = seniorBudget.IsVisible
            ? "按选定范围学习，购买后保留指定 Pt。"
            : "跳过赛前学习，不影响终局。";
        terminalNote.Text = terminalModePicker.SelectedIndex switch
        {
            1 => terminalSpendDown.IsChecked==true
                ? "终局先按清单购买，再用剩余 Pt 补学清单外的合适技能。保留禁买，空清单跳过。"
                : "终局只买所选清单内的技能，剩余 Pt 在结算后作废。",
            2 => "在结算前停下，由你手动学技和收尾。",
            _ => "不购买技能，直接自动结算；剩余 Pt 会作废。",
        };
        status.IsVisible=!useShared||SharedEntries.Any()||avoidList.Count>0;
        status.Text = !useShared ? Summary :
            $"原方案可买 {BuyableCount(SharedEntries)} 项、禁买 {avoidList.Count} 项。未选独立清单时沿用，禁买仍生效。可在「技能清单 → 历史清单」保存副本。";
    }

    private void ResolveClassicList(bool merge)
    {
        if (merge)
        {
            var existing = SharedEntries.Select(SkillKey).ToHashSet(StringComparer.Ordinal);
            foreach (var item in legacyClassic)
                if (existing.Add(SkillKey(item))) tierLists[0].Add(item);
            SelectBucket(0);
        }
        legacyClassic.Clear();
        Notify();
    }
}
