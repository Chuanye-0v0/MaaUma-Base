using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

public sealed partial class SharedSkillLibraryView
{
    private readonly Grid workspace = new() { ColumnSpacing = 14 };
    private readonly Border browserBackdrop = new()
    {
        Background = new SolidColorBrush(Color.FromArgb(56, 13, 25, 40)), IsVisible = false
    };
    private readonly Button browse = Action("SkillListBrowse", "已保存 · 历史");
    private readonly TextBox browserQuery = new()
    {
        Name = "SkillListFind", Watermark = "搜索清单名或来源", FontSize = 13, MinHeight = 32
    };
    private readonly StackPanel savedRows = new() { Name = "SkillListSavedRows", Spacing = 5 };
    private readonly StackPanel historyRows = new() { Name = "SkillListHistoryRows", Spacing = 5 };
    private readonly TextBlock savedCount = Text("", 12, T.Sub);
    private readonly TextBlock historyCount = Text("", 12, T.Sub);
    private Border browser = null!;
    private JObject[] savedLists = [], historyLists = [];
    private bool sideBySide;
    private bool IsHistory { get; set; }
    private IEnumerable<string> SavedNames => savedLists.Select(l => (string)l["name"]!);

    private void BuildBrowser()
    {
        var pane = new Grid { RowDefinitions = new("Auto,Auto,Auto,Auto,Auto,*"), RowSpacing = 10 };
        var savedScroll = new ScrollViewer { Content = savedRows, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
        var historyScroll = new ScrollViewer { Content = historyRows, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
        pane.SizeChanged += (_, e) => savedScroll.MaxHeight = Math.Max(76, e.NewSize.Height * 0.40);
        var saved = Horizontal(7, Text("已保存", 14, T.Text, true), savedCount);
        var history = Horizontal(7, Text("历史清单", 14, T.Text, true), historyCount, Badge("只读", T.Sub, T.Panel2));
        var divider = new Border { Height = 1 };
        T.Bind(divider, Border.BackgroundProperty, T.Line);
        foreach (var control in new Control[] { browserQuery, saved, savedScroll, divider, history, historyScroll })
        {
            Grid.SetRow(control, pane.Children.Count);
            pane.Children.Add(control);
        }
        browser = T.Card(pane, 13);
        browser.Name = "SkillListBrowser";
        workspace.Children.Add(bodyScroll);
        workspace.Children.Add(browserBackdrop);
        workspace.Children.Add(browser);
        browserQuery.TextChanged += (_, _) => RenderBrowser();
        browse.Click += (_, _) => OpenBrowser(!browser.IsVisible);
        browserBackdrop.PointerPressed += (_, args) => { OpenBrowser(false); args.Handled = true; };
        KeyDown += (_, args) =>
        {
            if (args.Key != Key.Escape || !browserBackdrop.IsVisible) return;
            OpenBrowser(false);
            args.Handled = true;
        };
    }

    private void LayoutBrowser(bool wide)
    {
        sideBySide = wide;
        workspace.ColumnDefinitions = wide ? new ColumnDefinitions("226,*") : new ColumnDefinitions("*");
        Grid.SetColumn(bodyScroll, wide ? 1 : 0);
        browse.IsVisible = !wide;
        browser.HorizontalAlignment = wide ? HorizontalAlignment.Stretch : HorizontalAlignment.Left;
        browser.Width = wide ? double.NaN : 280;
        OpenBrowser(false);
    }

    private void OpenBrowser(bool open)
    {
        browser.IsVisible = sideBySide || open;
        browserBackdrop.IsVisible = !sideBySide && open;
        if (browserBackdrop.IsVisible) browserQuery.Focus();
    }

    private void ReadLists()
    {
        savedLists = SharedSkillLibraryStore.Lists().OfType<JObject>().ToArray();
        historyLists = SharedSkillHistory.Read().OfType<JObject>().ToArray();
        browse.Content = $"已保存 {savedLists.Length} · 历史 {historyLists.Length}  ▾";
        RenderBrowser();
    }

    private void RenderBrowser()
    {
        if (draft == null) return;
        var term = browserQuery.Text?.Trim() ?? "";
        void Section(JObject[] items, StackPanel rows, TextBlock count, bool history)
        {
            rows.Children.Clear();
            for (var i = 0; i < items.Length; i++)
            {
                var entry = items[i];
                if (term.Length > 0 && !$"{entry["name"]} {entry["source"]}".Contains(term, StringComparison.OrdinalIgnoreCase))
                    continue;
                rows.Children.Add(ListItem(entry, i, history));
            }
            count.Text = term.Length > 0 ? $"{rows.Children.Count} / {items.Length}" : items.Length.ToString();
            if (rows.Children.Count > 0) return;
            var note = term.Length > 0 ? "没有匹配的清单。" : history
                ? "以前的育成、收菜清单和保存记录会显示在这里。"
                : "还没有保存的清单。可新建、导入，或从历史清单保存副本。";
            rows.Children.Add(Text(note, 12.5, T.Sub));
        }
        Section(savedLists, savedRows, savedCount, false);
        Section(historyLists, historyRows, historyCount, true);
    }

    private Border ListItem(JObject entry, int index, bool history)
    {
        var name = (string)entry["name"]!;
        var source = (string?)entry["source"];
        var active = history == IsHistory && (string?)entry["id"] == (string?)draft["id"];
        var count = entry["tiers"]!.Sum(t => (t["skills"] as JArray)?.Count ?? 0);
        var banned = (entry["avoid"] as JArray)?.Count ?? 0;
        var titleText = Text(name, 14, active ? T.Accent : T.Text, true);
        Trim(titleText);
        var heading = Line("*,Auto", titleText, Text(active ? "✓" : "", 14, T.Accent, true));
        var info = $"{count} 项技能" + (banned > 0 ? $" · {banned} 项禁买" : "");
        var details = new StackPanel
        {
            IsHitTestVisible = false, Spacing = 3, Margin = new Thickness(10, 7),
            Children = { heading, Text(info, 12, T.Sub) }
        };
        if (!string.IsNullOrEmpty(source))
        {
            var caption = Text(source, 12, T.Mute);
            Trim(caption);
            details.Children.Add(caption);
        }
        var button = Flat((history ? "SkillListHistory" : "SkillListSaved") + index, "");
        button.Height = double.NaN;
        button.HorizontalAlignment = HorizontalAlignment.Stretch;
        button.VerticalAlignment = VerticalAlignment.Stretch;
        button.Padding = default;
        AutomationProperties.SetName(button, name + " · " + info);
        ToolTip.SetTip(button, string.IsNullOrEmpty(source) ? name : name + "\n" + source);
        button.Click += async (_, _) => await ShowEntry(entry, history);
        var card = new Border
        {
            Name = button.Name + "Card",
            CornerRadius = new CornerRadius(9),
            BorderThickness = new Thickness(1),
            Child = new Grid { Children = { button, details } }
        };
        T.Bind(card, Border.BorderBrushProperty, active ? T.Accent : T.Line);
        T.Bind(card, Border.BackgroundProperty, active ? T.AccentSoft : T.Panel);
        return card;
    }

    private async Task ShowEntry(JObject entry, bool history)
    {
        if (history == IsHistory && (string?)entry["id"] == (string?)draft["id"])
        {
            OpenBrowser(false);
            return;
        }
        if (!await DiscardChanges()) return;
        LoadDraft(entry, history: history);
    }

    private void SaveHistoryCopy()
    {
        if (!IsHistory) return;
        var clone = new JObject
        {
            ["id"] = Guid.NewGuid().ToString("N"),
            ["name"] = SharedSkillLibraryStore.Unused(draft["name"] + " 副本", SavedNames),
            ["tiers"] = Tiers.DeepClone(),
            ["avoid"] = draft["avoid"]!.DeepClone(),
        };
        TryWork(() =>
        {
            SharedSkillLibraryStore.Write(null, clone);
            ReadLists();
            browserQuery.Text = "";
            LoadDraft(clone);
            Feedback($"已保存「{clone["name"]}」，可直接编辑。历史来源未修改。");
        });
    }
}
