using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Media;
using System;

namespace MFAAvalonia.Views.UserControls.Dashboard;

public sealed partial class DashboardCardGrid
{
    private DashboardCard? _draggingCard;
    private Point _dragStartPosition;
    private int _dragStartCol;
    private int _dragStartRow;
    private Rect? _dragPreviewRect;
    private Border? _dragPreviewBorder;
    private IBrush? _dragPreviewFill;
    private IBrush? _dragPreviewStroke;
    private bool _isUpdatingPreviewHost;

    private DashboardCard? _resizingCard;
    private int _resizeStartCol;
    private int _resizeStartRow;
    private int _resizeStartColSpan;
    private int _resizeStartRowSpan;
    private Rect _resizeStartRect;
    private double _resizeDeltaX;
    private double _resizeDeltaY;
    private bool _isResizing;

    private void OnCardDragStarted(object? sender, PointerPressedEventArgs e)
    {
        if (sender is not DashboardCard card)
        {
            return;
        }

        if (card.IsMaximized)
        {
            return;
        }

        _draggingCard = card;
        _dragStartPosition = e.GetPosition(this);
        _dragStartCol = ClampIndex(card.GridColumn, Columns);
        _dragStartRow = ClampIndex(card.GridRow, Rows);

        var colSpan = Math.Max(1, card.GridColumnSpan);
        var rowSpan = Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan);
        UpdateDragPreview(_dragStartCol, _dragStartRow, colSpan, rowSpan);
    }

    private void OnCardDragMoved(object? sender, PointerEventArgs e)
    {
        if (_draggingCard == null)
        {
            return;
        }
        var metrics = GetMetrics(Bounds.Size);
        if (metrics.CellPitchX <= 0 || metrics.CellPitchY <= 0)
        {
            ClearDragPreview();
            return;
        }


        var currentPosition = e.GetPosition(this);
        var deltaX = currentPosition.X - _dragStartPosition.X;
        var deltaY = currentPosition.Y - _dragStartPosition.Y;

        var deltaCol = (int)Math.Round(deltaX / metrics.CellPitchX);
        var deltaRow = (int)Math.Round(deltaY / metrics.CellPitchY);

        var targetCol = Math.Clamp(_dragStartCol + deltaCol, 0, Columns - 1);
        var targetRow = Math.Clamp(_dragStartRow + deltaRow, 0, Rows - 1);

        var colSpan = Math.Max(1, _draggingCard.GridColumnSpan);
        var rowSpan = Math.Max(1, _draggingCard.IsCollapsed ? 1 : _draggingCard.GridRowSpan);

        targetCol = Math.Clamp(targetCol, 0, Columns - colSpan);
        targetRow = Math.Clamp(targetRow, 0, Rows - rowSpan);

        if (!CanPlace(_draggingCard, targetCol, targetRow, colSpan, rowSpan))
        {
            ClearDragPreview();
            return;
        }

        UpdateDragPreview(targetCol, targetRow, colSpan, rowSpan);

        _draggingCard.GridColumn = targetCol;
        _draggingCard.GridRow = targetRow;
        InvalidateArrange();
    }

    private void OnCardDragEnded(object? sender, PointerReleasedEventArgs e)
    {
        _draggingCard = null;
        ClearDragPreview();
        SaveLayouts();
    }

    private void OnCardResizeStarted(object? sender, DashboardCardResizeEventArgs e)
    {
        if (sender is not DashboardCard card)
        {
            return;
        }

        if (card.IsMaximized)
        {
            return;
        }

        _resizingCard = card;
        _resizeStartCol = ClampIndex(card.GridColumn, Columns);
        _resizeStartRow = ClampIndex(card.GridRow, Rows);
        _resizeStartColSpan = Math.Max(1, card.GridColumnSpan);
        _resizeStartRowSpan = Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan);
        _resizeDeltaX = 0;
        _resizeDeltaY = 0;
        _isResizing = true;

        _resizeStartRect = GetRectFromGrid(_resizeStartCol, _resizeStartRow, _resizeStartColSpan, _resizeStartRowSpan);
        UpdateDragPreview(_resizeStartCol, _resizeStartRow, _resizeStartColSpan, _resizeStartRowSpan);
    }

    private void OnCardResized(object? sender, DashboardCardResizeEventArgs e)
    {
        if (sender is not DashboardCard card || !_isResizing || !ReferenceEquals(card, _resizingCard))
        {
            return;
        }

        _resizeDeltaX = e.HorizontalChange;
        _resizeDeltaY = e.VerticalChange;

        if (!TryBuildResizeLayout(card, e.Direction, _resizeDeltaX, _resizeDeltaY,
                out var newCol, out var newRow, out var newColSpan, out var newRowSpan))
        {
            ClearDragPreview();
            return;
        }

        UpdateDragPreview(newCol, newRow, newColSpan, newRowSpan);
    }

    private void OnCardResizeCompleted(object? sender, DashboardCardResizeEventArgs e)
    {
        if (sender is not DashboardCard card || !_isResizing || !ReferenceEquals(card, _resizingCard))
        {
            return;
        }

        if (TryBuildResizeLayout(card, e.Direction, _resizeDeltaX, _resizeDeltaY,
                out var newCol, out var newRow, out var newColSpan, out var newRowSpan))
        {
            card.GridColumn = newCol;
            card.GridRow = newRow;
            card.GridColumnSpan = newColSpan;
            card.GridRowSpan = card.IsCollapsed ? 1 : newRowSpan;

            if (!card.IsCollapsed)
            {
                card.ExpandedColumnSpan = newColSpan;
                card.ExpandedRowSpan = newRowSpan;
            }

            InvalidateMeasure();
            InvalidateArrange();
            SaveLayouts();
        }

        _isResizing = false;
        _resizingCard = null;
        ClearDragPreview();
    }

    private bool TryBuildResizeLayout(
        DashboardCard card,
        string direction,
        double horizontalChange,
        double verticalChange,
        out int newCol,
        out int newRow,
        out int newColSpan,
        out int newRowSpan)
    {
        newCol = _resizeStartCol;
        newRow = _resizeStartRow;
        newColSpan = Math.Max(1, _resizeStartColSpan);
        newRowSpan = Math.Max(1, card.IsCollapsed ? 1 : _resizeStartRowSpan);

        var metrics = GetMetrics(Bounds.Size);
        if (metrics.CellPitchX <= 0 || metrics.CellPitchY <= 0)
        {
            return false;
        }

        var rect = _resizeStartRect;
        var x = rect.X;
        var y = rect.Y;
        var w = rect.Width;
        var h = rect.Height;

        if (string.Equals(direction, "br", StringComparison.OrdinalIgnoreCase))
        {
            horizontalChange = -horizontalChange;
            verticalChange = -verticalChange;
        }
        else if (string.Equals(direction, "bl", StringComparison.OrdinalIgnoreCase)
                 || string.Equals(direction, "tr", StringComparison.OrdinalIgnoreCase))
        {
            (horizontalChange, verticalChange) = (verticalChange, horizontalChange);
            if (string.Equals(direction, "bl", StringComparison.OrdinalIgnoreCase))
                verticalChange = -verticalChange;
            if (string.Equals(direction, "tr", StringComparison.OrdinalIgnoreCase))
                horizontalChange = -horizontalChange;
        }

        switch (direction)
        {
            case "r":
            case "tr":
            case "br":
                w += horizontalChange;
                break;
            case "l":
            case "tl":
            case "bl":
                x += horizontalChange;
                w -= horizontalChange;
                break;
        }

        if (!card.IsCollapsed)
        {
            switch (direction)
            {
                case "b":
                case "bl":
                case "br":
                    h += verticalChange;
                    break;
                case "t":
                case "tl":
                case "tr":
                    y += verticalChange;
                    h -= verticalChange;
                    break;
            }
        }

        w = Math.Max(0, w);
        h = Math.Max(0, h);

        newCol = (int)Math.Round((x - Padding.Left) / metrics.CellPitchX);
        newRow = (int)Math.Round((y - Padding.Top) / metrics.CellPitchY);
        newColSpan = (int)Math.Round((w + CellSpacing) / metrics.CellPitchX);
        newRowSpan = (int)Math.Round((h + CellSpacing) / metrics.CellPitchY);

        newColSpan = Math.Max(1, newColSpan);
        newRowSpan = Math.Max(1, newRowSpan);

        if (card.IsCollapsed)
        {
            newRow = _resizeStartRow;
            newRowSpan = 1;
        }

        newCol = Math.Clamp(newCol, 0, Columns - 1);
        newRow = Math.Clamp(newRow, 0, Rows - 1);
        newColSpan = Math.Clamp(newColSpan, 1, Columns - newCol);
        newRowSpan = Math.Clamp(newRowSpan, 1, Rows - newRow);

        return CanPlace(card, newCol, newRow, newColSpan, newRowSpan);
    }

    private void UpdateDragPreview(int col, int row, int colSpan, int rowSpan)
    {
        var metrics = GetMetrics(Bounds.Size);
        if (metrics.CellPitchX <= 0 || metrics.CellPitchY <= 0)
        {
            ClearDragPreview();
            return;
        }

        var columns = Math.Max(1, Columns);
        var rows = Math.Max(1, Rows);

        colSpan = Math.Clamp(colSpan, 1, columns - col);
        rowSpan = Math.Clamp(rowSpan, 1, rows - row);

        var x = Padding.Left + col * metrics.CellPitchX;
        var y = Padding.Top + row * metrics.CellPitchY;

        var w = colSpan * metrics.CellWidth + (colSpan - 1) * CellSpacing;
        var h = rowSpan * metrics.CellHeight + (rowSpan - 1) * CellSpacing;

        _dragPreviewRect = new Rect(x, y, Math.Max(0, w), Math.Max(0, h));
        EnsureDragPreviewResources();

        if (_dragPreviewBorder != null)
        {
            _dragPreviewBorder.IsVisible = true;
        }

        InvalidateArrange();
    }

    private void ClearDragPreview()
    {
        if (_dragPreviewRect == null)
        {
            return;
        }

        _dragPreviewRect = null;
        if (_dragPreviewBorder != null)
        {
            _dragPreviewBorder.IsVisible = false;
        }

        InvalidateArrange();
    }

    private void EnsureDragPreviewResources()
    {
        if (_dragPreviewBorder == null)
        {
            return;
        }

        if (_dragPreviewFill != null && _dragPreviewStroke != null)
        {
            return;
        }

        if (TryGetResource("SukiPrimaryColor25", ActualThemeVariant, out var fill))
        {
            _dragPreviewFill = fill switch
            {
                IBrush brush => brush,
                Color color => new SolidColorBrush(color),
                _ => _dragPreviewFill
            };
        }

        _dragPreviewFill ??= new SolidColorBrush(Color.FromArgb(40, 64, 128, 255));

        if (TryGetResource("SukiPrimaryColor", ActualThemeVariant, out var stroke))
        {
            _dragPreviewStroke = stroke switch
            {
                IBrush brush => brush,
                Color color => new SolidColorBrush(color),
                _ => _dragPreviewStroke
            };
        }

        _dragPreviewStroke ??= new SolidColorBrush(Colors.DodgerBlue);

        _dragPreviewBorder.Background = _dragPreviewFill;
        _dragPreviewBorder.BorderBrush = _dragPreviewStroke;
    }

    private void ArrangeDragPreview()
    {
        if (_dragPreviewBorder == null)
        {
            return;
        }

        if (_dragPreviewRect is { } rect && _dragPreviewBorder.IsVisible)
        {
            _dragPreviewBorder.Arrange(rect);
        }
        else
        {
            _dragPreviewBorder.Arrange(new Rect(0, 0, 0, 0));
        }
    }

    private void EnsureDragPreviewHost()
    {
        if (_dragPreviewBorder == null)
        {
            return;
        }

        if (_isUpdatingPreviewHost)
        {
            return;
        }

        var index = Children.IndexOf(_dragPreviewBorder);
        if (index == -1)
        {
            _isUpdatingPreviewHost = true;
            Children.Add(_dragPreviewBorder);
            _isUpdatingPreviewHost = false;
            return;
        }

        if (index != Children.Count - 1)
        {
            _isUpdatingPreviewHost = true;
            Children.RemoveAt(index);
            Children.Add(_dragPreviewBorder);
            _isUpdatingPreviewHost = false;
        }
    }
}
