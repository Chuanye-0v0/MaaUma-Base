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
    private void RefreshCalendar()
    {
        if (calGrid == null) return;

        var selectedByTurn = new Dictionary<int, UmaCustomRaceEntry>();
        var yearCounts = new int[4];
        foreach (var id in selectedRaceIds)
        {
            if (byId.TryGetValue(id, out var entry))
            {
                selectedByTurn[entry.LarcOrdinal] = entry;
                if (entry.YearIndex is >= 1 and <= 3)
                    yearCounts[entry.YearIndex]++;
            }
        }
        var streakOrdinals = ComputeThreeRaceStreakOrdinals();
        var hasCustomStreak = selectedByTurn.Keys.Any(o => streakOrdinals.Contains(o));

        if (selectedCountBadge != null)
        {
            selectedCountBadge.Text = uaf?$"个人目标 {fixedGoals.Count} 场 · 加赛 {selectedByTurn.Count}/{MaxCustomRaces}":$"预计重赏 {fixedGoals.Count + selectedByTurn.Count} 场 · 自选 {selectedByTurn.Count}/{MaxCustomRaces}";
            ToolTip.SetTip(selectedCountBadge, $"含 {fixedGoals.Count} 场剧本目标，出道战另计。上限仅适用于自选加赛。");
        }
        if (clearAllButton != null)
            clearAllButton.IsEnabled = selectedRaceIds.Count > 0;
        if (streakBadge != null)
        {
            streakTone?.Dispose();
            string tone;
            if (selectedRaceIds.Count == 0)
            {
                streakBadge.Text = "点选虚线 + 格排入加赛";
                tone = PacerPolishTheme.Mute;
            }
            else if (hasCustomStreak)
            {
                streakBadge.Text = "⚠ 含三连战（注意疲劳）";
                tone = PacerPolishTheme.Warn;
            }
            else
            {
                streakBadge.Text = "✓ 无三连战";
                tone = PacerPolishTheme.Ok;
            }
            streakTone = streakBadge.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension(tone));
        }

        for (var y = 1; y <= 3; y++)
        {
            var btn = yearTabButtons[y - 1];
            var countTag = yearCounts[y] > 0 ? $" (+{yearCounts[y]})" : "";
            btn.Content = YearTabName(y) + countTag;
            SetTabAppearance(btn, y == activeYear);
        }

        calGrid.Children.Clear();
        for (var cell = 0; cell < 24; cell++)
        {
            if (activeYear == 1 && cell < 12)
            {
                calGrid.Children.Add(BuildPreDebutCell(JuniorPreDebutLabels[cell]));
                continue;
            }
            if (!uaf && activeYear == 3 && cell >= 19)
            {
                calGrid.Children.Add(new Border { Margin = new Thickness(3, 1.5), IsHitTestVisible = false });
                continue;
            }

            var ordinal = activeYear switch
            {
                1 => cell,          // 12..23
                2 => 24 + cell,     // 24..47
                _ => 48 + cell,     // 48..66
            };
            calGrid.Children.Add(BuildCalendarCell(ordinal, selectedByTurn, streakOrdinals));
        }
    }

    private Control BuildPreDebutCell(string dateLabel)
    {
        var box = new Border
        {
            Height = 38,
            CornerRadius = new CornerRadius(6),
            Background = SlotMutedBg,
            BorderBrush = CardSurfaceBorder,
            BorderThickness = new Thickness(1),
            Opacity = 0.42,
            Child = new TextBlock
            {
                Text = "出道前",
                FontSize = 9.5,
                Opacity = 0.65,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
            },
        };
        var lbl = new TextBlock
        {
            Text = dateLabel,
            FontSize = 10,
            Opacity = 0.56,
            HorizontalAlignment = HorizontalAlignment.Center,
        };
        return new StackPanel
        {
            Margin = new Thickness(3, 1.5),
            Spacing = 1,
            IsHitTestVisible = false,
            Children = { box, lbl },
        };
    }

    private Control BuildCalendarCell(
        int ordinal,
        Dictionary<int, UmaCustomRaceEntry> selectedByTurn,
        HashSet<int> streakOrdinals)
    {
        var month = (ordinal % 24) / 2 + 1;
        var isFirst = ordinal % 2 == 0;
        var dateLabel = month + "月 " + (isFirst ? "上半月" : "下半月");
        var isActive = ordinal == activeOrdinal && rightMode == 0;

        selectedByTurn.TryGetValue(ordinal, out var scheduled);
        fixedGoals.TryGetValue(ordinal, out var fixedGoal);
        var isOverseas = !uaf && OverseasLockedOrdinals.Contains(ordinal);
        byOrdinal.TryGetValue(ordinal, out var turnRaces);
        var selectableCount = turnRaces?.Count(r => r.LarcSelectable) ?? 0;
        var hasG1 = turnRaces?.Any(r => r.LarcSelectable && r.Grade == "G1") == true;
        var dirt = turnRaces?.Where(r=>r.LarcSelectable && r.SurfaceZh=="泥地").ToList();
        var isStreak = scheduled != null && streakOrdinals.Contains(ordinal);

        IBrush boxBg;
        IBrush defaultBorder = SlotBorder;
        string? tooltip;
        Control boxInner;

        if (fixedGoal != null)
        {
            boxBg = HorizontalGrad(fixedGoal.AccentStartHex, fixedGoal.AccentEndHex);
            defaultBorder = new SolidColorBrush(Color.Parse(fixedGoal.AccentEndHex));
            tooltip = $"[剧本目标] {fixedGoal.Title}（{YearTabName(YearFromOrdinal(ordinal))} {dateLabel}）· {fixedGoal.Subtitle}\n点击可在右侧查看或单独设置关键战跑法";

            var hasSpStyle = raceRunningStyles.TryGetValue(fixedGoal.SpecialKey, out var spOv);
            var spShort = hasSpStyle && spOv != null
                ? PerRaceRunningStyles.FirstOrDefault(p => p.Id == spOv).CompactLabel
                : null;

            var innerGrid = new Grid { RowDefinitions = new RowDefinitions("Auto,*") };
            var topRow = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 3,
                Children =
                {
                    new Border
                    {
                        Background = GoalTagBg,
                        CornerRadius = new CornerRadius(3),
                        Padding = new Thickness(4, 0),
                        Child = new TextBlock { Text = "目标", FontSize = 9, FontWeight = FontWeight.Bold, Foreground = Brushes.White },
                    }
                },
            };
            if (!string.IsNullOrEmpty(spShort))
            {
                topRow.Children.Add(new Border
                {
                    Background = StyleTagBg,
                    CornerRadius = new CornerRadius(3),
                    Padding = new Thickness(4, 0),
                    Child = new TextBlock { Text = spShort, FontSize = 9, FontWeight = FontWeight.Bold, Foreground = Brushes.White },
                });
            }
            innerGrid.Children.Add(topRow);

            var title = new TextBlock
            {
                Text = fixedGoal.Title,
                FontSize = 11.5,
                FontWeight = FontWeight.Bold,
                Foreground = Brushes.White,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
                TextTrimming = TextTrimming.CharacterEllipsis,
            };
            Grid.SetRow(title, 1);
            innerGrid.Children.Add(title);
            boxInner = innerGrid;
        }
        else if (scheduled != null)
        {
            boxBg = scheduled.Grade switch
            {
                "G1" => G1BannerBrush,
                "G2" => G2BannerBrush,
                _ => G3BannerBrush,
            };
            defaultBorder = GradePillBrush(scheduled.Grade);
            tooltip = $"已排：{scheduled.DisplayNameZh}（{scheduled.DateLabelZh} · {scheduled.SurfaceZh}{scheduled.DistanceM}m · {scheduled.VenueZh}）\n点击在右侧切换同回合其他赛事或设置单场跑法";

            var hasOv = raceRunningStyles.TryGetValue(scheduled.RaceId, out var ov);
            var ovShort = hasOv && ov != null
                ? PerRaceRunningStyles.FirstOrDefault(p => p.Id == ov).CompactLabel
                : null;

            var innerGrid = new Grid { RowDefinitions = new RowDefinitions("Auto,*"), Margin = new Thickness(0, 0, 14, 0) };
            var topRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 3 };
            topRow.Children.Add(new Border
            {
                Background = new SolidColorBrush(Color.FromArgb(170, 15, 23, 42)),
                CornerRadius = new CornerRadius(3),
                Padding = new Thickness(4, 0),
                Child = new TextBlock
                {
                    Text = DisplayGrade(scheduled.Grade),
                    FontSize = 9,
                    FontWeight = FontWeight.Bold,
                    Foreground = Brushes.White,
                },
            });
            if (!string.IsNullOrEmpty(ovShort))
            {
                topRow.Children.Add(new Border
                {
                    Background = StyleTagBg,
                    CornerRadius = new CornerRadius(3),
                    Padding = new Thickness(4, 0),
                    Child = new TextBlock { Text = ovShort, FontSize = 9, FontWeight = FontWeight.Bold, Foreground = Brushes.White },
                });
            }
            if (isStreak)
            {
                topRow.Children.Add(new Border
                {
                    Background = StreakBadgeBg,
                    CornerRadius = new CornerRadius(3),
                    Padding = new Thickness(3, 0),
                    Child = new TextBlock { Text = "连", FontSize = 9, FontWeight = FontWeight.Bold, Foreground = Brushes.White },
                });
            }
            innerGrid.Children.Add(topRow);

            var title = new TextBlock
            {
                Text = CompactCalendarTitle(scheduled),
                FontSize = 11,
                FontWeight = FontWeight.Bold,
                Foreground = Brushes.White,
                HorizontalAlignment = HorizontalAlignment.Left,
                VerticalAlignment = VerticalAlignment.Center,
                TextTrimming = TextTrimming.CharacterEllipsis,
            };
            Grid.SetRow(title, 1);
            innerGrid.Children.Add(title);
            boxInner = innerGrid;
        }
        else if (isOverseas)
        {
            boxBg = SlotOverseasBg;
            tooltip = $"海外远征期间（{dateLabel}）不可安排国内加赛";
            boxInner = new TextBlock
            {
                Text = "✈ 远征",
                FontSize = 12,
                Opacity = 0.82,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
            };
        }
        else if (selectableCount == 0)
        {
            boxBg = SlotMutedBg;
            tooltip = $"{dateLabel} 暂无可选赛事";
            boxInner = new TextBlock
            {
                Text = "暂无赛事",
                FontSize = 11,
                Opacity = 0.48,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center,
            };
        }
        else
        {
            boxBg = SlotEmptyBg;
            tooltip = $"{YearTabName(YearFromOrdinal(ordinal))} {dateLabel}：共 {selectableCount} 场赛事可选，点击前往右侧「参赛设定」选赛";
            var emptyGrid = new Grid();
            var hasDirt=dirt is {Count:>0};
            if(hasDirt)tooltip+="\n泥地 · "+string.Join("、",dirt!.Select(r=>r.ShortNameZhCn));
            var plus = PacerPolishTheme.TextBlock(hasDirt?$"＋{selectableCount} 场 · 泥地":$"＋{selectableCount} 场", 11,
                hasDirt ? PacerPolishTheme.Warn : PacerPolishTheme.Sub);
            plus.TextWrapping=TextWrapping.NoWrap;
            plus.TextTrimming=TextTrimming.CharacterEllipsis;
            plus.Margin=new Thickness(0,hasG1?10:0,0,0);
            plus.HorizontalAlignment = HorizontalAlignment.Center;
            emptyGrid.Children.Add(plus);
            if (hasG1)
            {
                emptyGrid.Children.Add(new Border
                {
                    Background = G1HintBg,
                    CornerRadius = new CornerRadius(3),
                    Padding = new Thickness(3, 0),
                    HorizontalAlignment = HorizontalAlignment.Right,
                    VerticalAlignment = VerticalAlignment.Top,
                    Margin = new Thickness(0, 1, 1, 0),
                    Child = new TextBlock
                    {
                        Text = dirt?.Any(r=>r.Grade=="G1")==true?"泥地 G1":"G1",
                        FontSize = 8.5,
                        FontWeight = FontWeight.Bold,
                        Foreground = G1HintFg,
                    },
                });
            }
            boxInner = emptyGrid;
        }

        var slotBtn = new Button
        {
            Name = prefix + "CalSlot_" + ordinal,
            Margin = new Thickness(0),
            Padding = new Thickness(4, 2),
            Background = Brushes.Transparent,
            BorderThickness = new Thickness(0),
            MinHeight = 0,
            CornerRadius = new CornerRadius(6),
            HorizontalAlignment = HorizontalAlignment.Stretch,
            VerticalAlignment = VerticalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            VerticalContentAlignment = VerticalAlignment.Stretch,
            Content = boxInner,
        };
        slotBtn.Click += (_, _) => JumpToTurn(ordinal);

        var cellHost = new Grid();
        cellHost.Children.Add(slotBtn);

        if (scheduled != null)
        {
            var capturedRace = scheduled;
            var removeBtn = new Button
            {
                Name = prefix + "SlotRemove_" + ordinal,
                Content = "✕",
                Width = 16,
                Height = 16,
                MinWidth = 0,
                MinHeight = 0,
                Padding = new Thickness(0),
                CornerRadius = new CornerRadius(8),
                Background = SlotRemoveBg,
                Foreground = Brushes.White,
                BorderThickness = new Thickness(0),
                FontSize = 9.5,
                IsVisible = false,
                HorizontalAlignment = HorizontalAlignment.Right,
                VerticalAlignment = VerticalAlignment.Top,
                Margin = new Thickness(0, 2, 2, 0),
                HorizontalContentAlignment = HorizontalAlignment.Center,
                VerticalContentAlignment = VerticalAlignment.Center,
            };
            ToolTip.SetTip(removeBtn, "取消 " + scheduled.ShortNameZhCn);
            removeBtn.Click += (_, _) => ToggleOrReplaceRace(capturedRace, jumpCalendar: false);
            cellHost.Children.Add(removeBtn);
            // Show only when hovering the cell, not every populated calendar entry.
            cellHost.PointerEntered += (_, _) => removeBtn.IsVisible = true;
            cellHost.PointerExited += (_, _) => removeBtn.IsVisible = false;
        }

        var slotBorder = new Border
        {
            Height = 38,
            CornerRadius = new CornerRadius(6),
            Background = boxBg,
            BorderBrush = defaultBorder,
            BorderThickness = isActive ? new Thickness(2) : new Thickness(1),
            Child = cellHost,
        };
        if (fixedGoal == null && scheduled == null)
        {
            if (boxInner is TextBlock mutedText)
                PacerPolishTheme.Bind(mutedText, TextBlock.ForegroundProperty, PacerPolishTheme.Mute);
            PacerPolishTheme.Bind(slotBorder, Border.BackgroundProperty, isOverseas ? PacerPolishTheme.Panel2 : PacerPolishTheme.Panel);
            PacerPolishTheme.Bind(slotBorder, Border.BorderBrushProperty, PacerPolishTheme.Line);
            if (!isOverseas && selectableCount > 0)
            {
                slotBorder.BorderThickness = new Thickness(0);
                cellHost.Children.Insert(0, DashedOutline(isActive ? PacerPolishTheme.Accent : PacerPolishTheme.Mute));
            }
            else if (!isOverseas && selectableCount == 0)
                slotBorder.Opacity = 0.62;
        }
        if (isActive && (fixedGoal != null || scheduled != null || isOverseas || selectableCount == 0))
            PacerPolishTheme.Bind(slotBorder, Border.BorderBrushProperty, PacerPolishTheme.Accent);
        ToolTip.SetTip(slotBorder, tooltip);

        var dateText = new TextBlock
        {
            Text = dateLabel,
            FontSize = 10,
            FontWeight = isActive ? FontWeight.Bold : FontWeight.Normal,
            Opacity = isActive ? 1.0 : 0.78,
            HorizontalAlignment = HorizontalAlignment.Center,
        };
        PacerPolishTheme.Bind(dateText, TextBlock.ForegroundProperty, isActive ? PacerPolishTheme.Accent : PacerPolishTheme.Sub);

        return new StackPanel
        {
            Margin = new Thickness(3, 1.5),
            Spacing = 1,
            Children = { slotBorder, dateText },
        };
    }

    private void SetTabAppearance(Button button, bool active)
    {
        if (tabStyles.TryGetValue(button, out var old))
        {
            if (old.Active == active) return;
            foreach (var binding in old.Bindings) binding.Dispose();
        }
        button.Classes.Remove("Accent");
        button.FontWeight = active ? FontWeight.SemiBold : FontWeight.Normal;
        button.ClearValue(Button.BackgroundProperty);
        button.ClearValue(Button.ForegroundProperty);
        button.ClearValue(Button.BorderBrushProperty);
        var bindings = new[]
        {
            button.Bind(Button.BackgroundProperty, new DynamicResourceExtension(active ? PacerPolishTheme.AccentSoft : PacerPolishTheme.Panel2)),
            button.Bind(Button.ForegroundProperty, new DynamicResourceExtension(active ? PacerPolishTheme.Text : PacerPolishTheme.Sub)),
            button.Bind(Button.BorderBrushProperty, new DynamicResourceExtension(active ? PacerPolishTheme.Accent : PacerPolishTheme.Line)),
        };
        tabStyles[button] = (active, bindings);
    }

    private static Rectangle DashedOutline(string strokeKey)
    {
        var outline = new Rectangle
        {
            RadiusX = 6, RadiusY = 6, StrokeThickness = 1.2,
            StrokeDashArray = new AvaloniaList<double> { 3, 3 },
            Stretch = Stretch.Fill,
            IsHitTestVisible = false,
        };
        PacerPolishTheme.Bind(outline, Shape.StrokeProperty, strokeKey);
        return outline;
    }

    private static Control LegendItem(string title, IBrush? fill, bool dashed = false)
    {
        var swatch = new Grid { Width = 14, Height = 14, VerticalAlignment = VerticalAlignment.Center };
        if (dashed) swatch.Children.Add(DashedOutline(PacerPolishTheme.Mute));
        else
        {
            var box = new Border { CornerRadius = new CornerRadius(3), BorderThickness = new Thickness(1), Background = fill };
            if (fill == null) PacerPolishTheme.Bind(box, Border.BackgroundProperty, PacerPolishTheme.Panel2);
            PacerPolishTheme.Bind(box, Border.BorderBrushProperty, PacerPolishTheme.Line);
            swatch.Children.Add(box);
        }
        return new StackPanel
        {
            Orientation = Orientation.Horizontal, Spacing = 5, Margin = new Thickness(0, 0, 12, 3),
            Children = { swatch, PacerPolishTheme.TextBlock(title, 12, PacerPolishTheme.Sub) },
        };
    }

    private static Border GradeBadge(string grade, bool compact) => new()
    {
        Background = GradePillBrush(grade),
        CornerRadius = new CornerRadius(9),
        MinWidth = compact ? 30 : 36,
        Padding = compact ? new Thickness(5, 1) : new Thickness(7, 2),
        Child = new TextBlock
        {
            Text = DisplayGrade(grade),
            FontSize = compact ? 10 : 11,
            FontWeight = FontWeight.Bold,
            Foreground = Brushes.White,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center,
        },
    };

    private static IBrush GradePillBrush(string grade) => grade switch
    {
        "G1" => G1PillBrush,
        "G2" => G2PillBrush,
        "Pre-OP" => new SolidColorBrush(Color.Parse("#755295")),
        _ => G3PillBrush,
    };

    private static string DisplayGrade(string grade) => grade switch
    {
        "G1" => "GI",
        "G2" => "GII",
        "G3" => "GIII",
        "Pre-OP" => "Pre-OP",
        _ => grade,
    };

    private static string CompactCalendarTitle(UmaCustomRaceEntry entry)
    {
        var raw = !string.IsNullOrWhiteSpace(entry.ShortNameZhCn) ? entry.ShortNameZhCn : entry.NameZhCn;
        if (raw.EndsWith("锦标赛", StringComparison.Ordinal) && raw.Length > 7)
            return raw[..^3] + "S";
        return raw;
    }

    private static string YearTabName(int yearIndex) => yearIndex switch
    {
        1 => "初级",
        2 => "经典级",
        _ => "高级",
    };

    private static LinearGradientBrush HorizontalGrad(string startHex, string endHex) => new()
    {
        StartPoint = new RelativePoint(0, 0, RelativeUnit.Relative),
        EndPoint = new RelativePoint(1, 0.2, RelativeUnit.Relative),
        GradientStops = new GradientStops
        {
            new GradientStop(Color.Parse(startHex), 0),
            new GradientStop(Color.Parse(endHex), 1),
        },
    };
}
