using System;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Interactivity;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.VisualTree;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

public sealed partial class SharedSkillLibraryView
{
    private readonly StackPanel board = new() { Name = "SkillListBoard", Spacing = 9 };
    private readonly ScrollViewer boardScroll = new() { HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    private readonly TextBlock boardHint = Text("", 12.5, T.Sub);
    private readonly string dragScope = Guid.NewGuid().ToString("N") + ":";
    private static readonly DataFormat<string> DragFormat = DataFormat.CreateStringApplicationFormat("MaaUma.SkillList.Entry");

    private (string ink,string fill) Tint(int group) => group == Tiers.Count
        ? (T.Bad, T.BadSoft) : (group % 4) switch
        {
            0 => (T.Warn, T.WarnSoft),
            1 => (T.Accent, T.AccentSoft),
            2 => (T.Ok, T.OkSoft),
            _ => (T.Sub, T.Panel2)
        };

    private Border BuildBoard()
    {
        var panel = new Grid { RowDefinitions = new("Auto,*"), RowSpacing = 13 };
        boardHint.HorizontalAlignment = HorizontalAlignment.Right;
        panel.Children.Add(Line("Auto,*", Section("学习顺序", "☷"), boardHint));
        boardScroll.Content = board;
        boardScroll.SizeChanged += (_, _) => FitTiers();
        Grid.SetRow(boardScroll, 1);
        panel.Children.Add(boardScroll);
        return T.Card(panel, 16);
    }

    private void UpdateContent()
    {
        membership.Clear();
        for (var group = 0; group <= Tiers.Count; group++)
            foreach (var id in Group(group).Values<string>().OfType<string>()) membership[id] = group;
        foreach (var (id,badge) in badges)
            if (badge.TryGetTarget(out var view)) UpdateBadge(id, view);
        UpdateHeading();
        RenderBoard();
    }

    private void RenderBoard()
    {
        board.Children.Clear();
        boardHint.Text = IsHistory ? "历史预览 · 保存副本后可编辑" : "点击档位后添加技能，拖动排序或换档";
        addingTo.Text = IsHistory ? "历史清单仅供预览" : $"点击技能加入「{GroupName(selected)}」";
        for (int i = 0; i <= Tiers.Count; i++)
            board.Children.Add(TierCard(i));
        FitTiers();
    }

    private void FitTiers()
    {
        if (board.Children.Count < 2) return;
        var count = board.Children.Count - 1;
        var height = Math.Clamp((boardScroll.Bounds.Height - 67 - count * board.Spacing) / count, 0, 142);
        for (int i = 0; i < count; i++)
            board.Children[i].MinHeight = height;
    }

    private Border TierCard(int i)
    {
        var active = !IsHistory && i == selected;
        var ban = i == Tiers.Count;
        var group = Group(i);
        var (ink,fill) = Tint(i);
        var titleBar = Horizontal(8, Badge(ban ? "⊘" : (i+1).ToString("00"), ink, fill),
            Text(GroupName(i), 14, T.Text, true), Text(group.Count.ToString(), 13, T.Sub));
        Control header = titleBar;
        if (!IsHistory)
        {
            var select = Flat("SkillListTier" + i, "");
            select.Padding = new Thickness(0);
            var label = Line("*,Auto", titleBar, Text(active ? "＋ 正在添加" : "", 12.5, T.Accent));
            label.IsHitTestVisible = false;
            Avalonia.Automation.AutomationProperties.SetName(select, "添加到" + GroupName(i));
            select.HorizontalAlignment = select.HorizontalContentAlignment = HorizontalAlignment.Stretch;
            select.Click += (_, _) => Activate(i);
            header = new Grid { Children = { select, label } };
        }
        var chips = new WrapPanel();
        foreach (var id in group.Values<string>().OfType<string>())
            chips.Children.Add(Tile(id));
        if (group.Count == 0)
            chips.Children.Add(Text(IsHistory ? "暂无技能" : ban ? "放入这里的技能始终不买" : active ? "从技能库选择技能，或拖到这里" : "选择本档后添加技能", 13, T.Mute));
        Control contents = ban && !active
            ? Line("Auto,*", header, chips)
            : new StackPanel { Spacing = 7, Children = { header, chips } };
        contents.VerticalAlignment = VerticalAlignment.Center;
        var card = new Border
        {
            Name = "SkillListGroup" + i,
            BorderThickness = new Thickness(active ? 2 : 1),
            Padding = active ? new Thickness(11, 8, 11, 7) : new Thickness(12, 9, 12, 8),
            CornerRadius = new CornerRadius(12),
            Child = contents
        };
        T.Bind(card, Border.BorderBrushProperty, active ? T.Accent : T.Line);
        T.Bind(card, Border.BackgroundProperty, active ? T.AccentSoft : T.Panel);
        if (IsHistory) return card;
        card.Tapped += (_, e) =>
        {
            if (e.Source is not Button && (e.Source as Visual)?.FindAncestorOfType<Button>() == null)
                Activate(i);
        };
        EnableDrop(card, i, null);
        return card;
    }

    private void Activate(int i)
    {
        if (selected == i) return;
        selected = i;
        RenderBoard();
    }

    private Border Tile(string id)
    {
        var gold = Skills.Value.TryGetValue(id, out var skill) && skill.Gold;
        var name = Text(SharedSkillAssets.Name(id), 13, gold ? T.Warn : T.Text);
        name.MaxWidth = 225;
        Trim(name);
        var content = Horizontal(5, SharedSkillAssets.Icon(id, 22), name);
        var tile = new Border
        {
            Margin = new Thickness(0, 0, 6, 5),
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8),
        };
        T.Bind(tile, Border.BackgroundProperty, gold ? T.WarnSoft : T.Panel);
        T.Bind(tile, Border.BorderBrushProperty, gold ? T.WarnSoft : T.Line);
        if (IsHistory)
        {
            tile.Padding = new Thickness(6, 4);
            tile.Child = content;
            ToolTip.SetTip(tile, skill?.Description ?? id);
            return tile;
        }
        var target = Flat("SkillListTile_" + id, "");
        target.Content = content;
        target.Padding = new Thickness(5, 1, 0, 1);
        target.Click += (_, _) => MoveMenu(target, id);
        EnableDrag(target, id);
        var remove = Flat("SkillListRemove_" + id, "×");
        remove.Width = 24;
        remove.FontSize = 16;
        remove.Padding = default;
        ToolTip.SetTip(remove, "移除 " + SharedSkillAssets.Name(id));
        remove.Click += (_, _) => Place(id, -1);
        tile.Child = Horizontal(0, target, remove);
        ToolTip.SetTip(target, (skill?.Description ?? id) + "\n点此调整顺序或档位");
        EnableDrop(tile, membership[id], id);
        return tile;
    }

    private void MoveMenu(Button target, string id)
    {
        var current = membership[id];
        var entries = Group(current);
        var index = entries.Values<string>().ToList().IndexOf(id);
        var menu = new MenuFlyout();
        void Option(string text, bool enabled, System.Action callback)
        {
            var item = new MenuItem { Header = text, IsEnabled = enabled };
            item.Click += (_, _) => callback();
            menu.Items.Add(item);
        }
        Option("上移", index > 0, () => Place(id, current, index - 1));
        Option("下移", index + 1 < entries.Count, () => Place(id, current, index + 1));
        menu.Items.Add(new Separator());
        for (var i = 0; i <= Tiers.Count; i++)
        {
            int next = i;
            Option("移到「" + GroupName(next) + "」", next != current, () => Place(id, next));
        }
        menu.ShowAt(target);
    }

    private void Place(string id, int destination, int? index = null)
    {
        if (IsHistory) return;
        if (membership.TryGetValue(id, out var previous))
            Group(previous).First(item => (string?)item == id).Remove();
        if (destination >= 0)
        {
            selected = destination;
            var group = Group(destination);
            group.Insert(Math.Clamp(index ?? group.Count, 0, group.Count), id);
        }
        Feedback("");
        UpdateContent();
    }

    private void EnableDrag(Button control, string id)
    {
        Point? start = null;
        control.AddHandler(InputElement.PointerPressedEvent, (_, e) =>
        {
            if (!IsHistory && e.GetCurrentPoint(control).Properties.IsLeftButtonPressed) start = e.GetPosition(control);
        }, RoutingStrategies.Tunnel);
        control.AddHandler(InputElement.PointerReleasedEvent, (_, _) => start = null, RoutingStrategies.Tunnel);
        control.AddHandler(InputElement.PointerMovedEvent, async (_, e) =>
        {
            if (start is not Point origin || !e.GetCurrentPoint(control).Properties.IsLeftButtonPressed) return;
            var delta = e.GetPosition(control) - origin;
            if (Math.Abs(delta.X) < 6 && Math.Abs(delta.Y) < 6) return;
            start = null;
            var data = new DataTransfer();
            data.Add(DataTransferItem.Create(DragFormat, dragScope + id));
            await DragDrop.DoDragDropAsync(e, data, DragDropEffects.Move);
        }, RoutingStrategies.Tunnel);
    }

    private void EnableDrop(Border target, int group, string? before)
    {
        string? Source(DragEventArgs e)
        {
            var value = e.DataTransfer.TryGetValue(DragFormat);
            return value != null && value.StartsWith(dragScope, StringComparison.Ordinal) ? value[dragScope.Length..] : null;
        }
        DragDrop.SetAllowDrop(target, true);
        target.AddHandler(DragDrop.DragOverEvent, (_, e) =>
        {
            e.DragEffects = Source(e) != null ? DragDropEffects.Move : DragDropEffects.None;
            e.Handled = true;
        });
        target.AddHandler(DragDrop.DropEvent, (_, e) =>
        {
            e.Handled = true;
            var id = Source(e);
            if (id == null || id == before) return;
            int? index = null;
            if (before != null)
            {
                var values = Group(group).Values<string>().ToList();
                values.Remove(id);
                index = values.IndexOf(before) + (e.GetPosition(target).X > target.Bounds.Width / 2 ? 1 : 0);
            }
            Place(id, group, index);
        });
    }
}
