using Avalonia;
using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Threading;
using Avalonia.Threading;

namespace MFAAvalonia.Views.UserControls.Dashboard;

public sealed partial class DashboardCardGrid
{
    private readonly Dictionary<DashboardCard, Rect> _lastArranged = new();
    private readonly Dictionary<DashboardCard, Rect> _pendingTransitions = new();
    private readonly Dictionary<DashboardCard, Rect> _activeRectAnimations = new();
    private readonly Dictionary<DashboardCard, CancellationTokenSource> _transitionTokens = new();
    private const int LayoutTransitionDurationMs = 250;

    private void QueueTransitionFromLastRect(DashboardCard card)
    {
        if (_lastArranged.TryGetValue(card, out var rect)
            && rect.Width > 0
            && rect.Height > 0)
        {
            _pendingTransitions[card] = rect;
        }
    }

    private void UpdateLastArranged(DashboardCard card, Rect rect)
    {
        if (rect.Width <= 0 || rect.Height <= 0)
        {
            return;
        }

        _lastArranged[card] = rect;
    }
    private void HandlePendingTransition(DashboardCard card, Rect rect)
    {
        if (!_pendingTransitions.TryGetValue(card, out var from))
        {
            return;
        }

        _pendingTransitions.Remove(card);
        StartRectTransition(card, from, rect);
    }

    private void StartRectTransition(DashboardCard card, Rect from, Rect to, Action? onCompleted = null)
    {
        if (from.Width <= 0 || from.Height <= 0 || to.Width <= 0 || to.Height <= 0)
        {
            return;
        }

        if (from == to)
        {
            return;
        }

        if (_transitionTokens.TryGetValue(card, out var previous))
        {
            previous.Cancel();
            previous.Dispose();
            _transitionTokens.Remove(card);
        }

        var cts = new CancellationTokenSource();
        _transitionTokens[card] = cts;

        _activeRectAnimations[card] = from;

        var duration = TimeSpan.FromMilliseconds(LayoutTransitionDurationMs);
        var stopwatch = Stopwatch.StartNew();
        var token = cts.Token;

        var timer = new DispatcherTimer(DispatcherPriority.Render)
        {
            Interval = TimeSpan.FromMilliseconds(16)
        };
        timer.Tick += (_, _) =>
        {
            try
            {
                if (token.IsCancellationRequested)
                {
                    timer.Stop();
                    CleanupTransition(card, token);
                    return;
                }

                var progress = Math.Clamp(stopwatch.Elapsed.TotalMilliseconds / duration.TotalMilliseconds, 0, 1);
                _activeRectAnimations[card] = LerpRect(from, to, progress);
                InvalidateArrange();

                if (progress >= 1d)
                {
                    timer.Stop();
                    _activeRectAnimations.Remove(card);
                    CleanupTransition(card, token);
                    try
                    {
                        onCompleted?.Invoke();
                    }
                    catch (Exception ex)
                    {
                        LoggerHelper.Error($"DashboardCardGrid animation completion failed: {ex.Message}", ex);
                    }
                    InvalidateArrange();
                }
            }
            catch (Exception ex)
            {
                timer.Stop();
                _activeRectAnimations.Remove(card);
                CleanupTransition(card, token);
                LoggerHelper.Error($"DashboardCardGrid animation tick failed: {ex.Message}", ex);
            }
        };

        token.Register(() => timer.Stop());
        timer.Start();
    }

    private static double Lerp(double from, double to, double progress)
    {
        return from + (to - from) * progress;
    }

    private static Rect LerpRect(Rect from, Rect to, double progress)
    {
        return new Rect(
            Lerp(from.X, to.X, progress),
            Lerp(from.Y, to.Y, progress),
            Lerp(from.Width, to.Width, progress),
            Lerp(from.Height, to.Height, progress));
    }

    private void CleanupTransition(DashboardCard card, CancellationToken token)
    {
        if (_transitionTokens.TryGetValue(card, out var cts) && cts.Token == token)
        {
            cts.Dispose();
            _transitionTokens.Remove(card);
        }
    }
}
