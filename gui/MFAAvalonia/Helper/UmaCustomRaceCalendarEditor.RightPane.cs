using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Rectangle = Avalonia.Controls.Shapes.Rectangle;
using Shape = Avalonia.Controls.Shapes.Shape;
using Avalonia.Collections;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaCustomRaceCalendarEditor
{
    private void RefreshRightPane()
    {
        if (rightBodyHost == null) return;

        if (rightTabSelectedBtn != null)
            rightTabSelectedBtn.Content = $"自选加赛 ({selectedRaceIds.Count})";

        var tabs = new[]
        {
            (Btn: rightTabTurnBtn, Mode: 0),
            (Btn: rightTabSelectedBtn, Mode: 1),
            (Btn: rightTabSearchBtn, Mode: 2),
        };
        foreach (var (btn, modeIdx) in tabs)
        {
            if (btn == null) continue;
            SetTabAppearance(btn, rightMode == modeIdx);
        }

        if (rightMode == 0)
        {
            RefreshTurnView();
            if (!ReferenceEquals(rightBodyHost.Content, turnViewPanel))
                rightBodyHost.Content = turnViewPanel;
        }
        else if (rightMode == 1)
        {
            RefreshMyPlanView();
            if (!ReferenceEquals(rightBodyHost.Content, myPlanViewPanel))
                rightBodyHost.Content = myPlanViewPanel;
        }
        else
        {
            RefreshRaceList();
            if (!ReferenceEquals(rightBodyHost.Content, searchViewPanel))
                rightBodyHost.Content = searchViewPanel;
        }
    }

    private void RefreshTurnView()
    {
        if (activeTurnTitle == null || activeTurnSubText == null || activeTurnListPanel == null || showTurnConflictsCheck == null)
            return;

        var y = YearFromOrdinal(activeOrdinal);
        var m = (activeOrdinal % 24) / 2 + 1;
        var halfZh = activeOrdinal % 2 == 0 ? "上半月" : "下半月";
        activeTurnTitle.Text = $"{YearTabName(y)} {m}月{halfZh}";

        var selectedSet = new HashSet<string>(selectedRaceIds, StringComparer.Ordinal);
        var selectedByTurn = new Dictionary<int, UmaCustomRaceEntry>();
        foreach (var id in selectedRaceIds)
        {
            if (byId.TryGetValue(id, out var sel))
                selectedByTurn[sel.LarcOrdinal] = sel;
        }

        activeTurnListPanel.Children.Clear();
        byOrdinal.TryGetValue(activeOrdinal, out var rawTurnRaces);
        var turnRaces = rawTurnRaces ?? Array.Empty<UmaCustomRaceEntry>();
        var selectableRaces = turnRaces.Where(r => r.LarcSelectable).ToArray();
        var conflictRaces = turnRaces.Where(r => !r.LarcSelectable).ToArray();

        if (fixedGoals.TryGetValue(activeOrdinal, out var goalInfo))
        {
            activeTurnSubText.Text = "剧本固定目标回合（无需额外加赛）";
            showTurnConflictsCheck.IsVisible = conflictRaces.Length > 0;
            activeTurnListPanel.Children.Add(BuildGoalTurnCard(goalInfo));

            if (showTurnConflictsCheck.IsChecked == true)
            {
                foreach (var cr in conflictRaces)
                    activeTurnListPanel.Children.Add(BuildInGameRaceCard(cr, selectedSet, selectedByTurn, jumpCalendarOnPick: false));
            }
            return;
        }

        if (!uaf && OverseasLockedOrdinals.Contains(activeOrdinal))
        {
            activeTurnSubText.Text = "海外远征期间（7～9月）不可参加国内加赛";
            showTurnConflictsCheck.IsVisible = conflictRaces.Length > 0;
            activeTurnListPanel.Children.Add(BuildTurnNoticeCard(
                "✈ 海外远征中",
                "经典级 / 高级 7月～9月正在法国远征，无法返回日本国内加赛。请点击上方 ‹ › 箭头或左侧高亮日历格选择其他回合。"));
            if (showTurnConflictsCheck.IsChecked == true)
            {
                foreach (var cr in conflictRaces)
                    activeTurnListPanel.Children.Add(BuildInGameRaceCard(cr, selectedSet, selectedByTurn, jumpCalendarOnPick: false));
            }
            return;
        }

        showTurnConflictsCheck.IsVisible = false;
        if (selectableRaces.Length == 0)
        {
            activeTurnSubText.Text = "本回合暂无可选赛事";
            activeTurnListPanel.Children.Add(BuildTurnNoticeCard(
                "暂无可选加赛",
                "可用上方 ‹ › 切换到相邻有可选赛事的回合。"));
            return;
        }

        selectedByTurn.TryGetValue(activeOrdinal, out var currentPick);
        activeTurnSubText.Text = currentPick != null
            ? $"共 {selectableRaces.Length} 场可选 · 本回合已排「{currentPick.ShortNameZhCn}」"
            : $"共 {selectableRaces.Length} 场可选赛事（同回合最多排 1 场）";

        foreach (var entry in selectableRaces)
            activeTurnListPanel.Children.Add(BuildInGameRaceCard(entry, selectedSet, selectedByTurn, jumpCalendarOnPick: false));
    }

    private Control BuildGoalTurnCard(LarcFixedGoal goal)
    {
        var curOv = raceRunningStyles.TryGetValue(goal.SpecialKey, out var ov) ? ov : "inherit";
        var ovIdx = Math.Max(0, Array.FindIndex(PerRaceRunningStyles, p => p.Id == curOv));
        var goalCombo = new ComboBox
        {
            Name = prefix + "GoalTurnStyleCombo",
            IsVisible = goal.CanSetStyle,
            ItemsSource = PerRaceRunningStyles.Select(p => p.Label).ToArray(),
            SelectedIndex = ovIdx,
            MinWidth = 138,
            Padding = new Thickness(8, 2),
            Height = 30,
            MinHeight = 0,
            FontSize = 12,
        };
        goalCombo.SelectionChanged += (_, _) =>
        {
            if (!goal.CanSetStyle || suppressEvents || goalCombo.SelectedIndex < 0 || goalCombo.SelectedIndex >= PerRaceRunningStyles.Length)
                return;
            var picked = PerRaceRunningStyles[goalCombo.SelectedIndex].Id;
            SetPerRaceRunningStyle(goal.SpecialKey, picked, goal.Title);
        };

        var banner = new Border
        {
            Width = 90,
            MinHeight = 50,
            CornerRadius = new CornerRadius(6),
            Background = HorizontalGrad(goal.AccentStartHex, goal.AccentEndHex),
            Padding = new Thickness(6, 4),
            Child = new TextBlock
            {
                Text = goal.Title,
                FontSize = 12.5,
                FontWeight = FontWeight.Bold,
                Foreground = Brushes.White,
                TextWrapping = TextWrapping.Wrap,
                TextAlignment = TextAlignment.Center,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
            },
        };

        var info = new StackPanel
        {
            Spacing = 4,
            VerticalAlignment = VerticalAlignment.Center,
            Children =
            {
                new WrapPanel
                {
                    Children =
                    {
                        new Border
                        {
                            Background = GoalTagBg,
                            Margin = new Thickness(0, 0, 6, 2),
                            CornerRadius = new CornerRadius(9),
                            Padding = new Thickness(7, 1),
                            Child = new TextBlock { Text = "剧本目标", FontSize = 10, FontWeight = FontWeight.Bold, Foreground = Brushes.White },
                        },
                        new TextBlock { Text = goal.Subtitle, FontSize = 12, FontWeight = FontWeight.SemiBold, TextWrapping = TextWrapping.Wrap },
                    },
                },
                new WrapPanel
                {
                    VerticalAlignment = VerticalAlignment.Center,
                    Children =
                    {
                        new TextBlock { Text = goal.CanSetStyle ? "本战单独跑法" : "同日有分支目标，沿用默认跑法",
                            TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 3, 8, 3), FontSize = 11.5, Opacity = 0.82, VerticalAlignment = VerticalAlignment.Center },
                        goalCombo,
                    },
                },
            },
        };

        var grid = new Grid { ColumnDefinitions = new ColumnDefinitions("Auto,*"), ColumnSpacing = 12 };
        grid.Children.Add(banner);
        Grid.SetColumn(info, 1);
        grid.Children.Add(info);

        return new Border
        {
            Background = SelectedCardBg,
            BorderBrush = SelectedCardBorder,
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8),
            Padding = new Thickness(10, 9),
            Child = grid,
        };
    }

    private Control BuildTurnNoticeCard(string title, string detail) => new Border
    {
        Background = CardSurfaceBg,
        BorderBrush = CardSurfaceBorder,
        BorderThickness = new Thickness(1),
        CornerRadius = new CornerRadius(8),
        Padding = new Thickness(14, 14),
        Child = new StackPanel
        {
            Spacing = 6,
            Children =
            {
                new TextBlock { Text = title, FontSize = 13.5, FontWeight = FontWeight.SemiBold },
                new TextBlock { Text = detail, FontSize = 12, Opacity = 0.8, TextWrapping = TextWrapping.Wrap },
            },
        },
    };

    private void RefreshMyPlanView()
    {
        if (myPlanListPanel == null) return;
        myPlanListPanel.Children.Clear();

        if (selectedRaceIds.Count == 0)
        {
            myPlanListPanel.Children.Add(BuildTurnNoticeCard(
                "暂未安排额外加赛",
                "可点击左上角「攻略赛程 -> 一键套用此赛程」直接抄作业，或在左侧 4×6 参赛计划网格点选任意绿色 ＋ 回合添加比赛。"));
            return;
        }

        var streakOrdinals = ComputeThreeRaceStreakOrdinals();
        foreach (var id in selectedRaceIds)
        {
            if (!byId.TryGetValue(id, out var entry)) continue;
            var hasOverride = raceRunningStyles.TryGetValue(id, out var curOverride);
            var curStyleId = hasOverride && curOverride != null ? curOverride : "inherit";
            var styleIdx = Math.Max(0, Array.FindIndex(PerRaceRunningStyles, p => p.Id == curStyleId));
            var isStreak = streakOrdinals.Contains(entry.LarcOrdinal);

            var rowGrid = new Grid { ColumnDefinitions = new ColumnDefinitions("Auto,*,Auto,Auto"), ColumnSpacing = 8 };

            var badge = GradeBadge(entry.Grade, compact: true);
            badge.VerticalAlignment = VerticalAlignment.Center;
            rowGrid.Children.Add(badge);

            var titleStack = new StackPanel { Spacing = 2, VerticalAlignment = VerticalAlignment.Center };
            var jumpBtn = new Button
            {
                Content = $"{entry.DateLabelZh} · {entry.ShortNameZhCn}",
                Background = Brushes.Transparent,
                BorderThickness = new Thickness(0),
                Padding = new Thickness(0),
                MinHeight = 0,
                Height = 20,
                FontSize = 12.5,
                FontWeight = FontWeight.SemiBold,
                HorizontalAlignment = HorizontalAlignment.Left,
            };
            var capturedJump = entry;
            jumpBtn.Click += (_, _) => JumpToTurn(capturedJump.LarcOrdinal);
            titleStack.Children.Add(jumpBtn);

            var dirTag = string.IsNullOrEmpty(entry.DirectionZh) ? "" : " " + entry.DirectionZh;
            var metaLine = $"{entry.VenueZh} {entry.SurfaceZh}{entry.DistanceM}米（{entry.DistanceCategoryZh}）{dirTag}";
            if (isStreak) metaLine += "  ·  ⚠ 三连战";
            var metaTb = new TextBlock
            {
                Text = metaLine,
                FontSize = 11,
                Opacity = isStreak ? 0.96 : 0.78,
                TextTrimming = TextTrimming.CharacterEllipsis,
            };
            if (isStreak)
                metaTb.Foreground = StreakWarnBrush;
            titleStack.Children.Add(metaTb);
            Grid.SetColumn(titleStack, 1);
            rowGrid.Children.Add(titleStack);

            var chipStyleCombo = new ComboBox
            {
                Name = prefix + "ChipStyle_" + SanitizeId(entry.RaceId),
                Tag = entry.RaceId,
                ItemsSource = PerRaceRunningStyles.Select(p => "跑法·" + p.CompactLabel).ToArray(),
                SelectedIndex = styleIdx,
                MinWidth = 90,
                Height = 28,
                MinHeight = 0,
                Padding = new Thickness(6, 2),
                FontSize = 11.5,
                VerticalAlignment = VerticalAlignment.Center,
            };
            var captured = entry;
            chipStyleCombo.SelectionChanged += (_, _) =>
            {
                if (suppressEvents || chipStyleCombo.SelectedIndex < 0 || chipStyleCombo.SelectedIndex >= PerRaceRunningStyles.Length)
                    return;
                var picked = PerRaceRunningStyles[chipStyleCombo.SelectedIndex].Id;
                SetPerRaceRunningStyle(captured.RaceId, picked, captured.ShortNameZhCn);
            };
            Grid.SetColumn(chipStyleCombo, 2);
            rowGrid.Children.Add(chipStyleCombo);

            var removeBtn = new Button
            {
                Name = prefix + "RemoveChip_" + SanitizeId(entry.RaceId),
                Tag = entry.RaceId,
                Content = "✕",
                Padding = new Thickness(7, 2),
                MinHeight = 0,
                Height = 28,
                FontSize = 11.5,
                VerticalAlignment = VerticalAlignment.Center,
            };
            removeBtn.Click += (_, _) => ToggleOrReplaceRace(captured, jumpCalendar: false);
            ToolTip.SetTip(removeBtn, "移除 " + entry.DisplayNameZh);
            Grid.SetColumn(removeBtn, 3);
            rowGrid.Children.Add(removeBtn);

            myPlanListPanel.Children.Add(new Border
            {
                Background = CardSurfaceBg,
                BorderBrush = CardSurfaceBorder,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(7),
                Padding = new Thickness(9, 6),
                Child = rowGrid,
            });
        }
    }

    private static string ShortChipTitle(UmaCustomRaceEntry entry)
    {
        if (!string.IsNullOrWhiteSpace(entry.PrimaryAliasZh) && entry.PrimaryAliasZh.Length <= 8)
            return entry.PrimaryAliasZh;
        return !string.IsNullOrWhiteSpace(entry.ShortNameZhCn) ? entry.ShortNameZhCn : entry.NameZhCn;
    }

    private static string ShortStyleChoiceLabel((string Id, string Label, string CompactLabel) choice) =>
        choice.Id == "inherit" ? "默认" : choice.Label;
}
