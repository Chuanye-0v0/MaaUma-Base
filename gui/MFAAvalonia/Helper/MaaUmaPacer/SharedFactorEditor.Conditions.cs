using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

public sealed partial class SharedFactorEditor
{
    private JArray? WhiteGroups => Conditions?["white"]?["groups"] as JArray;
    private static string Identity(string key) =>
        Regex.Replace(key[(key.IndexOf(':') + 1)..], @"[\s○〇◎！!。，,、]", "");

    private static void ValidateWhite(JObject? rule, string title)
    {
        if (rule == null) return;
        if (rule["groups"] is not JArray { Count: >= 1 and <= 100 } groups ||
            rule["min_groups"]?.Type != JTokenType.Integer || (int)rule["min_groups"]! < 1 || (int)rule["min_groups"]! > groups.Count)
            throw new FormatException($"「{title}」白因子需要命中的组数应在 1 到总组数之间。");
        var seen = new HashSet<string>();
        foreach (var group in groups)
        {
            if (group is not JArray { Count: > 0 }) throw new FormatException($"「{title}」有空白因子组。");
            foreach (var item in group)
            {
                var key = (string)item["key"]!;
                var name = Identity(key);
                if (name.Length == 0 || !seen.Add(name))
                    throw new FormatException($"「{title}」白因子「{name}」只能出现一次，请移除重复项。");
            }
        }
        if (seen.Count > 2000) throw new FormatException($"「{title}」白因子最多 2000 项。");
    }

    private void Condition(string color, JObject? value)
    {
        if (value == null)
        {
            Conditions?.Remove(color);
            if (Conditions is { Count: 0 }) current!.Remove("requirements");
        }
        else
        {
            current!["requirements"] ??= new JObject();
            Conditions![color] = value;
        }
        Feedback("");
        UpdateSummary();
    }

    private Control GoalsPage()
    {
        var info = Text("不同颜色要同时满足，同色候选命中任一项即可。没有设置条件时，仅按评分比较。", 13, T.Sub);
        var basics = new StackPanel { Spacing = 10, Children =
        {
            ColorCard("blue", "蓝因子"), ColorCard("pink", "红因子"), ColorCard("green", "绿因子"), DesignatedCard()
        }};
        return Vertical("Auto,*", info, Columns("43*,57*", Scroll(basics), WhiteCard()));
    }

    private static bool CanDesignate(string key) =>
        key.StartsWith("blue:", StringComparison.Ordinal) || key.StartsWith("pink:", StringComparison.Ordinal);

    private Border DesignatedCard()
    {
        var options = factors.Values.Where(f => CanDesignate(f.Key)).OrderBy(f => f.Kind == "蓝因子" ? 0 : 1).ToArray();
        var saved = (string?)current?["designated_factor"];
        var picker = new ComboBox
        {
            Name = "FactorDesignated", HorizontalAlignment = HorizontalAlignment.Stretch,
            ItemsSource = options.Select(f => $"{f.Kind} · {f.Name}").Prepend("不指定").ToArray(),
            SelectedIndex = Array.FindIndex(options, f => f.Key == saved) + 1
        };
        picker.SelectionChanged += (_, _) =>
        {
            if (picker.SelectedIndex < 0 || current == null) return;
            if (picker.SelectedIndex == 0) current.Remove("designated_factor");
            else current["designated_factor"] = options[picker.SelectedIndex - 1].Key;
            UpdateSummary();
        };
        return T.Card(new StackPanel
        {
            Spacing = 6, Children =
            {
                Columns("Auto,*", Text("因子指定卡", 15, T.Text, true), picker),
                Text("育成结束前仅免费使用已生效的因子指定通行证，不购买、不扣萝卜。星级随机，指定红因子需最终适性 A 以上。国服实机待验证。", 12.5, T.Sub)
            }
        }, 13);
    }

    private Border ColorCard(string color, string label)
    {
        bool Enabled() => Conditions?[color] is JObject;
        var options = new WrapPanel();
        var hint = Text("", 13, T.Sub);
        var stars = Stars("FactorGoalStars_" + color, (int?)Conditions?[color]?["min_stars"] ?? 2, value =>
        {
            if (Conditions?[color] is JObject rule) rule["min_stars"] = value;
        });
        void Update()
        {
            stars.IsEnabled = Enabled();
            hint.Text = Enabled() ? (color == "green" ? "任意固有技能" : "命中任一项") : "不限";
        }
        if (color == "green")
        {
            var toggle = new CheckBox { Name = "FactorAnyGreen", Content = "要求获得绿因子", IsChecked = Enabled() };
            toggle.IsCheckedChanged += (_, _) =>
            {
                Condition(color, toggle.IsChecked == true ? new JObject { ["min_stars"] = stars.SelectedIndex + 1 } : null);
                Update();
            };
            options.Children.Add(toggle);
        }
        else
        {
            foreach (var factor in factors.Values.Where(row => row.Key.StartsWith(color + ":", StringComparison.Ordinal)))
            {
                var check = new CheckBox
                {
                    Name = "FactorGoal_" + factor.Key, Content = factor.Name, FontSize = 14,
                    IsChecked = (Conditions?[color]?["keys"] as JArray)?.Values<string>().Contains(factor.Key) == true,
                    Margin = new Thickness(0, 2, 13, 6)
                };
                check.IsCheckedChanged += (_, _) =>
                {
                    var keys = Conditions?[color]?["keys"]?.Values<string>().OfType<string>().ToList() ?? [];
                    if (check.IsChecked == true) keys.Add(factor.Key); else keys.Remove(factor.Key);
                    Condition(color, keys.Count == 0 ? null : new JObject
                    {
                        ["keys"] = new JArray(keys), ["min_stars"] = stars.SelectedIndex + 1
                    });
                    Update();
                };
                options.Children.Add(check);
            }
        }
        Update();
        return T.Card(new StackPanel
        {
            Spacing = 8, Children = { Columns("Auto,*,Auto", TypeTag(color, label), hint, stars), options }
        }, 13);
    }

    private Border WhiteCard()
    {
        var add = MakeButton("FactorAddWhiteGroup", "＋ 新建组", true);
        add.Click += async (_, _) => await PickFactors(Page.Goals);
        var importer = ImportButton(true);
        importer.Margin = add.Margin = new Thickness(6,0,0,0);
        var header = new WrapPanel { Children = {
            new Border { Margin = new Thickness(0,0,10,0), VerticalAlignment=VerticalAlignment.Center,
                Child=Text("白因子", 16, T.Text, true) },
            PasteWhiteButton(true), importer, add
        }};
        var count = WhiteGroups?.Count ?? 0;
        var list = new StackPanel { Spacing = 9 };
        Control status;
        if (count == 0)
        {
            status = Text("未设置白因子要求", 14, T.Sub);
            list.Children.Add(Text("一组可以添加多个候选。想同时获得两项时，请分别放在两组，再选至少命中 2 组。", 13, T.Sub));
        }
        else
        {
            var min = new ComboBox
            {
                Name = "FactorMinGroups", ItemsSource = Enumerable.Range(1, count).ToArray(),
                SelectedIndex = (int)Conditions!["white"]!["min_groups"]! - 1, Width = 83
            };
            min.SelectionChanged += (_, _) =>
            {
                if (min.SelectedIndex >= 0) Conditions!["white"]!["min_groups"] = min.SelectedIndex + 1;
            };
            status = new WrapPanel { Children = { Text("至少命中 ",14,T.Text,true), min, Text($" / {count} 组　每组任选一项",13,T.Sub) } };
            for (int i = 0; i < count; i++) list.Children.Add(GroupCard(i, (JArray)WhiteGroups![i]));
        }
        return T.Card(Vertical("Auto,Auto,*",header,status,Scroll(list)),14);
    }

    private Border GroupCard(int index, JArray group)
    {
        var add = MakeButton("FactorExtendGroup" + index, "＋ 备选");
        add.Click += async (_, _) => await PickFactors(Page.Goals, index);
        var remove = MakeButton("FactorDeleteGroup" + index, "删除组");
        remove.Click += (_, _) => { group.Remove(); AfterDelete(); };
        var head = Columns("*,Auto,Auto", Text($"第 {index + 1} 组", 14, T.Text, true), add, remove);
        var rows = new StackPanel { Spacing = 6, Children = { head } };
        foreach (var item in group.OfType<JObject>())
        {
            var key = (string)item["key"]!;
            var stars = Stars("WhiteMinStars_" + key, (int)item["min_stars"]!, n => item["min_stars"] = n);
            var erase = MakeButton("WhiteRemove_" + key, "×");
            ToolTip.SetTip(erase, "移除白因子，空组一并移除");
            erase.Click += (_, _) =>
            {
                item.Remove();
                if (!group.HasValues) group.Remove();
                AfterDelete();
            };
            rows.Children.Add(Columns("*,Auto,Auto", Text(Resolve(key).Name), stars, erase));
        }
        var card = T.Card(rows, 10);
        T.Bind(card, Border.BackgroundProperty, T.Side);
        return card;
    }

    private void AfterDelete()
    {
        var count = WhiteGroups?.Count ?? 0;
        if (count == 0) Condition("white", null);
        else if ((int)Conditions!["white"]!["min_groups"]! > count)
            Conditions["white"]!["min_groups"] = count;
        ShowPage(Page.Goals);
    }

    private IEnumerable<string> WhiteKeys() => WhiteGroups?.OfType<JArray>()
        .SelectMany(g => g.OfType<JObject>()).Select(r => (string)r["key"]!) ?? [];

    private void AddWhite(IEnumerable<string> keys, int? group, bool separate)
    {
        var seen = WhiteKeys().Select(Identity).ToHashSet();
        var incoming = new List<string>();
        int duplicates = 0;
        foreach (var key in keys)
        {
            var token = Identity(key);
            if (token.Length == 0) { Feedback("请填写白因子名称。"); return; }
            if (seen.Add(token)) incoming.Add(key);
            else duplicates++;
        }
        if (incoming.Count == 0) { Feedback("所选白因子已在条件中，同一因子不能跨组重复。"); return; }
        var groups = WhiteGroups ?? new JArray();
        var extra = group != null ? 0 : separate ? incoming.Count : 1;
        if (groups.Count + extra > 100 || seen.Count > 2000)
        {
            Feedback("一次方案最多 100 组、2000 项白因子。请缩小选择范围。");
            return;
        }
        if (group == null && !separate)
        {
            group = groups.Count;
            groups.Add(new JArray());
        }
        foreach (var key in incoming)
        {
            var item = new JObject { ["key"] = key, ["min_stars"] = 1 };
            if (group != null) ((JArray)groups[group.Value]).Add(item);
            else groups.Add(new JArray(item));
        }
        if (WhiteGroups == null)
            Condition("white", new JObject { ["groups"] = groups, ["min_groups"] = 1 });
        ShowPage(Page.Goals);
        Feedback($"已添加 {incoming.Count} 项白因子，每项从 1 星开始。" +
                 (duplicates > 0 ? $"另有 {duplicates} 项已在其他组中，原条件不变。" : ""));
    }
}
