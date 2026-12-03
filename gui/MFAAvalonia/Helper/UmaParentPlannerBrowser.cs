using System;
using System.IO;
using System.Runtime.InteropServices;
using Avalonia.Controls;
using Avalonia.Threading;
using Microsoft.Web.WebView2.Core;

namespace MFAAvalonia.Helper;

/// <summary>
/// One original-site browser. The owning page keeps one instance per site and
/// never gives the website a host object, message handler or local-library data.
/// </summary>
public sealed partial class UmaParentPlannerBrowser : NativeControlHost, IDisposable
{
    private readonly Uri allowedOrigin;
    private readonly string profile;
    private readonly bool maliMode;
    private CoreWebView2Environment? environment;
    private CoreWebView2Controller? controller;
    private System.Drawing.Color? toolboxBackground;
    private IntPtr hostWindow;
    private IntPtr parkingWindow;
    private Window? ownerWindow;
    private string? pendingUrl;
    private bool initializing;
    private bool disposed;
    private bool documentReady;
    private bool lostPageState;
    private int lifetime;
    private long navigationVersion;
    private string? lastInitError;
    private bool IsToolbox => !maliMode && allowedOrigin.Scheme == Uri.UriSchemeHttp;
    private bool IsMali => maliMode;

    internal string? LastInitError => lastInitError;
    public event Action<string>? StatusChanged;
    internal enum BrowserReadyState { Loading, Ready, Error }
    internal event Action<BrowserReadyState>? ReadyStateChanged;

    public string? CurrentUrl
    {
        get
        {
            if (disposed) return null;
            if (controller == null) return pendingUrl;
            try { return controller.CoreWebView2.Source; }
            catch (Exception ex) when (ex is COMException or InvalidOperationException) { return null; }
        }
    }

    /// <param name="allowedOrigin">https://umadna.com or https://614tools.top.</param>
    /// <param name="profile">An app-owned, dedicated WebView2 user-data directory.</param>
    public UmaParentPlannerBrowser(string allowedOrigin, string profile) : this(ValidateOrigin(allowedOrigin), profile, maliMode: false) { }

    internal static UmaParentPlannerBrowser ForLocalToolbox(Uri origin, string profile)
    {
        if (!IsToolboxOrigin(origin))
            throw new ArgumentException("内嵌工具箱只支持已验证的本机端口。", nameof(origin));
        return new UmaParentPlannerBrowser(origin, profile, maliMode: false) { MinHeight = 0 };
    }

    internal static UmaParentPlannerBrowser ForMaliTool(string profile) =>
        new(new Uri("https://game.bilibili.com/"), profile, maliMode: true) { MinHeight = 420 };

    private UmaParentPlannerBrowser(Uri allowedOrigin, string profile) : this(allowedOrigin, profile, maliMode: false) { }

    private UmaParentPlannerBrowser(Uri allowedOrigin, string profile, bool maliMode)
    {
        this.allowedOrigin = allowedOrigin;
        this.maliMode = maliMode;
        if (string.IsNullOrWhiteSpace(profile)) throw new ArgumentException("浏览器资料目录不能为空。", nameof(profile));
        this.profile = Path.GetFullPath(profile);
        MinHeight = 320;
        SizeChanged += (_, _) => ResizeBrowser();
        PropertyChanged += (_, e) =>
        {
            if (e.Property == IsVisibleProperty) ResizeBrowser();
        };
    }

    public void Navigate(string url)
    {
        VerifyUsable();
        var allowed = IsMali ? IsAllowedMaliUrl(url, isSubframe: false) : IsAllowedUrl(allowedOrigin, url);
        if (!allowed)
            throw new ArgumentException(
                IsMali ? "仅支持吗哩吗哩官网及 B 站官方登录地址。"
                    : IsToolbox ? "仅支持当前本机工具箱地址。" : "仅支持该工具的作者原站地址。",
                nameof(url));
        pendingUrl = url;
        documentReady = false;
        ++navigationVersion;
        ReadyStateChanged?.Invoke(BrowserReadyState.Loading);
        if (controller != null) controller.CoreWebView2.Navigate(url);
        else if (hostWindow != IntPtr.Zero && !initializing) _ = InitializeAsync();
    }

    internal static Uri ValidateOrigin(string value)
    {
        if (!Uri.TryCreate(value, UriKind.Absolute, out var uri) || !uri.IsDefaultPort ||
            uri.UserInfo.Length != 0 || uri.AbsolutePath != "/" || uri.Query.Length != 0 || uri.Fragment.Length != 0 ||
            !((uri.Scheme == "https" && string.Equals(uri.Host, "umadna.com", StringComparison.OrdinalIgnoreCase)) ||
              (uri.Scheme == "https" && string.Equals(uri.Host, "614tools.top", StringComparison.OrdinalIgnoreCase))))
            throw new ArgumentException("浏览器仅支持已登记的作者原站。", nameof(value));
        return uri;
    }

    private static bool IsToolboxOrigin(Uri origin) => origin.IsAbsoluteUri && origin.Scheme == Uri.UriSchemeHttp &&
        origin.Port is 18765 or 18766 && origin.OriginalString == $"http://127.0.0.1:{origin.Port}/";

    internal static bool IsAllowedUrl(Uri origin, string value)
    {
        if (!Uri.TryCreate(value, UriKind.Absolute, out var uri) || uri.UserInfo.Length != 0 ||
            uri.Scheme != origin.Scheme || !string.Equals(uri.Host, origin.Host, StringComparison.OrdinalIgnoreCase) ||
            uri.Port != origin.Port)
            return false;
        if (origin.Scheme == Uri.UriSchemeHttp)
            return IsToolboxOrigin(origin) && value.StartsWith(origin.OriginalString, StringComparison.Ordinal);
        return origin.Scheme == Uri.UriSchemeHttps && uri.IsDefaultPort;
    }

    internal static bool IsAllowedMaliUrl(string? value, bool isSubframe)
    {
        if (string.IsNullOrWhiteSpace(value)) return false;
        if (isSubframe && string.Equals(value, "about:blank", StringComparison.Ordinal)) return true;
        if (!Uri.TryCreate(value, UriKind.Absolute, out var uri) || uri.UserInfo.Length != 0 ||
            uri.Scheme != Uri.UriSchemeHttps || !uri.IsDefaultPort)
            return false;
        var host = uri.Host.ToLowerInvariant();
        var topAllowed = host is "game.bilibili.com" or "passport.bilibili.com" or "account.bilibili.com" or "www.bilibili.com" or "passport.biligame.com"
            || host.EndsWith(".biligame.com", StringComparison.Ordinal);
        if (!isSubframe) return topAllowed;
        return topAllowed
            || host == "bilibili.com" || host.EndsWith(".bilibili.com", StringComparison.Ordinal)
            || host.EndsWith(".hdslb.com", StringComparison.Ordinal)
            || host.EndsWith(".biliapi.net", StringComparison.Ordinal)
            || host == "geetest.com" || host.EndsWith(".geetest.com", StringComparison.Ordinal)
            || host.EndsWith(".geevisit.com", StringComparison.Ordinal)
            || host.EndsWith(".gtimg.com", StringComparison.Ordinal)
            || host.EndsWith(".gtimg.cn", StringComparison.Ordinal);
    }

    private void ConfigureBrowser(CoreWebView2 web)
    {
        web.Settings.IsPasswordAutosaveEnabled = false;
        web.Settings.IsGeneralAutofillEnabled = false;
        web.Settings.AreDevToolsEnabled = false;
        web.Settings.AreHostObjectsAllowed = false;
        web.Settings.IsWebMessageEnabled = false;
        web.PermissionRequested += (_, e) => e.State = CoreWebView2PermissionState.Deny;
        web.BasicAuthenticationRequested += (_, e) => e.Cancel = true;
        web.ClientCertificateRequested += (_, e) => { e.Cancel = true; e.Handled = true; };
        web.NavigationStarting += (_, e) =>
        {
            var allowed = IsMali ? IsAllowedMaliUrl(e.Uri, isSubframe: false) : IsAllowedUrl(allowedOrigin, e.Uri);
            if (!allowed)
            {
                e.Cancel = true;
                StatusChanged?.Invoke(IsMali ? "已拦截离开吗哩吗哩/B站登录域的站外跳转。"
                    : IsToolbox ? "已拦截离开本机工具箱的跳转。" : "站外跳转未自动打开，可使用“作者原站”入口。");
                return;
            }
            documentReady = false;
            ++navigationVersion;
            pendingUrl = e.Uri;
            ReadyStateChanged?.Invoke(BrowserReadyState.Loading);
        };
        web.FrameNavigationStarting += (_, e) =>
        {
            var allowed = IsMali ? IsAllowedMaliUrl(e.Uri, isSubframe: true) : (e.Uri == "about:blank" || IsAllowedUrl(allowedOrigin, e.Uri));
            if (!allowed) e.Cancel = true;
        };
        web.LaunchingExternalUriScheme += (_, e) => e.Cancel = true;
        web.NewWindowRequested += (_, e) =>
        {
            e.Handled = true;
            if (IsMali && IsAllowedMaliUrl(e.Uri, isSubframe: false))
            {
                documentReady = false;
                ++navigationVersion;
                pendingUrl = e.Uri;
                web.Navigate(e.Uri);
                return;
            }
            StatusChanged?.Invoke(IsMali ? "已拦截站外弹窗；请在本窗口内完成 B 站登录。"
                : IsToolbox ? "工具箱内嵌页未打开新窗口。可在系统浏览器中查看链接。"
                : "网页新窗口未自动打开，可使用“作者原站”入口。");
        };
        web.DownloadStarting += (_, e) =>
        {
            e.Cancel = true;
            StatusChanged?.Invoke(IsToolbox ? "需要下载或导出时，请用系统浏览器打开工具箱。" : "内嵌页面不下载文件；需要导出时请打开作者原站。");
        };
        web.NavigationCompleted += (_, e) =>
        {
            var sourceUrl = controller?.CoreWebView2.Source ?? "";
            var sourceOk = controller != null && (IsMali ? IsAllowedMaliUrl(sourceUrl, isSubframe: false) : IsAllowedUrl(allowedOrigin, sourceUrl));
            documentReady = e.IsSuccess && e.HttpStatusCode < 400 && sourceOk;
            if (documentReady)
            {
                if (IsMali)
                {
                    var onMaliHost = IsAllowedUrl(allowedOrigin, sourceUrl);
                    StatusChanged?.Invoke(lostPageState ? "网页已重新加载，请检查登录状态后再检索。"
                        : onMaliHost ? "吗哩吗哩页面已就绪；如尚未登录请先手动登录 B 站账号，然后点上方按钮一键检索。"
                        : "正在 B 站登录页，完成手动登录后请点『回到吗哩页面』。");
                }
                else
                {
                    StatusChanged?.Invoke(lostPageState ? "网页已重新加载，请检查未保存的输入。"
                        : IsToolbox ? "资料工具箱已在面板内打开。" : "作者原站 · " + allowedOrigin.Host);
                }
                lostPageState = false;
                ReadyStateChanged?.Invoke(BrowserReadyState.Ready);
            }
            else if (IsMali && !e.IsSuccess && e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled)
            {
                StatusChanged?.Invoke("正在跳转页面，请稍候…");
            }
            else
            {
                StatusChanged?.Invoke(FormatNavigationFailure(e.WebErrorStatus.ToString(),e.HttpStatusCode,IsToolbox));
                ReadyStateChanged?.Invoke(BrowserReadyState.Error);
            }
        };
        web.ProcessFailed += (_, _) =>
        {
            documentReady = false;
            ++navigationVersion;
            StatusChanged?.Invoke(IsToolbox ? "工具箱内嵌页异常。请重试连接，或用系统浏览器打开。"
                : "网页进程异常，请重新打开作者原站；未保存的输入可能丢失。");
            ReadyStateChanged?.Invoke(BrowserReadyState.Error);
        };
    }

    internal static string NavigationFailureMessage(string error,int httpStatus) => FormatNavigationFailure(error,httpStatus,false);

    private static string FormatNavigationFailure(string error,int httpStatus,bool toolbox)
    {
        var http=httpStatus>0?$"HTTP {httpStatus}":"未收到站点响应";
        var fallback = toolbox ? "可重试连接，或用系统浏览器打开。" : "可打开作者原站；本地规划仍可使用。";
        return $"网页没有打开（{http}；浏览器错误：{error}）。{fallback}";
    }

    private void VerifyUsable()
    {
        Dispatcher.UIThread.VerifyAccess();
        ObjectDisposedException.ThrowIf(disposed, this);
    }
}
