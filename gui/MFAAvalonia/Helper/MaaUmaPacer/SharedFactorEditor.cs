using System;
using System.Collections.Generic;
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

/// <summary>Edits a working copy of named profiles, never a consumer's selection or spending limits.</summary>
public sealed partial class SharedFactorEditor : UserControl
{
    private readonly JObject store;
    private readonly Dictionary<string, Factor> factors;
    private readonly Dictionary<string, string> skillFactors;
    private readonly List<WhiteSource> sources;
    private readonly ComboBox profiles = new()
    {
        Name = "HarvestEditFactor", HorizontalAlignment = HorizontalAlignment.Stretch, PlaceholderText = "尚无因子方案"
    };
    private readonly TextBox name = new() { Name = "FactorProfileName", Watermark = "方案名称", MaxLength = 160 };
    private readonly Button create = MakeButton("HarvestNewFactor", "＋ 新建");
    private readonly Button copy = MakeButton("FactorCopy", "复制");
    private readonly Button delete = MakeButton("FactorDelete", "删除");
    private readonly Button goalsTab = MakeButton("FactorGoalsTab", "达标条件");
    private readonly Button scoreTab = MakeButton("FactorScoreTab", "未达标时评分");
    private readonly TextBlock summary = Text("", 13, T.Sub);
    private readonly TextBlock message = Text("", 13, T.Warn);
    private readonly ContentControl editor = new()
    {
        HorizontalContentAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Stretch
    };
    private readonly Grid tabs;
    private JObject? current;
    private enum Page { Goals, Scores }
    private Page page;
    private bool loading;
    private JArray Profiles => (JArray)store["factors"]!;
    private JArray Weights => (JArray)current!["weights"]!;
    private JArray StarWeights => (JArray)current!["star_weights"]!;
    private JObject? Conditions => current?["requirements"] as JObject;
    private bool SelectedByDaily => SelectedId != null && (string?)store["selection"]?["factor_profile_id"] == SelectedId;
    public string? SelectedId => (string?)current?["id"];

    public SharedFactorEditor(JObject store, JObject catalog, string? selectedId = null)
    {
        Name = "SharedFactorEditor";
        T.Install(this);
        T.Bind(this, BackgroundProperty, T.Bg);
        this.store = (JObject)store.DeepClone();
        if (this.store["factors"] is not JArray || catalog["factors"] is not JArray rows)
            throw new FormatException("因子目录或方案无法读取。");
        factors = rows.OfType<JObject>().Select(row => new Factor((string)row["key"]!, (string)row["name"]!, (string)row["kind"]!))
            .ToDictionary(f => f.Key, StringComparer.Ordinal);
        skillFactors = (catalog["skills"] as JArray ?? new JArray()).OfType<JObject>()
            .Where(s => s["id"]?.Type == JTokenType.String && s["factor_key"]?.Type == JTokenType.String)
            .ToDictionary(s => (string)s["id"]!, s => (string)s["factor_key"]!, StringComparer.Ordinal);
        sources = WhiteSources();

        var root = new Grid { RowDefinitions = new("Auto,Auto,*,Auto"), RowSpacing = 10 };
        var management = Columns("1.1*,*,Auto,Auto,Auto", profiles, name, create, copy, delete);
        root.Children.Add(management);
        tabs = Columns("Auto,Auto,*", goalsTab, scoreTab, summary);
        summary.HorizontalAlignment = HorizontalAlignment.Right;
        Grid.SetRow(tabs, 1);
        Grid.SetRow(editor, 2);
        Grid.SetRow(message, 3);
        message.Name = "FactorFeedback";
        message.IsVisible = false;
        summary.Name = "FactorSummary";
        root.Children.Add(tabs);
        root.Children.Add(editor);
        root.Children.Add(message);
        Content = root;

        profiles.ItemTemplate = new FuncDataTemplate<JObject>((item, _) =>
        {
            var caption = Text((string?)item?["name"] ?? "", 14, T.Text, true);
            caption.TextWrapping = TextWrapping.NoWrap;
            caption.TextTrimming = TextTrimming.CharacterEllipsis;
            return caption;
        });
        profiles.SelectionChanged += (_, _) =>
        {
            if (!loading && profiles.SelectedItem is JObject profile) SelectProfile(profile);
        };
        name.PropertyChanged += (_, e) =>
        {
            if (!loading && current != null && e.Property == TextBox.TextProperty)
                current["name"] = name.Text?.Trim() ?? "";
        };
        name.LostFocus += (_, _) =>
        {
            if (current != null) RefreshNames();
        };
        create.Click += (_, _) => AddProfile(false);
        copy.Click += (_, _) => AddProfile(true);
        delete.Click += async (_, _) =>
        {
            if (current == null || SelectedByDaily || TopLevel.GetTopLevel(this) is not Window owner) return;
            if (!await SharedSkillWorkspace.Confirm(owner, "删除因子方案", $"从本次编辑中删除「{current["name"]}」？保存后生效。", "删除"))
                return;
            current.Remove();
            SelectProfile(Profiles.OfType<JObject>().FirstOrDefault());
        };
        goalsTab.Click += (_, _) => ShowPage(Page.Goals);
        scoreTab.Click += (_, _) => ShowPage(Page.Scores);
        var id = selectedId ?? (string?)store["selection"]?["factor_profile_id"];
        SelectProfile(Profiles.OfType<JObject>().FirstOrDefault(row => (string?)row["id"] == id)
                      ?? Profiles.OfType<JObject>().FirstOrDefault());
    }

    private void SelectProfile(JObject? profile)
    {
        current = profile;
        RefreshNames();
        loading = true;
        name.Text = (string?)current?["name"] ?? "";
        loading = false;
        tabs.IsVisible = name.IsEnabled = profiles.IsEnabled = current != null;
        create.IsEnabled = Profiles.Count < 100;
        copy.IsEnabled = current != null && create.IsEnabled;
        delete.IsEnabled = current != null && !SelectedByDaily;
        ToolTip.SetTip(delete, SelectedByDaily ? "收菜正在使用此方案，请先在收菜设置中更换方案。" : null);
        ShowPage(page);
    }

    private void RefreshNames()
    {
        loading = true;
        try
        {
            profiles.ItemsSource = Profiles.OfType<JObject>().ToArray();
            profiles.SelectedItem = current;
        }
        finally { loading = false; }
    }

    private void AddProfile(bool clone)
    {
        if (Profiles.Count >= 100 || (clone && current == null)) return;
        var row = clone ? (JObject)current!.DeepClone()
            : new JObject { ["star_weights"] = new JArray(1, 2, 3), ["weights"] = new JArray() };
        row["id"] = Guid.NewGuid().ToString("N");
        var stem = clone ? (string?)current!["name"] + " 副本" : "新因子方案";
        if (stem.Length > 150) stem = stem[..150];
        var names = Profiles.OfType<JObject>().Select(obj => (string?)obj["name"]).ToHashSet(StringComparer.OrdinalIgnoreCase);
        var unique = stem;
        for (int i = 2; names.Contains(unique); i++) unique = stem + " " + i;
        row["name"] = unique;
        Profiles.Add(row);
        if (!clone) page = Page.Goals;
        SelectProfile(row);
        name.Focus();
        name.SelectAll();
    }

    private void ShowPage(Page next)
    {
        Feedback("");
        if (current == null)
        {
            var add = MakeButton("FactorStart", "＋ 新建因子方案", true);
            add.Click += (_, _) => AddProfile(false);
            add.HorizontalAlignment = HorizontalAlignment.Center;
            editor.Content = T.Card(new StackPanel
            {
                Spacing = 12, VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Center,
                Children =
                {
                    Text("先新建一份因子方案", 19, T.Text, true),
                    Text("设定合格条件，也可只比较未达标时的得分。", 14, T.Sub), add
                }
            });
            return;
        }
        page = next;
        foreach (var (tab, target) in new[] { (goalsTab,Page.Goals), (scoreTab,Page.Scores) })
        {
            var selected = page == target;
            T.Bind(tab, Button.BorderBrushProperty, selected ? T.Accent : T.Line);
            T.Bind(tab, Button.ForegroundProperty, selected ? T.Accent : T.Sub);
            T.Bind(tab, Button.BackgroundProperty, selected ? T.AccentSoft : T.Panel);
        }
        editor.Content = page == Page.Scores ? ScoresPage() : GoalsPage();
        UpdateSummary();
    }

    private void UpdateSummary()
    {
        var kinds = Conditions?.Count ?? 0;
        var scope = FactorPlanPicker.WhiteOnly(current!)
            ? $"仅白因子 {FactorPlanPicker.ScoredRows(current!).Count()} 项" : $"{Weights.Count} 项评分";
        summary.Text = (SelectedByDaily ? "收菜已选  ·  " : "") +
            (kinds == 0 ? "未设达标条件" : $"{kinds} 类条件") + $"  ·  {scope}" +
            (current?["designated_factor"]?.ToString() is { Length: > 0 } key ? $"  ·  指定 {Resolve(key).Name}" : "");
    }

    private void Feedback(string detail)
    {
        message.Text = detail;
        message.IsVisible = detail.Length > 0;
    }

    public JObject ReadStore()
    {
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var row in Profiles.OfType<JObject>())
        {
            var title = ((string?)row["name"] ?? "").Trim();
            if (title.Length == 0 || !names.Add(title))
                throw new FormatException("请为每个因子方案填写不同的名称。");
            if (row["score_scope"] != null && !FactorPlanPicker.WhiteOnly(row))
                throw new FormatException($"「{title}」评分范围无效。");
            var multipliers = ValidateThree(row["star_weights"], title);
            if (multipliers[0] > multipliers[1] || multipliers[1] > multipliers[2])
                throw new FormatException($"「{title}」的星级倍率应从低到高排列。");
            foreach (var rule in ((JArray)row["weights"]!).OfType<JObject>())
            {
                var label = title + " · " + Resolve((string)rule["key"]!).Name;
                if (!ValidNumber(rule["weight"]))
                    throw new FormatException($"「{label}」的权重应为 0 到 1000000 的数字。");
                if (rule["scores"] != null) ValidateThree(rule["scores"], label);
            }
            ValidateWhite(row["requirements"]?["white"] as JObject, title);
            if (row["designated_factor"] is JToken designated)
            {
                var key = designated.ToString();
                if (string.IsNullOrWhiteSpace(key)) row.Remove("designated_factor");
                else if (!factors.ContainsKey(key) || !CanDesignate(key))
                    throw new FormatException($"「{title}」只能指定一个蓝因子或红因子。");
            }
        }
        return (JObject)store.DeepClone();
    }

    private static bool ValidNumber(JToken? item) =>
        item?.Type is JTokenType.Integer or JTokenType.Float && item.Value<double>() is >= 0 and <= 1000000;

    private static decimal[] ValidateThree(JToken? values, string label)
    {
        if (values is not JArray { Count: 3 } rows || !rows.All(ValidNumber))
            throw new FormatException($"「{label}」每档应为 0 到 1000000 的数字。");
        return rows.Select(t => t.Value<decimal>()).ToArray();
    }

    private static TextBlock Text(string text, double size = 14, string color = T.Text, bool bold = false)
    {
        var block = T.TextBlock(text, size, color);
        if (bold) block.FontWeight = FontWeight.SemiBold;
        return block;
    }

    private static Button MakeButton(string name, string label, bool primary = false)
    {
        var b = new Button { Name = name, Content = label, CornerRadius = new CornerRadius(8) };
        if (primary) T.Primary(b);
        else T.Secondary(b);
        b.Padding = new Thickness(11, 5);
        b.FontSize = 13;
        return b;
    }

    private static Grid Columns(string widths, params Control[] controls)
    {
        var grid = new Grid { ColumnDefinitions = new ColumnDefinitions(widths), ColumnSpacing = 8 };
        for (var i = 0; i < controls.Length; i++)
        {
            var control = controls[i];
            Grid.SetColumn(control, i);
            grid.Children.Add(control);
        }
        return grid;
    }

    private static ComboBox Stars(string name, int initial, Action<int> change)
    {
        var box = new ComboBox
        {
            Name = name, ItemsSource = new[] { "1 星起", "2 星起", "仅 3 星" },
            SelectedIndex = initial - 1, Width = 105, VerticalAlignment = VerticalAlignment.Center
        };
        box.SelectionChanged += (_, _) => { if (box.SelectedIndex >= 0) change(box.SelectedIndex + 1); };
        return box;
    }

    private static ScrollViewer Scroll(Control content) => new()
    {
        Content = content, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
        VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalContentAlignment = HorizontalAlignment.Stretch,
        Padding = new Thickness(0, 0, 6, 0)
    };
}
