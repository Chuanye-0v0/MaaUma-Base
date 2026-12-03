using Avalonia;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Media;
using Avalonia.Reactive;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Views.UserControls.Dashboard;

public sealed partial class DashboardCardGrid
{
    private readonly List<Thumb> _columnSplitters = new();
    private readonly List<Thumb> _rowSplitters = new();
    private bool _isSyncingRowSplitters;
    private bool _isUpdatingSplitterHost;
    private SplitterDragContext? _activeSplitterContext;
    private SplitterLayout? _activeSplitterLayout;
    private RowSplitterDragContext? _activeRowSplitterContext;
    private Thumb? _activeSplitterThumb;
    private Thumb? _activeRowSplitterThumb;
    private bool _isSplitterDragging;
    private bool _isRowSplitterDragging;

    private void EnsureSplitters()
    {
        var required = Math.Max(0, Columns - 1);

        for (var i = _columnSplitters.Count - 1; i >= required; i--)
        {
            var splitter = _columnSplitters[i];
            splitter.DragDelta -= OnSplitterDragDelta;
            splitter.DragStarted -= OnSplitterDragStarted;
            splitter.DragCompleted -= OnSplitterDragCompleted;
            splitter.PointerEntered -= OnSplitterPointerEntered;
            splitter.PointerExited -= OnSplitterPointerExited;
            _columnSplitters.RemoveAt(i);
            Children.Remove(splitter);
        }

        for (var i = _columnSplitters.Count; i < required; i++)
        {
            var splitter = new Thumb
            {
                Tag = i,
                IsVisible = false,
                Background = Brushes.Transparent,
                ZIndex = 20,
                Opacity = 0,
                Classes =
                {
                    "DashboardGridSplitter"
                }
            };
            splitter.PointerEntered += OnSplitterPointerEntered;
            splitter.PointerExited += OnSplitterPointerExited;
            splitter.DragDelta += OnSplitterDragDelta;
            splitter.DragStarted += OnSplitterDragStarted;
            splitter.DragCompleted += OnSplitterDragCompleted;
            _columnSplitters.Add(splitter);
            Children.Add(splitter);
        }

        for (var i = 0; i < _columnSplitters.Count; i++)
        {
            _columnSplitters[i].Tag = i;
        }
    }

    private void EnsureRowSplitters()
    {
        if (_isRowSplitterDragging)
        {
            return;
        }

        var layouts = BuildRowSplitterLayouts();
        SyncRowSplitters(layouts);
    }

    private void SyncRowSplitters(IReadOnlyList<RowSplitterLayout> layouts)
    {
        if (_isSyncingRowSplitters)
        {
            return;
        }

        _isSyncingRowSplitters = true;
        try
        {
            var required = Math.Max(0, layouts.Count);

            for (var i = _rowSplitters.Count - 1; i >= required; i--)
            {
                var splitter = _rowSplitters[i];
                splitter.DragDelta -= OnRowSplitterDragDelta;
                splitter.DragStarted -= OnRowSplitterDragStarted;
                splitter.DragCompleted -= OnRowSplitterDragCompleted;
                splitter.PointerEntered -= OnRowSplitterPointerEntered;
                splitter.PointerExited -= OnRowSplitterPointerExited;
                _rowSplitters.RemoveAt(i);
                Children.Remove(splitter);
            }

            for (var i = _rowSplitters.Count; i < required; i++)
            {
                var splitter = new Thumb
                {
                    Tag = null,
                    IsVisible = false,
                    Background = Brushes.Transparent,
                    ZIndex = 20,
                    Opacity = 0,
                    Classes =
                    {
                        "DashboardGridSplitterHorizontal"
                    }
                };
                splitter.PointerEntered += OnRowSplitterPointerEntered;
                splitter.PointerExited += OnRowSplitterPointerExited;
                splitter.DragDelta += OnRowSplitterDragDelta;
                splitter.DragStarted += OnRowSplitterDragStarted;
                splitter.DragCompleted += OnRowSplitterDragCompleted;
                _rowSplitters.Add(splitter);
                Children.Add(splitter);
            }

            var assignCount = Math.Min(required, _rowSplitters.Count);
            for (var i = 0; i < assignCount; i++)
            {
                _rowSplitters[i].Tag = layouts[i];
            }
        }
        finally
        {
            _isSyncingRowSplitters = false;
        }
    }

    private void EnsureSplitterHost()
    {
        if (_isUpdatingSplitterHost)
        {
            return;
        }

        if (_columnSplitters.Count == 0 && _rowSplitters.Count == 0)
        {
            return;
        }

        _isUpdatingSplitterHost = true;
        foreach (var splitter in _columnSplitters)
        {
            var index = Children.IndexOf(splitter);
            if (index == -1)
            {
                Children.Add(splitter);
            }
        }

        foreach (var splitter in _rowSplitters)
        {
            var index = Children.IndexOf(splitter);
            if (index == -1)
            {
                Children.Add(splitter);
            }
        }
        _isUpdatingSplitterHost = false;
    }

    private void ArrangeColumnSplitters(Size finalSize)
    {
        if (_columnSplitters.Count == 0)
        {
            return;
        }

        var metrics = GetMetrics(finalSize);
        var columns = Math.Max(1, Columns);
        var rows = Math.Max(1, Rows);

        if (metrics.CellWidth <= 0 || metrics.CellHeight <= 0)
        {
            foreach (var splitter in _columnSplitters)
            {
                splitter.Arrange(new Rect(0, 0, 0, 0));
            }
            return;
        }

        var height = rows * metrics.CellHeight + (rows - 1) * CellSpacing;
        var top = Padding.Top;

        for (var i = 0; i < _columnSplitters.Count; i++)
        {
            var splitter = _columnSplitters[i];
            var isActive = _isSplitterDragging && ReferenceEquals(splitter, _activeSplitterThumb);
            SplitterLayout? layout = null;

            if (isActive)
            {
                layout = _activeSplitterLayout;
            }
            else if (!TryBuildSplitterLayout(i, out var resolved))
            {
                splitter.IsVisible = false;
                splitter.Arrange(new Rect(0, 0, 0, 0));
                continue;
            }
            else
            {
                layout = resolved;
            }

            if (layout == null)
            {
                splitter.IsVisible = false;
                splitter.Arrange(new Rect(0, 0, 0, 0));
                continue;
            }

            splitter.IsVisible = true;
            var boundaryOffset = isActive ? _activeSplitterContext?.LastDelta ?? 0 : 0;
            var boundary = Math.Clamp(i + boundaryOffset, 0, Math.Max(0, Columns - 2));
            var centerX = Padding.Left + (boundary + 1) * metrics.CellPitchX - CellSpacing * 0.5;
            var width = Math.Max(12, CellSpacing);
            var x = centerX - width / 2;

            var leftMin = int.MaxValue;
            var leftMax = int.MinValue;
            var rightMin = int.MaxValue;
            var rightMax = int.MinValue;

            foreach (var card in layout.LeftCards)
            {
                var row = ClampIndex(card.GridRow, rows);
                var span = Math.Clamp(Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan), 1, rows - row);
                leftMin = Math.Min(leftMin, row);
                leftMax = Math.Max(leftMax, row + span);
            }

            foreach (var card in layout.RightCards)
            {
                var row = ClampIndex(card.GridRow, rows);
                var span = Math.Clamp(Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan), 1, rows - row);
                rightMin = Math.Min(rightMin, row);
                rightMax = Math.Max(rightMax, row + span);
            }

            if (leftMin != int.MaxValue && leftMin == rightMin && leftMax == rightMax && rightMax > rightMin)
            {
                var y = Padding.Top + leftMin * metrics.CellPitchY;
                var h = (leftMax - leftMin) * metrics.CellHeight + (leftMax - leftMin - 1) * CellSpacing;
                splitter.Arrange(new Rect(x, y, width, Math.Max(0, h)));
            }
            else
            {
                splitter.Arrange(new Rect(x, top, width, Math.Max(0, height)));
            }
        }
    }

    private void ArrangeRowSplitters(Size finalSize)
    {
        var layouts = _isRowSplitterDragging
            ? _rowSplitters.Select(splitter => splitter.Tag).OfType<RowSplitterLayout>().ToList()
            : BuildRowSplitterLayouts();

        if (layouts.Count == 0)
        {
            foreach (var splitter in _rowSplitters)
            {
                splitter.Arrange(new Rect(0, 0, 0, 0));
            }
            return;
        }

        if (!_isRowSplitterDragging && _rowSplitters.Count != layouts.Count)
        {
            SyncRowSplitters(layouts);
        }

        var metrics = GetMetrics(finalSize);
        var columns = Math.Max(1, Columns);

        if (metrics.CellWidth <= 0 || metrics.CellHeight <= 0)
        {
            foreach (var splitter in _rowSplitters)
            {
                splitter.Arrange(new Rect(0, 0, 0, 0));
            }
            return;
        }

        for (var i = 0; i < layouts.Count && i < _rowSplitters.Count; i++)
        {
            var splitter = _rowSplitters[i];
            var layout = layouts[i];

            splitter.IsVisible = true;
            if (!_isRowSplitterDragging)
            {
                splitter.Tag = layout;
            }

            var boundaryOffset = _isRowSplitterDragging && ReferenceEquals(splitter, _activeRowSplitterThumb)
                ? _activeRowSplitterContext?.LastDelta ?? 0
                : 0;
            var boundary = Math.Clamp(layout.Boundary + boundaryOffset, 0, Math.Max(0, Rows - 2));
            var centerY = Padding.Top + (boundary + 1) * metrics.CellPitchY - CellSpacing * 0.5;
            var height = Math.Max(12, CellSpacing);
            var y = centerY - height / 2;

            var startColumn = Math.Clamp(layout.StartColumn, 0, Math.Max(0, columns - 1));
            var span = Math.Clamp(layout.ColumnSpan, 1, Math.Max(1, columns - startColumn));
            var x = Padding.Left + startColumn * metrics.CellPitchX;
            var w = span * metrics.CellWidth + (span - 1) * CellSpacing;

            splitter.Arrange(new Rect(x, y, Math.Max(0, w), height));
        }
    }

    private void OnSplitterDragStarted(object? sender, VectorEventArgs e)
    {
        if (sender is not Thumb splitter || splitter.Tag is not int boundary)
        {
            return;
        }

        if (!TryBuildSplitterLayout(boundary, out var layout))
        {
            return;
        }

        _isSplitterDragging = true;
        _activeSplitterThumb = splitter;
        _activeSplitterLayout = layout;
        splitter.ZIndex = 60;
        splitter.Opacity = 1;
        _activeSplitterContext = SplitterDragContext.FromLayout(layout, Columns);
        _activeSplitterContext.LastDelta = 0;
    }

    private void OnRowSplitterDragStarted(object? sender, VectorEventArgs e)
    {
        if (sender is not Thumb splitter || splitter.Tag is not RowSplitterLayout layout)
        {
            return;
        }

        _isRowSplitterDragging = true;
        _activeRowSplitterThumb = splitter;
        splitter.ZIndex = 60;
        splitter.Opacity = 1;
        _activeRowSplitterContext = RowSplitterDragContext.FromLayout(layout, Rows);
        _activeRowSplitterContext.LastDelta = 0;
    }

    private void OnSplitterDragDelta(object? sender, VectorEventArgs e)
    {
        if (_activeSplitterContext == null)
        {
            return;
        }

        var metrics = GetMetrics(Bounds.Size);
        if (metrics.CellPitchX <= 0)
        {
            return;
        }

        var rawDelta = (int)Math.Round(e.Vector.X / metrics.CellPitchX);
        var totalDelta = _activeSplitterContext.LastDelta + rawDelta;
        var clamped = _activeSplitterContext.ClampDelta(totalDelta);

        if (clamped == _activeSplitterContext.LastDelta)
        {
            return;
        }

        _activeSplitterContext.ApplyDelta(clamped);
        _activeSplitterContext.LastDelta = clamped;

        InvalidateMeasure();
        InvalidateArrange();
    }

    private void OnRowSplitterDragDelta(object? sender, VectorEventArgs e)
    {
        if (_activeRowSplitterContext == null)
        {
            return;
        }

        var metrics = GetMetrics(Bounds.Size);
        if (metrics.CellPitchY <= 0)
        {
            return;
        }

        var rawDelta = (int)Math.Round(e.Vector.Y / metrics.CellPitchY);
        var totalDelta = _activeRowSplitterContext.LastDelta + rawDelta;
        var clamped = _activeRowSplitterContext.ClampDelta(totalDelta);

        if (clamped == _activeRowSplitterContext.LastDelta)
        {
            return;
        }

        _activeRowSplitterContext.ApplyDelta(clamped);
        _activeRowSplitterContext.LastDelta = clamped;

        InvalidateMeasure();
        InvalidateArrange();
    }

    private void OnSplitterDragCompleted(object? sender, VectorEventArgs e)
    {
        if (_activeSplitterContext == null)
        {
            return;
        }

        _isSplitterDragging = false;
        if (sender is Thumb splitter)
        {
            splitter.ZIndex = 20;
            splitter.Opacity = splitter.IsPointerOver ? 1 : 0;
        }

        SaveLayouts();
        _activeSplitterContext = null;
        _activeSplitterLayout = null;
        _activeSplitterThumb = null;
        EnsureSplitters();
        EnsureSplitterHost();
        InvalidateMeasure();
        InvalidateArrange();
    }

    private void OnRowSplitterDragCompleted(object? sender, VectorEventArgs e)
    {
        if (_activeRowSplitterContext == null)
        {
            return;
        }

        _isRowSplitterDragging = false;
        if (sender is Thumb splitter)
        {
            splitter.ZIndex = 20;
            splitter.Opacity = splitter.IsPointerOver ? 1 : 0;
        }

        SaveLayouts();
        _activeRowSplitterContext = null;
        _activeRowSplitterThumb = null;
        EnsureRowSplitters();
        EnsureSplitterHost();
        InvalidateMeasure();
        InvalidateArrange();
    }


    private void OnSplitterPointerEntered(object? sender, PointerEventArgs e)
    {
        if (sender is Thumb splitter)
        {
            splitter.Opacity = 1;
        }
    }

    private void OnSplitterPointerExited(object? sender, PointerEventArgs e)
    {
        if (_isSplitterDragging)
        {
            return;
        }

        if (sender is Thumb splitter)
        {
            splitter.Opacity = 0;
        }
    }

    private void OnRowSplitterPointerEntered(object? sender, PointerEventArgs e)
    {
        if (sender is Thumb splitter)
        {
            splitter.Opacity = 1;
        }
    }

    private void OnRowSplitterPointerExited(object? sender, PointerEventArgs e)
    {
        if (_isRowSplitterDragging)
        {
            return;
        }

        if (sender is Thumb splitter)
        {
            splitter.Opacity = 0;
        }
    }
}
