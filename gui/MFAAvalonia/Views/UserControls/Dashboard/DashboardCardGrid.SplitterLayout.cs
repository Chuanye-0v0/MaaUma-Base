using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Views.UserControls.Dashboard;

public sealed partial class DashboardCardGrid
{
    private bool TryBuildSplitterLayout(int boundary, out SplitterLayout layout)
    {
        layout = new SplitterLayout(boundary);
        var columns = Math.Max(1, Columns);
        var rows = Math.Max(1, Rows);

        if (boundary < 0 || boundary >= columns - 1)
        {
            return false;
        }

        var leftCards = new Dictionary<int, DashboardCard>();
        var rightCards = new Dictionary<int, DashboardCard>();

        foreach (var card in Children.OfType<DashboardCard>())
        {
            if (!card.IsVisible)
            {
                continue;
            }

            var col = ClampIndex(card.GridColumn, columns);
            var row = ClampIndex(card.GridRow, rows);
            var colSpan = Math.Clamp(Math.Max(1, card.GridColumnSpan), 1, columns - col);
            var rowSpan = Math.Clamp(Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan), 1, rows - row);

            var leftEdge = col;
            var rightEdge = col + colSpan - 1;

            if (leftEdge <= boundary && rightEdge >= boundary + 1)
            {
                return false;
            }

            if (rightEdge == boundary || leftEdge == boundary + 1)
            {
                for (var r = row; r < row + rowSpan; r++)
                {
                    if (r < 0 || r >= rows)
                    {
                        continue;
                    }

                    if (rightEdge == boundary)
                    {
                        if (leftCards.TryGetValue(r, out var existing) && !ReferenceEquals(existing, card))
                        {
                            return false;
                        }

                        leftCards[r] = card;
                    }

                    if (leftEdge == boundary + 1)
                    {
                        if (rightCards.TryGetValue(r, out var existing) && !ReferenceEquals(existing, card))
                        {
                            return false;
                        }

                        rightCards[r] = card;
                    }
                }
            }
        }

        var rowsWithBoth = 0;
        for (var r = 0; r < rows; r++)
        {
            var hasLeft = leftCards.ContainsKey(r);
            var hasRight = rightCards.ContainsKey(r);

            if (hasLeft && hasRight)
            {
                rowsWithBoth++;
            }
        }

        if (rowsWithBoth == 0)
        {
            return false;
        }

        layout.LeftCards = leftCards.Values.Distinct().ToList();
        layout.RightCards = rightCards.Values.Distinct().ToList();
        return layout.LeftCards.Count > 0 && layout.RightCards.Count > 0;
    }

    private List<RowSplitterLayout> BuildRowSplitterLayouts()
    {
        var layouts = new List<RowSplitterLayout>();
        var columns = Math.Max(1, Columns);
        var rows = Math.Max(1, Rows);

        if (rows < 2)
        {
            return layouts;
        }

        for (var boundary = 0; boundary < rows - 1; boundary++)
        {
            var topCards = new Dictionary<int, DashboardCard>();
            var bottomCards = new Dictionary<int, DashboardCard>();

            foreach (var card in Children.OfType<DashboardCard>())
            {
                if (!card.IsVisible)
                {
                    continue;
                }

                var col = ClampIndex(card.GridColumn, columns);
                var row = ClampIndex(card.GridRow, rows);
                var colSpan = Math.Clamp(Math.Max(1, card.GridColumnSpan), 1, columns - col);
                var rowSpan = Math.Clamp(Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan), 1, rows - row);

                var topEdge = row;
                var bottomEdge = row + rowSpan - 1;

                if (topEdge <= boundary && bottomEdge >= boundary + 1)
                {
                    continue;
                }

                if (bottomEdge == boundary || topEdge == boundary + 1)
                {
                    for (var c = col; c < col + colSpan; c++)
                    {
                        if (c < 0 || c >= columns)
                        {
                            continue;
                        }

                        if (bottomEdge == boundary)
                        {
                            if (topCards.TryGetValue(c, out var existing) && !ReferenceEquals(existing, card))
                            {
                                topCards.Clear();
                                bottomCards.Clear();
                                goto NextBoundary;
                            }

                            topCards[c] = card;
                        }

                        if (topEdge == boundary + 1)
                        {
                            if (bottomCards.TryGetValue(c, out var existing) && !ReferenceEquals(existing, card))
                            {
                                topCards.Clear();
                                bottomCards.Clear();
                                goto NextBoundary;
                            }

                            bottomCards[c] = card;
                        }
                    }
                }
            }

            var groupedPairs = new Dictionary<(int Col, int Span), (DashboardCard Top, DashboardCard Bottom)>();

            for (var c = 0; c < columns; c++)
            {
                if (!topCards.TryGetValue(c, out var top) || !bottomCards.TryGetValue(c, out var bottom))
                {
                    continue;
                }

                var topCol = ClampIndex(top.GridColumn, columns);
                var topSpan = Math.Clamp(Math.Max(1, top.GridColumnSpan), 1, columns - topCol);

                if (topCol != ClampIndex(bottom.GridColumn, columns) || topSpan != Math.Clamp(Math.Max(1, bottom.GridColumnSpan), 1, columns - ClampIndex(bottom.GridColumn, columns)))
                {
                    continue;
                }

                groupedPairs.TryAdd((topCol, topSpan), (top, bottom));
            }

            foreach (var group in groupedPairs.OrderBy(item => item.Key.Col).ThenBy(item => item.Key.Span))
            {
                var layout = new RowSplitterLayout(boundary)
                {
                    StartColumn = group.Key.Col,
                    ColumnSpan = group.Key.Span,
                    TopCards = new List<DashboardCard>
                    {
                        group.Value.Top
                    },
                    BottomCards = new List<DashboardCard>
                    {
                        group.Value.Bottom
                    }
                };
                layouts.Add(layout);
            }

            NextBoundary:
            continue;
        }

        return layouts;
    }

    private sealed class SplitterLayout
    {
        public SplitterLayout(int boundary)
        {
            Boundary = boundary;
        }

        public int Boundary { get; }
        public List<DashboardCard> LeftCards { get; set; } = new();
        public List<DashboardCard> RightCards { get; set; } = new();
    }

    private sealed class RowSplitterLayout
    {
        public RowSplitterLayout(int boundary)
        {
            Boundary = boundary;
        }

        public int Boundary { get; }
        public int StartColumn { get; set; }
        public int ColumnSpan { get; set; }
        public List<DashboardCard> TopCards { get; set; } = new();
        public List<DashboardCard> BottomCards { get; set; } = new();
    }

    private sealed class SplitterDragContext
    {
        public int Boundary { get; init; }
        public int LastDelta { get; set; }
        public int MinDelta { get; init; }
        public int MaxDelta { get; init; }
        public Dictionary<DashboardCard, CardSnapshot> LeftCards { get; init; } = new();
        public Dictionary<DashboardCard, CardSnapshot> RightCards { get; init; } = new();

        public int ClampDelta(int delta)
        {
            return Math.Clamp(delta, MinDelta, MaxDelta);
        }

        public void ApplyDelta(int delta)
        {
            foreach (var (card, snapshot) in LeftCards)
            {
                card.GridColumnSpan = snapshot.ColumnSpan + delta;
            }

            foreach (var (card, snapshot) in RightCards)
            {
                card.GridColumn = snapshot.Column + delta;
                card.GridColumnSpan = snapshot.ColumnSpan - delta;
            }
        }

        public static SplitterDragContext FromLayout(SplitterLayout layout, int columns)
        {
            var leftSnapshots = new Dictionary<DashboardCard, CardSnapshot>();
            var rightSnapshots = new Dictionary<DashboardCard, CardSnapshot>();

            var minDelta = int.MinValue;
            var maxDelta = int.MaxValue;

            foreach (var card in layout.LeftCards)
            {
                var span = Math.Max(1, card.GridColumnSpan);
                leftSnapshots[card] = new CardSnapshot(card.GridColumn, span);
                minDelta = Math.Max(minDelta, 1 - span);
            }

            foreach (var card in layout.RightCards)
            {
                var span = Math.Max(1, card.GridColumnSpan);
                rightSnapshots[card] = new CardSnapshot(card.GridColumn, span);
                maxDelta = Math.Min(maxDelta, span - 1);
            }

            minDelta = Math.Max(minDelta, -(layout.Boundary + 1));
            maxDelta = Math.Min(maxDelta, columns - 1 - layout.Boundary);

            return new SplitterDragContext
            {
                Boundary = layout.Boundary,
                MinDelta = minDelta,
                MaxDelta = maxDelta,
                LeftCards = leftSnapshots,
                RightCards = rightSnapshots
            };
        }
    }

    private sealed class RowSplitterDragContext
    {
        public int Boundary { get; init; }
        public int LastDelta { get; set; }
        public int MinDelta { get; init; }
        public int MaxDelta { get; init; }
        public Dictionary<DashboardCard, RowSnapshot> TopCards { get; init; } = new();
        public Dictionary<DashboardCard, RowSnapshot> BottomCards { get; init; } = new();

        public int ClampDelta(int delta)
        {
            return Math.Clamp(delta, MinDelta, MaxDelta);
        }

        public void ApplyDelta(int delta)
        {
            foreach (var (card, snapshot) in TopCards)
            {
                card.GridRowSpan = snapshot.RowSpan + delta;
            }

            foreach (var (card, snapshot) in BottomCards)
            {
                card.GridRow = snapshot.Row + delta;
                card.GridRowSpan = snapshot.RowSpan - delta;
            }
        }

        public static RowSplitterDragContext FromLayout(RowSplitterLayout layout, int rows)
        {
            var topSnapshots = new Dictionary<DashboardCard, RowSnapshot>();
            var bottomSnapshots = new Dictionary<DashboardCard, RowSnapshot>();

            var minDelta = int.MinValue;
            var maxDelta = int.MaxValue;

            foreach (var card in layout.TopCards)
            {
                var span = Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan);
                topSnapshots[card] = new RowSnapshot(card.GridRow, span);
                minDelta = Math.Max(minDelta, 1 - span);
            }

            foreach (var card in layout.BottomCards)
            {
                var span = Math.Max(1, card.IsCollapsed ? 1 : card.GridRowSpan);
                bottomSnapshots[card] = new RowSnapshot(card.GridRow, span);
                maxDelta = Math.Min(maxDelta, span - 1);
            }

            minDelta = Math.Max(minDelta, -(layout.Boundary + 1));
            maxDelta = Math.Min(maxDelta, rows - 1 - layout.Boundary);

            return new RowSplitterDragContext
            {
                Boundary = layout.Boundary,
                MinDelta = minDelta,
                MaxDelta = maxDelta,
                TopCards = topSnapshots,
                BottomCards = bottomSnapshots
            };
        }
    }

    private sealed class CardSnapshot
    {
        public CardSnapshot(int column, int columnSpan)
        {
            Column = column;
            ColumnSpan = columnSpan;
        }

        public int Column { get; }
        public int ColumnSpan { get; }
    }

    private sealed class RowSnapshot
    {
        public RowSnapshot(int row, int rowSpan)
        {
            Row = row;
            RowSpan = rowSpan;
        }

        public int Row { get; }
        public int RowSpan { get; }
    }
}
