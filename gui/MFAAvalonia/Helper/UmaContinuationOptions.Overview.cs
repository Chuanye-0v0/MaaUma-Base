using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaContinuationOptions
{
    public string Summary
    {
        get
        {
            if (!EnabledForRun) return "未启用";
            var draft = ReadDraft();
            var points = checkpoints.Select(c => (JObject)draft[c.Key]!)
                .Concat(((JArray)draft["custom_dates"]!).OfType<JObject>());
            if (points.Any(p => (string?)p["mode"] == "filter" && !IsConfigured(p)))
                return "待添加条件";
            int count = points.Count(IsConfigured);
            return count > 0 ? $"已设 {count} 个检查点" : "仅记录";
        }
    }

    private static int Period(int year, int month, string half) =>
        year * 24 + month * 2 + (half == "second" ? 1 : 0);

    private void AddCheckpoint(string key, string title, int period, params Control[] fields)
    {
        var section = Section(title, fields);
        section.Name = "PacerCheck_" + key;
        section.IsVisible = false;
        section.PropertyChanged += (_, e) => {
            if (e.Property == Expander.IsExpandedProperty) RefreshCheckpoints();
        };
        checkpoints.Add((key, title, section, period));
        timeline.Children.Add(section);
    }

    private Control FailureRow(ComboBox mode, ComboBox box)
    {
        var row = SettingRow("未达标时", box);
        failureRows.Add((mode, row));
        return row;
    }

    private static void SetCheckpointHeader(Expander section, string title, JObject data, bool needsConditions = false)
    {
        // The runtime only schedules pre-expedition and second inheritance if configured.
        var details = needsConditions && (string?)data["mode"] == "observe" && !IsConfigured(data)
            ? "未设条件，不检查" : Describe(data);
        if (section.Header is Grid header)
        {
            ((TextBlock)header.Children[1]).Text = details;
            return;
        }
        var label = PacerPolishTheme.TextBlock(title);
        label.FontWeight = FontWeight.SemiBold;
        label.VerticalAlignment = VerticalAlignment.Center;
        var note = Note(details);
        note.VerticalAlignment = VerticalAlignment.Center;
        note.TextAlignment = TextAlignment.Right;
        Grid.SetColumn(note, 1);
        section.Header = new Grid {
            ColumnDefinitions = new("3*,4*"), ColumnSpacing = 10,
            Children = { label, note }
        };
    }

    private static Control DistanceFields(ComboBox distance, ComboBox rank) =>
        new StackPanel { Spacing = 8, Children = { SettingRow("距离", distance), SettingRow("最低适性", rank) } };

    private static bool IsConfigured(JObject value) =>
        (value["conditions"] as JArray)?.Count > 0 || (value["skills"] as JArray)?.Count > 0
        || (value["distances"] as JObject)?.HasValues == true
        || (value["max_rank"] != null && (string?)value["mode"] == "filter");

    private static string Describe(JObject value)
    {
        bool check = (string?)value["mode"] == "filter";
        if (!IsConfigured(value)) return check ? "待添加条件" : value["max_rank"] != null ? "不检查" : "仅记录";
        string result = !check ? "仅记录" : (string?)value["on_fail"] == "restart" ? "未达标重开" : "未达标时暂停";
        var conditions = new List<string>();
        if (value["conditions"] is JArray rows && rows.Count > 0)
        {
            string details = (string?)value["combine"] == "at_least"
                ? $"{rows.Count} 项中满足 {value["min_pass"]} 项" : $"{rows.Count} 项条件";
            if (rows.Count == 1 && rows[0] is JObject row)
            {
                string? label = (string?)row["kind"] switch {
                    "stat_sum_min" => "五维总和", "realtime_luck_min" => "胡度",
                    "adaptation_points_min" => "适应性 Pt", "supporter_points_min" => "协助者积分",
                    "stat_min" => (string?)row["stat"] switch {
                        "speed" => "速度", "stamina" => "耐力", "power" => "力量",
                        "guts" => "毅力", "wisdom" => "智力", _ => null
                    },
                    _ => null
                };
                if (label != null)
                    details = string.IsNullOrWhiteSpace((string?)row["minimum"]) ? $"{label}待填写" : $"{label} ≥ {row["minimum"]}";
            }
            conditions.Add(details);
        }
        var routes = new List<string>();
        if (value["distances"] is JObject distances && distances.Properties().FirstOrDefault() is { } pair)
        {
            var name = pair.Name switch { "short" => "短距离", "mile" => "英里", "medium" => "中距离", _ => "长距离" };
            routes.Add($"{name} ≥ {pair.Value}");
        }
        if ((value["skills"] as JArray)?.Count > 0)
            routes.Add($"技能 ≥ {value["min_skills"]} 项");
        if (routes.Count > 0) conditions.Add(string.Join(" 或 ", routes));
        if (value["max_rank"] != null)
            conditions.Add(value["max_rank"]!.ToString() == "1" ? "夺冠" : $"前 {value["max_rank"]} 名");
        return $"{string.Join(" 且 ", conditions)} · {result}";
    }

    private void RefreshCheckpoints()
    {
        if (loading) return;
        settings.IsVisible = EnabledForRun;
        notify.IsVisible = EnabledForRun;
        enabled.Content = _allowRestart ? "启用条件筛选" : "启用检查点";
        explanation.Text = _allowRestart
            ? "「仅记录」会自动继续。选「检查条件」可设置未达标时暂停或重开。"
            : "「仅记录」会自动继续。「未达标时暂停」会等你继续或手动接管，不会自动放弃本局。";
        templateSection.IsVisible = _allowRestart && !uaf;
        if (!EnabledForRun) return;
        firstDistanceFields.IsVisible = distanceEnabled.IsChecked == true;
        secondDistanceFields.IsVisible = inh2DistanceEnabled.IsChecked == true;
        foreach (var (mode, row) in failureRows)
            row.IsVisible = _allowRestart && mode.SelectedIndex == 0;
        var draft = ReadDraft();
        foreach (var (key, title, section, _) in checkpoints)
        {
            var data = (JObject)draft[key]!;
            section.IsVisible = section.IsExpanded || IsConfigured(data) || (string?)data["mode"] == "filter";
            SetCheckpointHeader(section, title, data, needsConditions: key is "pre_expedition" or "inheritance2");
        }
        for (int i = 0; i < customDateSections.Count; i++)
            customDateSections[i].UpdateHeader((JObject)draft["custom_dates"]![i]!);
        recordHint.IsVisible = !checkpoints.Any(c => c.Section.IsVisible) && customDateSections.Count == 0;
    }
}
