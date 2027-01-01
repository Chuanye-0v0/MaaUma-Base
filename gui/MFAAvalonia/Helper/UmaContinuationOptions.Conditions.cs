using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaContinuationOptions
{
    private sealed class CustomDateSection : Expander
    {
        protected override Type StyleKeyOverride => typeof(Expander);
        public string NodeId { get; }
        public int SortOrder => Period(year, month, half);
        private readonly int year;
        private readonly int month;
        private readonly string half;
        private readonly string label;
        private readonly ConditionSectionEditor editor;
        public event Action? Removed;
        public event Action? Changed;

        public CustomDateSection(JObject value,bool uaf=false)
        {
            NodeId = (string?)value["id"] ?? "date_2_12_second";
            year = ParseIntToken(value["year"], 2, 1, 3);
            month = ParseIntToken(value["month"], 12, 1, 12);
            half = (string?)value["half"] == "first" ? "first" : "second";
            label = (string?)value["label"] ?? $"{(year == 1 ? "初级" : year == 2 ? "经典" : "资深")}{month}月{(half == "second" ? "下" : "上")}";

            StyleSection(this);

            editor = new ConditionSectionEditor("日期条件", defaultFilterIndex: 0, showModeAndFail: true, sectionLabel: label, uaf:uaf);
            editor.Load(value, defaultObserve: false);

            var removeBtn = new Button { Content = "删除此日期" };
            PacerPolishTheme.Secondary(removeBtn);
            removeBtn.Click += (_, _) => Removed?.Invoke();
            editor.Changed += () => Changed?.Invoke();
            Content = PacerPolishTheme.Card(new StackPanel { Spacing = 8, Children = { editor, removeBtn } }, 12);
        }

        public void UpdateHeader(JObject value)
        {
            var date = $"{(year == 1 ? "初级" : year == 2 ? "经典" : "资深")} {month} 月{(half == "first" ? "上" : "下")}";
            var title = label.Replace(" ", "") == date.Replace(" ", "") ? date : $"{date} · {label}";
            SetCheckpointHeader(this, title, value);
        }

        public void SetMode(bool allowRestart, bool aceCycle) =>
            editor.SetMode(allowRestart, aceCycle ? "已停用（仅保留暂停）" : "已停用（仅保留暂停）");

        public JObject Read(bool validate)
        {
            var obj = editor.Read(validate, includeModeAndFail: true);
            obj["id"] = NodeId;
            obj["label"] = label;
            obj["year"] = year;
            obj["month"] = month;
            obj["half"] = half;
            return obj;
        }
    }

    private sealed class ConditionSectionEditor : StackPanel
    {
        private readonly bool showModeAndFail, uaf;
        private readonly string sectionLabel;
        private readonly ComboBox mode = Choice("检查条件", "仅记录");
        private readonly ComboBox combine = Choice("已选条件全部达标", "至少 N 项达标");
        private readonly TextBox minimum = Input("1", "最低达标项数");
        private readonly StackPanel conditionPanel = new() { Spacing = 8 };
        private readonly List<ConditionRow> rows = new();
        private readonly ComboBox onFail = Choice(PauseLabel, "已停用（仅保留暂停）");
        private bool allowRestartFlag = true;
        private readonly Control combineRow, minimumRow;
        private readonly Control? failureRow;
        public event Action? Changed;

        public ConditionSectionEditor(string addTargetName, int defaultFilterIndex, bool showModeAndFail, string sectionLabel = "节点", bool uaf=false)
        {
            this.uaf=uaf;this.showModeAndFail = showModeAndFail;
            this.sectionLabel = sectionLabel;
            Spacing = 8;
            if (showModeAndFail)
                Children.Add(SettingRow("检查方式", mode));
            Children.Add(combineRow = SettingRow("条件组合", combine));
            Children.Add(minimumRow = SettingRow("最低达标项数", minimum));
            Children.Add(conditionPanel);
            var addBtn = new Button { Content = $"添加{addTargetName}" };
            PacerPolishTheme.Secondary(addBtn);
            addBtn.Click += (_, _) => AddRow(new JObject { ["kind"] = "stat_sum_min" });
            Children.Add(addBtn);
            if (showModeAndFail)
                Children.Add(failureRow = SettingRow("未达标时", onFail));
            mode.SelectedIndex = defaultFilterIndex;
            mode.SelectionChanged += (_, _) => UpdateRows();
            combine.SelectionChanged += (_, _) => UpdateRows();
            onFail.SelectionChanged += (_, _) => Changed?.Invoke();
            UpdateRows();
        }

        private void UpdateRows()
        {
            combineRow.IsVisible = rows.Count > 1 || combine.SelectedIndex == 1;
            minimumRow.IsVisible = combine.SelectedIndex == 1;
            if (failureRow != null) failureRow.IsVisible = allowRestartFlag && mode.SelectedIndex == 0;
            Changed?.Invoke();
        }

        private void AddRow(JObject value)
        {
            var row = new ConditionRow(value,uaf);
            rows.Add(row);
            row.Changed += () => Changed?.Invoke();
            var card = PacerPolishTheme.Card(row, 12);
            conditionPanel.Children.Add(card);
            row.Remove.Click += (_, _) =>
            {
                rows.Remove(row);
                conditionPanel.Children.Remove(card);
                UpdateRows();
            };
            UpdateRows();
        }

        public void Load(JObject? section, bool defaultObserve)
        {
            section ??= new JObject();
            mode.SelectedIndex = (string?)section["mode"] switch
            {
                "filter" => 0,
                "observe" => 1,
                _ => defaultObserve ? 1 : 0,
            };
            combine.SelectedIndex = (string?)section["combine"] == "at_least" ? 1 : 0;
            minimum.Text = section["min_pass"]?.ToString() ?? "1";
            onFail.SelectedIndex = (string?)section["on_fail"] == "restart" ? 1 : 0;
            rows.Clear();
            conditionPanel.Children.Clear();
            foreach (var row in section["conditions"]?.OfType<JObject>() ?? Enumerable.Empty<JObject>())
                AddRow(row);
            UpdateRows();
        }

        public void SetMode(bool allowRestart, string restartLabel)
        {
            allowRestartFlag = allowRestart;
            if (!showModeAndFail) return;
            ApplyCheckChoices(mode, allowRestart);
            ApplyFailureChoices(onFail, allowRestart, restartLabel);
            UpdateRows();
        }

        public JObject Read(bool validate, bool includeModeAndFail)
        {
            var obj = new JObject
            {
                ["combine"] = combine.SelectedIndex == 0 ? "all" : "at_least",
                ["min_pass"] = Value(minimum, validate, 1, $"{sectionLabel}·最低达标项数", 1, 100),
                ["conditions"] = new JArray(rows.Select(row => row.Read(validate, sectionLabel))),
            };
            if (includeModeAndFail)
            {
                obj["mode"] = mode.SelectedIndex == 0 ? "filter" : "observe";
                obj["on_fail"] = allowRestartFlag && onFail.SelectedIndex == 1 ? "restart" : "pause";
            }
            return obj;
        }
    }

    private sealed class ConditionRow : StackPanel
    {
        private readonly string[] Keys =
        {
            "stat_sum_min", "realtime_luck_min", "stat_min", "adaptation_points_min", "supporter_points_min",
            "bond_ready_min", "bond_card_min", "friend_outing_unlocked", "chain_stage_min", "chain_complete",
            "cut_event_completed", "cut_present",
        };
        private readonly ComboBox kind = Choice(
            "五维总和最低值", "胡度下限", "指定属性最低值", "适应性Pt最低值", "协助者积分最低值",
            "羁绊达线最低张数", "指定卡羁绊最低值", "友人外出已解锁", "指定卡事件段数", "指定卡事件已完走",
            "大小切事件已走完", "已确认才能出众");
        private readonly ComboBox stat = Choice("速度", "耐力", "力量", "毅力", "智力");
        private readonly TextBox minimum = Input("", "填写最低值");
        private readonly TextBox card = Input("", "支援卡ID（指定卡条件必填）");
        private readonly TextBox bond = Input("80", "羁绊线");
        private readonly TextBox chain = Input("", "事件链ID（同卡有多个链时填写）");
        private readonly ComboBox cut = Choice("大切", "小切");
        public Button Remove { get; } = new() { Content = "移除条件" };
        public event Action? Changed;

        public ConditionRow(JObject value,bool uaf)
        {
            if(uaf){
                var names=kind.ItemsSource!.Cast<string>().ToArray();
                var supported=new[]{"stat_sum_min","stat_min","bond_ready_min","bond_card_min","friend_outing_unlocked"};
                var keep=Enumerable.Range(0,Keys.Length).Where(i=>supported.Contains(Keys[i])||Keys[i]==(string?)value["kind"]).ToArray();
                kind.ItemsSource=keep.Select(i=>names[i]).ToArray();
                Keys=keep.Select(i=>Keys[i]).ToArray();
            }
            Spacing = 8;
            PacerPolishTheme.Secondary(Remove);
            Children.Add(kind);
            Children.Add(stat);
            Children.Add(minimum);
            Children.Add(card);
            Children.Add(bond);
            Children.Add(chain);
            Children.Add(cut);
            Children.Add(Remove);
            kind.SelectedIndex = Math.Max(0, Array.IndexOf(Keys, (string?)value["kind"]));
            stat.SelectedIndex = Math.Max(0, Array.IndexOf(new[] { "speed", "stamina", "power", "guts", "wisdom" }, (string?)value["stat"]));
            minimum.Text = value["minimum"]?.ToString() ?? "";
            card.Text = (string?)value["card_id"] ?? "";
            bond.Text = value["bond_threshold"]?.ToString() ?? "80";
            chain.Text = (string?)value["chain_id"] ?? "";
            cut.SelectedIndex = (string?)value["event_kind"] == "small" ? 1 : 0;
            kind.SelectionChanged += (_, _) => { Render(); Changed?.Invoke(); };
            stat.SelectionChanged += (_, _) => Changed?.Invoke();
            minimum.TextChanged += (_, _) => Changed?.Invoke();
            Render();
        }

        private void Render()
        {
            if (kind.SelectedIndex < 0 || kind.SelectedIndex >= Keys.Length) return;
            var key = Keys[kind.SelectedIndex];
            minimum.Watermark = key switch {
                "realtime_luck_min" => "−30 到 30，0 为理论期望",
                "bond_ready_min" => "最低张数，1 到 6",
                "chain_stage_min" => "最低段数，1 到 20",
                _ => "填写最低值"
            };
            stat.IsVisible = key == "stat_min";
            minimum.IsVisible = !new[] { "friend_outing_unlocked", "chain_complete", "cut_event_completed", "cut_present" }.Contains(key);
            card.IsVisible = key is "bond_card_min" or "chain_stage_min" or "chain_complete";
            bond.IsVisible = key == "bond_ready_min";
            chain.IsVisible = key is "chain_stage_min" or "chain_complete";
            cut.IsVisible = key == "cut_event_completed";
        }

        public JObject Read(bool validate, string sectionLabel = "节点", bool uaf=false)
        {
            var key = Keys[Math.Max(0, kind.SelectedIndex)];
            var value = new JObject { ["kind"] = key };
            if (minimum.IsVisible)
            {
                var minText = (minimum.Text ?? "").Trim();
                if (validate && string.IsNullOrWhiteSpace(minText))
                {
                    PacerPolishTheme.Bind(minimum, TextBox.BorderBrushProperty, PacerPolishTheme.Bad);
                    throw new FormatException($"续养配置：{sectionLabel}·条件最低值不能为空。");
                }
                if (key == "realtime_luck_min")
                {
                    if (validate)
                    {
                        if (!double.TryParse(minText, NumberStyles.Float, CultureInfo.InvariantCulture, out var d)
                            || !double.IsFinite(d) || d < -30.0 || d > 30.0)
                        {
                            PacerPolishTheme.Bind(minimum, TextBox.BorderBrushProperty, PacerPolishTheme.Bad);
                            throw new FormatException($"续养配置：{sectionLabel}·胡度值最低门槛请填写 -30 ～ 30 的数值。");
                        }
                        PacerPolishTheme.Bind(minimum, TextBox.BorderBrushProperty, PacerPolishTheme.Line);
                        value["minimum"] = Math.Abs(d - Math.Round(d)) < 1e-9 ? new JValue((long)Math.Round(d)) : new JValue(d);
                    }
                    else
                    {
                        if (double.TryParse(minText, NumberStyles.Float, CultureInfo.InvariantCulture, out var d)
                            && double.IsFinite(d))
                            value["minimum"] = Math.Abs(d - Math.Round(d)) < 1e-9 ? new JValue((long)Math.Round(d)) : new JValue(d);
                        else
                            value["minimum"] = new JValue(minText);
                    }
                }
                else if (key == "bond_ready_min")
                {
                    value["minimum"] = Value(minimum, validate, -1, $"{sectionLabel}·达线支援张数", 1, 6);
                }
                else if (key == "bond_card_min")
                {
                    value["minimum"] = Value(minimum, validate, -1, $"{sectionLabel}·关键卡羁绊线", 0, 100);
                }
                else if (key == "chain_stage_min")
                {
                    value["minimum"] = Value(minimum, validate, -1, $"{sectionLabel}·事件段数", 1, 20);
                }
                else
                {
                    value["minimum"] = Value(minimum, validate, -1, $"{sectionLabel}·条件最低值");
                }
            }
            if (stat.IsVisible)
                value["stat"] = new[] { "speed", "stamina", "power", "guts", "wisdom" }[Math.Max(0, stat.SelectedIndex)];
            if (card.IsVisible)
                value["card_id"] = card.Text?.Trim() ?? "";
            if (bond.IsVisible)
                value["bond_threshold"] = Value(bond, validate, 80, $"{sectionLabel}·羁绊线", 0, 100);
            if (chain.IsVisible && !string.IsNullOrWhiteSpace(chain.Text))
                value["chain_id"] = chain.Text.Trim();
            if (cut.IsVisible)
                value["event_kind"] = cut.SelectedIndex == 0 ? "big" : "small";
            return value;
        }
    }
}
