using Avalonia.Media;
using CommunityToolkit.Mvvm.Input;
using MaaFramework.Binding;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.ViewModels.Other;
using MFAAvalonia.ViewModels.UsersControls;
using SukiUI.Dialogs;
using System;
using System.Linq;
using System.Threading.Tasks;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    private string InstanceName => MaaProcessorManager.Instance.GetInstanceName(Processor.InstanceId);

    private IDisposable BeginUiLogScope(string operation)
    {
        return LoggerHelper.PushContext(
            source: "UI",
            operation: operation,
            instanceId: Processor.InstanceId,
            instanceName: InstanceName);
    }

    private void LogUiStateChange(string operation, string message)
    {
        using var _ = BeginUiLogScope(operation);
        LoggerHelper.Info(message);
    }

    private void LogStartBlocked(string reason)
    {
        LoggerHelper.Warning($"操作被拒绝：{reason} | {DescribeCurrentSelection()}");
    }

    private static string DescribeAdbDeviceInfo(AdbDeviceInfo info)
    {
        var configLength = string.IsNullOrWhiteSpace(info.Config) ? 0 : info.Config.Length;
        return $"name={info.Name}, serial={info.AdbSerial}, configLength={configLength}";
    }

    private string DescribeCurrentSelection()
    {
        var controller = OperatingSystem.IsAndroid()
            ? $"ShizukuNative (interface={CurrentController})"
            : CurrentController.ToString();
        var resource = string.IsNullOrWhiteSpace(CurrentResource) ? "<none>" : CurrentResource;
        var device = CurrentDevice switch
        {
            AdbDeviceInfo adb => $"{adb.Name} ({adb.AdbSerial})",
            DesktopWindowInfo win => $"{win.Name} (0x{win.Handle.ToInt64():X})",
            MacOSWindowInfo macOS => $"{macOS.Name} ({macOS.WindowId})",
            WlRootsSocketInfo wlRoots => wlRoots.SocketPath,
            null => "<none>",
            _ => CurrentDevice.ToString() ?? "<unknown>"
        };

        return $"controller={controller}, resource={resource}, device={device}";
    }

    private string DescribeSelectedTasks()
    {
        var selectedTasks = TaskItemViewModels
            .Where(task => !task.IsResourceOptionItem && (task.IsChecked || task.IsCheckedWithNull == null))
            .Select(task => task.InterfaceItem?.Name ?? task.InterfaceItem?.Entry ?? "<unnamed>")
            .ToList();

        return $"selectedTasks={selectedTasks.Count} [{string.Join(", ", selectedTasks)}]";
    }

    /// <summary>
    /// 日志最大数量限制，超出后自动清理旧日志
    /// </summary>
    private const int MaxLogCount = 150;

    /// <summary>
    /// 每次清理时移除的日志数量
    /// </summary>
    private const int LogCleanupBatchSize = 30;

    /// <summary>
    /// 使用 DisposableObservableCollection 自动管理 LogItemViewModel 的生命周期
    /// 当元素被移除或集合被清空时，会自动调用 Dispose() 释放事件订阅
    /// </summary>
    public DisposableObservableCollection<LogItemViewModel> LogItemViewModels => Processor.LogItemViewModels;

    /// <summary>
    /// 清理超出限制的旧日志，防止内存泄漏
    /// DisposableObservableCollection 会自动调用被移除元素的 Dispose()
    /// </summary>
    private void TrimExcessLogs()
    {
        if (LogItemViewModels.Count <= MaxLogCount) return;

        // 计算需要移除的数量
        var removeCount = Math.Min(LogCleanupBatchSize, LogItemViewModels.Count - MaxLogCount + LogCleanupBatchSize);

        // 使用 RemoveRange 批量移除，DisposableObservableCollection 会自动 Dispose
        LogItemViewModels.RemoveRange(0, removeCount);

        // 清理字体缓存，释放未使用的字体资源
        // 这可以防止因渲染特殊Unicode字符而加载的大量字体占用内存
        try
        {
            FontService.Instance.ClearFontCache();
            LoggerHelper.Info("[内存优化] 已清理字体缓存");
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"清理字体缓存失败: {ex.Message}");
        }
    }

    public static string FormatFileSize(long size)
    {
        return MaaProcessor.FormatFileSize(size);
    }

    public static string FormatDownloadSpeed(double speed)
    {
        return MaaProcessor.FormatDownloadSpeed(speed);
    }
    public void OutputDownloadProgress(long value = 0, long maximum = 1, int len = 0, double ts = 1)
    {
        Processor.OutputDownloadProgress(value, maximum, len, ts);
    }

    public void ClearDownloadProgress()
    {
        Processor.ClearDownloadProgress();
    }

    public void OutputDownloadProgress(string output, bool downloading = true)
    {
        Processor.OutputDownloadProgress(output, downloading);
    }

    public static readonly string INFO = "info:";
    public static readonly string[] ERROR = ["err:", "error:"];
    public static readonly string[] WARNING = ["warn:", "warning:"];
    public static readonly string TRACE = "trace:";
    public static readonly string DEBUG = "debug:";
    public static readonly string CRITICAL = "critical:";
    public static readonly string SUCCESS = "success:";

    public static bool CheckShouldLog(string content)
    {
        return MaaProcessor.CheckShouldLog(content);
    }

    public void AddLog(string content,
        IBrush? brush,
        string weight = "Regular",
        bool changeColor = true,
        bool showTime = true)
    {
        Processor.AddLog(content, brush, weight, changeColor, showTime);
    }

    public void AddLog(string content,
        string color = "",
        string weight = "Regular",
        bool changeColor = true,
        bool showTime = true)
    {
        Processor.AddLog(content, color, weight, changeColor, showTime);
    }

    public void AddLogByKey(string key, IBrush? brush = null, bool changeColor = true, bool transformKey = true, params string[] formatArgsKeys)
    {
        Processor.AddLogByKey(key, brush, changeColor, transformKey, formatArgsKeys);
    }

    public void AddLogByKey(string key, string color, bool changeColor = true, bool transformKey = true, params string[] formatArgsKeys)
    {
        Processor.AddLogByKey(key, color, changeColor, transformKey, formatArgsKeys);
    }

    public void AddMarkdown(string key, IBrush? brush = null, bool changeColor = true, bool transformKey = true, params string[] formatArgsKeys)
    {
        Processor.AddMarkdown(key, brush, changeColor, transformKey, formatArgsKeys);
    }

    [RelayCommand]
    private void Clear()
    {
        using var _ = BeginUiLogScope("ClearLogs");
        // DisposableObservableCollection 会自动调用所有元素的 Dispose()
        Processor.ClearLogs();
        LoggerHelper.UserAction("清空监控日志", null,
            operation: "ClearLogs", instanceId: Processor.InstanceId, instanceName: InstanceName);
    }

    [RelayCommand]
    private Task Export()
    {
        using var _ = BeginUiLogScope("ExportLogs");
        LoggerHelper.UserAction("导出日志", null,
            operation: "ExportLogs", instanceId: Processor.InstanceId, instanceName: InstanceName);

        Instances.DialogManager.CreateDialog()
            .WithTitle(LangKeys.ExportLog.ToLocalization())
            .WithViewModel(dialog => new ExportLogDialogViewModel(dialog))
            .Dismiss().ByClickingBackground()
            .TryShow();

        return Task.CompletedTask;
    }
}
