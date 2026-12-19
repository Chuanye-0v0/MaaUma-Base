using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.CompilerServices;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using SukiUI.Controls;

namespace MFAAvalonia.Helper;

/// <summary>Local release notes. Reading or dismissing them never invokes a task or service.</summary>
public static class MaaUmaUpdateAnnouncement
{
    public const string CurrentVersion = "0.8.8";
    private const bool EnhancedBuild = true;
    private static readonly string[] CurrentNotes = {
        "优化面板内更新安装体验：在安装按钮下方显示阻塞原因并支持「重新检测」，重开面板可恢复同目录已校验的更新包。",
        "修复更新空闲检测与育成中心读取旧版未注册策略（如历史扩展策略记录）时报错卡住的问题，历史记录保留只读查看且不覆盖原配置。",
        "修复社区版保存 PushPlus 推送令牌与 AI 接口密钥失败的问题，兼容直接读取旧版已加密保存的令牌并改进保存状态提示。",
        "补全静默 ADB 输出环境下的在线状态检测、设备预检与扫描失败日志记录（结合 0.8.7 修复旧版育成中心开局报连接失败的问题）。"
    };
    private const string SeenFile = "maauma-update-announcements.json";
    private static readonly Dictionary<string, Window> OpenWindows = new(StringComparer.OrdinalIgnoreCase);
    private static readonly ConditionalWeakTable<Window, object> AttachedOwners = new();

    private static JObject? ReadObject(string path, long maximumBytes = 131072)
    {
        try {
            var file = new FileInfo(path);
            if (!file.Exists || file.Length > maximumBytes) return null;
            return JObject.Parse(File.ReadAllText(path));
        }
        catch { return null; }
    }

    private static string Scalar(JObject? value, string key) =>
        value?[key] is JValue { Type: JTokenType.String } text ? text.Value<string>() ?? "" : "";

    public static string RuntimeVersion(string packageRoot)
    {
        var manifest = ReadObject(Path.Combine(packageRoot, "public-package-manifest.json"), 4 * 1024 * 1024);
        var version = Scalar(manifest, "version");
        return Version.TryParse(version, out _) ? version : CurrentVersion;
    }

    private static string[] ReadReleaseNotes(string root, string version, string edition)
    {
        var metadata = ReadObject(Path.Combine(root, "maauma-edition.json"));
        if (metadata?["release_notes"] is not JObject notes || Scalar(notes, "version") != version ||
            notes[edition] is not JArray entries) return version == CurrentVersion ? CurrentNotes : Array.Empty<string>();
        return entries.Where(value => value.Type == JTokenType.String).Select(value => value.Value<string>() ?? "")
            .Where(value => !string.IsNullOrWhiteSpace(value)).Take(12).ToArray();
    }

    public static bool WasSeen(string packageRoot)
    {
        var state = ReadObject(Path.Combine(packageRoot, "config", SeenFile));
        var key = SeenKey(packageRoot);
        return state?["seen_versions"] is JArray versions && versions.Any(value =>
            value.Type == JTokenType.String && value.Value<string>() == key);
    }

    /// <summary>Recognizes the transaction written by existing 0.4.17 installers.</summary>
    public static bool IsSuccessfulUpgrade(string packageRoot)
    {
        try {
            var root = Path.GetFullPath(packageRoot);
            var state = ReadObject(Path.Combine(root, "updates", "maauma-suite-state.json"));
            if (Scalar(state, "phase") != "installed" || Scalar(state, "purpose") == "updater_only") return false;
            var manifest = ReadObject(Path.Combine(root, "public-package-manifest.json"), 4 * 1024 * 1024);
            var version = Scalar(manifest, "version");
            if (!Version.TryParse(version, out _) || Scalar(state, "base_version") != version) return false;
            // The installed state is the durable transaction result. Its temporary stage may have been cleaned.
            return true;
        }
        catch { return false; }
    }

    public static bool ShouldShowAutomatically(string packageRoot) =>
        IsSuccessfulUpgrade(packageRoot) && !WasSeen(packageRoot);

    // Announcement edition detection begin.
    private static bool HasEnhancedComponent(string root)
    {
#pragma warning disable CS0162 // Edition-specific builds retain this compile-time guard.
        if (!EnhancedBuild) return false;
        var modules = ReadObject(Path.Combine(root, "config", "maauma-modules.json"), 4 * 1024 * 1024);
        return modules?["components"] is JObject components && components["pacer"] is JObject &&
            Directory.Exists(Path.Combine(root, "pacer", "backend"));
#pragma warning restore CS0162
    }
    // Announcement edition detection end.

    private static bool IsCommunity(string root) =>
        Scalar(ReadObject(Path.Combine(root, "maauma-edition.json")), "edition") == "community";

    private static string SeenKey(string root) =>
        RuntimeVersion(root) + (IsCommunity(root) ? ":community" : HasEnhancedComponent(root) ? ":enhanced" : ":standard");

    private static void RememberSeen(string root, string seenKey)
    {
        try {
            var directory = Path.Combine(root, "config");
            Directory.CreateDirectory(directory);
            var path = Path.Combine(directory, SeenFile);
            var prior = ReadObject(path);
            var versions = prior?["seen_versions"] is JArray rows
                ? rows.Where(value => value.Type == JTokenType.String).Select(value => value.Value<string>()!)
                    .Where(value => value.Length <= 80).ToHashSet(StringComparer.Ordinal)
                : new HashSet<string>(StringComparer.Ordinal);
            versions.Add(seenKey);
            var state = new JObject { ["schema_version"] = "maauma.announcement_seen.v1", ["seen_versions"] = new JArray(versions.Order()) };
            var temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try {
                File.WriteAllText(temporary, state.ToString(Formatting.Indented));
                File.Move(temporary, path, true);
            }
            finally { if (File.Exists(temporary)) File.Delete(temporary); }
        }
        catch { /* A preferences write cannot interrupt running tasks or application shutdown. */ }
    }

    public static Window CreateWindow(string packageRoot, bool afterUpdate = false)
    {
        var root = Path.GetFullPath(packageRoot);
        var version = RuntimeVersion(root);
        var seenKey = SeenKey(root);
        var body = new StackPanel { Margin = new Thickness(26), Spacing = 16 };
        body.Children.Add(new TextBlock { Name = "MaaUmaAnnouncementHeading", Text = $"MaaUma {version} 更新公告",
            FontSize = 24, FontWeight = FontWeight.Bold, TextWrapping = TextWrapping.Wrap });
        body.Children.Add(new TextBlock { Name = "MaaUmaAnnouncementContext", Text = afterUpdate
            ? $"已更新至 {version}。这次更新带来了以下变化：" : "本版本更新内容", TextWrapping = TextWrapping.Wrap });
        var community = IsCommunity(root);
        var standardNotes = ReadReleaseNotes(root, version, community ? "community" : "standard");
        body.Children.Add(new TextBlock { Name = "MaaUmaAnnouncementStandardNotes", Text = standardNotes.Length > 0
            ? string.Join("\n\n", standardNotes) : afterUpdate ? $"已更新至 {version}，具体变更见发布说明。" : $"本版本为 {version}，具体变更见发布说明。",
            TextWrapping = TextWrapping.Wrap });
        // Announcement enhanced presentation begin.
        if (!community && HasEnhancedComponent(root)) {
            var enhancedNotes = ReadReleaseNotes(root, version, "enhanced");
            if (enhancedNotes.Length > 0) body.Children.Add(new TextBlock { Name = "MaaUmaAnnouncementEnhancedNotes",
                Text = string.Join("\n\n", enhancedNotes), TextWrapping = TextWrapping.Wrap });
        }
        // Announcement enhanced presentation end.
        body.Children.Add(new TextBlock { Text = "关闭后不再自动提示本版本；可在“系统设置 → 更新与反馈 → 更新公告”回看。",
            FontSize = 13, TextWrapping = TextWrapping.Wrap });
        var close = new Button { Name = "MaaUmaAnnouncementClose", Content = "知道了", HorizontalAlignment = HorizontalAlignment.Right };
        body.Children.Add(close);
        var window = new SukiWindow { Name = "MaaUmaUpdateAnnouncement", Title = $"MaaUma {version} 更新公告",
            Width = 690, Height = 430, MinWidth = 480, MinHeight = 320,
            WindowStartupLocation = WindowStartupLocation.CenterOwner, Content = new ScrollViewer { Content = body } };
        var displayed = false;
        window.Opened += (_, _) => displayed = true;
        window.Closed += (_, _) => { if (displayed) RememberSeen(root, seenKey); OpenWindows.Remove(root); };
        close.Click += (_, _) => window.Close();
        return window;
    }

    public static Window ShowCurrent(Window? owner = null, string? packageRoot = null, bool afterUpdate = false)
    {
        var root = Path.GetFullPath(packageRoot ?? AppContext.BaseDirectory);
        if (OpenWindows.TryGetValue(root, out var existing)) { existing.Activate(); return existing; }
        var window = CreateWindow(root, afterUpdate);
        OpenWindows[root] = window;
        try { if (owner?.IsVisible == true) window.Show(owner); else window.Show(); }
        catch { OpenWindows.Remove(root); throw; }
        return window;
    }

    public static void Attach(Window owner, string? packageRoot = null)
    {
        if (AttachedOwners.TryGetValue(owner, out _)) return;
        AttachedOwners.Add(owner, new object());
        var root = Path.GetFullPath(packageRoot ?? AppContext.BaseDirectory);
        Dispatcher.UIThread.Post(() => {
            try { if (owner.IsVisible && ShouldShowAutomatically(root)) ShowCurrent(owner, root, afterUpdate: true); }
            catch { /* Announcement failure must not prevent normal startup. */ }
        }, DispatcherPriority.Loaded);
    }
}
