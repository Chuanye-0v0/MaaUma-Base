using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

public sealed partial class SharedFactorEditor
{
    private sealed record Factor(string Key, string Name, string Kind);
    private sealed record WhiteSource(string Title, string[] Keys)
    {
        public override string ToString() => Title;
    }

    private Factor Resolve(string key) => factors.TryGetValue(key, out var row) ? row
        : new Factor(key, key[(key.IndexOf(':') + 1)..], "自定义");

    private List<WhiteSource> WhiteSources()
    {
        var choices = new List<WhiteSource>();
        void Add(string? name, IEnumerable<string> ids)
        {
            var keys = ids.Select(id => skillFactors.GetValueOrDefault(id)).OfType<string>()
                .Where(key => key.StartsWith("white:", StringComparison.Ordinal) && factors.ContainsKey(key))
                .Distinct(StringComparer.Ordinal).ToArray();
            if (keys.Length != 0) choices.Add(new WhiteSource($"{name} · {keys.Length} 项", keys));
        }
        foreach (var list in SharedSkillLibraryStore.Lists().OfType<JObject>())
        {
            var copy = (JObject)list.DeepClone();
            copy["through"] = ((JArray)list["tiers"]!).Count;
            Add($"共享 · {list["name"]}", SharedSkillUse.Skills(copy));
        }
        foreach (var list in (store["skills"] as JArray ?? new JArray()).OfType<JObject>())
            Add($"历史 · {list["name"]}", list["skill_ids"]?.Values<string>().OfType<string>() ?? []);
        return choices;
    }

    private static Window Dialog(Window owner, string title, double height)
    {
        var window = new Window
        {
            Title = title, WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Width = Math.Clamp(owner.Bounds.Width - 42, 490, 630), Height = height, MinWidth = 460,
            MinHeight = Math.Min(360, height)
        };
        T.Install(window);
        T.Bind(window, Window.BackgroundProperty, T.Bg);
        return window;
    }

    private static StackPanel End(params Control[] controls)
    {
        var panel = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8,
            HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center };
        foreach (var c in controls) panel.Children.Add(c);
        return panel;
    }

    private static Grid Vertical(string heights, params Control[] controls)
    {
        var grid = new Grid { RowDefinitions = new RowDefinitions(heights), RowSpacing = 10 };
        for (var i = 0; i < controls.Length; i++)
        {
            Grid.SetRow(controls[i], i);
            grid.Children.Add(controls[i]);
        }
        return grid;
    }

    private static (string ink,string fill) Tint(string key) => key switch
    {
        "blue" or "蓝因子" => (T.Accent, T.AccentSoft),
        "pink" or "红因子" => (T.Bad, T.BadSoft),
        "green" or "绿因子" => (T.Ok, T.OkSoft),
        _ => (T.Sub, T.Panel2)
    };

    private static Border TypeTag(string key, string text)
    {
        var (ink, fill) = Tint(key);
        var tag = new Border
        {
            Padding = new Thickness(7, 3), CornerRadius = new CornerRadius(7), VerticalAlignment = VerticalAlignment.Center,
            Child = Text(text, 12.5, ink, true)
        };
        T.Bind(tag, Border.BackgroundProperty, fill);
        return tag;
    }

    private async Task PickFactors(Page destination, int? group = null)
    {
        if (TopLevel.GetTopLevel(this) is not Window owner || current == null) return;
        var white = destination == Page.Goals;
        var title = white ? group == null ? "添加白因子组" : $"向第 {group + 1} 组添加备选" : "添加评分因子";
        var dialog = Dialog(owner, title, Math.Clamp(owner.Bounds.Height - 52, 490, 615));
        var search = new TextBox { Name = "FactorSearch", Watermark = "按名称搜索，可多选" };
        var kinds = new[] { "全部", "蓝因子", "红因子", "绿因子", "白因子" };
        var category = new ComboBox { Name = "FactorKind", ItemsSource = kinds, SelectedIndex = white ? 4 : 0, IsEnabled = !white, Width = 120 };
        var results = new ListBox
        {
            Name = "FactorMatches", SelectionMode = SelectionMode.Multiple | SelectionMode.Toggle,
            ItemTemplate = new FuncDataTemplate<Factor>((f, _) => f == null ? null :
                Columns("Auto,*", TypeTag(f.Kind, f.Kind), Text(f.Name)))
        };
        var hint = Text("", 13, T.Sub);
        var custom = new TextBox { Name = "FactorCustomName", Watermark = "库外因子可填写游戏中的完整名称", MaxLength = 153 };
        var cancel = MakeButton("FactorCancel", "取消");
        var confirm = MakeButton("FactorConfirm", "添加", true);
        var chosen = new HashSet<string>();
        var used = white ? WhiteKeys().Select(Identity).ToHashSet() : Weights.Select(t => (string)t["key"]!).ToHashSet();
        var candidates = factors.Values.Where(f => white ? f.Key.StartsWith("white:", StringComparison.Ordinal)
            && !used.Contains(Identity(f.Key)) : !used.Contains(f.Key)).ToArray();
        var selecting = false;
        void Update()
        {
            var hasCustom = !string.IsNullOrWhiteSpace(custom.Text);
            confirm.IsEnabled = chosen.Count > 0 || hasCustom;
            hint.Text = $"已选 {chosen.Count + (hasCustom ? 1 : 0)} 项 · " +
                (white ? "已在其他组的白因子不再列出" : "已评分的因子不再列出");
        }
        void Search()
        {
            var kind = category.SelectedIndex;
            var visible = candidates.Where(x => (kind <= 0 || x.Kind == kinds[kind]) &&
                x.Name.Contains(search.Text?.Trim() ?? "", StringComparison.OrdinalIgnoreCase)).ToArray();
            selecting = true;
            try
            {
                results.ItemsSource = visible;
                foreach (var match in visible.Where(x => chosen.Contains(x.Key)))
                    if (!results.SelectedItems!.Contains(match)) results.SelectedItems.Add(match);
            }
            finally { selecting = false; }
            Update();
        }
        results.SelectionChanged += (_, args) =>
        {
            if (selecting) return;
            foreach (var removed in args.RemovedItems.OfType<Factor>()) chosen.Remove(removed.Key);
            foreach (var added in args.AddedItems.OfType<Factor>()) chosen.Add(added.Key);
            Update();
        };
        search.TextChanged += (_, _) => Search();
        category.SelectionChanged += (_, _) => Search();
        custom.TextChanged += (_, _) => Update();
        cancel.Click += (_, _) => dialog.Close(false);
        confirm.Click += (_, _) => dialog.Close(true);
        cancel.IsCancel = true;
        dialog.Content = new Border { Padding = new Thickness(18), Child = Vertical("Auto,*,Auto,Auto",
            Columns("*,Auto", search, category), results, custom, Columns("*,Auto", hint, End(cancel, confirm))) };
        Search();
        if (!await dialog.ShowDialog<bool>(owner)) return;
        if (!string.IsNullOrWhiteSpace(custom.Text))
        {
            var text = custom.Text.Trim();
            var match = factors.Values.FirstOrDefault(f => (!white || f.Kind == "白因子") && f.Name == text);
            chosen.Add(match?.Key ?? "custom:" + text);
        }
        if (white) AddWhite(chosen, group, false);
        else AddScores(chosen);
    }

    private Button ImportButton(bool white)
    {
        var import = MakeButton(white ? "GoalImportWhites" : "HarvestImportWhites", "从技能清单导入");
        import.IsEnabled = sources.Count > 0;
        ToolTip.SetTip(import, sources.Count > 0 ? "按技能对应的白因子去重。已有设置保持不变。" : "请先保存一份包含可用白因子的技能清单。");
        import.Click += async (_, _) =>
        {
            if (TopLevel.GetTopLevel(this) is not Window owner) return;
            var window = Dialog(owner, "从技能清单导入白因子", white ? 310 : 245);
            var source = new ComboBox
            {
                Name = "HarvestWhiteSource", ItemsSource = sources, SelectedIndex = 0,
                HorizontalAlignment = HorizontalAlignment.Stretch
            };
            var placement = new ComboBox
            {
                Name = "WhiteGroupPlacement", IsVisible = white, SelectedIndex = 0,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                ItemsSource = new[] { "每项单独成组", "合为一组，任一项命中即可" }
                    .Concat(Enumerable.Range(1, WhiteGroups?.Count ?? 0).Select(n => $"加入第 {n} 组")).ToArray()
            };
            var cancel = MakeButton("FactorCancel", "取消");
            var accept = MakeButton("FactorConfirmImport", "导入", true);
            cancel.IsCancel = true;
            cancel.Click += (_, _) => window.Close(false);
            accept.Click += (_, _) => window.Close(true);
            window.Content = new StackPanel { Margin = new Thickness(18), Spacing = 13, Children =
            {
                Text("技能清单", 15, T.Text, true), source, placement,
                Text("提取全部档位中的白因子，排除禁买项。相同因子只加一次，保留已设置的星级和分数。", 13, T.Sub),
                End(cancel, accept)
            }};
            if (!await window.ShowDialog<bool>(owner) || source.SelectedItem is not WhiteSource list) return;
            if (white) AddWhite(list.Keys, placement.SelectedIndex < 2 ? null : placement.SelectedIndex - 2, placement.SelectedIndex == 0);
            else AddScores(list.Keys);
        };
        return import;
    }
}
