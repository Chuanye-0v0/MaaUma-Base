using Avalonia;
using Avalonia.Controls;
using Avalonia.Threading;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using System;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Views.Windows;

public partial class RootView
{
    private bool _hasValidPosition = false;
    // 缓存最后一个有效的窗口位置和大小
    private PixelPoint _lastValidPosition;
    private double _lastValidWidth;
    private double _lastValidHeight;

    // 防抖机制：避免频繁保存窗口位置导致内存泄漏
    private CancellationTokenSource? _saveWindowPositionCts;
    private bool _pendingSave = false;
    private const int SaveDebounceDelayMs = 500; // 500ms 防抖延迟

    /// <summary>
    /// 加载窗口大小和位置
    /// </summary>
    private void LoadWindowSizeAndPosition()
    {
        try
        {
            // 加载窗口大小
            var widthStr = ConfigurationManager.Current.GetValue(ConfigurationKeys.MainWindowWidth, "");
            var heightStr = ConfigurationManager.Current.GetValue(ConfigurationKeys.MainWindowHeight, "");

            if (!string.IsNullOrEmpty(widthStr) && !string.IsNullOrEmpty(heightStr))
            {
                if (double.TryParse(widthStr, out double width) && double.TryParse(heightStr, out double height))
                {
                    if (width > 100 && height > 100) // 确保有效的窗口大小
                    {
                        Width = width;
                        Height = height;
                        _lastValidWidth = width;
                        _lastValidHeight = height;
                        LoggerHelper.Info($"窗口大小已加载：宽度={width}，高度={height}");
                    }
                }
            }


            // 加载窗口位置
            var posXStr = ConfigurationManager.Current.GetValue(ConfigurationKeys.MainWindowPositionX, "");
            var posYStr = ConfigurationManager.Current.GetValue(ConfigurationKeys.MainWindowPositionY, "");

            if (!string.IsNullOrEmpty(posXStr) && !string.IsNullOrEmpty(posYStr))
            {
                if (int.TryParse(posXStr, out int posX) && int.TryParse(posYStr, out int posY))
                {
                    // 验证位置是否在屏幕范围内
                    if (IsPositionValid(posX, posY))
                    {
                        Position = new PixelPoint(posX, posY);
                        WindowStartupLocation = WindowStartupLocation.Manual;
                        _hasValidPosition = true; // 标记已有有效位置
                        _lastValidPosition = new PixelPoint(posX, posY); // 缓存位置
                        LoggerHelper.Info($"窗口位置已加载：X={posX}，Y={posY}");
                    }
                    else
                    {
                        LoggerHelper.Info($"保存的窗口位置 ({posX}, {posY}) 不在有效屏幕范围内，使用默认居中位置");
                    }
                }
            }

            // 加载窗口最大化状态
            var maximizedStr = ConfigurationManager.Current.GetValue(ConfigurationKeys.MainWindowMaximized, "false");
            if (bool.TryParse(maximizedStr, out bool isMaximized) && isMaximized)
            {
                WindowState = WindowState.Maximized;
                LoggerHelper.Info("窗口将以最大化状态启动");
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"加载窗口大小和位置失败：{ex.Message}");
        }
    }

    /// <summary>
    /// 验证窗口位置是否在有效屏幕范围内
    /// </summary>
    private bool IsPositionValid(int x, int y)
    {
        try
        {
            var screens = Screens;
            if (screens?.All == null || screens.All.Count == 0)
                return true; // 如果无法获取屏幕信息，默认认为有效

            // 检查位置是否在任意屏幕范围内（允许一定的边界容差）
            const int margin = 50; // 至少要有50像素在屏幕内
            foreach (var screen in screens.All)
            {
                var bounds = screen.Bounds;
                if (x >= bounds.X - (Width - margin) && x <= bounds.X + bounds.Width - margin && y >= bounds.Y - (Height - margin) && y <= bounds.Y + bounds.Height - margin)
                {
                    return true;
                }
            }
            return false;
        }
        catch
        {
            return true; // 出错时默认认为有效
        }
    }

    private void SaveWindowSizeOnChange(object? sender, SizeChangedEventArgs e)
    {
        // 初始化过程中不保存窗口大小
        if (!_isInitializing && WindowState == WindowState.Normal)
        {
            SaveWindowSizeAndPosition();
        }
    }

    private void SaveWindowPositionOnChange(object? sender, PixelPointEventArgs e)
    {
        // 初始化过程中不保存窗口位置
        if (!_isInitializing && WindowState == WindowState.Normal)
        {
            // 检查位置是否有效（不是 0,0 或者已经确认有效）
            var position = e.Point;
            if (position.X == 0 && position.Y == 0 && !_hasValidPosition)
            {
                // 忽略初始的 (0, 0) 位置
                return;
            }

            // 一旦位置不是 (0, 0)，标记为有效并缓存位置
            if (position.X != 0 || position.Y != 0)
            {
                _hasValidPosition = true;
                _lastValidPosition = position;
            }

            SaveWindowSizeAndPosition();
        }
    }

    /// <summary>
    /// 保存窗口大小和位置（带防抖机制）
    /// </summary>
    public void SaveWindowSizeAndPosition()
    {
        // 初始化过程中不保存
        if (_isInitializing)
        {
            return;
        }

        // 更新缓存的窗口状态（这部分是轻量级操作，可以立即执行）
        UpdateCachedWindowState();

        // 使用防抖机制延迟实际的配置保存
        ScheduleDebouncedSave();
    }

    /// <summary>
    /// 更新缓存的窗口状态（轻量级操作）
    /// </summary>
    private void UpdateCachedWindowState()
    {
        try
        {
            if (WindowState == WindowState.Normal)
            {
                // 缓存窗口大小
                double width = Width;
                double height = Height;
                if (width > 100 && height > 100)
                {
                    _lastValidWidth = width;
                    _lastValidHeight = height;
                }

                // 缓存窗口位置
                var position = Position;
                if (position.X != 0 || position.Y != 0)
                {
                    _hasValidPosition = true;
                    _lastValidPosition = position;
                }
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"更新缓存窗口状态失败：{ex.Message}");
        }
    }

    /// <summary>
    /// 调度防抖保存
    /// </summary>
    private void ScheduleDebouncedSave()
    {
        // 标记有待保存的更改
        _pendingSave = true;

        // 取消之前的延迟保存任务
        _saveWindowPositionCts?.Cancel();
        _saveWindowPositionCts?.Dispose();
        _saveWindowPositionCts = new CancellationTokenSource();

        var token = _saveWindowPositionCts.Token;

        // 启动新的延迟保存任务
        Task.Run(async () =>
        {
            try
            {
                await Task.Delay(SaveDebounceDelayMs, token);

                // 如果没有被取消，执行实际保存
                if (!token.IsCancellationRequested && _pendingSave)
                {
                    _pendingSave = false;
                    await Dispatcher.UIThread.InvokeAsync(ExecuteActualSave);
                }
            }
            catch (TaskCanceledException)
            {
                // 此次延迟保存已取消。
                return;
            }
            catch (Exception ex)
            {
                LoggerHelper.Error($"防抖保存任务失败：{ex.Message}");
            }
        }, token);
    }

    /// <summary>
    /// 执行实际的配置保存（在防抖延迟后调用）
    /// </summary>
    private void ExecuteActualSave()
    {
        try
        {
            // 保存最大化状态
            bool isMaximized = WindowState == WindowState.Maximized;
            ConfigurationManager.Current.SetValue(ConfigurationKeys.MainWindowMaximized, isMaximized.ToString().ToLower());

            // 保存缓存的窗口大小
            if (_lastValidWidth > 100 && _lastValidHeight > 100)
            {
                ConfigurationManager.Current.SetValue(ConfigurationKeys.MainWindowWidth, _lastValidWidth.ToString());
                ConfigurationManager.Current.SetValue(ConfigurationKeys.MainWindowHeight, _lastValidHeight.ToString());
            }

            // 保存缓存的窗口位置
            if (_hasValidPosition)
            {
                ConfigurationManager.Current.SetValue(ConfigurationKeys.MainWindowPositionX, _lastValidPosition.X.ToString());
                ConfigurationManager.Current.SetValue(ConfigurationKeys.MainWindowPositionY, _lastValidPosition.Y.ToString());
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"保存窗口大小和位置失败：{ex.Message}");
        }
    }

    /// <summary>
    /// 立即保存窗口大小和位置（用于关闭窗口时）
    /// </summary>
    public void SaveWindowSizeAndPositionImmediately()
    {
        // 取消任何待处理的防抖保存
        _saveWindowPositionCts?.Cancel();
        _saveWindowPositionCts?.Dispose();
        _saveWindowPositionCts = null;
        _pendingSave = false;

        // 更新缓存并立即保存
        UpdateCachedWindowState();
        ExecuteActualSave();
    }
}
