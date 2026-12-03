using System;
using System.Drawing;
using System.Runtime.InteropServices;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Platform;
using Avalonia.Threading;

namespace MFAAvalonia.Helper;

public sealed partial class UmaParentPlannerBrowser
{
    private delegate IntPtr WndProcDelegate(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct WNDCLASS
    {
        public uint style;
        public IntPtr lpfnWndProc;
        public int cbClsExtra;
        public int cbWndExtra;
        public IntPtr hInstance;
        public IntPtr hIcon;
        public IntPtr hCursor;
        public IntPtr hbrBackground;
        public string? lpszMenuName;
        public string lpszClassName;
    }
    private const string HostWindowClassName = "MaaUmaWebView2Host";
    private static readonly WndProcDelegate DefWndProcRef = DefWindowProcW;
    private static readonly string ResolvedHostClass = RegisterHostClass();

    private static string RegisterHostClass()
    {
        if (!OperatingSystem.IsWindows()) return "STATIC";
        try
        {
            var u32 = GetModuleHandleW("user32.dll");
            if (u32 == IntPtr.Zero) u32 = LoadLibraryW("user32.dll");
            var defProc = u32 != IntPtr.Zero ? GetProcAddress(u32, "DefWindowProcW") : IntPtr.Zero;
            if (defProc == IntPtr.Zero) defProc = Marshal.GetFunctionPointerForDelegate(DefWndProcRef);

            var wc = new WNDCLASS
            {
                style = 0x0008,
                lpfnWndProc = defProc,
                hInstance = GetModuleHandleW(null),
                hbrBackground = (IntPtr)6, // COLOR_WINDOW + 1
                lpszClassName = HostWindowClassName,
            };
            var atom = RegisterClassW(ref wc);
            return (atom != 0 || Marshal.GetLastWin32Error() == 1410) ? HostWindowClassName : "STATIC";
        }
        catch { return "STATIC"; }
    }

    protected override void OnAttachedToVisualTree(VisualTreeAttachmentEventArgs e)
    {
        base.OnAttachedToVisualTree(e);
        ObserveOwnerWindow();
    }

    private void ObserveOwnerWindow()
    {
        if (TopLevel.GetTopLevel(this) is not Window owner || ReferenceEquals(owner, ownerWindow)) return;
        if (ownerWindow != null) ownerWindow.Closed -= OwnerClosed;
        ownerWindow = owner;
        ownerWindow.Closed += OwnerClosed;
    }

    private void OwnerClosed(object? sender, EventArgs e) => Dispose();

    protected override IPlatformHandle CreateNativeControlCore(IPlatformHandle parent)
    {
        VerifyUsable();
        if (!OperatingSystem.IsWindows() || parent.HandleDescriptor != "HWND")
            return base.CreateNativeControlCore(parent);
        ObserveOwnerWindow();
        EnsureParkingWindow();
        var scale = TopLevel.GetTopLevel(this)?.RenderScaling ?? 1.0;
        var initW = Bounds.Width >= 16 ? Math.Max(1, (int)(Bounds.Width * scale)) : 800;
        var initH = Bounds.Height >= 16 ? Math.Max(1, (int)(Bounds.Height * scale)) : 500;
        var hInst = GetModuleHandleW(null);
        // WS_CHILD | WS_VISIBLE | WS_CLIPCHILDREN | WS_CLIPSIBLINGS
        hostWindow = CreateWindowEx(0, ResolvedHostClass, "", 0x40000000 | 0x10000000 | 0x02000000 | 0x04000000,
            0, 0, initW, initH, parent.Handle, IntPtr.Zero, hInst, IntPtr.Zero);
        if (hostWindow == IntPtr.Zero) throw new InvalidOperationException("无法创建网页显示区域。");
        if (controller != null)
        {
            try
            {
                controller.ParentWindow = hostWindow;
                controller.NotifyParentWindowPositionChanged();
                ResizeBrowser();
            }
            catch (Exception ex) when (ex is COMException or InvalidOperationException)
            {
                DropController();
                lostPageState = true;
                StatusChanged?.Invoke("网页显示恢复失败，需要重新加载；未保存的网页输入可能丢失。");
                ReadyStateChanged?.Invoke(BrowserReadyState.Error);
            }
        }
        if (controller == null && !initializing)
        {
            Dispatcher.UIThread.Post(() =>
            {
                if (!disposed && controller == null && !initializing && hostWindow != IntPtr.Zero)
                    _ = InitializeAsync();
            }, DispatcherPriority.Loaded);
        }
        return new PlatformHandle(hostWindow, "HWND");
    }

    private void EnsureParkingWindow()
    {
        if (parkingWindow != IntPtr.Zero) return;
        // Dedicated hidden overlapped window used only as a temporary detach park across tab switches.
        parkingWindow = CreateWindowEx(0, ResolvedHostClass, "", 0x00000000,
            0, 0, 1, 1, IntPtr.Zero, IntPtr.Zero, GetModuleHandleW(null), IntPtr.Zero);
        if (parkingWindow == IntPtr.Zero) throw new InvalidOperationException("无法准备网页切换区域。");
    }

    private void ResizeBrowser()
    {
        if (disposed || controller == null) return;
        var scale = TopLevel.GetTopLevel(this)?.RenderScaling ?? 1;
        try
        {
            controller.Bounds = new Rectangle(0, 0, Math.Max(1, (int)(Bounds.Width * scale)), Math.Max(1, (int)(Bounds.Height * scale)));
            controller.IsVisible = hostWindow != IntPtr.Zero && IsVisible;
        }
        catch (Exception ex) when (ex is COMException or InvalidOperationException)
        {
            documentReady = false;
            StatusChanged?.Invoke(IsToolbox ? "内嵌显示暂不可用，可重试连接或用系统浏览器打开。"
                : "网页显示暂不可用，请重新打开作者原站。");
            ReadyStateChanged?.Invoke(BrowserReadyState.Error);
        }
    }

    protected override void DestroyNativeControlCore(IPlatformHandle control)
    {
        if (hostWindow == IntPtr.Zero || control.Handle != hostWindow)
        {
            base.DestroyNativeControlCore(control);
            return;
        }
        if (!disposed && controller != null)
        {
            try
            {
                controller.IsVisible = false;
                controller.ParentWindow = parkingWindow;
                controller.NotifyParentWindowPositionChanged();
            }
            catch (Exception ex) when (ex is COMException or InvalidOperationException)
            {
                DropController();
                lostPageState = true;
                StatusChanged?.Invoke("网页未能保留当前输入，下次进入时会重新加载。");
                ReadyStateChanged?.Invoke(BrowserReadyState.Error);
            }
        }
        DestroyWindow(hostWindow);
        hostWindow = IntPtr.Zero;
    }

    private void DropController()
    {
        documentReady = false;
        ++navigationVersion;
        var old = controller;
        controller = null;
        environment = null;
        if (old == null) return;
        try { old.Close(); }
        catch (Exception ex) when (ex is COMException or InvalidOperationException)
        {
            // The retiring controller can already be disconnected when the host is released.
            return;
        }
    }

    public void Dispose()
    {
        Dispatcher.UIThread.VerifyAccess();
        if (disposed) return;
        disposed = true;
        ++lifetime;
        if (ownerWindow != null) ownerWindow.Closed -= OwnerClosed;
        ownerWindow = null;
        DropController();
        if (parkingWindow != IntPtr.Zero) { DestroyWindow(parkingWindow); parkingWindow = IntPtr.Zero; }
        // Avalonia owns hostWindow's detach/destruction; do not destroy it twice.
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr GetModuleHandleW(string? lpModuleName);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr LoadLibraryW(string lpLibFileName);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, ExactSpelling = true, SetLastError = true)]
    private static extern IntPtr GetProcAddress(IntPtr hModule, string lpProcName);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern ushort RegisterClassW(ref WNDCLASS lpWndClass);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr DefWindowProcW(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateWindowEx(int extended, string className, string name, int style,
        int x, int y, int width, int height, IntPtr parent, IntPtr menu, IntPtr instance, IntPtr parameter);
    [DllImport("user32.dll")]
    private static extern bool DestroyWindow(IntPtr hwnd);
    [DllImport("user32.dll")]
    private static extern bool IsWindow(IntPtr hWnd);
    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")]
    private static extern IntPtr GetParent(IntPtr hWnd);
    [DllImport("user32.dll")]
    private static extern IntPtr GetAncestor(IntPtr hwnd, uint gaFlags);
    [DllImport("ole32.dll")]
    private static extern int OleInitialize(IntPtr pvReserved);
}
