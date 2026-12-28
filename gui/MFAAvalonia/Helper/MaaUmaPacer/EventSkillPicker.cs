using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.VisualTree;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public enum EventSkillPickerMode
{
    PriorityList,
    ExcludeChips
}

public sealed record EventSkillChoice(
    string Id,
    string Name,
    string Description,
    string DbId,
    string Rarity = "",
    string SkillType = "")
{
    public string Label => Name + (string.IsNullOrEmpty(DbId) ? " · " + Id : " · " + DbId);
    public override string ToString() => Label;
}

/// <summary>Edits skill priority lists or exclusion chip sets; candidate IDs never request immediate purchases.</summary>
public sealed class EventSkillPicker : StackPanel
{
    private static readonly DataFormat<string> DragDataFormat = DataFormat.CreateStringApplicationFormat("UmaCutPanel.EventSkillPicker.DragRow");

    internal static readonly IReadOnlyDictionary<string, string> Aliases =
        new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["斗志昂扬"] = "斗志高昂",
            ["王手"] = "将军",
            ["弧线的教授"] = "弧线大师",
            ["弯道教授"] = "弧线大师",
            ["教授"] = "弧线大师",
            ["地固"] = "打基础",
            ["出闸"] = "专注力",
            ["金出闸"] = "专心一意",
            ["先手必胜"] = "先发制人",
            ["好转一息"] = "喘口气",
            ["金弯回"] = "圆弧艺术家",
            ["弯回"] = "弯道恢复○",
            ["直回"] = "直线恢复",
            ["垂马"] = "回避失速优俊少女",
        };

    private readonly IReadOnlyList<EventSkillChoice> catalog;
    private readonly EventSkillPickerMode mode;
    private readonly Dictionary<string, EventSkillChoice> byId;
    private readonly Dictionary<string, EventSkillChoice> byName;
    private readonly HashSet<string> duplicateNames;
    private readonly JArray values = new();
    private readonly TextBox search;
    private readonly ListBox results;
    private readonly Border resultsCard;
    private readonly TextBlock searchStatus;
    private readonly StackPanel listPanel;
    private readonly WrapPanel chipsPanel;
    private readonly TextBlock emptyHint;
    private readonly string dragScope = Guid.NewGuid().ToString("N");

    public event Action? Changed;
    /// <summary>Raised before <see cref="Changed"/> when the user adds a skill via search/Enter/click.</summary>
    public event Action<string, string>? SkillAdded;

    public JArray Values => (JArray)values.DeepClone();
    public int Count => values.Count;
    public string DisplayText => string.Join("\n", values.Select(DisplayValue));

    public EventSkillPicker(string name, IReadOnlyList<EventSkillChoice> catalog, EventSkillPickerMode mode = EventSkillPickerMode.PriorityList)
    {
        Name = name;
        Spacing = 8;
        this.catalog = catalog;
        this.mode = mode;
        PacerPolishTheme.Install(this);

        byId = catalog.GroupBy(row => row.Id, StringComparer.Ordinal)
            .ToDictionary(group => group.Key, group => group.First(), StringComparer.Ordinal);
        byName = catalog.GroupBy(row => row.Name, StringComparer.Ordinal)
            .ToDictionary(group => group.Key, group => group.First(), StringComparer.Ordinal);
        duplicateNames = catalog.GroupBy(row => row.Name, StringComparer.Ordinal)
            .Where(group => group.Select(row => row.Id).Distinct(StringComparer.Ordinal).Skip(1).Any())
            .Select(group => group.Key).ToHashSet(StringComparer.Ordinal);

        search = new TextBox
        {
            Name = name + "Search",
            MinHeight = 36,
            FontSize = 14,
            VerticalContentAlignment = VerticalAlignment.Center,
            Watermark = mode == EventSkillPickerMode.PriorityList
                ? "搜索技能名、简称/黑话或编号（如：王手、地固、教授、出闸），回车或点击候选加入末尾"
                : "搜索要排除的技能名、简称或编号（如：777、准备突围），回车或点击候选加入"
        };

        results = new ListBox
        {
            Name = name + "Results",
            MaxHeight = 220,
            Background = Brushes.Transparent,
            BorderThickness = new Thickness(0)
        };
        results.ItemTemplate = new FuncDataTemplate<EventSkillChoice>((row, _) =>
        {
            if (row == null) return new Border();
            var title = PacerPolishTheme.TextBlock(row.Name, 14);
            title.FontWeight = FontWeight.SemiBold;
            title.TextTrimming = TextTrimming.CharacterEllipsis;

            var topLine = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 6,
                VerticalAlignment = VerticalAlignment.Center,
                Children = { title }
            };
            AppendSkillTags(topLine.Children, row);
            if (!string.IsNullOrEmpty(row.DbId))
            {
                var db = PacerPolishTheme.TextBlock("#" + row.DbId, 11.5, PacerPolishTheme.Mute);
                db.VerticalAlignment = VerticalAlignment.Center;
                topLine.Children.Add(db);
            }

            var contentStack = new StackPanel { Spacing = 2, Children = { topLine } };
            if (!string.IsNullOrWhiteSpace(row.Description))
            {
                var desc = PacerPolishTheme.TextBlock(row.Description, 12, PacerPolishTheme.Sub);
                desc.MaxLines = 1;
                desc.TextTrimming = TextTrimming.CharacterEllipsis;
                contentStack.Children.Add(desc);
            }

            var clickBtn = new Button
            {
                Content = contentStack,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                Background = Brushes.Transparent,
                BorderThickness = new Thickness(0),
                Padding = new Thickness(8, 5),
                CornerRadius = new CornerRadius(6),
                Cursor = new Cursor(StandardCursorType.Hand)
            };
            clickBtn.Click += (_, _) => AddChoice(row);
            return clickBtn;
        });

        resultsCard = new Border
        {
            Name = name + "ResultsCard",
            CornerRadius = new CornerRadius(8),
            BorderThickness = new Thickness(1),
            Padding = new Thickness(4),
            IsVisible = false,
            Child = results
        };
        PacerPolishTheme.Bind(resultsCard, Border.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(resultsCard, Border.BorderBrushProperty, PacerPolishTheme.Line);

        searchStatus = PacerPolishTheme.TextBlock("", 12.5, PacerPolishTheme.Mute);
        searchStatus.Name = name + "SearchStatus";
        searchStatus.IsVisible = false;

        emptyHint = PacerPolishTheme.TextBlock(
            mode == EventSkillPickerMode.PriorityList
                ? "尚未添加技能，可在上方搜索添加。"
                : "没有排除任何技能。",
            PacerPolishTheme.HintSize,
            PacerPolishTheme.Mute);
        emptyHint.Name = name + "Empty";
        emptyHint.Margin = new Thickness(2, 4);

        listPanel = new StackPanel
        {
            Name = name + "List",
            Spacing = 6,
            IsVisible = false
        };

        chipsPanel = new WrapPanel
        {
            Name = name + "Chips",
            Orientation = Orientation.Horizontal,
            IsVisible = false
        };

        Children.Add(search);
        Children.Add(resultsCard);
        Children.Add(searchStatus);
        Children.Add(emptyHint);
        if (mode == EventSkillPickerMode.PriorityList)
            Children.Add(listPanel);
        else
            Children.Add(chipsPanel);

        search.TextChanged += (_, _) => Filter();
        search.KeyDown += Search_KeyDown;
        results.DoubleTapped += (_, _) => AddSelected();

        Filter();
        RenderItems();
    }

    private void Search_KeyDown(object? sender, KeyEventArgs e)
    {
        if (e.Key == Key.Enter)
        {
            e.Handled = true;
            AddSelected();
        }
        else if (e.Key == Key.Down && resultsCard.IsVisible && results.ItemCount > 0)
        {
            e.Handled = true;
            results.SelectedIndex = Math.Min(results.ItemCount - 1, Math.Max(0, results.SelectedIndex + 1));
        }
        else if (e.Key == Key.Up && resultsCard.IsVisible && results.ItemCount > 0)
        {
            e.Handled = true;
            results.SelectedIndex = Math.Max(0, results.SelectedIndex - 1);
        }
        else if (e.Key == Key.Escape && !string.IsNullOrEmpty(search.Text))
        {
            e.Handled = true;
            search.Text = "";
        }
    }

    public void SetValues(JToken? value)
    {
        values.RemoveAll();
        if (value is JArray array)
            foreach (var item in array) values.Add(item.DeepClone());
        else if (value?.Type == JTokenType.String)
            foreach (var line in ((string?)value ?? "").Split('\n'))
            {
                var item = line.TrimEnd('\r');
                if (!string.IsNullOrWhiteSpace(item)) values.Add(item);
            }
        RenderItems();
    }

    public string FormatDisplay(string raw) => DisplayValue(new JValue(raw));

    public bool RemoveMatching(string rawOrId, out string? removedDisplayName)
    {
        removedDisplayName = null;
        var key = CanonicalKey(rawOrId);
        if (string.IsNullOrEmpty(key)) return false;
        var removed = false;
        for (int i = values.Count - 1; i >= 0; i--)
        {
            if (IsSameSkill(values[i], rawOrId))
            {
                removedDisplayName ??= DisplayValue(values[i]);
                values.RemoveAt(i);
                removed = true;
            }
        }
        if (removed)
            RenderItems();
        return removed;
    }

    public bool AppendValue(string rawOrId, bool raiseChanged = false)
    {
        var clean = rawOrId.Trim();
        if (string.IsNullOrEmpty(clean) || AlreadySelected(clean)) return false;
        values.Add(clean);
        RenderItems();
        if (raiseChanged) Changed?.Invoke();
        return true;
    }

    public bool MoveItem(int fromIndex, int toIndex)
    {
        if (fromIndex < 0 || fromIndex >= values.Count || toIndex < 0 || toIndex >= values.Count || fromIndex == toIndex)
            return false;
        var item = values[fromIndex];
        values.RemoveAt(fromIndex);
        values.Insert(toIndex, item);
        RenderItems();
        Changed?.Invoke();
        return true;
    }

    private EventSkillChoice? ResolveChoice(string raw)
    {
        var clean = raw.Trim();
        if (string.IsNullOrEmpty(clean)) return null;
        if (byId.TryGetValue(clean, out var exact)) return exact;
        if (!clean.StartsWith("cn:", StringComparison.Ordinal) && byId.TryGetValue("cn:" + clean, out var cnPrefixed))
            return cnPrefixed;
        if (byName.TryGetValue(clean, out var named)) return named;
        return null;
    }

    private string CanonicalKey(string raw)
    {
        var clean = raw.Trim();
        if (string.IsNullOrEmpty(clean)) return "";
        if (byId.TryGetValue(clean, out var exact)) return StripCnPrefix(exact.Id);
        return StripCnPrefix(clean);
    }

    private static string StripCnPrefix(string s) =>
        s.StartsWith("cn:", StringComparison.OrdinalIgnoreCase) ? s[3..] : s;

    private bool IsSameSkill(JToken existing, string candidateRaw)
    {
        var existingRaw = existing.Type == JTokenType.String ? (string?)existing ?? "" : existing.ToString();
        if (string.Equals(existingRaw, candidateRaw, StringComparison.Ordinal)) return true;
        return string.Equals(CanonicalKey(existingRaw), CanonicalKey(candidateRaw), StringComparison.OrdinalIgnoreCase);
    }

    private string DisplayValue(JToken value)
    {
        var raw = value.Type == JTokenType.String ? (string?)value ?? "" : value.ToString();
        // Keep legacy names and unknown values intact. The existing backend owns normalization.
        var resolved = ResolveChoice(raw);
        if (resolved == null) return raw;
        return duplicateNames.Contains(resolved.Name) ? resolved.Name + " · " + resolved.Id : resolved.Name;
    }

    private void Filter()
    {
        var query = (search.Text ?? "").Trim();
        if (query.Length == 0)
        {
            results.ItemsSource = Array.Empty<EventSkillChoice>();
            resultsCard.IsVisible = false;
            if (catalog.Count == 0)
            {
                searchStatus.Text = "技能候选暂不可用，已保存的技能仍保留，可调整顺序或移除。";
                searchStatus.IsVisible = true;
            }
            else
            {
                searchStatus.Text = "";
                searchStatus.IsVisible = false;
            }
            return;
        }

        var aliasTargets = Aliases
            .Where(kv => kv.Key.Contains(query, StringComparison.OrdinalIgnoreCase))
            .Select(kv => kv.Value)
            .ToHashSet(StringComparer.OrdinalIgnoreCase);
        var matches = catalog.Where(row =>
            (row.Name + " " + row.Description + " " + row.DbId + " " + row.Id)
            .Contains(query, StringComparison.OrdinalIgnoreCase)
            || aliasTargets.Contains(row.Name)).ToArray();

        results.ItemsSource = matches.Take(40).ToArray();
        resultsCard.IsVisible = matches.Length > 0;
        results.SelectedIndex = matches.Length > 0 ? 0 : -1;
        if (matches.Length == 0)
        {
            searchStatus.Text = "没有匹配技能，请换一个关键词。";
            searchStatus.IsVisible = true;
        }
        else
        {
            searchStatus.Text = "";
            searchStatus.IsVisible = false;
        }
    }

    private void RenderItems()
    {
        var count = values.Count;
        emptyHint.IsVisible = count == 0;
        if (mode == EventSkillPickerMode.PriorityList)
            RenderPriorityRows();
        else
            RenderExcludeChips();
    }

    private void RenderPriorityRows()
    {
        listPanel.Children.Clear();
        listPanel.IsVisible = values.Count > 0;
        for (int i = 0; i < values.Count; i++)
        {
            var idx = i;
            var val = values[i];
            var raw = val.Type == JTokenType.String ? (string?)val ?? "" : val.ToString();
            var resolved = ResolveChoice(raw);
            var displayName = DisplayValue(val);

            var grip = PacerPolishTheme.TextBlock("⋮⋮", 13, PacerPolishTheme.Mute);
            grip.VerticalAlignment = VerticalAlignment.Center;
            grip.Cursor = new Cursor(StandardCursorType.Hand);
            ToolTip.SetTip(grip, "拖动调整顺位");

            var ordinal = PacerPolishTheme.TextBlock($"{idx + 1}", 13, idx == 0 ? PacerPolishTheme.Accent : PacerPolishTheme.Sub);
            ordinal.FontWeight = FontWeight.SemiBold;
            ordinal.MinWidth = 22;
            ordinal.TextAlignment = TextAlignment.Center;
            ordinal.VerticalAlignment = VerticalAlignment.Center;

            var nameBlock = PacerPolishTheme.TextBlock(displayName, 14.5, PacerPolishTheme.Text);
            nameBlock.TextWrapping = TextWrapping.NoWrap;
            nameBlock.TextTrimming = TextTrimming.CharacterEllipsis;
            nameBlock.VerticalAlignment = VerticalAlignment.Center;
            if (resolved != null && !string.IsNullOrWhiteSpace(resolved.Description))
                ToolTip.SetTip(nameBlock, $"{displayName}\n{resolved.Description}");

            var tags = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 4,
                VerticalAlignment = VerticalAlignment.Center
            };
            if (resolved != null)
                AppendSkillTags(tags.Children, resolved);

            var upBtn = SmallIconButton(Name + "MoveUp_" + idx, "↑", "上移", idx > 0, () => MoveItem(idx, idx - 1));
            var downBtn = SmallIconButton(Name + "MoveDown_" + idx, "↓", "下移", idx < values.Count - 1, () => MoveItem(idx, idx + 1));
            var delBtn = SmallIconButton(Name + "Remove_" + idx, "✕", "移除", true, () => RemoveAt(idx));

            var actions = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 4,
                VerticalAlignment = VerticalAlignment.Center,
                Children = { upBtn, downBtn, delBtn }
            };

            var rowGrid = new Grid
            {
                ColumnDefinitions = new("Auto,Auto,*,Auto,Auto"),
                ColumnSpacing = 8,
                VerticalAlignment = VerticalAlignment.Center
            };
            rowGrid.Children.Add(grip);
            Grid.SetColumn(ordinal, 1); rowGrid.Children.Add(ordinal);
            Grid.SetColumn(nameBlock, 2); rowGrid.Children.Add(nameBlock);
            Grid.SetColumn(tags, 3); rowGrid.Children.Add(tags);
            Grid.SetColumn(actions, 4); rowGrid.Children.Add(actions);

            var rowBorder = new Border
            {
                Name = Name + "Row_" + idx,
                CornerRadius = new CornerRadius(8),
                BorderThickness = new Thickness(1),
                Padding = new Thickness(10, 6),
                MinHeight = 40,
                Child = rowGrid
            };
            PacerPolishTheme.Bind(rowBorder, Border.BackgroundProperty, PacerPolishTheme.Panel2);
            var lineBinding = rowBorder.Bind(Border.BorderBrushProperty, new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension(PacerPolishTheme.Line));
            IDisposable? activeHighlight = null;

            DragDrop.SetAllowDrop(rowBorder, true);
            Point? dragStart = null;
            bool dragStarted = false;

            rowBorder.PointerPressed += (_, e) =>
            {
                if (e.GetCurrentPoint(rowBorder).Properties.IsLeftButtonPressed
                    && (e.Source as Visual)?.FindAncestorOfType<Button>() == null)
                {
                    dragStart = e.GetPosition(rowBorder);
                    dragStarted = false;
                }
                else
                {
                    dragStart = null;
                }
            };
            rowBorder.PointerReleased += (_, _) => { dragStart = null; dragStarted = false; };
            rowBorder.PointerMoved += async (_, e) =>
            {
                if (dragStart is not Point start || dragStarted) return;
                if (!e.GetCurrentPoint(rowBorder).Properties.IsLeftButtonPressed) { dragStart = null; return; }
                var pos = e.GetPosition(rowBorder);
                if (Math.Abs(pos.X - start.X) < 6 && Math.Abs(pos.Y - start.Y) < 6) return;
                dragStarted = true;
                var data = new DataTransfer();
                data.Add(DataTransferItem.Create(DragDataFormat, $"{dragScope}:{idx}"));
                await DragDrop.DoDragDropAsync(e, data, DragDropEffects.Move);
                dragStart = null;
                dragStarted = false;
            };
            rowBorder.AddHandler(DragDrop.DragOverEvent, (_, e) =>
            {
                if (TryParseDragIndex(e.DataTransfer, out var sourceIdx) && sourceIdx != idx)
                {
                    e.DragEffects = DragDropEffects.Move;
                    if (activeHighlight == null)
                    {
                        lineBinding.Dispose();
                        activeHighlight = rowBorder.Bind(Border.BorderBrushProperty, new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension(PacerPolishTheme.Accent));
                    }
                }
                else
                {
                    e.DragEffects = DragDropEffects.None;
                }
                e.Handled = true;
            });
            rowBorder.AddHandler(DragDrop.DragLeaveEvent, (_, _) =>
            {
                if (activeHighlight != null)
                {
                    activeHighlight.Dispose();
                    activeHighlight = null;
                    lineBinding = rowBorder.Bind(Border.BorderBrushProperty, new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension(PacerPolishTheme.Line));
                }
            });
            rowBorder.AddHandler(DragDrop.DropEvent, (_, e) =>
            {
                if (activeHighlight != null)
                {
                    activeHighlight.Dispose();
                    activeHighlight = null;
                    lineBinding = rowBorder.Bind(Border.BorderBrushProperty, new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension(PacerPolishTheme.Line));
                }
                if (TryParseDragIndex(e.DataTransfer, out var sourceIdx) && sourceIdx != idx)
                    MoveItem(sourceIdx, idx);
                e.Handled = true;
            });

            listPanel.Children.Add(rowBorder);
        }
    }

    private bool TryParseDragIndex(IDataTransfer data, out int sourceIdx)
    {
        sourceIdx = -1;
        if (data.TryGetValue(DragDataFormat) is not string payload) return false;
        var sep = payload.LastIndexOf(':');
        if (sep <= 0) return false;
        if (!string.Equals(payload[..sep], dragScope, StringComparison.Ordinal)) return false;
        return int.TryParse(payload[(sep + 1)..], out sourceIdx) && sourceIdx >= 0 && sourceIdx < values.Count;
    }

    private void RenderExcludeChips()
    {
        chipsPanel.Children.Clear();
        chipsPanel.IsVisible = values.Count > 0;
        for (int i = 0; i < values.Count; i++)
        {
            var idx = i;
            var val = values[i];
            var raw = val.Type == JTokenType.String ? (string?)val ?? "" : val.ToString();
            var resolved = ResolveChoice(raw);
            var displayName = DisplayValue(val);

            var label = PacerPolishTheme.TextBlock(displayName, 13.5, PacerPolishTheme.Text);
            label.TextWrapping = TextWrapping.NoWrap;
            label.VerticalAlignment = VerticalAlignment.Center;

            var removeBtn = new Button
            {
                Name = Name + "Remove_" + idx,
                Content = "✕",
                Width = 22,
                Height = 22,
                MinHeight = 0,
                Padding = new Thickness(0),
                CornerRadius = new CornerRadius(11),
                Background = Brushes.Transparent,
                BorderThickness = new Thickness(0),
                FontSize = 11,
                HorizontalContentAlignment = HorizontalAlignment.Center,
                VerticalContentAlignment = VerticalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
                Cursor = new Cursor(StandardCursorType.Hand)
            };
            PacerPolishTheme.Bind(removeBtn, Button.ForegroundProperty, PacerPolishTheme.Sub);
            ToolTip.SetTip(removeBtn, "取消排除");
            removeBtn.Click += (_, _) => RemoveAt(idx);

            var chip = new Border
            {
                Name = Name + "Chip_" + idx,
                CornerRadius = new CornerRadius(14),
                BorderThickness = new Thickness(1),
                Padding = new Thickness(10, 4, 5, 4),
                Margin = new Thickness(0, 0, 8, 8),
                Child = new StackPanel
                {
                    Orientation = Orientation.Horizontal,
                    Spacing = 5,
                    VerticalAlignment = VerticalAlignment.Center,
                    Children = { label, removeBtn }
                }
            };
            PacerPolishTheme.Bind(chip, Border.BackgroundProperty, PacerPolishTheme.Panel2);
            PacerPolishTheme.Bind(chip, Border.BorderBrushProperty, PacerPolishTheme.Line);
            if (resolved != null && !string.IsNullOrWhiteSpace(resolved.Description))
                ToolTip.SetTip(chip, $"{displayName}\n{resolved.Description}");

            chipsPanel.Children.Add(chip);
        }
    }

    private static Button SmallIconButton(string name, string symbol, string tip, bool enabled, Action onClick)
    {
        var btn = new Button
        {
            Name = name,
            Content = symbol,
            Width = 28,
            Height = 28,
            MinHeight = 0,
            IsEnabled = enabled,
            HorizontalContentAlignment = HorizontalAlignment.Center,
            VerticalContentAlignment = VerticalAlignment.Center
        };
        PacerPolishTheme.Secondary(btn);
        btn.FontSize = 13;
        btn.Padding = new Thickness(0);
        ToolTip.SetTip(btn, tip);
        btn.Click += (_, _) => onClick();
        return btn;
    }

    private static void AppendSkillTags(Controls target, EventSkillChoice row)
    {
        var (rarityText, rarityFg, rarityBg) = row.Rarity.ToLowerInvariant() switch
        {
            "gold" => ("金技", PacerPolishTheme.Warn, PacerPolishTheme.WarnSoft),
            "unique" => ("固有", PacerPolishTheme.Accent, PacerPolishTheme.AccentSoft),
            "normal" => ("白技", PacerPolishTheme.Sub, PacerPolishTheme.Panel),
            "story" => ("剧情", PacerPolishTheme.Sub, PacerPolishTheme.Panel),
            _ => ("", "", "")
        };
        if (!string.IsNullOrEmpty(rarityText))
            target.Add(TagPill(rarityText, rarityFg, rarityBg, borderNeeded: rarityBg == PacerPolishTheme.Panel));

        var typeText = row.SkillType.ToLowerInvariant() switch
        {
            "speed" => "速度",
            "acceleration" => "加速",
            "recovery" => "回复",
            "green" => "绿技",
            "debuff" => "干扰",
            _ => ""
        };
        if (!string.IsNullOrEmpty(typeText))
            target.Add(TagPill(typeText, PacerPolishTheme.Sub, PacerPolishTheme.Panel, borderNeeded: true));
    }

    private static Border TagPill(string text, string fgKey, string bgKey, bool borderNeeded)
    {
        var label = PacerPolishTheme.TextBlock(text, 11.5, fgKey);
        label.TextWrapping = TextWrapping.NoWrap;
        label.FontWeight = FontWeight.Medium;
        var pill = new Border
        {
            CornerRadius = new CornerRadius(5),
            Padding = new Thickness(6, 2),
            BorderThickness = new Thickness(borderNeeded ? 1 : 0),
            VerticalAlignment = VerticalAlignment.Center,
            Child = label
        };
        PacerPolishTheme.Bind(pill, Border.BackgroundProperty, bgKey);
        if (borderNeeded)
            PacerPolishTheme.Bind(pill, Border.BorderBrushProperty, PacerPolishTheme.Line);
        return pill;
    }

    private bool AlreadySelected(string id) => values.Any(value => IsSameSkill(value, id));

    private void AddSelected()
    {
        if (results.SelectedItem is EventSkillChoice row)
        {
            AddChoice(row);
        }
        else if (results.ItemsSource is IEnumerable<EventSkillChoice> items && items.FirstOrDefault() is EventSkillChoice first)
        {
            AddChoice(first);
        }
    }

    private void AddChoice(EventSkillChoice row)
    {
        var displayName = duplicateNames.Contains(row.Name) ? row.Name + " · " + row.Id : row.Name;
        if (AlreadySelected(row.Id))
        {
            if (!string.IsNullOrEmpty(search.Text)) search.Text = "";
            return;
        }
        values.Add(row.Id);
        if (!string.IsNullOrEmpty(search.Text))
            search.Text = "";
        RenderItems();
        SkillAdded?.Invoke(row.Id, displayName);
        Changed?.Invoke();
    }

    private void RemoveAt(int index)
    {
        if (index < 0 || index >= values.Count) return;
        values.RemoveAt(index);
        RenderItems();
        Changed?.Invoke();
    }

    public static IReadOnlyList<EventSkillChoice> LoadCatalog(string root, out string? error)
    {
        error = null;
        try
        {
            var appRoot = Path.GetFullPath(root);
            if (string.Equals(Path.GetFileName(Path.TrimEndingDirectorySeparator(appRoot)), "pacer", StringComparison.OrdinalIgnoreCase))
                appRoot = Path.GetDirectoryName(Path.TrimEndingDirectorySeparator(appRoot)) ?? appRoot;
            var path = Path.Combine(appRoot, "backend", "data", "harvest", "catalog.json");
            if (!File.Exists(path))
            {
                error = "未找到技能候选库；已保存的技能仍会保留。";
                return Array.Empty<EventSkillChoice>();
            }
            var plannerTypes = LoadPlannerTypeMap(appRoot);
            var data = JObject.Parse(File.ReadAllText(path));
            if ((int?)data["version"] != 1 || data["skills"] is not JArray skills)
                throw new InvalidDataException();
            var rows = new List<EventSkillChoice>();
            foreach (var item in skills.OfType<JObject>())
            {
                var id = (string?)item["id"];
                var name = (string?)item["name"];
                if (string.IsNullOrWhiteSpace(id) || string.IsNullOrWhiteSpace(name)) throw new InvalidDataException();
                var rarity = ((string?)item["rarity"] ?? "").Trim();
                var skillType = "";
                if (plannerTypes.TryGetValue(id, out var tById))
                    skillType = tById;
                else if (plannerTypes.TryGetValue(name, out var tByName))
                    skillType = tByName;
                rows.Add(new EventSkillChoice(id, name, (string?)item["description"] ?? "", (string?)item["db_id"] ?? "", rarity, skillType));
            }
            if (rows.Count != skills.Count || rows.Select(row => row.Id).Distinct(StringComparer.Ordinal).Count() != rows.Count)
                throw new InvalidDataException();
            return rows;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidDataException
            or Newtonsoft.Json.JsonException or ArgumentException or InvalidOperationException or FormatException
            or InvalidCastException or OverflowException)
        {
            error = "技能候选库暂时无法读取；已保存的技能仍会保留，可稍后重试。";
            return Array.Empty<EventSkillChoice>();
        }
    }

    private static Dictionary<string, string> LoadPlannerTypeMap(string appRoot)
    {
        var map = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var candidate in new[]
        {
            Path.Combine(appRoot, "pacer", "backend", "data", "skills", "cn_uaf_end", "cn_skill_planner_catalog.json"),
            Path.Combine(appRoot, "pacer", "backend", "data", "skills", "cn_larc_end", "cn_skill_planner_catalog.json"),
            Path.Combine(appRoot, "backend", "data", "skills", "cn_larc_end", "cn_skill_planner_catalog.json"),
            Path.Combine(appRoot, "pacer", "backend", "bridges", "skills", "backend", "data", "skills", "cn-20260916", "cn_skill_planner_catalog.json"),
            Path.Combine(appRoot, "backend", "bridges", "skills", "backend", "data", "skills", "cn-20260916", "cn_skill_planner_catalog.json"),
            Path.Combine(appRoot, "pacer", "backend", "data", "skills", "cn-20260916", "cn_skill_planner_catalog.json"),
            Path.Combine(appRoot, "backend", "data", "skills", "cn-20260916", "cn_skill_planner_catalog.json"),
        })
        {
            if (!File.Exists(candidate)) continue;
            try
            {
                var doc = JObject.Parse(File.ReadAllText(candidate));
                if (doc["skills"] is not JArray arr) continue;
                foreach (var item in arr.OfType<JObject>())
                {
                    var type = ((string?)item["type"] ?? "").Trim();
                    if (string.IsNullOrEmpty(type)) continue;
                    var sid = ((string?)item["skill_id"] ?? (string?)item["id"] ?? "").Trim();
                    var name = ((string?)item["name_zh_cn"] ?? (string?)item["name"] ?? "").Trim();
                    if (!string.IsNullOrEmpty(sid)) map.TryAdd(sid, type);
                    if (!string.IsNullOrEmpty(name)) map.TryAdd(name, type);
                }
                if (map.Count > 0) break;
            }
            catch
            {
                // Optional enrichment only.
            }
        }
        return map;
    }
}
