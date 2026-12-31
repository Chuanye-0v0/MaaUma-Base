using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Shapes;
using Avalonia.Media;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;

namespace MFAAvalonia.Views.UserControls;

public partial class TeachingTipOverlay : UserControl
{
    private int _currentStep;
    private List<TutorialStep>? _steps;
    private Border? _tipBorder;
    private Border? _overlayMask;
    private TextBlock? _titleBlock;
    private TextBlock? _descBlock;
    private Button? _prevButton;
    private Button? _nextButton;
    private Button? _closeButton;
    private Canvas? _overlayCanvas;
    private Polygon? _arrow;
    private Grid? _overlayRoot;
    private DispatcherTimer? _trackingTimer;
    private Rect? _lastTargetBounds;
    private Size _lastOverlaySize;
    private Control? _target;
    private bool _required;
    private Action? _completed;
    private Func<bool>? _shouldYield;

    /// <summary>
    /// Indicates whether a tutorial is currently running.
    /// Used to prevent re-triggering while active.
    /// </summary>
    public bool IsRunning { get; private set; }

    public TeachingTipOverlay()
    {
        InitializeComponent();
        _overlayRoot = this.FindControl<Grid>("OverlayRoot");
        _overlayCanvas = this.FindControl<Canvas>("OverlayCanvas");
        _overlayMask = this.FindControl<Border>("OverlayMask");
        _tipBorder = this.FindControl<Border>("TipBorder");
        _titleBlock = this.FindControl<TextBlock>("TipTitle");
        _descBlock = this.FindControl<TextBlock>("TipDescription");
        _prevButton = this.FindControl<Button>("PrevButton");
        _nextButton = this.FindControl<Button>("NextButton");
        _closeButton = this.FindControl<Button>("CloseButton");
        _arrow = this.FindControl<Polygon>("TipArrow");

        if (_prevButton != null) _prevButton.Click += (_, _) => Move(-1);
        if (_nextButton != null) _nextButton.Click += (_, _) => Move(1);
        if (_closeButton != null) _closeButton.Click += (_, _) => { if (!_required) AbortTutorial(); };
    }

    protected override void OnUnloaded(Avalonia.Interactivity.RoutedEventArgs e)
    {
        AbortTutorial();
        base.OnUnloaded(e);
    }

    public void StartTutorial(List<TutorialStep> steps, bool required = false,
        Action? completed = null, Func<bool>? shouldYield = null)
    {
        if (steps.Count == 0 || IsRunning || shouldYield?.Invoke() == true) return;
        _steps = steps;
        _required = required;
        _completed = completed;
        _shouldYield = shouldYield;
        _currentStep = -1;
        if (_closeButton != null) _closeButton.IsVisible = !required;
        IsRunning = IsVisible = true;
        StartTracking();
        Move(1);
    }

    private void StartTracking()
    {
        if (_trackingTimer != null) return;
        _trackingTimer = new DispatcherTimer
        {
            Interval = TimeSpan.FromMilliseconds(300)
        };
        _trackingTimer.Tick += OnTrackingTick;
        _trackingTimer.Start();
    }

    private void StopTracking()
    {
        if (_trackingTimer == null) return;
        _trackingTimer.Stop();
        _trackingTimer.Tick -= OnTrackingTick;
        _trackingTimer = null;
    }
    private void OnTrackingTick(object? sender, EventArgs e)
    {
        if (!IsRunning || _steps == null) return;
        if (_shouldYield?.Invoke() == true) { AbortTutorial(); return; }
        PositionTipAtTarget(_steps[_currentStep]);
    }

    private void ShowCurrentStep()
    {
        if (_steps == null || _currentStep < 0 || _currentStep >= _steps.Count) return;

        var step = _steps[_currentStep];

        if (_titleBlock != null)
            _titleBlock.Text = $"{_currentStep + 1} / {_steps.Count}   {step.Title}";
        if (_descBlock != null)
            _descBlock.Text = step.Description;

        if (_prevButton != null)
        {
            _prevButton.IsVisible = _currentStep > 0;
            _prevButton.Content = "上一步";
        }

        if (_nextButton != null)
        {
            bool isLast = _currentStep == _steps.Count - 1;
            _nextButton.Content = isLast ? "完成" : "下一步";
        }

        _target = null;
        _lastOverlaySize = default;
        _nextButton?.Focus();
        Dispatcher.UIThread.Post(() =>
        {
            if (IsRunning && _steps?[_currentStep] == step) PositionTipAtTarget(step);
        }, DispatcherPriority.Loaded);
    }

    private void PositionTipAtTarget(TutorialStep step)
    {
        if (_tipBorder == null || _overlayRoot == null || _arrow == null || _overlayMask == null) return;
        var size = _overlayRoot.Bounds.Size;
        if (size.Width < 1 || size.Height < 1) return;
        var maskW = size.Width;
        var maskH = size.Height;
        try
        {
            // A page may be lazy, hidden for this mode, or replaced while switching tabs.
            if (_target == null || !_target.IsEffectivelyVisible || TopLevel.GetTopLevel(_target) == null)
            {
                _target = step.FindTarget?.Invoke();
                _target?.BringIntoView();
            }

            var targetBounds = _target?.TransformToVisual(_overlayRoot) is { } transform
                ? new Rect(_target.Bounds.Size).TransformToAABB(transform).Inflate(step.CutoutPadding)
                    .Intersect(new Rect(size))
                : (Rect?)null;
            if (_lastTargetBounds == targetBounds && size == _lastOverlaySize) return;
            _lastTargetBounds = targetBounds;
            _lastOverlaySize = size;
            _tipBorder.MaxWidth = Math.Max(_tipBorder.MinWidth, Math.Min(360, maskW - 16));
            _tipBorder.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
            var tipSize = _tipBorder.DesiredSize;
            if (targetBounds is not { Width: > 1, Height: > 1 } cutout)
            {
                _overlayMask.Clip = null;
                _arrow.IsVisible = false;
                Canvas.SetLeft(_tipBorder, Math.Max(0, (maskW - tipSize.Width) / 2));
                Canvas.SetTop(_tipBorder, Math.Max(0, (maskH - tipSize.Height) / 2));
                return;
            }
            UpdateOverlayClip(cutout, maskW, maskH);
            var placement = CalculateBestPlacement(cutout, tipSize, maskW, maskH, step.PreferredPlacement);
            PositionArrow(placement, cutout, tipSize, out double tipX, out double tipY);

            tipX = Math.Max(8, Math.Min(tipX, maskW - tipSize.Width - 8));
            tipY = Math.Max(8, Math.Min(tipY, maskH - tipSize.Height - 8));

            // Re-adjust arrow so it stays attached to the (possibly clamped) tip border
            AdjustArrowToTip(placement, cutout, tipX, tipY, tipSize);

            Canvas.SetLeft(_tipBorder, tipX);
            Canvas.SetTop(_tipBorder, tipY);
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"更新教学提示位置失败：原因={ex.Message}", ex);
        }
    }

    private void UpdateOverlayClip(Rect cutout, double totalW, double totalH)
    {
        if (_overlayMask == null) return;

        var fullRect = new RectangleGeometry(new Rect(0, 0, totalW, totalH));
        var cutoutRect = new RectangleGeometry(cutout)
        {
            RadiusX = 8,
            RadiusY = 8
        };

        var combined = new CombinedGeometry(GeometryCombineMode.Exclude, fullRect, cutoutRect);
        _overlayMask.Clip = combined;
    }

    private TipPlacement CalculateBestPlacement(
        Rect targetBounds,
        Size tipSize,
        double canvasW,
        double canvasH,
        TipPlacement preferred)
    {
        if (HasSpace(preferred, targetBounds, tipSize, canvasW, canvasH))
            return preferred;

        TipPlacement[] fallbacks =
            [TipPlacement.Bottom, TipPlacement.Top, TipPlacement.Left, TipPlacement.Right];
        foreach (var p in fallbacks)
        {
            if (HasSpace(p, targetBounds, tipSize, canvasW, canvasH))
                return p;
        }

        return TipPlacement.Bottom;
    }

    private static bool HasSpace(TipPlacement placement, Rect target, Size tip, double cw, double ch)
    {
        const double arrowSize = 12;
        return placement switch
        {
            TipPlacement.Top => target.Y - tip.Height - arrowSize > 0,
            TipPlacement.Bottom => target.Bottom + tip.Height + arrowSize < ch,
            TipPlacement.Left => target.X - tip.Width - arrowSize > 0,
            TipPlacement.Right => target.Right + tip.Width + arrowSize < cw,
            _ => true
        };
    }

    /// <summary>
    /// Calculates initial tip position and sets arrow shape for the given placement.
    /// The arrow fills the space between target and tip (arrowSize == gap).
    /// </summary>
    private void PositionArrow(TipPlacement placement,
        Rect targetBounds,
        Size tipSize,
        out double tipX,
        out double tipY)
    {
        const double arrowSize = 12;

        if (_arrow == null)
        {
            tipX = tipY = 0;
            return;
        }

        switch (placement)
        {
            case TipPlacement.Bottom:
                tipX = targetBounds.Center.X - tipSize.Width / 2;
                tipY = targetBounds.Bottom + arrowSize;
                _arrow.Points =
                [
                    new Point(0, arrowSize),
                    new Point(arrowSize, 0),
                    new Point(arrowSize * 2, arrowSize)
                ];
                _arrow.IsVisible = true;
                break;

            case TipPlacement.Top:
                tipX = targetBounds.Center.X - tipSize.Width / 2;
                tipY = targetBounds.Y - tipSize.Height - arrowSize;
                _arrow.Points =
                [
                    new Point(0, 0),
                    new Point(arrowSize, arrowSize),
                    new Point(arrowSize * 2, 0)
                ];
                _arrow.IsVisible = true;
                break;

            case TipPlacement.Left:
                tipX = targetBounds.X - tipSize.Width - arrowSize;
                tipY = targetBounds.Center.Y - tipSize.Height / 2;
                _arrow.Points =
                [
                    new Point(0, 0),
                    new Point(arrowSize, arrowSize),
                    new Point(0, arrowSize * 2)
                ];
                _arrow.IsVisible = true;
                break;

            case TipPlacement.Right:
                tipX = targetBounds.Right + arrowSize;
                tipY = targetBounds.Center.Y - tipSize.Height / 2;
                _arrow.Points =
                [
                    new Point(arrowSize, 0),
                    new Point(0, arrowSize),
                    new Point(arrowSize, arrowSize * 2)
                ];
                _arrow.IsVisible = true;
                break;

            default:
                tipX = tipY = 0;
                _arrow.IsVisible = false;
                break;
        }
    }

    /// <summary>
    /// Positions the arrow so its base is flush with the (clamped) tip border edge.
    /// The arrow overlaps the tip by a few pixels to eliminate any visible seam.
    /// Arrow lateral position tracks the target center, clamped within tip bounds
    /// (away from rounded corners).
    /// </summary>
    private void AdjustArrowToTip(TipPlacement placement,
        Rect targetBounds,
        double tipX,
        double tipY,
        Size tipSize)
    {
        if (_arrow == null) return;

        const double arrowSize = 12;
        const double cornerMargin = 20; // keep arrow away from rounded corners (CornerRadius=10)
        const double overlap = 3; // overlap into tip to eliminate anti-aliasing seam

        switch (placement)
        {
            case TipPlacement.Bottom:
            {
                var arrowX = Clamp(targetBounds.Center.X - arrowSize,
                    tipX + cornerMargin, tipX + tipSize.Width - cornerMargin - arrowSize * 2);
                Canvas.SetLeft(_arrow, arrowX);
                Canvas.SetTop(_arrow, tipY - arrowSize + overlap);
                break;
            }
            case TipPlacement.Top:
            {
                var arrowX = Clamp(targetBounds.Center.X - arrowSize,
                    tipX + cornerMargin, tipX + tipSize.Width - cornerMargin - arrowSize * 2);
                Canvas.SetLeft(_arrow, arrowX);
                Canvas.SetTop(_arrow, tipY + tipSize.Height - overlap);
                break;
            }
            case TipPlacement.Right:
            {
                var arrowY = Clamp(targetBounds.Center.Y - arrowSize,
                    tipY + cornerMargin, tipY + tipSize.Height - cornerMargin - arrowSize * 2);
                Canvas.SetLeft(_arrow, tipX - arrowSize + overlap);
                Canvas.SetTop(_arrow, arrowY);
                break;
            }
            case TipPlacement.Left:
            {
                var arrowY = Clamp(targetBounds.Center.Y - arrowSize,
                    tipY + cornerMargin, tipY + tipSize.Height - cornerMargin - arrowSize * 2);
                Canvas.SetLeft(_arrow, tipX + tipSize.Width - overlap);
                Canvas.SetTop(_arrow, arrowY);
                break;
            }
        }
    }

    private static double Clamp(double value, double min, double max)
    {
        if (min > max) return (min + max) / 2; // fallback: center if range is invalid
        return Math.Max(min, Math.Min(value, max));
    }

    private void Move(int delta)
    {
        if (_steps == null || _currentStep + delta < 0) return;
        if (_shouldYield?.Invoke() == true) { AbortTutorial(); return; }
        if (_currentStep + delta == _steps.Count)
        {
            var completed = _completed;
            AbortTutorial();
            completed?.Invoke();
            return;
        }
        _currentStep += delta;
        try { _steps[_currentStep].OnEnter?.Invoke(); }
        catch (Exception ex) { LoggerHelper.Error("无法切换引导页", ex); }
        ShowCurrentStep();
    }

    public void AbortTutorial()
    {
        StopTracking();
        IsRunning = IsVisible = false;
        _steps = null;
        _target = null;
        _completed = null;
        _shouldYield = null;
    }
}

public class TutorialStep
{
    public string Title { get; set; } = string.Empty;
    public string Description { get; set; } = string.Empty;
    /// <summary>
    /// Lazy finder that re-locates the target control each time it's needed.
    /// This avoids stale references when SukiSideMenu recreates page content.
    /// </summary>
    public Func<Control?>? FindTarget { get; set; }
    public TipPlacement PreferredPlacement { get; set; } = TipPlacement.Bottom;
    /// <summary>
    /// Extra padding around the target control for the cutout highlight area.
    /// </summary>
    public Thickness CutoutPadding { get; set; } = new(0);
    /// <summary>
    /// Called when entering this step (e.g. navigate to a page).
    /// </summary>
    public Action? OnEnter { get; set; }
}

public enum TipPlacement
{
    Top,
    Bottom,
    Left,
    Right
}
