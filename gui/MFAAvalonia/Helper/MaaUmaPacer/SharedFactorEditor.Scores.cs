using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

public sealed partial class SharedFactorEditor
{
    private const string ScoreColumns = "*,107,112,85,85,85,85,46";
    private readonly Dictionary<JObject, JArray> directDrafts = new();
    private readonly Dictionary<JObject, WeakReference<System.Action>> calculated = new();

    // Edit only the specific field that changed. No rounding or reshaping of
    // untouched legacy weights, even when switching profiles or tabs.
    private static TextBox Points(string inputName, JToken initial, Action<JToken> write)
    {
        var box = new TextBox
        {
            Name = inputName, Text = Convert.ToString((initial as JValue)?.Value, CultureInfo.InvariantCulture),
            FontSize = 13, Padding = new Thickness(6, 5), MinWidth = 0, VerticalContentAlignment = VerticalAlignment.Center
        };
        box.PropertyChanged += (_, change) =>
        {
            if (change.Property != TextBox.TextProperty) return;
            if (decimal.TryParse(box.Text, NumberStyles.Float, CultureInfo.InvariantCulture, out var n) &&
                n is >= 0 and <= 1000000)
            {
                write(new JValue(n));
                ToolTip.SetTip(box, null);
            }
            else
            {
                write(new JValue(box.Text ?? ""));
                ToolTip.SetTip(box, "请输入 0 到 1000000 的数字。");
            }
        };
        return box;
    }

    private Control ScoresPage()
    {
        calculated.Clear();
        var add = MakeButton("FactorAddScores", "＋ 添加评分因子", true);
        add.Click += async (_, _) => await PickFactors(Page.Scores);
        var active = current!;
        var whiteOnly = FactorPlanPicker.WhiteOnly(active);
        var scored = FactorPlanPicker.ScoredRows(active).ToArray();
        var scope = new ComboBox
        {
            Name = "FactorScoreScope", ItemsSource = new[] { "全部因子", "仅白因子" },
            SelectedIndex = whiteOnly ? 1 : 0, MinWidth = 138
        };
        scope.SelectionChanged += (_, _) =>
        {
            if (!ReferenceEquals(current, active) || scope.SelectedIndex < 0 || (scope.SelectedIndex == 1) == whiteOnly) return;
            if (scope.SelectedIndex == 1) active["score_scope"] = "white";
            else active.Remove("score_scope");
            ShowPage(Page.Scores);
        };
        var heading = Columns("Auto,*,Auto,Auto,Auto", Text("评分范围",15,T.Text,true), scope,
            PasteWhiteButton(false), ImportButton(false), add);
        var note = Text(whiteOnly
            ? "只计白因子和自定义项。其余颜色的分数保留，切回全部即可查看。达标条件仍会提前停抽。"
            : "达标即停止重抽。未达标时保留总分更高的结果，低于星级门槛的因子不计分。", 13, T.Sub);
        var scale = new WrapPanel { Children = { Text("权重模式的星级倍率　", 14, T.Text, true) } };
        for (int i = 0; i < 3; i++)
        {
            var index = i;
            var field = Points("FactorStarWeight" + (i+1), StarWeights[i], value =>
            {
                StarWeights[index] = value;
                foreach (var callback in calculated.Values)
                    if (callback.TryGetTarget(out var update)) update();
            });
            field.Width = 84;
            field.Margin = new Thickness(8,0,16,0);
            scale.Children.Add(Text($"{i+1} 星", 13, T.Sub));
            scale.Children.Add(field);
        }
        scale.Children.Add(Text("只影响按权重计分的行", 12, T.Sub));
        var titles = Columns(ScoreColumns,
            Text($"评分因子 · {scored.Length}", 13, T.Sub, true), Text("计分门槛",13,T.Sub),
            Text("计分方式",13,T.Sub), Text("权重",13,T.Sub), Text("1 星",13,T.Sub),
            Text("2 星",13,T.Sub), Text("3 星",13,T.Sub), new Border());
        titles.Margin = new Thickness(0,0,6,0);
        Control lines;
        if (scored.Length == 0)
            lines = Text("没有评分项。可从目录添加，也可从技能清单导入白因子。", 14, T.Sub);
        else
        {
            var repeater = new ItemsRepeater { Name = "FactorScoreRows" };
            repeater.ItemTemplate = new FuncDataTemplate<JObject>((item, _) =>
            {
                var holder = new Border();
                void Fill(JObject rule)
                {
                    holder.Child = ScoreLine(rule);
                    holder.Tag = rule;
                }
                holder.DataContextChanged += (_, _) =>
                {
                    if (holder.DataContext is JObject data && !ReferenceEquals(data, holder.Tag)) Fill(data);
                };
                if (item != null) Fill(item);
                return holder;
            });
            repeater.ItemsSource = scored;
            lines = Scroll(repeater);
        }
        var table = Vertical("Auto,Auto,Auto,Auto,*", heading, note, scale, titles, lines);
        table.MinWidth = 812;
        return T.Card(new ScrollViewer
        {
            HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
            VerticalScrollBarVisibility = ScrollBarVisibility.Disabled, Content = table
        }, 14);
    }

    private Control ScoreLine(JObject item)
    {
        var key = (string)item["key"]!;
        var factor = Resolve(key);
        var text = Text(factor.Name, 14, T.Text, true);
        text.TextWrapping = TextWrapping.NoWrap;
        text.TextTrimming = TextTrimming.CharacterEllipsis;
        ToolTip.SetTip(text, factor.Name);
        var label = Columns("Auto,*",TypeTag(factor.Kind, factor.Kind),text);
        var style = new ComboBox
        {
            Name = "FactorMode_" + key, ItemsSource = new[] { "按权重", "按星填分" },
            HorizontalAlignment = HorizontalAlignment.Stretch, VerticalAlignment = VerticalAlignment.Center,
            SelectedIndex = item["scores"] == null ? 0 : 1
        };
        var fields = Enumerable.Range(0, 3).Select(_ => new Border()).ToArray();
        var weightCell = new Border();
        TextBox? weight = null;
        var minStars = Stars("FactorMinStars_" + key, (int)item["min_stars"]!, value =>
        {
            item["min_stars"] = value;
            DrawScores();
        });
        weight = Points("FactorWeight_" + key, item["weight"]!, value =>
        {
            item["weight"] = value;
            DrawScores();
        });
        var erase = MakeButton("FactorScoreRemove_" + key, "×");
        ToolTip.SetTip(erase, "移除评分项");
        erase.Click += (_, _) =>
        {
            item.Remove();
            directDrafts.Remove(item);
            ShowPage(Page.Scores);
        };

        decimal? Product(int i) => ValidNumber(item["weight"]) && ValidNumber(StarWeights[i])
            ? item["weight"]!.Value<decimal>() * StarWeights[i].Value<decimal>() : null;

        void DrawScores()
        {
            var scores = item["scores"] as JArray;
            weightCell.Child = scores == null ? weight : Text("—", 13, T.Mute);
            for (int i = 0; i < 3; i++)
            {
                var index = i;
                var active = i+1 >= (int)item["min_stars"]!;
                if (scores != null)
                {
                    var points = Points($"FactorScore{i+1}_" + key, scores[i], value => scores[index] = value);
                    points.IsEnabled = active;
                    fields[i].Child = points;
                }
                else
                    fields[i].Child = Text(active ? Product(i)?.ToString(CultureInfo.InvariantCulture) ?? "—" : "不计分", 13, active ? T.Text : T.Mute);
                ToolTip.SetTip(fields[i], active ? null : "低于计分门槛，数值保留但不计分。");
            }
        }
        style.SelectionChanged += (_, _) =>
        {
            if (style.SelectedIndex == 0 && item["scores"] is JArray previous)
            {
                directDrafts[item] = previous;
                item.Remove("scores");
            }
            else if (style.SelectedIndex == 1 && item["scores"] == null)
            {
                var values = Enumerable.Range(0, 3).Select(Product).ToArray();
                if (!ValidNumber(item["weight"]) || !directDrafts.ContainsKey(item) &&
                    values.Any(x => x is null or > 1000000))
                {
                    Feedback("现有分数不能转换为直接填分，请先调整权重或倍率。");
                    style.SelectedIndex = 0;
                    return;
                }
                item["scores"] = directDrafts.TryGetValue(item, out var prior)
                    ? prior.DeepClone() : new JArray(values);
            }
            DrawScores();
        };
        // Keep this callback alive only while its row is on screen.
        System.Action update = DrawScores;
        calculated[item] = new WeakReference<System.Action>(update);
        DrawScores();
        var line = Columns(ScoreColumns, label, minStars, style, weightCell, fields[0], fields[1], fields[2], erase);
        line.Tag = update;
        var row = new Border { Child = line, BorderThickness = new Thickness(0, 0, 0, 1), Padding = new Thickness(0, 5) };
        T.Bind(row, Border.BorderBrushProperty, T.Line);
        return row;
    }

    private void AddScores(IEnumerable<string> keys)
    {
        var seen = Weights.Select(x => (string)x["key"]!).ToHashSet();
        var additions = keys.Where(seen.Add).ToList();
        if (seen.Count > 2000) { Feedback("每份方案最多 2000 个评分项。"); return; }
        if (additions.Count == 0) { Feedback("这些因子已在评分表中，原有分数不变。"); return; }
        foreach (var key in additions)
            Weights.Add(new JObject { ["key"] = key, ["weight"] = 10, ["min_stars"] = 1 });
        ShowPage(Page.Scores);
        Feedback($"已添加 {additions.Count} 项，初始权重 10。可将计分方式改为按星填分。");
    }
}
