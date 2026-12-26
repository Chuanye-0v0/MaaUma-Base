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
    // Keep the full title as one or two balanced lines instead of leaving
    // a suffix such as 杯 or 赛 alone. Race identity remains the catalog ID.
    internal static string[] BannerLines(string name)
    {
        if(name.Length<=5)return new[]{name};
        if(name=="广播协会英里杯")return new[]{"广播协会","英里杯"};
        if(name=="英里冠军南部杯")return new[]{"英里冠军","南部杯"};
        var split=(name.Length+1)/2;
        foreach(var word in new[]{"锦标赛","大赛","纪念","优俊","冠军","英里","德比","杯赛"})
        {
            var at=name.IndexOf(word,StringComparison.Ordinal);
            if(at>=2 && name.Length-at>=2 && Math.Abs(at*2-name.Length)<=2)
            {
                split=at;
                break;
            }
        }
        return new[]{name[..split],name[split..]};
    }

    // One title can occur in more than one year. Only share its image.
    // Schedule selection, conflicts and running style still use the full race ID.
    private sealed class RaceTitlePlate : Control
    {
        private static readonly Dictionary<string, Avalonia.Media.Imaging.Bitmap?> Titles = new();
        private static readonly Typeface Face = new("Microsoft YaHei UI", FontStyle.Normal, FontWeight.Bold);
        private readonly Avalonia.Media.Imaging.Bitmap? title;
        private readonly string name;
        private readonly IBrush background;

        internal static Avalonia.Media.Imaging.Bitmap? LoadTitle(string id)
        {
            var parts = id.Split('.');
            return parts.Length >= 2 && parts[0] == "race" ? LoadCode(parts[1]) : null;
        }

        internal static Avalonia.Media.Imaging.Bitmap? LoadCode(string? code)
        {
            if (code == null || code.Length != 4 || !code.All(char.IsAsciiDigit)) return null;
            if (Titles.TryGetValue(code, out var cached)) return cached;
            using var stream = typeof(RaceTitlePlate).Assembly
                .GetManifestResourceStream($"MaaUma.RaceTitles.{code}.png");
            if (stream != null) return Titles[code] = new Avalonia.Media.Imaging.Bitmap(stream);
            // Personal goals can reference an alternate edition of the same race.
            // Substitute only the artwork. The original calendar key is unchanged.
            return Titles[code] = code switch
            {
                "1025" => LoadCode("1012"), // 宝冢纪念
                "1027" => LoadCode("1006"), // 天王奖（春）
                "1028" => LoadCode("1005"), // 皋月奖
                "1029" => LoadCode("1016"), // 天王奖（秋）
                "1030" => LoadCode("1110"), // 英里冠军南部杯
                "1031" => LoadCode("1019"), // 全国杯
                _ => null
            };
        }

        public RaceTitlePlate(UmaCustomRaceEntry race)
        {
            Width = 108;
            Height = 54;
            name = race.NameZhCn;
            background = GradePillBrush(race.Grade);
            title = LoadTitle(race.RaceId);
            Avalonia.Automation.AutomationProperties.SetName(this, name);
        }

        public override void Render(DrawingContext dc)
        {
            base.Render(dc);
            var bounds = new Rect(Bounds.Size);
            if (title != null)
            {
                dc.DrawImage(title, bounds);
                return;
            }
            // Unbundled source builds and newly added races stay readable.
            dc.DrawRectangle(background, null, bounds, 6, 6);
            var lines = BannerLines(name);
            for (var i = 0; i < lines.Length; i++)
            {
                var text = new FormattedText(lines[i], System.Globalization.CultureInfo.CurrentCulture,
                    FlowDirection.LeftToRight, Face, Math.Min(15, 98.0 / Math.Max(1, lines[i].Length)), Brushes.White);
                dc.DrawText(text, new Point((bounds.Width - text.Width) / 2,
                    (bounds.Height - text.Height) / 2 + (i - (lines.Length - 1) / 2.0) * 20));
            }
        }
    }

    private void RefreshRaceList()
    {
        if (raceListPanel == null || filterSummaryText == null)
            return;

        var query = (searchBox?.Text ?? "").Trim().ToLowerInvariant();
        var yearIdx = yearFilter?.SelectedIndex ?? 0;
        var gradeIdx = gradeFilter?.SelectedIndex ?? 0;
        var surfaceIdx = surfaceFilter?.SelectedIndex ?? 0;
        var distIdx = distanceFilter?.SelectedIndex ?? 0;
        var includeConflicts = showConflictsCheck?.IsChecked == true;

        var selectedSet = new HashSet<string>(selectedRaceIds, StringComparer.Ordinal);
        var selectedByTurn = new Dictionary<int, UmaCustomRaceEntry>();
        foreach (var id in selectedRaceIds)
        {
            if (byId.TryGetValue(id, out var sel))
                selectedByTurn[sel.LarcOrdinal] = sel;
        }

        var matches = catalog.Where(e =>
        {
            if (!includeConflicts && !e.LarcSelectable) return false;
            if (yearIdx is >= 1 and <= 3 && e.YearIndex != yearIdx) return false;
            if (gradeIdx == 1 && e.Grade != "G1") return false;
            if (gradeIdx == 2 && e.Grade != "G2") return false;
            if (gradeIdx == 3 && e.Grade != "G3") return false;
            if (gradeIdx == 4 && e.Grade != "Pre-OP") return false;
            if (surfaceIdx == 1 && e.Surface != "turf") return false;
            if (surfaceIdx == 2 && e.Surface != "dirt") return false;
            if (distIdx == 1 && e.DistanceCategory != "sprint") return false;
            if (distIdx == 2 && e.DistanceCategory != "mile") return false;
            if (distIdx == 3 && e.DistanceCategory != "medium") return false;
            if (distIdx == 4 && e.DistanceCategory != "long") return false;
            if (query.Length > 0)
            {
                foreach (var token in query.Split(' ', StringSplitOptions.RemoveEmptyEntries))
                {
                    if (!e.SearchHaystack.Contains(token, StringComparison.Ordinal))
                        return false;
                }
            }
            return true;
        }).ToArray();

        var selectableMatchCount = matches.Count(m => m.LarcSelectable);
        filterSummaryText.Text = includeConflicts
            ? $"共 {matches.Length} 场（其中 {selectableMatchCount} 场可安排加赛）"
            : $"共 {matches.Length} 场可选赛事（点击「+ 排入」同步定位左侧日历）";

        raceListPanel.Children.Clear();
        if (matches.Length == 0)
        {
            var empty = Note("没有找到符合筛选条件的赛事，可清空关键词或调整筛选条件。");
            empty.Margin = new Thickness(6, 10);
            raceListPanel.Children.Add(empty);
            return;
        }

        foreach (var entry in matches)
            raceListPanel.Children.Add(BuildInGameRaceCard(entry, selectedSet, selectedByTurn, jumpCalendarOnPick: true, showDateLine: true));
    }

    private Control BuildInGameRaceCard(
        UmaCustomRaceEntry entry,
        HashSet<string> selectedSet,
        Dictionary<int, UmaCustomRaceEntry> selectedByTurn,
        bool jumpCalendarOnPick,
        bool showDateLine = false)
    {
        var isSelected = selectedSet.Contains(entry.RaceId);
        selectedByTurn.TryGetValue(entry.LarcOrdinal, out var sameTurnOther);
        var hasSameTurnOther = !isSelected && sameTurnOther != null;

        var rowGrid = new Grid
        {
            ColumnDefinitions = new ColumnDefinitions("Auto,*,Auto"),
            ColumnSpacing = 9,
        };

        var banner = new RaceTitlePlate(entry)
        {
            Opacity = entry.LarcSelectable ? 1.0 : 0.6,
            VerticalAlignment = VerticalAlignment.Center
        };
        ToolTip.SetTip(banner, entry.NameZhCn);
        rowGrid.Children.Add(banner);

        // 2. Middle Info (Grade Pill + Track/Dist/Direction + Fans + Surface/Dist Pills)
        var infoStack = new StackPanel { Spacing = 4, VerticalAlignment = VerticalAlignment.Center };

        var topLine = new WrapPanel { VerticalAlignment = VerticalAlignment.Center };
        var gradePill = GradeBadge(entry.Grade, compact: true);
        gradePill.Margin = new Thickness(0, 0, 6, 1);
        gradePill.VerticalAlignment = VerticalAlignment.Center;
        topLine.Children.Add(gradePill);

        var dirSuffix = string.IsNullOrEmpty(entry.DirectionZh) ? "" : " " + entry.DirectionZh;
        var trackText = $"{entry.VenueZh} {entry.SurfaceZh} {entry.DistanceM}米（{entry.DistanceCategoryZh}）{dirSuffix}";
        topLine.Children.Add(new TextBlock
        {
            Text = trackText,
            FontSize = 11.5,
            FontWeight = FontWeight.SemiBold,
            Opacity = entry.LarcSelectable ? 0.96 : 0.62,
            VerticalAlignment = VerticalAlignment.Center,
        });
        infoStack.Children.Add(topLine);

        var bottomRow = new WrapPanel { VerticalAlignment = VerticalAlignment.Center };
        if (showDateLine)
        {
            bottomRow.Children.Add(new TextBlock
            {
                Text = entry.DateLabelZh + "  ·  ",
                FontSize = 11,
                FontWeight = FontWeight.SemiBold,
                VerticalAlignment = VerticalAlignment.Center,
            });
        }
        bottomRow.Children.Add(new TextBlock
        {
            Text = $"粉丝 ≥ {entry.FanRequirement:N0} 人",
            FontSize = 11,
            Opacity = 0.82,
            Margin = new Thickness(0, 0, 8, 0),
            VerticalAlignment = VerticalAlignment.Center,
        });
        bottomRow.Children.Add(MiniAptitudeTag(entry.SurfaceZh, entry.Surface == "turf"));
        bottomRow.Children.Add(MiniAptitudeTag(entry.DistanceCategoryZh, true));
        infoStack.Children.Add(bottomRow);

        if (!entry.LarcSelectable && !string.IsNullOrWhiteSpace(entry.LarcConflictReason))
        {
            infoStack.Children.Add(new TextBlock
            {
                Text = "不可选：" + entry.LarcConflictReason,
                FontSize = 10.5,
                Foreground = ConflictWarningBrush,
                TextWrapping = TextWrapping.Wrap,
            });
        }
        else if (hasSameTurnOther && sameTurnOther != null)
        {
            infoStack.Children.Add(new TextBlock
            {
                Text = $"同回合已排：{sameTurnOther.ShortNameZhCn}（点击可换选）",
                FontSize = 10.5,
                Opacity = 0.78,
                TextWrapping = TextWrapping.Wrap,
            });
        }

        Grid.SetColumn(infoStack, 1);
        rowGrid.Children.Add(infoStack);

        // 3. Right Action Button + Optional Per-Race Style Selector
        var actionCol = new StackPanel
        {
            Spacing = 4,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Right,
        };
        var actionBtn = new Button
        {
            Name = prefix + "RaceToggle_" + SanitizeId(entry.RaceId),
            Tag = entry.RaceId,
            MinWidth = 78,
            Height = 28,
            MinHeight = 0,
            Padding = new Thickness(8, 2),
            CornerRadius = new CornerRadius(6),
            FontSize = 11.5,
            FontWeight = isSelected ? FontWeight.SemiBold : FontWeight.Normal,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalContentAlignment = HorizontalAlignment.Center,
            IsEnabled = entry.LarcSelectable,
            Content = !entry.LarcSelectable
                ? "剧本冲突"
                : isSelected
                    ? "✓ 已排参赛"
                    : hasSameTurnOther
                        ? "⇄ 换选本场"
                        : "＋ 排入",
        };
        PacerPolishTheme.Secondary(actionBtn);
        actionBtn.FontSize = 12;
        actionBtn.Padding = new Thickness(8, 5);
        if (isSelected)
        {
            PacerPolishTheme.Bind(actionBtn, Button.BackgroundProperty, PacerPolishTheme.OkSoft);
            PacerPolishTheme.Bind(actionBtn, Button.ForegroundProperty, PacerPolishTheme.Ok);
        }
        var captured = entry;
        actionBtn.Click += (_, _) => ToggleOrReplaceRace(captured, jumpCalendar: jumpCalendarOnPick);
        actionCol.Children.Add(actionBtn);

        if (isSelected)
        {
            var hasOverride = raceRunningStyles.TryGetValue(entry.RaceId, out var curOv);
            var curStyleId = hasOverride && curOv != null ? curOv : "inherit";
            var styleIdx = Math.Max(0, Array.FindIndex(PerRaceRunningStyles, p => p.Id == curStyleId));
            var turnStyleCombo = new ComboBox
            {
                Name = prefix + "TurnRaceStyle_" + SanitizeId(entry.RaceId),
                Tag = entry.RaceId,
                ItemsSource = PerRaceRunningStyles.Select(p => "跑法·" + p.CompactLabel).ToArray(),
                SelectedIndex = styleIdx,
                MinWidth = 86,
                Height = 29,
                MinHeight = 0,
                Padding = new Thickness(6, 2),
                FontSize = 11.5,
            };
            turnStyleCombo.IsVisible=!uaf;
            turnStyleCombo.SelectionChanged += (_, _) =>
            {
                if (suppressEvents || turnStyleCombo.SelectedIndex < 0 || turnStyleCombo.SelectedIndex >= PerRaceRunningStyles.Length)
                    return;
                var picked = PerRaceRunningStyles[turnStyleCombo.SelectedIndex].Id;
                SetPerRaceRunningStyle(captured.RaceId, picked, captured.ShortNameZhCn);
            };
            ToolTip.SetTip(turnStyleCombo, "单独设置本场跑法");
            actionCol.Children.Add(turnStyleCombo);
        }

        Grid.SetColumn(actionCol, 2);
        rowGrid.Children.Add(actionCol);

        var raceCard = new Border
        {
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8),
            Padding = new Thickness(8, 6),
            Opacity = entry.LarcSelectable ? 1 : 0.72,
            Child = rowGrid,
        };
        PacerPolishTheme.Bind(raceCard, Border.BackgroundProperty, isSelected ? PacerPolishTheme.OkSoft : PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(raceCard, Border.BorderBrushProperty, isSelected ? PacerPolishTheme.Ok : PacerPolishTheme.Line);
        return raceCard;
    }

    private static Control MiniAptitudeTag(string label, bool showStar)
    {
        var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 2, VerticalAlignment = VerticalAlignment.Center };
        if (showStar)
            row.Children.Add(new TextBlock { Text = "★", FontSize = 9.5, Foreground = StarTint, VerticalAlignment = VerticalAlignment.Center });
        row.Children.Add(new TextBlock { Text = label, FontSize = 10, Opacity = 0.88, VerticalAlignment = VerticalAlignment.Center });
        return new Border
        {
            Background = TagBg,
            BorderBrush = TagBorder,
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8),
            Padding = new Thickness(5, 1),
            Margin = new Thickness(0, 0, 4, 0),
            Child = row,
        };
    }

    private static string SanitizeId(string raceId) => raceId.Replace('.', '_').Replace('-', '_');
}
