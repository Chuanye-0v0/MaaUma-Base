using System;
using System.Globalization;
using System.Linq;
using Avalonia.Controls;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaContinuationOptions
{
    public JObject Read() => Read(true);
    public JObject ReadDraft() => Read(false);

    public bool TryValidateForSave(out JObject? validated)
    {
        if (!EnabledForRun)
        {
            HasUnsubmittedDraft = false;
            PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
            validation.Text = "";
            validated = ReadDraft();
            return true;
        }
        try
        {
            validated = Read(true);
            HasUnsubmittedDraft = false;
            PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
            validation.Text = "";
            return true;
        }
        catch (FormatException error)
        {
            HasUnsubmittedDraft = true;
            PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Bad);
            validation.Text = error.Message;
            validated = null;
            return false;
        }
    }

    public JObject ReadForSubmission(JObject? saved)
    {
        try
        {
            var result = Read();
            HasUnsubmittedDraft = false;
            PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
            validation.Text = "";
            return result;
        }
        catch (FormatException error)
        {
            if (EnabledForRun)
            {
                HasUnsubmittedDraft = false;
                PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Bad);
                validation.Text = "续养/筛选配置未完成：" + error.Message;
                throw;
            }
            HasUnsubmittedDraft = true;
            PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
            validation.Text = "监控已关闭。未填完的内容仅保留在本窗口，已保存的条件不变。";
            var result = saved == null
                ? new JObject { ["schema_version"] = "larc_continuation.v1" }
                : (JObject)saved.DeepClone();
            result["enabled"] = false;
            return result;
        }
    }

    private JObject Read(bool validate)
    {
        var distances = new JObject();
        if (distanceEnabled.IsChecked == true)
            distances[new[] { "short", "mile", "medium", "long" }[Math.Max(0, distance.SelectedIndex)]] = rank.SelectedItem?.ToString() ?? "S";

        var inh2Distances = new JObject();
        if (inh2DistanceEnabled.IsChecked == true)
            inh2Distances[new[] { "short", "mile", "medium", "long" }[Math.Max(0, inh2Distance.SelectedIndex)]] = inh2Rank.SelectedItem?.ToString() ?? "S";

        var inh2Obj = inheritance2Conditions.Read(validate, includeModeAndFail: false);
        inh2Obj["mode"] = inh2Mode.SelectedIndex == 0 ? "filter" : "observe";
        inh2Obj["skills"] = new JArray((inh2Skills.Text ?? "").Split('\n').Select(s => s.Trim()).Where(s => s.Length > 0).Distinct());
        inh2Obj["min_skills"] = Value(inh2SkillMinimum, validate, 1, "第二次继承后·技能最低命中数", 1, 200);
        inh2Obj["distances"] = inh2Distances;
        inh2Obj["on_fail"] = _allowRestart && inh2Failure.SelectedIndex == 1 ? "restart" : "pause";

        return new JObject
        {
            ["schema_version"] = "larc_continuation.v1",
            ["enabled"] = enabled.IsChecked == true,
            ["notify"] = notify.IsChecked == true,
            ["junior"] = juniorSection.Read(validate, includeModeAndFail: true),
            ["pre_expedition"] = preExpeditionSection.Read(validate, includeModeAndFail: true),
            ["inheritance"] = new JObject
            {
                ["mode"] = inheritanceMode.SelectedIndex == 0 ? "filter" : "observe",
                ["skills"] = new JArray((skills.Text ?? "").Split('\n').Select(s => s.Trim()).Where(s => s.Length > 0).Distinct()),
                ["min_skills"] = Value(skillMinimum, validate, 1, "继承后·技能最低命中数", 1, 200),
                ["distances"] = distances,
                ["on_fail"] = _allowRestart && inheritanceFailure.SelectedIndex == 1 ? "restart" : "pause",
            },
            ["classic_arc"] = new JObject
            {
                ["mode"] = classicArcMode.SelectedIndex == 0 ? "filter" : "observe",
                ["max_rank"] = Value(classicArcMaxRank, validate, 1, "首次凯旋门·最低要求名次", 1, 20),
                ["on_fail"] = _allowRestart && classicArcFailure.SelectedIndex == 1 ? "restart" : "pause",
            },
            ["inheritance2"] = inh2Obj,
            ["custom_dates"] = new JArray(customDateSections.Select(s => s.Read(validate))),
        };
    }

    public void Load(JObject? value)
    {
        loading = true;
        try
        {
            foreach (var point in checkpoints) point.Section.IsExpanded = false;
            LoadFields(value);
        }
        finally
        {
            loading = false;
            RefreshCheckpoints();
        }
    }

    private void LoadFields(JObject? value)
    {
        HasUnsubmittedDraft = false;
        PacerPolishTheme.Bind(validation, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
        validation.Text = "";
        value ??= new JObject();
        enabled.IsChecked = (bool?)value["enabled"] == true;
        notify.IsChecked = (bool?)value["notify"] != false;

        juniorSection.Load(value["junior"] as JObject, defaultObserve: true);
        preExpeditionSection.Load(value["pre_expedition"] as JObject, defaultObserve: true);

        var after = value["inheritance"] as JObject ?? new();
        inheritanceMode.SelectedIndex = (string?)after["mode"] == "filter" ? 0 : 1;
        skills.Text = string.Join("\n", after["skills"]?.Values<string>() ?? Array.Empty<string>());
        skillMinimum.Text = after["min_skills"]?.ToString() ?? "1";
        inheritanceFailure.SelectedIndex = (string?)after["on_fail"] == "restart" ? 1 : 0;
        var pair = (after["distances"] as JObject)?.Properties().FirstOrDefault();
        distanceEnabled.IsChecked = pair != null;
        if (pair != null)
        {
            distance.SelectedIndex = Math.Max(0, Array.IndexOf(new[] { "short", "mile", "medium", "long" }, pair.Name));
            rank.SelectedIndex = Math.Max(0, Array.IndexOf(new[] { "G", "F", "E", "D", "C", "B", "A", "S" }, pair.Value.ToString()));
        }

        var arc = value["classic_arc"] as JObject ?? new();
        classicArcMode.SelectedIndex = (string?)arc["mode"] == "filter" ? 0 : 1;
        classicArcMaxRank.Text = arc["max_rank"]?.ToString() ?? "1";
        classicArcFailure.SelectedIndex = (string?)arc["on_fail"] == "restart" ? 1 : 0;

        var inh2 = value["inheritance2"] as JObject ?? new();
        inh2Mode.SelectedIndex = (string?)inh2["mode"] == "filter" ? 0 : 1;
        inheritance2Conditions.Load(inh2, defaultObserve: true);
        inh2Skills.Text = string.Join("\n", inh2["skills"]?.Values<string>() ?? Array.Empty<string>());
        inh2SkillMinimum.Text = inh2["min_skills"]?.ToString() ?? "1";
        inh2Failure.SelectedIndex = (string?)inh2["on_fail"] == "restart" ? 1 : 0;
        var pair2 = (inh2["distances"] as JObject)?.Properties().FirstOrDefault();
        inh2DistanceEnabled.IsChecked = pair2 != null;
        if (pair2 != null)
        {
            inh2Distance.SelectedIndex = Math.Max(0, Array.IndexOf(new[] { "short", "mile", "medium", "long" }, pair2.Name));
            inh2Rank.SelectedIndex = Math.Max(0, Array.IndexOf(new[] { "G", "F", "E", "D", "C", "B", "A", "S" }, pair2.Value.ToString()));
        }

        dates.IsVisible = false;
        foreach (var prior in customDateSections) timeline.Children.Remove(prior);
        customDateSections.Clear();
        foreach (var entry in value["custom_dates"]?.OfType<JObject>() ?? Enumerable.Empty<JObject>())
        {
            var y = ParseIntToken(entry["year"], 2, 1, 3);
            var m = ParseIntToken(entry["month"], 12, 1, 12);
            var h = (string?)entry["half"] == "first" ? "first" : "second";
            var label = (string?)entry["label"] ?? $"{(y == 1 ? "初级" : y == 2 ? "经典" : "高级")}{m}月{(h == "second" ? "下" : "上")}";
            AddCustomDate(y, m, h, label, entry);
        }
        SetMode(_allowRestart, _aceCycle);
    }

    public void SetMode(bool allowRestart, bool aceCycle = false)
    {
        _allowRestart = allowRestart;
        _aceCycle = aceCycle;
        var restartLabel = aceCycle ? "已停用（仅保留暂停）" : "已停用（仅保留暂停）";
        ApplyCheckChoices(inheritanceMode, allowRestart);
        ApplyCheckChoices(classicArcMode, allowRestart);
        ApplyCheckChoices(inh2Mode, allowRestart);
        ApplyFailureChoices(inheritanceFailure, allowRestart, restartLabel);
        ApplyFailureChoices(classicArcFailure, allowRestart, restartLabel);
        ApplyFailureChoices(inh2Failure, allowRestart, restartLabel);
        juniorSection.SetMode(allowRestart, restartLabel);
        preExpeditionSection.SetMode(allowRestart, restartLabel);
        foreach (var section in customDateSections)
            section.SetMode(allowRestart, aceCycle);
        RefreshCheckpoints();
    }

    private const string PauseLabel = "暂停育成，等待处理";

    private static void ApplyCheckChoices(ComboBox box, bool allowRestart)
    {
        // Filter and observe retain their indices, including for imported dates.
        string filter = allowRestart ? "检查条件" : "未达标时暂停";
        if (Equals(box.Items[0], filter)) return;
        int selected = box.SelectedIndex;
        box.ItemsSource = new[] { filter, (string)box.Items[1]! };
        box.SelectedIndex = selected;
    }

    private static void ApplyFailureChoices(ComboBox box, bool allowRestart, string restartLabel)
    {
        var idx = box.SelectedIndex;
        box.ItemsSource = allowRestart ? new[] { PauseLabel, restartLabel } : new[] { PauseLabel };
        box.IsEnabled = allowRestart;
        box.SelectedIndex = allowRestart ? Math.Clamp(idx, 0, 1) : 0;
    }

    private static int ParseIntToken(JToken? token, int fallback, int min, int max)
    {
        if (token == null || token.Type == JTokenType.Null)
            return fallback;
        if (token.Type == JTokenType.Integer)
            return Math.Clamp((int)token, min, max);
        var text = token.ToString().Trim();
        return int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out var parsed)
            ? Math.Clamp(parsed, min, max)
            : fallback;
    }

    private static int Number(TextBox box, int fallback = 0, string fieldLabel = "续养门槛", int min = 0, int max = 1000000000)
    {
        var text = (box.Text ?? "").Trim();
        if (string.IsNullOrWhiteSpace(text))
        {
            if (fallback >= min && fallback <= max)
            {
                PacerPolishTheme.Bind(box, TextBox.BorderBrushProperty, PacerPolishTheme.Line);
                return fallback;
            }
            PacerPolishTheme.Bind(box, TextBox.BorderBrushProperty, PacerPolishTheme.Bad);
            throw new FormatException($"续养配置：{fieldLabel}应为 {min}～{max} 的整数。");
        }
        if (int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out var n) && n >= min && n <= max)
        {
            PacerPolishTheme.Bind(box, TextBox.BorderBrushProperty, PacerPolishTheme.Line);
            return n;
        }
        PacerPolishTheme.Bind(box, TextBox.BorderBrushProperty, PacerPolishTheme.Bad);
        throw new FormatException($"续养配置：{fieldLabel}应为 {min}～{max} 的整数。");
    }

    private static JToken Value(TextBox box, bool validate, int fallback = 0, string fieldLabel = "续养门槛", int min = 0, int max = 1000000000)
    {
        if (validate)
            return new JValue(Number(box, fallback, fieldLabel, min, max));
        var text = (box.Text ?? "").Trim();
        if (string.IsNullOrWhiteSpace(text))
            return new JValue("");
        return int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out var parsed)
            ? new JValue(parsed)
            : new JValue(text);
    }
}
