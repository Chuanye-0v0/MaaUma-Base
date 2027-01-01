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

    private readonly CheckBox enabled = new() { Name = "PacerContinuationEnabled", Content = "启用检查点" };
    private readonly TextBlock explanation = Note("");
    private readonly StackPanel settings = new() { Name = "PacerContinuationSettings", Spacing = 8, IsVisible = false };
    private readonly List<(string Key, string Title, Expander Section, int Period)> checkpoints = new();
    private readonly List<(ComboBox Mode, Control Row)> failureRows = new();
    private readonly Control templateSection;
    private readonly Control firstDistanceFields;
    private readonly Control secondDistanceFields;
    private readonly TextBlock recordHint = Note("默认记录初级 12 月下和首次继承；可在下方选择日期设置条件。");
    private bool loading;
    private readonly TextBlock validation = new() { Name = "PacerContinuationValidation", TextWrapping = TextWrapping.Wrap };
    private readonly ComboBox templateChoice = new() { HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly Button applyTemplateBtn = new() { Content = "套用模板" };
    private readonly TextBlock templateSummary = Note("");
    private readonly List<(string Label, string Summary, string ConfigJson)> templateEntries = new();

    private readonly ConditionSectionEditor juniorSection;
    private readonly ConditionSectionEditor preExpeditionSection;
    private readonly ConditionSectionEditor inheritance2Conditions;

    private readonly ComboBox inheritanceMode = Choice("检查条件", "仅记录");
    private readonly TextBox skills = new()
    {
        AcceptsReturn = true,
        MinHeight = 72,
        TextWrapping = TextWrapping.Wrap,
        Watermark = "可选，每行一个技能名称或 ID",
    };
    private readonly TextBox skillMinimum = Input("1", "技能最低命中数");
    private readonly CheckBox distanceEnabled = new() { Content = "检查距离适性" };
    private readonly ComboBox distance = Choice("短距离", "英里", "中距离", "长距离");
    private readonly ComboBox rank = Choice("G", "F", "E", "D", "C", "B", "A", "S");
    private readonly ComboBox inheritanceFailure = Choice(PauseLabel, "已停用（仅保留暂停）");

    private readonly ComboBox classicArcMode = Choice("检查条件", "不检查");
    private readonly TextBox classicArcMaxRank = Input("1", "1 至 20，填 1 需夺冠");
    private readonly ComboBox classicArcFailure = Choice(PauseLabel, "已停用（仅保留暂停）");

    private readonly ComboBox inh2Mode = Choice("检查条件", "仅记录");
    private readonly TextBox inh2Skills = new()
    {
        AcceptsReturn = true,
        MinHeight = 64,
        TextWrapping = TextWrapping.Wrap,
        Watermark = "可选，每行一个技能名称或 ID",
    };
    private readonly TextBox inh2SkillMinimum = Input("1", "技能最低命中数");
    private readonly CheckBox inh2DistanceEnabled = new() { Content = "检查距离适性" };
    private readonly ComboBox inh2Distance = Choice("短距离", "英里", "中距离", "长距离");
    private readonly ComboBox inh2Rank = Choice("G", "F", "E", "D", "C", "B", "A", "S");
    private readonly ComboBox inh2Failure = Choice(PauseLabel, "已停用（仅保留暂停）");

    private readonly StackPanel timeline = new() { Name = "PacerContinuationTimeline", Spacing = 8 };
    private readonly WrapPanel dates = new() { Orientation = Orientation.Horizontal, IsVisible = false };
    private readonly List<CustomDateSection> customDateSections = new();
    private readonly ComboBox customYear = Choice("初级（第1年）", "经典（第2年）", "资深（第3年）");
    private readonly ComboBox customMonth = new() { ItemsSource = Enumerable.Range(1, 12).Select(m => $"{m}月").ToArray(), SelectedIndex = 11, MinWidth = 76 };
    private readonly ComboBox customHalf = Choice("上半月", "下半月");

    private readonly CheckBox notify = new() { Name = "PacerContinuationNotify", Content = "检查点暂停时发送通知", IsChecked = true };

    private readonly bool uaf;
    public UmaContinuationOptions():this(false){}
    internal UmaContinuationOptions(bool uaf)
    {
        this.uaf=uaf;
        PacerPolishTheme.Install(this);
        if(uaf)notify.Content="检查点暂停时提醒我";
        PacerPolishTheme.Bind(this, BackgroundProperty, PacerPolishTheme.Bg);
        Spacing = 8;
        foreach (var check in new[] { enabled, distanceEnabled, inh2DistanceEnabled, notify })
        {
            check.FontSize = PacerPolishTheme.BodySize;
            PacerPolishTheme.Bind(check, CheckBox.ForegroundProperty, PacerPolishTheme.Text);
        }
        foreach (var input in new TemplatedControl[] { templateChoice, skills, inh2Skills, customMonth })
            PolishInput(input);
        validation.FontSize = PacerPolishTheme.HintSize;
        PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
        enabled.Margin = new Thickness(0, 0, 20, 0);
        Children.Add(new WrapPanel { Children = { enabled, notify } });
        Children.Add(settings);
        explanation.Name = "PacerContinuationExplanation";
        explanation.TextWrapping = TextWrapping.Wrap;
        settings.Children.Add(explanation);

        validation.IsVisible = false;
        validation.PropertyChanged += (_, e) => {
            if (e.Property == TextBlock.TextProperty) validation.IsVisible = !string.IsNullOrEmpty(validation.Text);
        };
        settings.Children.Add(validation);
        settings.Children.Add(recordHint);

        juniorSection = new ConditionSectionEditor("条件", 1, true, "初级 12 月下", uaf);
        preExpeditionSection = new ConditionSectionEditor("条件", 1, true, uaf?"首次合宿前":"首次远征前", uaf);
        inheritance2Conditions = new ConditionSectionEditor("条件", 1, false, "第二次继承后", uaf);
        firstDistanceFields = DistanceFields(distance, rank);
        secondDistanceFields = DistanceFields(inh2Distance, inh2Rank);

        AddCheckpoint("junior", "初级 12 月下", Period(1, 12, "second"), juniorSection);
        AddCheckpoint("inheritance", "经典 4 月 · 首次继承", Period(2, 4, "first"),
            SettingRow("检查方式", inheritanceMode),
            skills, SettingRow("技能最低命中数", skillMinimum),
            distanceEnabled, firstDistanceFields,
            Note("技能已学或可学即算命中。技能和适性满足其一即可通过。"),
            FailureRow(inheritanceMode, inheritanceFailure));
        AddCheckpoint("pre_expedition", uaf?"经典 6 月下 · 首次合宿前":"经典 6 月下 · 远征前", Period(2, 6, "second"), preExpeditionSection);
        if(!uaf)AddCheckpoint("classic_arc", "经典 10 月 · 首次凯旋门后", Period(2, 10, "second"),
            SettingRow("检查方式", classicArcMode),
            SettingRow("最终名次不低于", classicArcMaxRank),
            Note("填 1 要求夺冠，填 3 要求进入前三。以重赛后的最终名次为准。"),
            FailureRow(classicArcMode, classicArcFailure));
        AddCheckpoint("inheritance2", "资深 4 月 · 二次继承", Period(3, 4, "first"),
            SettingRow("检查方式", inh2Mode),
            inheritance2Conditions, inh2Skills, SettingRow("技能最低命中数", inh2SkillMinimum),
            inh2DistanceEnabled, secondDistanceFields,
            Note("已设置的训练条件和继承要求须同时满足。"),
            FailureRow(inh2Mode, inh2Failure));

        settings.Children.Add(timeline);
        settings.Children.Add(BuildCheckpointPicker());
        templateSection = Section("筛选模板", BuildTemplateBar());
        templateSection.Name = "PacerContinuationTemplates";
        if(!uaf)settings.Children.Add(templateSection);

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
        enabled.IsCheckedChanged += (_, _) => {
            RefreshCheckpoints();
            EnabledChanged?.Invoke();
        };
        foreach (var part in new[] { juniorSection, preExpeditionSection, inheritance2Conditions })
            part.Changed += RefreshCheckpoints;
        foreach (var choice in new[] { inheritanceMode, classicArcMode, inh2Mode, inheritanceFailure,
                                       classicArcFailure, inh2Failure, distance, rank, inh2Distance, inh2Rank })
            choice.SelectionChanged += (_, _) => RefreshCheckpoints();
        foreach (var box in new[] { skills, inh2Skills, classicArcMaxRank, skillMinimum, inh2SkillMinimum })
            box.TextChanged += (_, _) => RefreshCheckpoints();
        foreach (var check in new[] { distanceEnabled, inh2DistanceEnabled })
            check.IsCheckedChanged += (_, _) => RefreshCheckpoints();
        SetMode(true);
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

        panel.Children.Add(row);
        panel.Children.Add(templateSummary);
        return panel;
    }

    public void RefreshTemplateChoices()
    {
        templateEntries.Clear();
        if(uaf)return;
        foreach (var preset in StrategyPackCatalog.ScreeningPresets)
            templateEntries.Add((preset.Name, preset.Summary, preset.ConfigJson));
        templateEntries.Add((
            "初级 12 月下与远征前 · 仅记录",
            "记录初级 12 月下和远征前的五维总和及远征前胡度，不中断育成。",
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
        if (!_allowRestart || !EnabledForRun) return;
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
            validation.Text = "未能套用模板。" + ex.Message;
        }
    }

    private Control BuildCheckpointPicker()
    {
        var choice = Choice(checkpoints.Select(c => c.Title).ToArray());
        choice.Name = "PacerContinuationDateChoice";
        var edit = new Button { Name = "PacerContinuationEdit", Content = "设置检查点" };
        var custom = new Button { Name = "PacerContinuationCustom", Content = "自定义日期" };
        var add = new Button { Name = "PacerContinuationAddDate", Content = "添加检查点" };
        foreach (var button in new[] { edit, custom, add }) PacerPolishTheme.Secondary(button);
        var row = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var control in new Control[] { choice, edit, custom }) {
            control.Margin = new Thickness(0, 0, 8, 4);
            row.Children.Add(control);
        }
        foreach (var control in new Control[] { customYear, customMonth, customHalf, add }) {
            control.Margin = new Thickness(0, 0, 8, 4);
            dates.Children.Add(control);
        }
        edit.Click += (_, _) => {
            var index = choice.SelectedIndex;
            if (index < 0 || index >= checkpoints.Count) return;
            var section = checkpoints[index].Section;
            section.IsVisible = section.IsExpanded = true;
            section.BringIntoView();
        };
        custom.Click += (_, _) => dates.IsVisible = !dates.IsVisible;
        add.Click += (_, _) => {
            var y = customYear.SelectedIndex + 1;
            var m = customMonth.SelectedIndex + 1;
            var h = customHalf.SelectedIndex == 0 ? "first" : "second";
            var yName = y == 1 ? "初级" : y == 2 ? "经典" : "资深";
            AddCustomDate(y, m, h, $"{yName} {m} 月{(h == "second" ? "下" : "上")}");
        };
        return new StackPanel { Spacing = 4, Children = { row, dates } };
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
        var section = new CustomDateSection(item,uaf);
        section.SetMode(_allowRestart, _aceCycle);
        section.Removed += () =>
        {
            customDateSections.Remove(section);
            timeline.Children.Remove(section);
            RefreshCheckpoints();
        };
        section.Changed += RefreshCheckpoints;
        // The timeline is chronological. Keep the original list order for round-trip serialization.
        var index = checkpoints.Count(c => c.Period <= section.SortOrder)
            + customDateSections.Count(c => c.SortOrder <= section.SortOrder);
        customDateSections.Add(section);
        timeline.Children.Insert(index, section);
        section.IsExpanded = payload == null;
        if (payload == null) dates.IsVisible = false;
        RefreshCheckpoints();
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
        var section = new Expander { Header = label, Content = PacerPolishTheme.Card(panel, 12) };
        StyleSection(section);
        return section;
    }

    private static void StyleSection(Expander section)
    {
        section.FontSize = PacerPolishTheme.BodySize;
        section.HorizontalAlignment = HorizontalAlignment.Stretch;
        section.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        PacerPolishTheme.Bind(section, Expander.ForegroundProperty, PacerPolishTheme.Text);
        PacerPolishTheme.Bind(section, Expander.BackgroundProperty, PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(section, Expander.BorderBrushProperty, PacerPolishTheme.Line);
    }
}
