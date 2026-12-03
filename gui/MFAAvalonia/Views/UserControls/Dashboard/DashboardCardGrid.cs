using Avalonia;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Reactive;
using MFAAvalonia.Configuration;
using System;
using System.Collections.Generic;
using System.Collections.Specialized;
using System.Linq;

namespace MFAAvalonia.Views.UserControls.Dashboard;

/// <summary>
/// 网格化 Dashboard 容器：根据 Rows/Columns 将可用区域划分为格子，子项使用 DashboardCard 的
/// GridRow/GridColumn/GridRowSpan/GridColumnSpan 来定位；拖拽与缩放会吸附到格子坐标。
/// </summary>
public sealed partial class DashboardCardGrid : Panel
{
    public bool HasSavedLayout() => ConfigurationManager.Current.ContainsKey(GetLayoutKey());
    public static readonly StyledProperty<string> GridIdProperty =
        AvaloniaProperty.Register<DashboardCardGrid, string>(nameof(GridId), string.Empty);

    public string GridId
    {
        get => GetValue(GridIdProperty);
        set => SetValue(GridIdProperty, value);
    }

    public static readonly StyledProperty<int> ColumnsProperty =
        AvaloniaProperty.Register<DashboardCardGrid, int>(nameof(Columns), 3);

    public int Columns
    {
        get => GetValue(ColumnsProperty);
        set => SetValue(ColumnsProperty, value);
    }

    public static readonly StyledProperty<int> RowsProperty =
        AvaloniaProperty.Register<DashboardCardGrid, int>(nameof(Rows), 2);

    public int Rows
    {
        get => GetValue(RowsProperty);
        set => SetValue(RowsProperty, value);
    }

    public static readonly StyledProperty<double> CellSpacingProperty =
        AvaloniaProperty.Register<DashboardCardGrid, double>(nameof(CellSpacing), 10);

    public double CellSpacing
    {
        get => GetValue(CellSpacingProperty);
        set => SetValue(CellSpacingProperty, value);
    }

    public static readonly StyledProperty<Thickness> PaddingProperty =
        AvaloniaProperty.Register<DashboardCardGrid, Thickness>(nameof(Padding), new Thickness(15, 5, 15, 25));

    public Thickness Padding
    {
        get => GetValue(PaddingProperty);
        set => SetValue(PaddingProperty, value);
    }

    private readonly Dictionary<DashboardCard, IDisposable> _visibilitySubscriptions = new();

    public DashboardCardGrid()
    {
        Children.CollectionChanged += OnChildrenCollectionChanged;

        _dragPreviewBorder = new Border
        {
            IsHitTestVisible = false,
            IsVisible = false,
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8)
        };
        _dragPreviewBorder.ZIndex = 10;
    }

    protected override void OnLoaded(RoutedEventArgs e)
    {
        base.OnLoaded(e);
        AttachToAllCards();
        EnsureLayoutsLoaded();
        EnsureMaximizedCardState();
        EnsureDragPreviewHost();
        EnsureSplitters();
        EnsureRowSplitters();
        EnsureSplitterHost();
    }

    protected override void OnPropertyChanged(AvaloniaPropertyChangedEventArgs change)
    {
        base.OnPropertyChanged(change);

        if (change.Property == ColumnsProperty)
        {
            _activeSplitterContext = null;
            EnsureSplitters();
            EnsureSplitterHost();
            InvalidateMeasure();
            InvalidateArrange();
        }

        if (change.Property == RowsProperty)
        {
            _activeRowSplitterContext = null;
            EnsureRowSplitters();
            EnsureSplitterHost();
            InvalidateMeasure();
            InvalidateArrange();
        }
    }

    protected override void OnUnloaded(RoutedEventArgs e)
    {
        base.OnUnloaded(e);
        DetachFromAllCards();
    }

    private void OnChildrenCollectionChanged(object? sender, NotifyCollectionChangedEventArgs e)
    {
        if (e.OldItems != null)
        {
            foreach (var item in e.OldItems.OfType<DashboardCard>())
            {
                DetachCard(item);
            }
        }

        if (e.NewItems != null)
        {
            foreach (var item in e.NewItems.OfType<DashboardCard>())
            {
                AttachCard(item);
            }
        }

        if (!_isUpdatingPreviewHost)
        {
            EnsureDragPreviewHost();
        }

        EnsureSplitters();
        EnsureRowSplitters();
        EnsureSplitterHost();

        InvalidateMeasure();
        InvalidateArrange();
    }

    private void AttachToAllCards()
    {
        foreach (var card in Children.OfType<DashboardCard>())
        {
            AttachCard(card);
        }
    }

    private void DetachFromAllCards()
    {
        foreach (var card in Children.OfType<DashboardCard>())
        {
            DetachCard(card);
        }
    }

    private void AttachCard(DashboardCard card)
    {
        card.DragStarted -= OnCardDragStarted;
        card.DragMoved -= OnCardDragMoved;
        card.DragEnded -= OnCardDragEnded;
        card.ResizeStarted -= OnCardResizeStarted;
        card.Resized -= OnCardResized;
        card.ResizeCompleted -= OnCardResizeCompleted;
        card.CollapseStateChanged -= OnCardCollapseStateChanged;
        card.MaximizeStateChanged -= OnCardMaximizeStateChanged;

        card.DragStarted += OnCardDragStarted;
        card.DragMoved += OnCardDragMoved;
        card.DragEnded += OnCardDragEnded;
        card.ResizeStarted += OnCardResizeStarted;
        card.Resized += OnCardResized;
        card.ResizeCompleted += OnCardResizeCompleted;
        card.CollapseStateChanged += OnCardCollapseStateChanged;
        card.MaximizeStateChanged += OnCardMaximizeStateChanged;

        if (_visibilitySubscriptions.TryGetValue(card, out var subscription))
        {
            subscription.Dispose();
            _visibilitySubscriptions.Remove(card);
        }

        _visibilitySubscriptions[card] = card
            .GetObservable(IsVisibleProperty)
            .Subscribe(new AnonymousObserver<bool>(isVisible => OnCardVisibilityChanged(card, isVisible)));

        OnCardVisibilityChanged(card, card.IsVisible);
    }

    private void DetachCard(DashboardCard card)
    {
        card.DragStarted -= OnCardDragStarted;
        card.DragMoved -= OnCardDragMoved;
        card.DragEnded -= OnCardDragEnded;
        card.ResizeStarted -= OnCardResizeStarted;
        card.Resized -= OnCardResized;
        card.ResizeCompleted -= OnCardResizeCompleted;
        card.CollapseStateChanged -= OnCardCollapseStateChanged;
        card.MaximizeStateChanged -= OnCardMaximizeStateChanged;

        if (_visibilitySubscriptions.TryGetValue(card, out var subscription))
        {
            subscription.Dispose();
            _visibilitySubscriptions.Remove(card);
        }

        _hiddenCards.Remove(card);

        if (ReferenceEquals(_maximizedCard, card))
        {
            _maximizedCard = null;
            _maximizedLayout = null;
        }
    }
}
