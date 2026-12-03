using Avalonia;
using Avalonia.Media;
using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.Linq;
using MFAAvalonia.Extensions;

namespace MFAAvalonia.Views.UserControls.Dashboard;

public sealed partial class DashboardCardGrid
{
    private DashboardCard? _maximizedCard;
    private HiddenLayout? _maximizedLayout;
    private bool _isApplyingMaximize;

    private readonly Dictionary<DashboardCard, HiddenLayout> _hiddenCards = new();
    private readonly HashSet<DashboardCard> _restoringHiddenCards = new();

    private void OnCardCollapseStateChanged(object? sender, bool e)
    {
        if (sender is not DashboardCard card)
        {
            return;
        }

        if (card.IsMaximized)
        {
            return;
        }

        var col = ClampIndex(card.GridColumn, Columns);
        var row = ClampIndex(card.GridRow, Rows);
        var colSpan = Math.Max(1, card.GridColumnSpan);
        var rowSpan = Math.Max(1, card.GridRowSpan);

        var fromRect = GetRectFromGrid(col, row, colSpan, rowSpan);

        if (card.IsCollapsed)
        {
            card.ExpandedRowSpan = Math.Max(1, card.GridRowSpan);
            card.ExpandedColumnSpan = Math.Max(1, card.GridColumnSpan);
            card.GridRowSpan = 1;
        }
        else
        {
            var desiredRowSpan = Math.Max(1, card.ExpandedRowSpan);
            var maxRowSpan = GetMaxAvailableRowSpan(card, col, row, colSpan);
            card.GridRowSpan = Math.Clamp(desiredRowSpan, 1, Math.Max(1, maxRowSpan));
        }

        InvalidateMeasure();
        InvalidateArrange();

        var toRect = GetRectFromGrid(col, row, colSpan, card.GridRowSpan);
        StartRectTransition(card, fromRect, toRect, SaveLayouts);
    }


    private int GetMaxAvailableRowSpan(DashboardCard card, int col, int row, int colSpan)
    {
        if (Rows <= 0)
        {
            return 1;
        }

        var occupied = BuildOccupied(exclude: card);
        var max = 0;

        for (var r = row; r < Rows; r++)
        {
            var blocked = false;
            for (var c = col; c < col + colSpan; c++)
            {
                if (occupied[c, r])
                {
                    blocked = true;
                    break;
                }
            }

            if (blocked)
            {
                break;
            }

            max++;
        }

        return Math.Max(1, max);
    }

    private void OnCardVisibilityChanged(DashboardCard card, bool isVisible)
    {
        if (!isVisible)
        {
            if (_restoringHiddenCards.Contains(card))
            {
                InvalidateMeasure();
                InvalidateArrange();
                return;
            }

            if (!_hiddenCards.ContainsKey(card))
            {
                _hiddenCards[card] = HiddenLayout.FromCard(card);
            }

            InvalidateMeasure();
            InvalidateArrange();
            return;
        }

        if (!_hiddenCards.TryGetValue(card, out var layout))
        {
            return;
        }

        _restoringHiddenCards.Add(card);

        try
        {
            var col = ClampIndex(layout.Col, Columns);
            var row = ClampIndex(layout.Row, Rows);
            var colSpan = Math.Max(1, layout.ColSpan);
            var rowSpan = layout.IsCollapsed ? 1 : Math.Max(1, layout.RowSpan);

            colSpan = Math.Clamp(colSpan, 1, Columns - col);
            rowSpan = Math.Clamp(rowSpan, 1, Rows - row);

            var placed = TryPlaceCard(card, col, row, colSpan, rowSpan)
                         || TryPlaceFirstAvailable(card, colSpan, rowSpan);

            if (!placed)
            {
                if (IsLiveViewCard(card))
                {
                    placed = TryPlaceBestAvailableWithin(card, colSpan, rowSpan);
                    if (!placed)
                    {
                        _hiddenCards[card] = layout;
                        card.IsVisible = false;
                        ToastHelper.Warn(
                            LangKeys.Warning.ToLocalization(),
                            "实时画面已开启，但当前布局没有可用空间，请调整主页面卡片布局。");
                        return;
                    }
                }
                else
                {
                    placed = TryPlaceFirstAvailable(card, 1, 1);
                    if (!placed)
                    {
                        placed = TryPlaceCard(card, 0, 0, 1, 1);
                    }
                }
            }

            if (!placed)
            {
                return;
            }

            _hiddenCards.Remove(card);
            card.ExpandedColumnSpan = Math.Max(1, layout.ExpandedColSpan);
            card.ExpandedRowSpan = Math.Max(1, layout.ExpandedRowSpan);
            card.IsCollapsed = layout.IsCollapsed;

            InvalidateMeasure();
            InvalidateArrange();
            SaveLayouts();
        }
        finally
        {
            _restoringHiddenCards.Remove(card);
        }
    }

    private static bool IsLiveViewCard(DashboardCard card)
    {
        return string.Equals(card.CardId, "live_view", StringComparison.OrdinalIgnoreCase);
    }

    private sealed class HiddenLayout
    {
        public int Col { get; init; }
        public int Row { get; init; }
        public int ColSpan { get; init; }
        public int RowSpan { get; init; }
        public int ExpandedColSpan { get; init; }
        public int ExpandedRowSpan { get; init; }
        public bool IsCollapsed { get; init; }

        public static HiddenLayout FromCard(DashboardCard card)
        {
            return new HiddenLayout
            {
                Col = card.GridColumn,
                Row = card.GridRow,
                ColSpan = card.GridColumnSpan,
                RowSpan = card.GridRowSpan,
                ExpandedColSpan = card.ExpandedColumnSpan,
                ExpandedRowSpan = card.ExpandedRowSpan,
                IsCollapsed = card.IsCollapsed
            };
        }
    }

    private void OnCardMaximizeStateChanged(object? sender, bool isMaximized)
    {
        if (sender is not DashboardCard card || _isApplyingMaximize)
        {
            return;
        }

        if (isMaximized)
        {
            ApplyMaximize(card);
        }
        else
        {
            RestoreMaximize(card);
        }
    }

    private void EnsureMaximizedCardState()
    {
        if (_maximizedCard != null)
        {
            return;
        }

        var maximized = Children.OfType<DashboardCard>()
            .FirstOrDefault(card => card.IsMaximized);

        if (maximized != null)
        {
            ApplyMaximize(maximized);
        }
    }


    private void ApplyMaximize(DashboardCard card)
    {
        if (_maximizedCard != null && !ReferenceEquals(_maximizedCard, card))
        {
            _isApplyingMaximize = true;
            _maximizedCard.IsMaximized = false;
            _isApplyingMaximize = false;
            RestoreMaximize(_maximizedCard);
        }

        if (ReferenceEquals(_maximizedCard, card))
        {
            return;
        }

        _suppressLayoutSave = true;
        _maximizedCard = card;
        _maximizedLayout = HiddenLayout.FromCard(card);
        card.IsMaximizeTransitionActive = true;
        card.ZIndex = 100;

        card.IsCollapsed = false;

        var fromRect = _lastArranged.TryGetValue(card, out var last)
            ? last
            : GetRectFromGrid(
                ClampIndex(card.GridColumn, Columns),
                ClampIndex(card.GridRow, Rows),
                Math.Max(1, card.GridColumnSpan),
                Math.Max(1, card.GridRowSpan));

        var toRect = new Rect(
            Padding.Left,
            Padding.Top,
            Math.Max(0, Bounds.Width - Padding.Left - Padding.Right),
            Math.Max(0, Bounds.Height - Padding.Top - Padding.Bottom));

        _suppressLayoutSave = false;
        StartRectTransition(card, fromRect, toRect, () =>
        {
            foreach (var other in Children.OfType<DashboardCard>())
            {
                if (!ReferenceEquals(other, card))
                {
                    other.IsVisible = false;
                }
            }
        });
        InvalidateMeasure();
        InvalidateArrange();
    }

    private void RestoreMaximize(DashboardCard card)
    {
        if (!ReferenceEquals(_maximizedCard, card))
        {
            return;
        }

        _suppressLayoutSave = true;

        if (_maximizedLayout != null)
        {
            card.ExpandedColumnSpan = Math.Max(1, _maximizedLayout.ExpandedColSpan);
            card.ExpandedRowSpan = Math.Max(1, _maximizedLayout.ExpandedRowSpan);
            card.IsCollapsed = _maximizedLayout.IsCollapsed;
        }

        foreach (var other in Children.OfType<DashboardCard>())
        {
            if (!ReferenceEquals(other, card))
            {
                other.IsVisible = true;
            }
        }

        card.IsMaximizeTransitionActive = true;
        card.ZIndex = 100;

        var fromRect = _lastArranged.TryGetValue(card, out var last)
            ? last
            : new Rect(
                Padding.Left,
                Padding.Top,
                Math.Max(0, Bounds.Width - Padding.Left - Padding.Right),
                Math.Max(0, Bounds.Height - Padding.Top - Padding.Bottom));

        var toRect = GetRectFromGrid(
            ClampIndex(card.GridColumn, Columns),
            ClampIndex(card.GridRow, Rows),
            Math.Max(1, card.GridColumnSpan),
            Math.Max(1, card.GridRowSpan));

        StartRectTransition(card, fromRect, toRect, () =>
        {
            card.IsMaximizeTransitionActive = false;
            card.ZIndex = 0;
            _maximizedCard = null;
            _maximizedLayout = null;
            _suppressLayoutSave = false;
            InvalidateMeasure();
            InvalidateArrange();
        });
    }

    private void ApplyMaximizeOpacityMask(Rect? maximizedRect, Dictionary<DashboardCard, Rect> arrangedRects)
    {
        if (maximizedRect is not { } maxRect)
        {
            foreach (var card in arrangedRects.Keys)
            {
                card.OpacityMask = null;
            }
            return;
        }

        foreach (var (card, rect) in arrangedRects)
        {
            if (card.IsMaximized || ReferenceEquals(card, _maximizedCard))
            {
                card.OpacityMask = null;
                continue;
            }

            var intersection = rect.Intersect(maxRect);
            if (intersection.Width <= 0 || intersection.Height <= 0)
            {
                card.OpacityMask = null;
                continue;
            }

            var topLeft = this.TranslatePoint(intersection.Position, card);
            var bottomRight = this.TranslatePoint(intersection.BottomRight, card);
            if (topLeft == null || bottomRight == null)
            {
                card.OpacityMask = null;
                continue;
            }

            var left = Math.Min(topLeft.Value.X, bottomRight.Value.X);
            var top = Math.Min(topLeft.Value.Y, bottomRight.Value.Y);
            var right = Math.Max(topLeft.Value.X, bottomRight.Value.X);
            var bottom = Math.Max(topLeft.Value.Y, bottomRight.Value.Y);

            var localIntersect = new Rect(new Point(left, top), new Point(right, bottom));
            var cardRect = new Rect(0, 0, rect.Width, rect.Height);

            var clipGeometry = new CombinedGeometry(
                GeometryCombineMode.Exclude,
                new RectangleGeometry(cardRect),
                new RectangleGeometry(localIntersect));

            card.OpacityMask = new DrawingBrush
            {
                Stretch = Stretch.None,
                AlignmentX = AlignmentX.Left,
                AlignmentY = AlignmentY.Top,
                Drawing = new GeometryDrawing
                {
                    Brush = Brushes.White,
                    Geometry = clipGeometry
                }
            };
        }
    }
}
