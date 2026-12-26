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
    private sealed record WhiteTier(string Label, string[] Keys);
    private sealed record WhiteSource(string Title, WhiteTier[] Tiers, bool Legacy)
    {
        public override string ToString() => Title;
    }

    private Factor Resolve(string key) => factors.TryGetValue(key, out var row) ? row
        : new Factor(key, key[(key.IndexOf(':') + 1)..], "自定义");

    private List<WhiteSource> WhiteSources()
    {
        var choices = new List<WhiteSource>();
        string[] Map(IEnumerable<string> ids) => ids.Select(id => skillFactors.GetValueOrDefault(id)).OfType<string>()
            .Where(key => key.StartsWith("white:", StringComparison.Ordinal) && factors.ContainsKey(key))
            .Distinct(StringComparer.Ordinal).ToArray();

        void Add(string title, WhiteTier[] tiers, bool legacy = false)
        {
            var count = tiers.SelectMany(t => t.Keys).Distinct(StringComparer.Ordinal).Count();
            if (count > 0) choices.Add(new WhiteSource($"{title} · {count} 项", tiers, legacy));
        }

        foreach (var list in SharedSkillLibraryStore.Lists().OfType<JObject>())
        {
            // Map each tier independently. The T2 upgrade of a T0 skill must
            // remain importable even when T0 is unchecked.
            var avoid = (list["avoid"] as JArray ?? new JArray()).Values<string>().OfType<string>()
                .ToHashSet(StringComparer.Ordinal);
            var tiers = ((JArray)list["tiers"]!).OfType<JObject>().Select((tier, i) =>
            {
                var id = (string?)tier["id"];
                var code = id?.Length is > 1 and < 5 && id[0] == 'T' && id.Skip(1).All(char.IsDigit)
                    ? id : $"T{i}";
                var label = ((string?)tier["label"])?.Trim();
                var title = string.IsNullOrEmpty(label) || label == code ? code : $"{code}  {label}";
                var ids = ((JArray)tier["skills"]!).Values<string>().OfType<string>().Where(id => !avoid.Contains(id));
                return new WhiteTier(title, Map(ids));
            }).ToArray();
            Add($"共享 · {list["name"]}", tiers);
        }
        foreach (var list in (store["skills"] as JArray ?? new JArray()).OfType<JObject>())
        {
            var ids = list["skill_ids"]?.Values<string>().OfType<string>() ?? [];
            Add($"历史 · {list["name"]}", [new WhiteTier("历史清单", Map(ids))], legacy: true);
        }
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
        var whiteOnly = white || FactorPlanPicker.WhiteOnly(current);
        var title = white ? group == null ? "添加白因子组" : $"向第 {group + 1} 组添加备选" : "添加评分因子";
        var dialog = Dialog(owner, title, Math.Clamp(owner.Bounds.Height - 52, 490, 615));
        var search = new TextBox { Name = "FactorSearch", Watermark = "按名称搜索，可多选" };
        var kinds = new[] { "全部", "蓝因子", "红因子", "绿因子", "白因子" };
        var category = new ComboBox { Name = "FactorKind", ItemsSource = kinds, SelectedIndex = whiteOnly ? 4 : 0, IsEnabled = !whiteOnly, Width = 120 };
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
            && !used.Contains(Identity(f.Key)) : (!whiteOnly || f.Key.StartsWith("white:", StringComparison.Ordinal)) && !used.Contains(f.Key)).ToArray();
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
            var match = factors.Values.FirstOrDefault(f => (!whiteOnly || f.Kind == "白因子") && f.Name == text);
            chosen.Add(match?.Key ?? "custom:" + text);
        }
        if (white) AddWhite(chosen, group, false);
        else AddScores(chosen);
    }

    private string[] GroupPlacements() =>
        new[] { "每项单独成组", "合为一组，任一项命中即可" }
            .Concat(Enumerable.Range(1, WhiteGroups?.Count ?? 0).Select(n => $"加入第 {n} 组")).ToArray();

    private Button PasteWhiteButton(bool goals)
    {
        var button = MakeButton(goals ? "GoalPasteWhites" : "ScorePasteWhites", "粘贴导入");
        button.Click += async (_, _) =>
        {
            if (TopLevel.GetTopLevel(this) is not Window owner || current == null) return;
            var profile = current;
            var whiteFactors = factors.Values.Where(x => x.Key.StartsWith("white:", StringComparison.Ordinal)).ToArray();
            var used = goals ? WhiteKeys().Select(Identity).ToHashSet()
                : Weights.Select(x => (string)x["key"]!).ToHashSet();
            var result = await SharedTextImport.Whites(owner,
                goals ? SharedTextImport.Target.WhiteGroups : SharedTextImport.Target.WhiteScores,
                goals ? GroupPlacements() : ["按权重乘星级倍率", "按命中给固定分（各星同分）"],
                goals ? whiteFactors.Where(x => used.Contains(Identity(x.Key))).Select(x => x.Key) : used,
                whiteFactors.Select(x => (x.Key,x.Name)), skillFactors);
            if (result == null || !ReferenceEquals(current,profile)) return;
            if (goals)
            {
                AddWhite(result.Items.Select(x => x.Id),result.Destination < 2 ? null : result.Destination - 2,
                    result.Destination == 0);
                return;
            }
            var existing = Weights.OfType<JObject>().ToDictionary(x => (string)x["key"]!,StringComparer.Ordinal);
            var additions = result.Items.Count(item => !existing.ContainsKey(item.Id));
            if (Weights.Count + additions > 2000) { Feedback("每份方案最多 2000 个评分项。"); return; }
            foreach (var item in result.Items)
            {
                if (!existing.TryGetValue(item.Id,out var row))
                {
                    row = new JObject { ["key"]=item.Id,["min_stars"]=1 };
                    Weights.Add(row);
                }
                else if (item.Points == null) continue;
                var amount = item.Points ?? 10m;
                row["weight"] = amount;
                directDrafts.Remove(row);
                if (result.Fixed) row["scores"] = new JArray(amount,amount,amount);
                else row.Remove("scores");
            }
            ShowPage(Page.Scores);
            Feedback($"白因子评分新增 {additions} 项，更新 {result.Items.Length-additions} 项。保存方案后生效。");
        };
        return button;
    }

    private Button ImportButton(bool white)
    {
        var import = MakeButton(white ? "GoalImportWhites" : "HarvestImportWhites", "从技能清单导入");
        import.IsEnabled = sources.Count > 0;
        ToolTip.SetTip(import, sources.Count > 0 ? "按技能对应的白因子去重。已有设置保持不变。" : "请先保存一份包含可用白因子的技能清单。");
        import.Click += async (_, _) =>
        {
            if (TopLevel.GetTopLevel(this) is not Window owner) return;
            var window = Dialog(owner, "从技能清单导入白因子",
                Math.Clamp(owner.Bounds.Height - 54, 380, white ? 540 : 488));
            window.Name = "FactorTierImport";
            var source = new ComboBox
            {
                Name = "HarvestWhiteSource", ItemsSource = sources, SelectedIndex = 0,
                HorizontalAlignment = HorizontalAlignment.Stretch
            };
            var placement = new ComboBox
            {
                Name = "WhiteGroupPlacement", IsVisible = white, SelectedIndex = 0,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                ItemsSource = GroupPlacements()
            };
            var cancel = MakeButton("FactorCancel", "取消");
            var accept = MakeButton("FactorConfirmImport", "导入", true);
            var all = MakeButton("FactorTierAll", "全选");
            var none = MakeButton("FactorTierNone", "清空");
            var tierBox = new StackPanel { Name = "FactorTierPanel", Spacing = 6 };
            var tierHeading = Columns("*,Auto", Text("导入档位", 15, T.Text, true), End(all, none));
            var legacyHint = Text("历史清单没有档位，将导入可用的白因子。", 13, T.Sub);
            var count = Text("", 14, T.Text, true);
            count.Name = "FactorImportCount";
            var preview = Text("", 13, T.Sub);
            preview.Name = "FactorImportPreview";
            preview.TextWrapping = TextWrapping.Wrap;
            var checks = new List<(CheckBox Box, WhiteTier Tier)>();
            var existing = white ? WhiteKeys().Select(Identity).ToHashSet(StringComparer.Ordinal)
                : Weights.Select(x => (string)x["key"]!).ToHashSet(StringComparer.Ordinal);
            string[] additions = [];
            bool refreshing = false;
            void Preview()
            {
                if (refreshing) return;
                var selected = checks.Where(x => x.Box.IsChecked == true).SelectMany(x => x.Tier.Keys)
                    .DistinctBy(key => white ? Identity(key) : key, StringComparer.Ordinal).ToArray();
                additions = selected.Where(k => !existing.Contains(white ? Identity(k) : k)).ToArray();
                var duplicates = selected.Length - additions.Length;
                count.Text = $"选中 {selected.Length} 项  ·  已有 {duplicates} 项  ·  新增 {additions.Length} 项";
                preview.Text = selected.Length == 0 ? "请勾选至少一个有白因子的档位。"
                    : additions.Length == 0 ? "所选白因子都已存在，已有设置会保留。"
                    : string.Join("、", additions.Select(key => Resolve(key).Name));
                all.IsEnabled = checks.Any(x => x.Box.IsEnabled && x.Box.IsChecked != true);
                none.IsEnabled = checks.Any(x => x.Box.IsChecked == true);
                accept.IsEnabled = additions.Length > 0;
                accept.Content = additions.Length == 0 ? "导入" : $"导入 {additions.Length} 项";
            }
            void SelectAll(bool value)
            {
                refreshing = true;
                foreach (var (box, _) in checks) box.IsChecked = value && box.IsEnabled;
                refreshing = false;
                Preview();
            }
            void ShowTiers()
            {
                tierBox.Children.Clear();
                checks.Clear();
                var list = source.SelectedItem as WhiteSource;
                tierHeading.IsVisible = tierBox.IsVisible = list is { Legacy: false };
                legacyHint.IsVisible = list is { Legacy: true };
                if (list != null)
                {
                    for (var i = 0; i < list.Tiers.Length; i++)
                    {
                        var tier = list.Tiers[i];
                        var caption = Text($"{tier.Label}  ·  {tier.Keys.Length} 项", 14);
                        caption.TextWrapping = TextWrapping.NoWrap;
                        caption.TextTrimming = TextTrimming.CharacterEllipsis;
                        var box = new CheckBox
                        {
                            Name = $"FactorTier_{i}", Content = caption,
                            IsEnabled = tier.Keys.Length > 0, IsChecked = tier.Keys.Length > 0,
                            HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch
                        };
                        ToolTip.SetTip(box, tier.Keys.Length == 0 ? "该档没有可导入的白因子" : tier.Label);
                        box.IsCheckedChanged += (_, _) => Preview();
                        checks.Add((box, tier));
                    }
                    for (var i = 0; i < checks.Count; i += 2)
                    {
                        Control second = i + 1 < checks.Count ? checks[i + 1].Box : new Border();
                        tierBox.Children.Add(Columns("*,*", checks[i].Box, second));
                    }
                }
                Preview();
            }
            source.SelectionChanged += (_, _) => ShowTiers();
            all.Click += (_, _) => SelectAll(true);
            none.Click += (_, _) => SelectAll(false);
            cancel.IsCancel = true;
            cancel.Click += (_, _) => window.Close(false);
            accept.Click += (_, _) => { if (additions.Length > 0) window.Close(true); };
            var contents = new StackPanel { Spacing = 10, Children =
            {
                Text("技能清单", 15, T.Text, true), source, tierHeading, tierBox, legacyHint, placement,
                T.Card(new StackPanel { Spacing = 6, Children = { count, preview } }, 13),
                Text("禁买项已排除。跨档重复只计一次，已有星级和分数保持不变。", 13, T.Sub)
            }};
            window.Content = new Border { Padding = new Thickness(18),
                Child = Vertical("*,Auto", Scroll(contents), End(cancel, accept)) };
            ShowTiers();
            if (!await window.ShowDialog<bool>(owner) || additions.Length == 0) return;
            if (white) AddWhite(additions, placement.SelectedIndex < 2 ? null : placement.SelectedIndex - 2, placement.SelectedIndex == 0);
            else AddScores(additions);
        };
        return import;
    }
}
