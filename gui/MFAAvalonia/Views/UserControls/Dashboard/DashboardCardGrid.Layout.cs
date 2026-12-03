using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using MFAAvalonia.Helper.ValueType;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Views.UserControls.Dashboard;

public sealed partial class DashboardCardGrid
{
    protected override Size MeasureOverride(Size availableSize)
    {
        var columns = Math.Max(1, Columns);
        var rows = Math.Max(1, Rows);

        var sizeForMetrics = new Size(
            double.IsInfinity(availableSize.Width) ? Bounds.Width : availableSize.Width,
            double.IsInfinity(availableSize.Height) ? Bounds.Height : availableSize.Height);

        var metrics = GetMetrics(sizeForMetrics);

        foreach (var child in Children)
        {
            if (child is not Control c)
            {
                continue;
            }

            if (ReferenceEquals(child, _dragPreviewBorder))
            {
                var rect = _dragPreviewRect ?? new Rect();
                c.Measure(new Size(Math.Max(0, rect.Width), Math.Max(0, rect.Height)));
                continue;
            }

            if (child is Thumb splitter && _columnSplitters.Contains(splitter))
            {
                c.Measure(new Size(16, Math.Max(0, sizeForMetrics.Height)));
                continue;
            }

            if (child is Thumb rowSplitter && _rowSplitters.Contains(rowSplitter))
            {
                c.Measure(new Size(Math.Max(0, sizeForMetrics.Width), 16));
                continue;
            }

            if (child is DashboardCard card)
            {
                if (!card.IsVisible)
                {
                    c.Measure(new Size(0, 0));
                    continue;
                }

                if (card.IsMaximized)
                {
                    var maxWidth = Math.Max(0, sizeForMetrics.Width - Padding.Left - Padding.Right);
                    var maxHeight = Math.Max(0, sizeForMetrics.Height - Padding.Top - Padding.Bottom);
                    c.Measure(new Size(maxWidth, maxHeight));
                    continue;
                }

                var colSpan = Math.Max(1, card.GridColumnSpan);
                var rowSpan = Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan);
                colSpan = Math.Clamp(colSpan, 1, columns);
                rowSpan = Math.Clamp(rowSpan, 1, rows);

                var w = colSpan * metrics.CellWidth + (colSpan - 1) * CellSpacing;
                var h = rowSpan * metrics.CellHeight + (rowSpan - 1) * CellSpacing;

                c.Measure(new Size(Math.Max(0, w), Math.Max(0, h)));
                continue;
            }

            c.Measure(availableSize);
        }

        return availableSize;
    }

    protected override Size ArrangeOverride(Size finalSize)
    {
        var columns = Math.Max(1, Columns);
        var rows = Math.Max(1, Rows);
        var metrics = GetMetrics(finalSize);
        var arrangedRects = new Dictionary<DashboardCard, Rect>();
        Rect? maximizedRect = null;

        foreach (var child in Children.OfType<Control>())
        {
            if (ReferenceEquals(child, _dragPreviewBorder))
            {
                continue;
            }

            if (child is Thumb splitter && _columnSplitters.Contains(splitter))
            {
                continue;
            }

            if (child is Thumb rowSplitter && _rowSplitters.Contains(rowSplitter))
            {
                continue;
            }

            if (child is not DashboardCard card)
            {
                child.Arrange(new Rect(finalSize));
                continue;
            }

            if (!card.IsVisible)
            {
                child.Arrange(new Rect(0, 0, 0, 0));
                continue;
            }
            var isMaximizeVisual = card.IsMaximized
                || (ReferenceEquals(card, _maximizedCard) && card.IsMaximizeTransitionActive);

            if (isMaximizeVisual)
            {
                var maxWidth = Math.Max(0, finalSize.Width - Padding.Left - Padding.Right);
                var maxHeight = Math.Max(0, finalSize.Height - Padding.Top - Padding.Bottom);
                var rect1 = new Rect(Padding.Left, Padding.Top, maxWidth, maxHeight);
                var arranged1 = _activeRectAnimations.GetValueOrDefault(card, rect1);
                child.Arrange(arranged1);
                UpdateLastArranged(card, rect1);
                HandlePendingTransition(card, rect1);
                arrangedRects[card] = arranged1;
                maximizedRect = arranged1;
                continue;
            }

            var col = ClampIndex(card.GridColumn, columns);
            var row = ClampIndex(card.GridRow, rows);

            var colSpan = Math.Max(1, card.GridColumnSpan);
            var rowSpan = Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan);

            colSpan = Math.Clamp(colSpan, 1, columns - col);
            rowSpan = Math.Clamp(rowSpan, 1, rows - row);

            var x = Padding.Left + col * metrics.CellPitchX;
            var y = Padding.Top + row * metrics.CellPitchY;

            var w = colSpan * metrics.CellWidth + (colSpan - 1) * CellSpacing;
            var h = rowSpan * metrics.CellHeight + (rowSpan - 1) * CellSpacing;

            card.GridColumn = col;
            card.GridRow = row;
            card.GridColumnSpan = colSpan;
            card.GridRowSpan = rowSpan;

            var rect = new Rect(x, y, Math.Max(0, w), Math.Max(0, h));
            var arranged = _activeRectAnimations.GetValueOrDefault(card, rect);
            child.Arrange(arranged);
            UpdateLastArranged(card, rect);
            HandlePendingTransition(card, rect);
            arrangedRects[card] = arranged;
        }

        ApplyMaximizeOpacityMask(maximizedRect, arrangedRects);
        ArrangeDragPreview();
        ArrangeColumnSplitters(finalSize);
        ArrangeRowSplitters(finalSize);

        return finalSize;
    }

    private (double CellWidth, double CellHeight, double CellPitchX, double CellPitchY) GetMetrics(Size size)
    {
        var columns = Math.Max(1, Columns);
        var rows = Math.Max(1, Rows);

        var innerW = Math.Max(0, size.Width - Padding.Left - Padding.Right);
        var innerH = Math.Max(0, size.Height - Padding.Top - Padding.Bottom);

        var w = Math.Max(0, innerW - (columns - 1) * CellSpacing) / columns;
        var h = Math.Max(0, innerH - (rows - 1) * CellSpacing) / rows;

        return (w, h, w + CellSpacing, h + CellSpacing);
    }
    private static int ClampIndex(int index, int count)
    {
        if (count <= 0)
        {
            return 0;
        }

        return Math.Clamp(index, 0, count - 1);
    }

    private Rect GetRectFromGrid(int col, int row, int colSpan, int rowSpan)
    {
        var metrics = GetMetrics(Bounds.Size);
        var x = Padding.Left + col * metrics.CellPitchX;
        var y = Padding.Top + row * metrics.CellPitchY;
        var w = colSpan * metrics.CellWidth + (colSpan - 1) * CellSpacing;
        var h = rowSpan * metrics.CellHeight + (rowSpan - 1) * CellSpacing;
        return new Rect(x, y, Math.Max(0, w), Math.Max(0, h));
    }

    private bool CanPlace(DashboardCard movingCard, int col, int row, int colSpan, int rowSpan)
    {
        if (Columns <= 0 || Rows <= 0)
        {
            return false;
        }

        if (col < 0 || row < 0 || col + colSpan > Columns || row + rowSpan > Rows)
        {
            return false;
        }

        var occupied = BuildOccupied(exclude: movingCard);

        for (var c = col; c < col + colSpan; c++)
        {
            for (var r = row; r < row + rowSpan; r++)
            {
                if (occupied[c, r])
                {
                    return false;
                }
            }
        }

        return true;
    }

    private bool[,] BuildOccupied(DashboardCard? exclude)
    {
        var cols = Math.Max(1, Columns);
        var rows = Math.Max(1, Rows);

        var occupied = new bool[cols, rows];

        foreach (var card in Children.OfType<DashboardCard>())
        {
            if (ReferenceEquals(card, exclude))
            {
                continue;
            }

            if (!card.IsVisible)
            {
                continue;
            }

            var col = ClampIndex(card.GridColumn, cols);
            var row = ClampIndex(card.GridRow, rows);

            var colSpan = Math.Max(1, card.GridColumnSpan);
            var rowSpan = Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan);

            colSpan = Math.Clamp(colSpan, 1, cols - col);
            rowSpan = Math.Clamp(rowSpan, 1, rows - row);

            for (var c = col; c < col + colSpan; c++)
            {
                for (var r = row; r < row + rowSpan; r++)
                {
                    occupied[c, r] = true;
                }
            }
        }

        return occupied;
    }

    private bool HasOverlaps(IEnumerable<DashboardCardLayout> layouts, int columns, int rows)
    {
        columns = Math.Max(1, columns);
        rows = Math.Max(1, rows);

        var occupied = new bool[columns, rows];

        foreach (var layout in layouts)
        {
            if (string.IsNullOrWhiteSpace(layout.Id))
            {
                continue;
            }

            // Hidden cards do not occupy dashboard cells. This is especially important for
            // LiveView: when it is disabled, another card may intentionally be moved into its
            // saved position. Treating the hidden card as occupied here would reject that valid
            // layout on the next launch and silently restore the default layout.
            var card = Children.OfType<DashboardCard>()
                .FirstOrDefault(c => string.Equals(c.CardId, layout.Id, StringComparison.OrdinalIgnoreCase));
            if (card is { IsVisible: false })
            {
                continue;
            }

            var colSpan = Math.Max(1, layout.ColSpan);
            var rowSpan = layout.IsCollapsed ? 1 : Math.Max(1, layout.RowSpan);

            if (layout.Col < 0 || layout.Row < 0)
            {
                return true;
            }

            if (layout.Col >= columns || layout.Row >= rows)
            {
                return true;
            }

            if (layout.Col + colSpan > columns || layout.Row + rowSpan > rows)
            {
                return true;
            }

            for (var c = layout.Col; c < layout.Col + colSpan; c++)
            {
                for (var r = layout.Row; r < layout.Row + rowSpan; r++)
                {
                    if (occupied[c, r])
                    {
                        return true;
                    }

                    occupied[c, r] = true;
                }
            }
        }

        return false;
    }

    private bool TryPlaceCard(DashboardCard card, int col, int row, int colSpan, int rowSpan)
    {
        col = Math.Clamp(col, 0, Math.Max(0, Columns - 1));
        row = Math.Clamp(row, 0, Math.Max(0, Rows - 1));
        colSpan = Math.Clamp(colSpan, 1, Math.Max(1, Columns - col));
        rowSpan = Math.Clamp(rowSpan, 1, Math.Max(1, Rows - row));

        if (!CanPlace(card, col, row, colSpan, rowSpan))
        {
            return false;
        }

        card.GridColumn = col;
        card.GridRow = row;
        card.GridColumnSpan = colSpan;
        card.GridRowSpan = rowSpan;
        return true;
    }

    private bool TryPlaceFirstAvailable(DashboardCard card, int colSpan, int rowSpan)
    {
        if (Columns <= 0 || Rows <= 0)
        {
            return false;
        }

        colSpan = Math.Clamp(colSpan, 1, Columns);
        rowSpan = Math.Clamp(rowSpan, 1, Rows);

        for (var row = 0; row <= Rows - rowSpan; row++)
        {
            for (var col = 0; col <= Columns - colSpan; col++)
            {
                if (CanPlace(card, col, row, colSpan, rowSpan))
                {
                    card.GridColumn = col;
                    card.GridRow = row;
                    card.GridColumnSpan = colSpan;
                    card.GridRowSpan = rowSpan;
                    return true;
                }
            }
        }

        return false;
    }

    private bool TryPlaceBestAvailableWithin(DashboardCard card, int maxColSpan, int maxRowSpan)
    {
        if (Columns <= 0 || Rows <= 0)
        {
            return false;
        }

        maxColSpan = Math.Clamp(maxColSpan, 1, Columns);
        maxRowSpan = Math.Clamp(maxRowSpan, 1, Rows);

        for (var area = maxColSpan * maxRowSpan - 1; area >= 1; area--)
        {
            for (var rowSpan = maxRowSpan; rowSpan >= 1; rowSpan--)
            {
                for (var colSpan = maxColSpan; colSpan >= 1; colSpan--)
                {
                    if (colSpan * rowSpan != area)
                    {
                        continue;
                    }

                    if (TryPlaceFirstAvailable(card, colSpan, rowSpan))
                    {
                        return true;
                    }
                }
            }
        }

        return false;
    }
}
