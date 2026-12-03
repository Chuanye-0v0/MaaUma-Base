using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Shared native editor for multi-node continuation, luck gating, and preset kill-lines.</summary>
public sealed partial class UmaContinuationOptions : StackPanel
{
    public bool EnabledForRun => enabled.IsChecked == true;
    public bool HasUnsubmittedDraft { get; private set; }
    public string DraftNotice => HasUnsubmittedDraft ? validation.Text ?? "" : "";
    public event Action? EnabledChanged;
    public event Action<JObject?>? TemplateApplied;

    private bool _allowRestart = true;
    private bool _aceCycle;

    private readonly CheckBox enabled = new() { Content = "启用多节点条件筛选 / 胡度监控" };
    private readonly TextBlock validation = new() { Name = "PacerContinuationValidation", TextWrapping = TextWrapping.Wrap };
    private readonly ComboBox templateChoice = new() { HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly Button applyTemplateBtn = new() { Content = "套用模板" };
    private readonly TextBlock templateSummary = Note("");
    private readonly List<(string Label, string Summary, string ConfigJson)> templateEntries = new();

    private readonly ConditionSectionEditor juniorSection;
    private readonly ConditionSectionEditor preExpeditionSection;
    private readonly ConditionSectionEditor inheritance2Conditions;

    private readonly ComboBox inheritanceMode = Choice("筛选", "仅记录，不筛选");
    private readonly TextBox skills = new()
    {
        AcceptsReturn = true,
        MinHeight = 72,
        TextWrapping = TextWrapping.Wrap,
        Watermark = "目标技能：一行一项，可填国服名称或技能ID",
    };
    private readonly TextBox skillMinimum = Input("1", "技能最低命中数");
    private readonly CheckBox distanceEnabled = new() { Content = "启用第2年首次继承距离适性筛选（如中距离 S，与技能路线满足任一条即通过）" };
    private readonly ComboBox distance = Choice("短距离", "英里", "中距离", "长距离");
    private readonly ComboBox rank = Choice("G", "F", "E", "D", "C", "B", "A", "S");
    private readonly ComboBox inheritanceFailure = Choice("暂停保留并通知", "结束本局后回刷切");

    private readonly ComboBox classicArcMode = Choice("筛选", "仅记录，不筛选");
    private readonly TextBox classicArcMaxRank = Input("1", "名次上限（1=必须夺冠，1～20）");
    private readonly ComboBox classicArcFailure = Choice("暂停保留并通知", "结束本局后回刷切");

    private readonly ComboBox inh2Mode = Choice("筛选", "仅记录，不筛选");
    private readonly TextBox inh2Skills = new()
    {
        AcceptsReturn = true,
        MinHeight = 64,
        TextWrapping = TextWrapping.Wrap,
        Watermark = "可选：二继承目标技能（一行一项）；留空则仅按上方条件组合判断",
    };
    private readonly TextBox inh2SkillMinimum = Input("1", "技能最低命中数");
    private readonly CheckBox inh2DistanceEnabled = new() { Content = "启用第3年二次继承距离适性筛选（如中距离 S）" };
    private readonly ComboBox inh2Distance = Choice("短距离", "英里", "中距离", "长距离");
    private readonly ComboBox inh2Rank = Choice("G", "F", "E", "D", "C", "B", "A", "S");
    private readonly ComboBox inh2Failure = Choice("暂停保留并通知", "结束本局后回刷切");

    private readonly StackPanel customDatesPanel = new() { Spacing = 8 };
    private readonly List<CustomDateSection> customDateSections = new();
    private readonly ComboBox customYear = Choice("初级（第1年）", "经典（第2年）", "高级（第3年）");
    private readonly ComboBox customMonth = new() { ItemsSource = Enumerable.Range(1, 12).Select(m => $"{m}月").ToArray(), SelectedIndex = 11, MinWidth = 76 };
    private readonly ComboBox customHalf = Choice("上半月", "下半月");

    private readonly CheckBox notify = new() { Content = "使用已有通知设置提醒号主", IsChecked = true };

    public UmaContinuationOptions()
    {
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this, BackgroundProperty, PacerPolishTheme.Bg);
        Spacing = 12;
        foreach (var check in new[] { enabled, distanceEnabled, inh2DistanceEnabled, notify })
        {
            check.FontSize = PacerPolishTheme.BodySize;
            PacerPolishTheme.Bind(check, CheckBox.ForegroundProperty, PacerPolishTheme.Text);
        }
        foreach (var input in new TemplatedControl[] { templateChoice, skills, inh2Skills, customMonth })
            PolishInput(input);
        validation.FontSize = PacerPolishTheme.HintSize;
        PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
        enabled.IsCheckedChanged += (_, _) => EnabledChanged?.Invoke();
        Children.Add(PacerPolishTheme.Card(new StackPanel { Spacing = 8, Children = {
            enabled, validation,
            Note("门槛由你定义；支持首年12月下、第2年经典4月首次继承、经典6月远征前、经典10月上首次凯旋门、第3年高级4月二次继承及任意自定义年月节点。普通育成模式下仅暂停保留并通知。")
        }}));
        Children.Add(BuildTemplateBar());

        juniorSection = new ConditionSectionEditor("条件", defaultFilterIndex: 1, showModeAndFail: true, sectionLabel: "首年");
        Children.Add(Section("第一节点 · 初级12月下", juniorSection));

        Children.Add(Section("第二节点 · 第2年 经典4月（首次继承 · 距离适性/技能）",
            SettingRow("节点模式", inheritanceMode),
            skills,
            SettingRow("技能最低命中数", skillMinimum),
            Note("已学和已可学习都算，不购买；满足技能数量或指定距离等级任一条即继续。"),
            distanceEnabled, SettingRow("目标距离", distance), SettingRow("要求等级", rank),
            Note("若希望保留两次继承机会到第3年终审，此处可保持「仅记录，不筛选」，改在下方「第五节点 · 第3年 高级4月」勾选距离适性。"),
            SettingRow("明确未通过时", inheritanceFailure)));

        preExpeditionSection = new ConditionSectionEditor("条件", defaultFilterIndex: 1, showModeAndFail: true, sectionLabel: "首次远征前");
        Children.Add(Section("第三节点 · 经典6月下（首次远征前）", preExpeditionSection));

        Children.Add(Section("第四节点 · 第2年 经典10月上（首次凯旋门后）",
            SettingRow("节点模式", classicArcMode),
            SettingRow("要求名次上限（1 = 必须夺冠，可填 1～20）", classicArcMaxRank),
            Note("经典10月上首次凯旋门（含闹钟重赛）完赛后按最终名次判定：填 1 表示未夺冠即触发未通过动作，填 3 表示前 3 名通过；若名次未能清晰识别将自动暂停保留，不会误杀。"),
            SettingRow("明确未通过时", classicArcFailure)));

        inheritance2Conditions = new ConditionSectionEditor("二继承条件", defaultFilterIndex: 1, showModeAndFail: false, sectionLabel: "第二次继承后");
        Children.Add(Section("第五节点 · 第3年 高级4月（二次继承 · 距离适性/五维/技能）",
            SettingRow("节点模式", inh2Mode),
            inheritance2Conditions,
            inh2Skills,
            SettingRow("二继承技能最低命中数", inh2SkillMinimum),
            inh2DistanceEnabled, SettingRow("二继承目标距离", inh2Distance), SettingRow("要求等级", inh2Rank),
            Note("第3年两次继承均已完成，推荐在此配置「中距离 S + 未通过重开」；若同时配置了五维条件与距离适性，需全部达标才通过。"),
            SettingRow("明确未通过时", inh2Failure)));

        Children.Add(Section("自定义日期筛选节点（支持经典12月下 / 高级6月下等任意时间）", BuildCustomDatesContent()));
        Children.Add(PacerPolishTheme.Card(new StackPanel { Spacing = 8, Children = {
            notify,
            Note("胡度值门槛以 0.0 为理论期望中心（约半数正常局 < 0），检查点按全阶段累计胡度判定且中途接管/样本不足时自动跳过；仅建议用于「刷切保底 (cut_preserve)」早期筛胚，成品马循环（ace_career_cycle）优先使用五维总和（stat_sum_min）硬结果筛选。未知状态不会误杀，自动重开仅在支持自动重开的循环模式下可用。")
        }}));

        distance.SelectedIndex = 2;
        rank.SelectedIndex = 7;
        inh2Distance.SelectedIndex = 2;
        inh2Rank.SelectedIndex = 7;
        classicArcMode.SelectedIndex = 1;
        inheritanceMode.SelectedIndex = 1;
        inh2Mode.SelectedIndex = 1;
        customYear.SelectedIndex = 1;
        customHalf.SelectedIndex = 1;

        RefreshTemplateChoices();
    }

    private Control BuildTemplateBar()
    {
        var panel = new StackPanel { Spacing = 8 };
        PacerPolishTheme.Primary(applyTemplateBtn);
        var row = new Grid
        {
            ColumnDefinitions = new ColumnDefinitions("*,Auto"),
            ColumnSpacing = 8,
        };
        Grid.SetColumn(templateChoice, 0);
        Grid.SetColumn(applyTemplateBtn, 1);
        row.Children.Add(templateChoice);
        row.Children.Add(applyTemplateBtn);

        templateChoice.SelectionChanged += (_, _) =>
        {
            var idx = templateChoice.SelectedIndex;
            templateSummary.Text = idx >= 0 && idx < templateEntries.Count ? templateEntries[idx].Summary : "";
        };
        applyTemplateBtn.Click += (_, _) => ApplySelectedTemplate();

        var heading = PacerPolishTheme.TextBlock("筛选 / 杀马预设模板（可一键导入后继续微调）", PacerPolishTheme.SectionSize);
        heading.FontWeight = FontWeight.SemiBold;
        panel.Children.Add(heading);
        panel.Children.Add(row);
        panel.Children.Add(templateSummary);
        return PacerPolishTheme.Card(panel);
    }

    public void RefreshTemplateChoices()
    {
        templateEntries.Clear();
        foreach (var preset in StrategyPackCatalog.ScreeningPresets)
            templateEntries.Add((preset.Name, preset.Summary, preset.ConfigJson));
        templateEntries.Add((
            "免费测试样本 · 首年+远征仅记录监控（暂停版）",
            "开放给所有用户的温和观察样本：自动记录首年与远征前五维和胡度值，未达标仅暂停不重开。",
            """
            {
              "schema_version": "larc_continuation.v1",
              "enabled": true,
              "notify": true,
              "junior": { "mode": "observe", "combine": "all", "min_pass": 1, "conditions": [ { "kind": "stat_sum_min", "minimum": 1600 } ], "on_fail": "pause" },
              "pre_expedition": { "mode": "observe", "combine": "all", "min_pass": 1, "conditions": [ { "kind": "realtime_luck_min", "minimum": -4 }, { "kind": "stat_sum_min", "minimum": 2400 } ], "on_fail": "pause" },
              "inheritance": { "mode": "observe", "skills": [], "min_skills": 1, "distances": {}, "on_fail": "pause" },
              "classic_arc": { "mode": "observe", "max_rank": 1, "on_fail": "pause" },
              "inheritance2": { "mode": "observe", "combine": "all", "min_pass": 1, "conditions": [], "skills": [], "min_skills": 1, "distances": {}, "on_fail": "pause" },
              "custom_dates": []
            }
            """));
        templateChoice.ItemsSource = templateEntries.Select(e => e.Label).ToArray();
        if (templateEntries.Count > 0)
            templateChoice.SelectedIndex = 0;
    }

    private void ApplySelectedTemplate()
    {
        var idx = templateChoice.SelectedIndex;
        if (idx < 0 || idx >= templateEntries.Count)
            return;
        try
        {
            var raw = JObject.Parse(templateEntries[idx].ConfigJson);
            var tf = raw["training_failure_restart"] as JObject;
            var clean = (JObject)raw.DeepClone();
            clean.Remove("training_failure_restart");
            Load(clean);
            SetMode(_allowRestart, _aceCycle);
            TemplateApplied?.Invoke(tf != null ? (JObject)tf.DeepClone() : null);
            EnabledChanged?.Invoke();
        }
        catch (Exception ex)
        {
            validation.Text = "套用筛选模板失败：" + ex.Message;
        }
    }

    private Control BuildCustomDatesContent()
    {
        var wrap = new StackPanel { Spacing = 8 };
        var quickRow = new WrapPanel { Orientation = Orientation.Horizontal };
        var btnClassicDec = new Button { Content = "+ 经典12月下" };
        PacerPolishTheme.Secondary(btnClassicDec);
        btnClassicDec.Click += (_, _) => AddCustomDate(2, 12, "second", "经典12月下");
        var btnSeniorJun = new Button { Content = "+ 高级6月下" };
        PacerPolishTheme.Secondary(btnSeniorJun);
        btnSeniorJun.Click += (_, _) => AddCustomDate(3, 6, "second", "高级6月下");
        btnClassicDec.Margin = btnSeniorJun.Margin = new Thickness(0, 0, 8, 4);
        quickRow.Children.Add(btnClassicDec);
        quickRow.Children.Add(btnSeniorJun);

        var addRow = new WrapPanel { Orientation = Orientation.Horizontal };
        var addBtn = new Button { Content = "+ 添加日期节点" };
        PacerPolishTheme.Secondary(addBtn);
        addBtn.Click += (_, _) =>
        {
            var y = customYear.SelectedIndex + 1;
            var m = customMonth.SelectedIndex + 1;
            var h = customHalf.SelectedIndex == 0 ? "first" : "second";
            var yName = y == 1 ? "初级" : y == 2 ? "经典" : "高级";
            AddCustomDate(y, m, h, $"{yName}{m}月{(h == "second" ? "下" : "上")}");
        };
        foreach (var control in new Control[] { customYear, customMonth, customHalf, addBtn })
        {
            control.Margin = new Thickness(0, 0, 8, 4);
            addRow.Children.Add(control);
        }

        wrap.Children.Add(quickRow);
        wrap.Children.Add(addRow);
        wrap.Children.Add(customDatesPanel);
        return wrap;
    }

    private void AddCustomDate(int year, int month, string half, string label, JObject? payload = null)
    {
        var id = (string?)payload?["id"];
        if (string.IsNullOrWhiteSpace(id))
            id = $"date_{year}_{month}_{half}";
        if (customDateSections.Any(s => string.Equals(s.NodeId, id, StringComparison.Ordinal)))
        {
            validation.Text = $"自定义日期节点「{label}」已存在，无需重复添加。";
            return;
        }
        validation.Text = "";
        var item = payload != null
            ? (JObject)payload.DeepClone()
            : new JObject
            {
                ["id"] = id,
                ["label"] = label,
                ["year"] = year,
                ["month"] = month,
                ["half"] = half,
                ["mode"] = "filter",
                ["combine"] = "all",
                ["min_pass"] = 1,
                ["conditions"] = new JArray(),
                ["on_fail"] = _allowRestart ? "restart" : "pause",
            };
        var section = new CustomDateSection(item);
        section.SetMode(_allowRestart, _aceCycle);
        section.Removed += () =>
        {
            customDateSections.Remove(section);
            customDatesPanel.Children.Remove(section);
        };
        customDateSections.Add(section);
        customDatesPanel.Children.Add(section);
    }

    private static void PolishInput(TemplatedControl input)
    {
        input.FontSize = PacerPolishTheme.BodySize;
        input.MinHeight = Math.Max(input.MinHeight, 34);
        PacerPolishTheme.Bind(input, TemplatedControl.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(input, TemplatedControl.ForegroundProperty, PacerPolishTheme.Text);
        PacerPolishTheme.Bind(input, TemplatedControl.BorderBrushProperty, PacerPolishTheme.Line);
    }

    private static TextBox Input(string text, string hint)
    {
        var box = new TextBox { Text = text, Watermark = hint, MinWidth = 110 };
        PolishInput(box);
        return box;
    }

    private static ComboBox Choice(params string[] values)
    {
        var box = new ComboBox { ItemsSource = values, SelectedIndex = 0, HorizontalAlignment = HorizontalAlignment.Stretch };
        PolishInput(box);
        return box;
    }

    private static TextBlock Note(string text) => PacerPolishTheme.TextBlock(text, PacerPolishTheme.HintSize, PacerPolishTheme.Sub);

    private static Control SettingRow(string label, Control field)
    {
        var title = PacerPolishTheme.TextBlock(label);
        title.FontWeight = FontWeight.SemiBold;
        field.HorizontalAlignment = HorizontalAlignment.Stretch;
        var row = new Grid { ColumnDefinitions = new("*,*"), ColumnSpacing = 12 };
        row.Children.Add(title);
        Grid.SetColumn(field, 1);
        row.Children.Add(field);
        return row;
    }
    private static Expander Section(string label, params Control[] children)
    {
        var panel = new StackPanel { Spacing = 8 };
        foreach (var child in children)
            panel.Children.Add(child);
        var section = new Expander { Header = label, IsExpanded = false, Content = PacerPolishTheme.Card(panel, 12),
            FontSize = PacerPolishTheme.BodySize, HorizontalContentAlignment = HorizontalAlignment.Stretch };
        PacerPolishTheme.Bind(section, Expander.ForegroundProperty, PacerPolishTheme.Text);
        PacerPolishTheme.Bind(section, Expander.BackgroundProperty, PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(section, Expander.BorderBrushProperty, PacerPolishTheme.Line);
        return section;
    }
}
