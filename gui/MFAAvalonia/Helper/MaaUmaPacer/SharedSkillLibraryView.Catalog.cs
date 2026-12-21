using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

public sealed partial class SharedSkillLibraryView
{
    private static readonly string[] Kinds = ["", "speed", "acceleration", "recovery", "green", "debuff"];
    private static readonly string[] KindLabels = ["全部", "速度", "加速", "回复", "绿技", "妨害"];
    private static readonly string[] Distances = ["", "short", "mile", "middle", "long"];
    private static readonly string[] DistanceLabels = ["全部距离", "短距离", "英里", "中距离", "长距离"];
    private static readonly string[] StylesKeys = ["", "leader", "front", "betweener", "chaser"];
    private static readonly string[] StyleLabels = ["全部跑法", "领跑", "跟前", "居中", "后追"];

    private sealed record Skill(string Id, string Name, string Kind, bool Gold, int Price, string[] Distances,
        string[] Styles, string Detail, string Description, string Search);

    private static Skill ReadSkill(JObject row)
    {
        string[] Terms(string key) => row[key]!.Values<string>().OfType<string>().ToArray();
        var id = (string)row["i"]!;
        var kind = (string)row["t"]!;
        var name = (string)row["n"]!;
        var distance = Terms("d");
        var style = Terms("s");
        var labels = distance.Select(d => Array.IndexOf(Distances, d)).Where(i => i > 0).Select(i => DistanceLabels[i])
            .Concat(style.Select(s => Array.IndexOf(StylesKeys, s)).Where(i => i > 0).Select(i => StyleLabels[i]));
        var scope = string.Join(" / ", labels.DefaultIfEmpty("通用"));
        var category = KindLabels[Math.Max(0, Array.IndexOf(Kinds, kind))];
        var searchText = string.Join(" ", new[] { id, name, row["db"]?.ToString() }.Concat(Terms("a")));
        return new Skill(id, name, kind, (bool)row["g"]!, (int)row["p"]!, distance, style, category + " · " + scope,
            (string?)row["desc"] ?? "", searchText);
    }

    private static readonly Lazy<Dictionary<string,Skill>> Skills = new(() =>
        SharedSkillAssets.Catalog.OfType<JObject>().Select(ReadSkill).ToDictionary(x => x.Id));
    private readonly TextBox query = new() { Name = "SkillListSearch", Watermark = "搜索技能名、日文名或编号", MinHeight = 36,
        FontSize = 14, VerticalContentAlignment = VerticalAlignment.Center };
    private readonly ComboBox distances = Filter("SkillListDistance", DistanceLabels);
    private readonly ComboBox styles = Filter("SkillListStyle", StyleLabels);
    private readonly ComboBox rarity = Filter("SkillListRarity", ["全部稀有度", "金技能", "普通技能"]);
    private readonly TextBlock matchCount = Text("", 12, T.Sub);
    private readonly TextBlock addingTo = Text("", 12, T.Accent);
    private readonly TextBlock noMatches = Text("没有匹配的技能，试试其他关键词或重置筛选。", 14, T.Mute);
    private readonly WrapPanel categories = new();
    private readonly ItemsRepeater results = new() { Name = "SkillListMatches" };
    private readonly ScrollViewer resultScroll = new() { HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    private readonly Dictionary<string, int> membership = new();
    private readonly Dictionary<string, WeakReference<Border>> badges = new();
    private int category;
    private bool resetting;

    private static ComboBox Filter(string name, string[] items) => new()
    {
        Name = name, ItemsSource = items, SelectedIndex = 0, FontSize = 13,
        HorizontalAlignment = HorizontalAlignment.Stretch, MinWidth = 0
    };

    private static Grid Line(string columns, params Control[] cells)
    {
        var grid = new Grid { ColumnDefinitions = new ColumnDefinitions(columns), ColumnSpacing = 8 };
        for (int i = 0; i < cells.Length; ++i)
        {
            Grid.SetColumn(cells[i], i);
            grid.Children.Add(cells[i]);
        }
        return grid;
    }

    private static StackPanel Section(string title, string symbol, TextBlock? count = null)
    {
        var glyph = new Border { Child = Text(symbol, 18, T.Accent, true), Padding = new Thickness(6, 0), CornerRadius = new CornerRadius(8) };
        T.Bind(glyph, Border.BackgroundProperty, T.AccentSoft);
        var head = Horizontal(8, glyph, Text(title, 17, T.Text, true));
        if (count != null) head.Children.Add(count);
        return head;
    }

    private Border BuildCatalog()
    {
        var card = new Grid { RowDefinitions = new("Auto,*,Auto"), RowSpacing = 10 };
        var reset = Flat("SkillListReset", "重置筛选", true);
        matchCount.Name = "SkillListMatchCount";
        reset.Click += (_, _) =>
        {
            resetting = true;
            query.Text = "";
            distances.SelectedIndex = styles.SelectedIndex = rarity.SelectedIndex = 0;
            category = 0;
            resetting = false;
            RefreshCategories();
            Search();
        };
        var header = new StackPanel
        {
            Spacing = 10, Children =
            {
                Line("*,Auto", Section("技能库", "⊞", matchCount), reset), query, categories,
                Line("*,*,*", distances, styles, rarity)
            }
        };
        RefreshCategories();
        card.Children.Add(header);
        results.ItemTemplate = new FuncDataTemplate<Skill>((row, _) =>
        {
            // ItemsRepeater can reuse the template's root for a different skill.
            var holder = new Border();
            holder.DataContextChanged += (_, _) =>
            {
                if (holder.DataContext is Skill current) holder.Child = SkillRow(current);
            };
            if (row != null) holder.Child = SkillRow(row);
            return holder;
        });
        resultScroll.Content = results;
        Grid.SetRow(resultScroll, 1);
        card.Children.Add(resultScroll);
        Grid.SetRow(noMatches, 1);
        noMatches.HorizontalAlignment = HorizontalAlignment.Center;
        card.Children.Add(noMatches);
        var bottom = Line("*,Auto", addingTo, Text("基础 Pt · 以游戏为准", 12, T.Sub));
        Grid.SetRow(bottom, 2);
        card.Children.Add(bottom);
        query.TextChanged += (_, _) => Search();
        foreach (var filter in new[] { distances, styles, rarity }) filter.SelectionChanged += (_, _) => Search();
        Search();
        return T.Card(card, 16);
    }

    private void RefreshCategories()
    {
        categories.Children.Clear();
        for (var i = 0; i < Kinds.Length; i++)
        {
            int index = i;
            var button = Flat("SkillListKind" + i, KindLabels[i], i == category);
            button.Padding = new Thickness(8, 3);
            button.Click += (_, _) => { category = index; RefreshCategories(); Search(); };
            categories.Children.Add(button);
        }
    }

    private void RefreshFilters()
    {
        resetting = true;
        void Options(ComboBox picker, string[] labels, string shortName)
        {
            var index = picker.SelectedIndex;
            picker.ItemsSource = shortFilters ? new[] {shortName}.Concat(labels.Skip(1)).ToArray() : labels;
            picker.SelectedIndex = Math.Max(0, index);
            ToolTip.SetTip(picker, labels[0]);
        }
        Options(distances, DistanceLabels, "距离");
        Options(styles, StyleLabels, "跑法");
        Options(rarity, ["全部稀有度", "金技能", "普通技能"], "稀有度");
        resetting = false;
    }

    private void Search()
    {
        if (resetting) return;
        var needle = query.Text?.Trim() ?? "";
        var distance = Distances[Math.Max(0, distances.SelectedIndex)];
        var style = StylesKeys[Math.Max(0, styles.SelectedIndex)];
        var filtered = Skills.Value.Values.Where(row =>
            (category == 0 || row.Kind == Kinds[category]) &&
            (distance.Length == 0 || row.Distances.Contains("any") || row.Distances.Contains(distance)) &&
            (style.Length == 0 || row.Styles.Contains("any") || row.Styles.Contains(style)) &&
            (rarity.SelectedIndex <= 0 || row.Gold == (rarity.SelectedIndex == 1)) &&
            row.Search.Contains(needle, StringComparison.OrdinalIgnoreCase)).ToList();
        if (needle.Length > 0)
            filtered = filtered.OrderByDescending(x => x.Name.Equals(needle, StringComparison.OrdinalIgnoreCase)).ToList();
        matchCount.Text = $"{filtered.Count} 项";
        noMatches.IsVisible = filtered.Count == 0;
        results.ItemsSource = filtered;
        resultScroll.Offset = default;
    }

    private static Border Badge(string caption, string foreground, string fill, double size = 12)
    {
        var badge = new Border { Child = Text(caption, size, foreground, true), Padding = new Thickness(6, 3),
            CornerRadius = new CornerRadius(7), VerticalAlignment = VerticalAlignment.Center };
        T.Bind(badge, Border.BackgroundProperty, fill);
        return badge;
    }

    private static void Trim(TextBlock text)
    {
        text.TextWrapping = TextWrapping.NoWrap;
        text.TextTrimming = TextTrimming.CharacterEllipsis;
    }

    private Control SkillRow(Skill skill)
    {
        var name = Text(skill.Name, 14, T.Text, true);
        Trim(name);
        var head = Line("*,Auto", name, skill.Gold ? Badge("金", T.Warn, T.WarnSoft, 11) : new Border());
        head.HorizontalAlignment = HorizontalAlignment.Left;
        var detail = Text(skill.Detail + "　" + skill.Description, 12, T.Sub);
        Trim(detail);
        var info = new StackPanel { Spacing = 3, VerticalAlignment = VerticalAlignment.Center, Children = { head, detail } };
        var marker = new Border { VerticalAlignment = VerticalAlignment.Center };
        badges[skill.Id] = new(marker);
        UpdateBadge(skill.Id, marker);
        var row = Line("Auto,*,Auto,Auto", SharedSkillAssets.Icon(skill.Id, 40), info,
            Text(skill.Price + " Pt", 12.5, T.Sub), marker);
        row.Margin = new Thickness(5, 6);
        row.IsHitTestVisible = false;
        var action = Flat("SkillListAdd_" + skill.Id, "");
        action.Height = 63;
        action.Padding = new Thickness(5, 6);
        action.HorizontalAlignment = HorizontalAlignment.Stretch;
        action.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        Avalonia.Automation.AutomationProperties.SetName(action, "添加 " + skill.Name);
        ToolTip.SetTip(action, $"{skill.Name} · {skill.Detail} · {skill.Price} Pt\n{skill.Description}");
        action.Click += (_, _) =>
        {
            if (IsHistory)
            {
                Feedback("历史清单仅供预览。请先保存副本，再添加技能。");
                return;
            }
            if (membership.TryGetValue(skill.Id, out var group) && group == selected)
                Feedback("「" + skill.Name + "」已在本档，点击右侧技能可以换档。");
            else if (membership.ContainsKey(skill.Id))
                MoveMenu(action, skill.Id);
            else Place(skill.Id, selected);
        };
        EnableDrag(action, skill.Id);
        var divider = new Border { Child = new Grid { Children = { action, row } }, BorderThickness = new Thickness(0, 0, 0, 1) };
        T.Bind(divider, Border.BorderBrushProperty, T.Line);
        return divider;
    }

    private void UpdateBadge(string id, Border marker)
    {
        marker.Child = membership.TryGetValue(id, out var j)
            ? Badge("✓ " + GroupName(j), Tint(j).ink, Tint(j).fill)
            : IsHistory ? null : Badge("＋", T.Accent, T.AccentSoft, 15);
    }
}
