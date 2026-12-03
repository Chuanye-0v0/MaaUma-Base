using Avalonia.Threading;
using MFAAvalonia.Helper;
using MFAAvalonia.Views.Windows;
using System;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Authentication;
using System.Text;
using System.Threading.Tasks;

namespace MFAAvalonia;

public partial class App
{
    private void OnDispatcherUnhandledException(object sender, DispatcherUnhandledExceptionEventArgs e)
    {
        try
        {
            // 如果已经显示过启动错误，不再显示其他错误对话框
            if (System.Threading.Interlocked.CompareExchange(ref _hasShownStartupError, 0, 0) == 1)
            {
                LoggerHelper.Error($"启动失败后又发生 UI 线程异常，已忽略弹窗：原因={e.Exception.Message}", e.Exception);
                e.Handled = true;
                return;
            }

            if (TryIgnoreException(e.Exception, out string errorMessage))
            {
                LoggerHelper.Warning(errorMessage);
                LoggerHelper.Error($"已忽略 UI 线程异常：原因={e.Exception.Message}", e.Exception);
                e.Handled = true;
                return;
            }

            e.Handled = true;
            LoggerHelper.Error(e.Exception);
            TelemetryService.CaptureException(e.Exception, "ui-thread");
            ErrorView.ShowException(e.Exception);
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"处理 UI 线程异常时发生错误：原因={ex.Message}", ex);
            if (System.Threading.Interlocked.CompareExchange(ref _hasShownStartupError, 0, 0) == 0)
            {
                ErrorView.ShowException(ex, true);
            }
        }
    }

    void CurrentDomain_UnhandledException(object sender, UnhandledExceptionEventArgs e)
    {
        try
        {
            // 如果已经显示过启动错误，不再显示其他错误对话框
            if (System.Threading.Interlocked.CompareExchange(ref _hasShownStartupError, 0, 0) == 1)
            {
                LoggerHelper.Error($"启动失败后又发生非 UI 线程异常，已忽略弹窗：对象={e.ExceptionObject}");
                return;
            }

            if (e.ExceptionObject is Exception ex && TryIgnoreException(ex, out string errorMessage))
            {
                LoggerHelper.Warning(errorMessage);
                LoggerHelper.Error($"已忽略非 UI 线程异常：原因={ex.Message}", ex);
                return;
            }

            var sbEx = new StringBuilder();
            if (e.IsTerminating)
                sbEx.Append("非UI线程发生致命错误");
            else
                sbEx.Append("非UI线程异常：");

            if (e.ExceptionObject is Exception ex2)
            {
                TelemetryService.CaptureException(ex2, "app-domain");
                ErrorView.ShowException(ex2);
                sbEx.Append(ex2);
            }
            else
            {
                sbEx.Append(e.ExceptionObject);
            }
            LoggerHelper.Error($"捕获到非 UI 线程未处理异常：详情={sbEx}", e.ExceptionObject as Exception ?? new Exception(sbEx.ToString()));
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"处理非 UI 线程异常时发生错误：原因={ex.Message}", ex);
        }
    }

    void TaskScheduler_UnobservedTaskException(object sender, UnobservedTaskExceptionEventArgs e)
    {
        try
        {
            // 如果已经显示过启动错误，不再显示其他错误对话框
            if (System.Threading.Interlocked.CompareExchange(ref _hasShownStartupError, 0, 0) == 1)
            {
                LoggerHelper.Error($"启动失败后又发生未观察任务异常，已忽略弹窗：原因={e.Exception.Message}", e.Exception);
                e.SetObserved();
                return;
            }

            if (TryIgnoreException(e.Exception, out string errorMessage))
            {
                LoggerHelper.Warning(errorMessage);
                LoggerHelper.Info($"已忽略未观察任务异常：原因={e.Exception.Message}");
            }
            else
            {
                LoggerHelper.Error(e.Exception);
                TelemetryService.CaptureException(e.Exception, "unobserved-task");
                ErrorView.ShowException(e.Exception);

                foreach (var item in e.Exception.InnerExceptions ?? Enumerable.Empty<Exception>())
                {
                    LoggerHelper.Error(string.Format("异常类型：{0}{1}来自：{2}{3}异常内容：{4}",
                        item.GetType(), Environment.NewLine, item.Source,
                        Environment.NewLine, item.Message));
                }
            }

            e.SetObserved();
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"处理未观察任务异常时发生错误：原因={ex.Message}", ex);
            e.SetObserved();
        }
    }

// 统一的异常过滤方法，返回是否应该忽略以及对应的错误消息
    private bool TryIgnoreException(Exception ex, out string errorMessage)
    {
        errorMessage = string.Empty;

        // 递归检查InnerException
        if (ex.InnerException != null && TryIgnoreException(ex.InnerException, out errorMessage))
            return true;

        // 检查AggregateException的所有InnerExceptions
        if (ex is AggregateException aggregateEx)
        {
            foreach (var innerEx in aggregateEx.InnerExceptions)
            {
                if (TryIgnoreException(innerEx, out errorMessage))
                    return true;
            }
        }
        if (ex is IOException exception && exception.Message.Contains("EOF"))
        {
            errorMessage = "SSL验证证书错误";
            LoggerHelper.Warning($"已忽略 EOF 类型 IO 异常：原因={exception.Message}");
            return true;
        }

        // 检查特定类型的异常并设置对应的错误消息
        if (ex is OperationCanceledException)
        {
            errorMessage = "已忽略任务取消异常";
            return true;
        }

        if (ex is InvalidOperationException && ex.Message.Contains("Stop"))
        {
            errorMessage = "已忽略与 Stop 相关的异常：" + ex.Message;
            return true;
        }

        if (ex.GetType().FullName == "SharpHook.HookException")
        {
            errorMessage = "macOS中的全局快捷键Hook异常，可能是由于权限不足或系统限制导致的";
            return true;
        }

        if (ex is AuthenticationException)
        {
            errorMessage = "SSL验证证书错误";
            return true;
        }

        if (ex is SocketException)
        {
            errorMessage = "代理设置的SSL验证错误";
            return true;
        }

        // 检查 DBus 异常（仅在 Linux 上可用）
        if (TryHandleDBusException(ex, out errorMessage))
        {
            return true;
        }

//忽略 SEHException，这通常是由于外部组件（如 MaaFramework）的问题导致的
// 这些异常已经在业务逻辑中处理了（如显示连接失败消息），不应该再次显示给用户
        if (ex is SEHException)
        {
            errorMessage = "已忽略外部组件异常（SEHException）：" + ex.Message;
            return true;
        }

        return false;
    }

    /// <summary>
    /// 尝试处理 DBus 异常（仅在 Linux 上可用）
    /// 使用反射来避免在 Windows 上加载 Tmds.DBus.Protocol 程序集
    /// </summary>
    private static bool TryHandleDBusException(Exception ex, out string errorMessage)
    {
        errorMessage = string.Empty;
        try
        {
            // 检查异常类型名称，避免直接引用 Tmds.DBus.Protocol 类型
            var exType = ex.GetType();
            if (exType.FullName == "Tmds.DBus.Protocol.DBusException")
            {
                // 使用反射获取 ErrorName 和 Message 属性
                var errorNameProp = exType.GetProperty("ErrorName");
                var errorName = errorNameProp?.GetValue(ex) as string;

                if (errorName == "org.freedesktop.DBus.Error.ServiceUnknown" && ex.Message.Contains("com.canonical.AppMenu.Registrar"))
                {
                    errorMessage = "检测到DBus服务(com.canonical.AppMenu.Registrar)不可用，这在非Unity桌面环境中是正常现象";
                    return true;
                }
            }
        }
        catch
        {
            // 如果反射失败，忽略错误
            return false;
        }

        return false;
    }
}
