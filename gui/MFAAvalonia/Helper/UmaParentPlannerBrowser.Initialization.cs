using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Avalonia.Threading;
using Microsoft.Web.WebView2.Core;

namespace MFAAvalonia.Helper;

public sealed partial class UmaParentPlannerBrowser
{
    internal static string? BuildBrowserArguments(bool isToolbox, string? baseArgs)
    {
        const string loopbackNoProxyArgs = "--no-proxy-server --proxy-bypass-list=<-loopback>";
        if (!isToolbox)
            return string.IsNullOrWhiteSpace(baseArgs) ? null : baseArgs;
        return string.IsNullOrWhiteSpace(baseArgs)
            ? loopbackNoProxyArgs
            : loopbackNoProxyArgs + " " + baseArgs;
    }

    private static (string ProfileDir, string DiagPath, bool UsedLocalFallback) ResolveWritableWebToolsPaths(
        string requestedProfile, string defaultDiagPath)
    {
        if (TryEnsureWritableDirectory(requestedProfile))
            return (requestedProfile, defaultDiagPath, false);

        var profileLeaf = Path.GetFileName(requestedProfile.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
        if (string.IsNullOrWhiteSpace(profileLeaf))
            profileLeaf = "default";
        var fallbackProfile = Path.Combine(AppContext.BaseDirectory, "temp", "web-tools", profileLeaf);
        var fallbackDiag = Path.Combine(AppContext.BaseDirectory, "logs", "web-tools", "webview2-diag.log");
        TryEnsureWritableDirectory(fallbackProfile);
        return (fallbackProfile, fallbackDiag, true);
    }

    private static bool TryEnsureWritableDirectory(string dirPath)
    {
        try
        {
            Directory.CreateDirectory(dirPath);
            var probe = Path.Combine(dirPath, ".write-probe");
            File.WriteAllText(probe, "ok");
            File.Delete(probe);
            return true;
        }
        catch (Exception ex) when (ex is UnauthorizedAccessException or IOException)
        {
            return false;
        }
    }

    private async Task InitializeAsync()
    {
        if (disposed || initializing || controller != null) return;
        initializing = true;
        lastInitError = null;
        var version = lifetime;
        CoreWebView2Controller? created = null;
        string? origTemp = Environment.GetEnvironmentVariable("TEMP");
        string? origTmp = Environment.GetEnvironmentVariable("TMP");
        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var safeTemp = Path.Combine(localAppData, "Temp");
        var defaultDiagPath = Path.Combine(localAppData, "MaaUma", "web-tools", "webview2-diag.log");
        var (activeProfile, diagPath, usedLocalFallback) = ResolveWritableWebToolsPaths(profile, defaultDiagPath);
        if (usedLocalFallback)
            LoggerHelper.Warning($"WebView2 profile directory was not writable; falling back to app-local directory: {activeProfile}");

        try
        {
            try { OleInitialize(IntPtr.Zero); }
            catch (Exception failure)
            {
                LoggerHelper.Warning($"Could not initialize OLE for the embedded browser: {failure.Message}");
            }
            EnsureParkingWindow();

            // Wait briefly for Avalonia Win32NativeControlHost to finish reparenting and showing the host HWND.
            for (var wait = 0; wait < 6; wait++)
            {
                if (disposed || version != lifetime) return;
                if (hostWindow != IntPtr.Zero && IsWindowVisible(GetAncestor(hostWindow, 2))) break;
                await Task.Delay(30);
            }
            if (disposed || version != lifetime) return;

            var swFlags = "--disable-gpu --disable-gpu-compositing --disable-direct-composition --disable-features=RendererCodeIntegrity --enable-logging --v=1";
            var attempts = new (string Label, string ProfileDir, string? ExtraArgs, bool UseParking)[]
            {
                ("standard", activeProfile, BuildBrowserArguments(IsToolbox, null), false),
                ("software-clean", activeProfile + "-sw", BuildBrowserArguments(IsToolbox, swFlags), false),
                ("parking-reparent", activeProfile + "-sw2", BuildBrowserArguments(IsToolbox, swFlags), true),
            };

            var attemptLogs = new List<string>(attempts.Length);
            Exception? lastEx = null;
            var lastStep = "Init";
            var succeeded = false;

            try
            {
                if (Directory.Exists(safeTemp))
                {
                    if (!string.Equals(origTemp, safeTemp, StringComparison.OrdinalIgnoreCase))
                        Environment.SetEnvironmentVariable("TEMP", safeTemp);
                    if (!string.Equals(origTmp, safeTemp, StringComparison.OrdinalIgnoreCase))
                        Environment.SetEnvironmentVariable("TMP", safeTemp);
                }

                for (var idx = 0; idx < attempts.Length; idx++)
                {
                    var attempt = attempts[idx];
                    var step = "CreateAsync";
                    string? browserVer = null;
                    created = null;
                    try
                    {
                        Directory.CreateDirectory(attempt.ProfileDir);
                        var opts = string.IsNullOrEmpty(attempt.ExtraArgs)
                            ? null
                            : new CoreWebView2EnvironmentOptions(attempt.ExtraArgs);
                        var env = await CoreWebView2Environment.CreateAsync(null, attempt.ProfileDir, opts);
                        if (disposed || version != lifetime) return;
                        browserVer = env.BrowserVersionString;

                        step = "CreateController";
                        var createParent = attempt.UseParking
                            ? parkingWindow
                            : (hostWindow != IntPtr.Zero ? hostWindow : parkingWindow);
                        created = await env.CreateCoreWebView2ControllerAsync(createParent);
                        if (disposed || version != lifetime)
                        {
                            try { created.Close(); }
                            catch (COMException)
                            {
                                // The controller is already disconnecting during a superseded initialization.
                                Debug.WriteLine("The superseded browser controller was already disconnected.");
                            }
                            created = null;
                            return;
                        }

                        if (hostWindow != IntPtr.Zero && createParent != hostWindow)
                        {
                            step = "Reparent";
                            created.ParentWindow = hostWindow;
                        }

                        step = "SetVisible";
                        created.IsVisible = hostWindow != IntPtr.Zero && IsVisible;

                        step = "ConfigureBrowser";
                        ConfigureBrowser(created.CoreWebView2);

                        environment = env;
                        controller = created;
                        if (IsToolbox && toolboxBackground.HasValue)
                            try { controller.DefaultBackgroundColor = toolboxBackground.Value; }
                            catch (Exception ignored) when (ignored is COMException or InvalidOperationException or ArgumentException)
                            {
                                // Keep the native default if the controller rejects the optional background.
                                Debug.WriteLine($"Browser background update skipped: {ignored.GetType().Name}");
                            }
                            catch (Exception failure)
                            {
                                LoggerHelper.Warning($"Could not initialize the toolbox background: {failure.GetType().Name}");
                            }
                        created = null;

                        ResizeBrowser();
                        try { controller.NotifyParentWindowPositionChanged(); }
                        catch (Exception ignored) when (ignored is COMException or InvalidOperationException)
                        {
                            // The native parent can detach before the position notification.
                            Debug.WriteLine($"Browser parent position update skipped: {ignored.GetType().Name}");
                        }
                        catch (Exception failure)
                        {
                            LoggerHelper.Warning($"Could not notify the browser of its parent position: {failure.GetType().Name}");
                        }
                        Dispatcher.UIThread.Post(ResizeBrowser);

                        step = "Navigate";
                        if (pendingUrl != null) controller.CoreWebView2.Navigate(pendingUrl);

                        attemptLogs.Add($"{attempt.Label}[ok ver={browserVer ?? "-"}]");
                        if (idx > 0 && attemptLogs.Count > 1)
                        {
                            AppendDiagLog(diagPath,
                                $"[{DateTimeOffset.Now:yyyy-MM-dd HH:mm:ss zzz}] [OK-FALLBACK] profile={profile} used={attempt.Label} ver={browserVer ?? "-"} firstErr={attemptLogs[0]}");
                        }
                        succeeded = true;
                        break;
                    }
                    catch (Exception ex)
                    {
                        if (created != null)
                        {
                            try { created.Close(); }
                            catch (COMException)
                            {
                                // The failed controller can already be disconnected during the retry.
                                Debug.WriteLine("The browser controller was already disconnected before retry.");
                            }
                            created = null;
                        }
                        lastEx = ex;
                        lastStep = step;
                        attemptLogs.Add($"{attempt.Label}[step={step}, ver={browserVer ?? "-"}]: {ex.GetType().Name} 0x{ex.HResult:X8}: {ex.Message}");
                    }
                }
            }
            finally
            {
                Environment.SetEnvironmentVariable("TEMP", origTemp);
                Environment.SetEnvironmentVariable("TMP", origTmp);
            }

            if (!succeeded && lastEx != null && !disposed && version == lifetime)
            {
                controller = null;
                environment = null;
                documentReady = false;
                lastInitError = $"{lastEx.GetType().Name} 0x{lastEx.HResult:X8} (step={lastStep}): {lastEx.Message}";

                var sb = new StringBuilder();
                var rootHwnd = hostWindow != IntPtr.Zero ? GetAncestor(hostWindow, 2) : IntPtr.Zero;
                var parentHwnd = hostWindow != IntPtr.Zero ? GetParent(hostWindow) : IntPtr.Zero;
                sb.AppendLine($"[{DateTimeOffset.Now:yyyy-MM-dd HH:mm:ss zzz}] [FAIL] profile={profile} apt={Thread.CurrentThread.GetApartmentState()} host=0x{hostWindow.ToInt64():X} isWin={(hostWindow != IntPtr.Zero && IsWindow(hostWindow))} parent=0x{parentHwnd.ToInt64():X} root=0x{rootHwnd.ToInt64():X} rootVis={(rootHwnd != IntPtr.Zero && IsWindowVisible(rootHwnd))} bounds={Bounds.Width:0.#}x{Bounds.Height:0.#}");
                sb.AppendLine($"  origTemp={origTemp ?? "<null>"} origTmp={origTmp ?? "<null>"} safeTemp={safeTemp}");
                foreach (var item in attemptLogs) sb.AppendLine($"  attempt: {item}");
                if (!string.IsNullOrWhiteSpace(lastEx.StackTrace)) sb.AppendLine($"  stack: {lastEx.StackTrace.Trim()}");

                AppendFilteredChromeDebug(sb, profile + "-sw");
                AppendFilteredChromeDebug(sb, profile + "-sw2");
                AppendDiagLog(diagPath, sb.ToString().TrimEnd());

                var fallback = IsMali ? "可点上方“系统浏览器打开 ↗”，并在下方备选导入框粘贴结果。"
                    : IsToolbox ? "可重试连接，或用系统浏览器打开。" : "可打开作者原站；本地规划仍可使用。";
                var permissionHint = lastEx is UnauthorizedAccessException
                    ? "内嵌浏览器数据目录不可写（目录权限或完整性级别受限），请确认安装目录可写，或直接点击上方用系统浏览器打开。"
                    : $"内嵌浏览器启动失败（{lastEx.GetType().Name}，0x{lastEx.HResult:X8}，步骤 {lastStep}）。{fallback}";
                StatusChanged?.Invoke(permissionHint);
                ReadyStateChanged?.Invoke(BrowserReadyState.Error);
            }
        }
        catch (Exception error)
        {
            if (created != null)
            {
                try
                {
                    created.Close();
                }
                catch (COMException)
                {
                    // Initialization failed and the native controller may already be disconnected.
                    Debug.WriteLine("The failed browser controller was already disconnected.");
                }
            }
            if (!disposed && version == lifetime)
            {
                controller = null;
                environment = null;
                documentReady = false;
                lastInitError = $"{error.GetType().Name} 0x{error.HResult:X8} (step=Outer): {error.Message}";
                AppendDiagLog(diagPath,
                    $"[{DateTimeOffset.Now:yyyy-MM-dd HH:mm:ss zzz}] [OUTER-FAIL] profile={profile} err={lastInitError}{Environment.NewLine}{error.StackTrace}");
                var fallback = IsMali ? "可点上方“系统浏览器打开 ↗”，并在下方备选导入框粘贴结果。"
                    : IsToolbox ? "可重试连接，或用系统浏览器打开。" : "可打开作者原站；本地规划仍可使用。";
                StatusChanged?.Invoke($"内嵌浏览器启动失败（{error.GetType().Name}，0x{error.HResult:X8}，步骤 Outer）。{fallback}");
                ReadyStateChanged?.Invoke(BrowserReadyState.Error);
            }
        }
        finally { if (version == lifetime) initializing = false; }
    }

    private static void AppendDiagLog(string diagPath, string text)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(diagPath)!);
            File.AppendAllText(diagPath, text + Environment.NewLine);
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not append the embedded browser diagnostic log: {failure.Message}");
        }
    }

    private static void AppendFilteredChromeDebug(StringBuilder sb, string profileDir)
    {
        try
        {
            var chromeLog = Path.Combine(profileDir, "EBWebView", "chrome_debug.log");
            if (!File.Exists(chromeLog)) return;
            var keywords = new[] { "ERROR", "FATAL", "WARNING", "WebView2HostRoot", "embedded_browser", "mojo", "ipc", "sandbox", "gpu", "code_integrity" };
            var matched = new List<string>(40);
            foreach (var line in File.ReadLines(chromeLog, Encoding.UTF8))
            {
                for (var i = 0; i < keywords.Length; i++)
                {
                    if (line.IndexOf(keywords[i], StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        matched.Add(line);
                        break;
                    }
                }
                if (matched.Count >= 40) break;
            }
            if (matched.Count == 0) return;
            sb.AppendLine($"  chrome_debug ({profileDir}, {matched.Count} lines):");
            foreach (var line in matched) sb.AppendLine($"    {line}");
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not read the embedded browser debug log: {failure.Message}");
        }
    }
}
