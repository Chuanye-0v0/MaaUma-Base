using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using MaaFramework.Binding;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Read-only discovery when the native finder returns no devices.</summary>
internal static class MaaUmaAdbDiscovery
{
    private static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;
    private static readonly object AdbRestartLock = new();
    private static DateTime _lastAdbRestartUtc = DateTime.MinValue;

    internal static bool HasRunningMuMuProcess()
    {
        if (!OperatingSystem.IsWindows()) return false;
        foreach (var name in new[] { "MuMuNxMain", "MuMuNxDevice", "MuMuVMMHeadless", "MuMuPlayer" })
        {
            var procs = Process.GetProcessesByName(name);
            var any = procs.Length > 0;
            foreach (var proc in procs) proc.Dispose();
            if (any) return true;
        }
        return false;
    }

    private static bool RunAdbCommand(string adb, string arguments, int timeoutMs)
    {
        try
        {
            var info = new ProcessStartInfo(adb, arguments)
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            using var proc = Process.Start(info);
            if (proc == null) return false;
            _ = proc.StandardOutput.ReadToEndAsync();
            _ = proc.StandardError.ReadToEndAsync();
            return proc.WaitForExit(timeoutMs) && proc.ExitCode == 0;
        }
        catch (Exception ex) when (ex is IOException or System.ComponentModel.Win32Exception
            or InvalidOperationException)
        {
            return false;
        }
    }

    private static HashSet<int> LoopbackListeningPorts()
    {
        try
        {
            return IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners()
                .Where(ep => IPAddress.IsLoopback(ep.Address))
                .Select(ep => ep.Port)
                .ToHashSet();
        }
        catch (Exception ex) when (ex is NetworkInformationException or InvalidOperationException)
        {
            return new HashSet<int>();
        }
    }

    private static List<(string Endpoint, string? Status)> TryRecoverStaleAdbServer(
        string adb, AdbDeviceInfo? saved, Dictionary<string, int> slots)
    {
        var online = UmaParentLibraryPage.DiscoverOnlineAdbEndpoints(new[] { adb }).ToList();
        var ports = LoopbackListeningPorts();
        var mumuAlive = slots.Count > 0 || (HasRunningMuMuProcess() && (ports.Contains(5555) || ports.Contains(16384)));
        if (!mumuAlive) return online;

        if (online.Count == 0 && slots.Count > 0)
        {
            foreach (var endpoint in slots.Keys)
                RunAdbCommand(adb, $"connect {endpoint}", 2500);
            online = UmaParentLibraryPage.DiscoverOnlineAdbEndpoints(new[] { adb }).ToList();
        }

        var wantsConsoleSerial = saved?.AdbSerial?.StartsWith("emulator-", StringComparison.OrdinalIgnoreCase) == true;
        var hasConsoleSerial = online.Any(x => x.Endpoint.StartsWith("emulator-", StringComparison.OrdinalIgnoreCase));
        var needRestart = online.Count == 0 || (wantsConsoleSerial && !hasConsoleSerial && ports.Contains(5555));
        if (!needRestart) return online;

        bool canRestart;
        lock (AdbRestartLock)
        {
            var now = DateTime.UtcNow;
            canRestart = (now - _lastAdbRestartUtc) >= TimeSpan.FromSeconds(30);
            if (canRestart) _lastAdbRestartUtc = now;
        }
        if (!canRestart) return online;

        LoggerHelper.Info("检测到 MuMu 模拟器正在运行但 ADB 在线设备为空或缺少 emulator 串号（疑似 adb server 抢跑），正在自动重启 ADB 服务重新扫描...");
        RunAdbCommand(adb, "kill-server", 3000);
        RunAdbCommand(adb, "start-server", 4000);
        online = UmaParentLibraryPage.DiscoverOnlineAdbEndpoints(new[] { adb }).ToList();
        if (online.Count == 0 && slots.Count > 0)
        {
            foreach (var endpoint in slots.Keys)
                RunAdbCommand(adb, $"connect {endpoint}", 2500);
            online = UmaParentLibraryPage.DiscoverOnlineAdbEndpoints(new[] { adb }).ToList();
        }
        return online;
    }

    internal static string? MuMuRoot(string? executable)
    {
        if (string.IsNullOrWhiteSpace(executable) || !Path.IsPathFullyQualified(executable)) return null;
        var dir = new FileInfo(executable).Directory;
        if (dir == null) return null;
        if (Paths.Equals(dir.Name, "nx_main")) return dir.Parent?.FullName;
        if (!Paths.Equals(dir.Name, "shell")) return null;
        return Paths.Equals(dir.Parent?.Parent?.Name, "nx_device")
            ? dir.Parent?.Parent?.Parent?.FullName : dir.Parent?.FullName;
    }

    private static IEnumerable<string> RunningRoots()
    {
        if (!OperatingSystem.IsWindows()) yield break;
        foreach (var name in new[] { "MuMuNxMain", "MuMuNxDevice", "MuMuPlayer" })
        {
            foreach (var proc in Process.GetProcessesByName(name))
            {
                string? root;
                using (proc)
                {
                    try { root = MuMuRoot(proc.MainModule?.FileName); }
                    catch (Exception ex) when (ex is System.ComponentModel.Win32Exception
                        or InvalidOperationException or NotSupportedException) { continue; }
                }
                if (root != null) yield return root;
            }
        }
    }

    internal static string? Resolve(string? configured, string? pathEnv = null, bool checkCommon = true)
    {
        var exe = OperatingSystem.IsWindows() ? "adb.exe" : "adb";
        var path = configured?.Trim().Trim('"');
        if (!string.IsNullOrWhiteSpace(path) && !Paths.Equals(path, "adb") && !Paths.Equals(path,"adb.exe")
            && File.Exists(path)) return Path.GetFullPath(path);
        if (checkCommon)
        {
            foreach (var folder in new[] { AppContext.BaseDirectory, Path.Combine(AppContext.BaseDirectory, "platform-tools") })
            {
                var file = Path.Combine(folder, exe);
                if (File.Exists(file)) return file;
            }
        }
        foreach (var entry in (pathEnv ?? Environment.GetEnvironmentVariable("PATH") ?? "")
                 .Split(Path.PathSeparator, StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries))
        {
            var dir = entry.Trim('"');
            if (!Path.IsPathFullyQualified(dir)) continue;
            var file = Path.Combine(dir, exe);
            if (File.Exists(file)) return file;
        }
        if (checkCommon && OperatingSystem.IsWindows())
        {
            var standard = new[] { Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                @"C:\Program Files", @"D:\Program Files" }
                .Where(Path.IsPathFullyQualified)
                .SelectMany(p => new[] { "MuMuPlayer", "MuMuPlayer-12.0", "MuMu Player 12", "MuMuPlayerGlobal-12.0" }
                    .Select(name => Path.Combine(p, "Netease", name)));
            foreach (var root in RunningRoots().Concat(standard).Distinct(Paths))
                foreach (var leaf in new[] { "nx_main", "shell" })
                {
                    var candidate = Path.Combine(root, leaf, exe);
                    if (File.Exists(candidate)) return candidate;
                }
        }
        return null;
    }

    // A running MuMu can expose both emulator-* and TCP aliases. Use the
    // manager's real loopback port and slot instead of guessing by index.
    internal static Dictionary<string, int> ParseInstances(string json, ISet<int> listening)
    {
        var found = new Dictionary<string, int>();
        IEnumerable<JObject> rows = JToken.Parse(json) switch
        {
            JObject single when single["adb_port"] != null || single["index"] != null => new[] { single },
            JObject map => map.Properties().Select(p => p.Value).OfType<JObject>(),
            JArray list => list.OfType<JObject>(),
            _ => Enumerable.Empty<JObject>()
        };
        foreach (var row in rows)
        {
            if (row.Value<string>("adb_host_ip") != "127.0.0.1" ||
                row.Value<bool?>("is_process_started") != true || row.Value<bool?>("is_android_started") != true ||
                !int.TryParse(row["index"]?.ToString(), out var index) || index < 0 ||
                !int.TryParse(row["adb_port"]?.ToString(), out var port) ||
                port is < 1 or > 65535 || !listening.Contains(port)) continue;
            found["127.0.0.1:" + port] = index;
        }
        return found;
    }

    internal static string? FindMuMuManager(string root, string adb)
    {
        // A manually selected nx_device/.../shell/adb.exe can lack a sibling manager.
        var folders = new[] { Path.GetDirectoryName(adb)!, Path.Combine(root, "nx_main"), Path.Combine(root, "shell") };
        return folders.Distinct(Paths).Select(folder => Path.Combine(folder, "MuMuManager.exe")).FirstOrDefault(File.Exists);
    }

    private static Dictionary<string,int> RunningInstances(string? root, string adb)
    {
        if (root == null || (!RunningRoots().Contains(root, Paths) && !HasRunningMuMuProcess())) return new();
        var tool = FindMuMuManager(root, adb);
        if (tool == null) return new();
        try
        {
            var info = new ProcessStartInfo(tool, "info -v all")
            {
                UseShellExecute=false, CreateNoWindow=true, RedirectStandardOutput=true, RedirectStandardError=true
            };
            using var proc = Process.Start(info);
            if (proc == null) return new();
            var output = proc.StandardOutput.ReadToEndAsync();
            _ = proc.StandardError.ReadToEndAsync();
            if (!proc.WaitForExit(3000) || proc.ExitCode != 0 || !output.Wait(500)) return new();
            var ports = LoopbackListeningPorts();
            return ParseInstances(output.Result, ports);
        }
        catch (Exception ex) when (ex is IOException or System.ComponentModel.Win32Exception
            or Newtonsoft.Json.JsonException or InvalidOperationException or FormatException or AggregateException
            or InvalidCastException or OverflowException)
        {
            LoggerHelper.Warning($"MuMu 实例信息不可用，继续读取 ADB 在线设备 ({ex.GetType().Name})");
            return new();
        }
    }

    internal static List<AdbDeviceInfo> Fallback(string adb, AdbDeviceInfo? saved)
    {
        var root = MuMuRoot(adb);
        var slots = RunningInstances(root, adb);
        var online = UmaParentLibraryPage.DiscoverOnlineAdbEndpoints(new[] { adb }).ToList();
        if (online.Count == 0)
            online = TryRecoverStaleAdbServer(adb, saved, slots);
        return Merge(adb, saved, slots, online.Select(x => x.Endpoint));
    }

    internal static List<AdbDeviceInfo> Merge(string adb, AdbDeviceInfo? saved,
        Dictionary<string,int> slots, IEnumerable<string> online)
    {
        var root = MuMuRoot(adb);
        var devices = new List<AdbDeviceInfo>();
        foreach (var endpoint in slots.Keys.Concat(online).Distinct(StringComparer.Ordinal))
        {
            var isMuMu = slots.TryGetValue(endpoint, out var index);
            var config = isMuMu ? JObject.FromObject(new { extras=new { mumu=new {
                enable=true, index, path=root!.Replace('\\','/') } } }).ToString(Newtonsoft.Json.Formatting.None) : "{}";
            if (saved != null && string.Equals(saved.AdbSerial,endpoint,StringComparison.OrdinalIgnoreCase)
                && Paths.Equals((saved.AdbPath ?? "").Replace('\\','/'),adb.Replace('\\','/'))
                && (!isMuMu || Converters.DeviceDisplayConverter.GetFirstEmulatorIndex(saved.Config)==index))
            {
                devices.Add(saved);
                continue;
            }
            devices.Add(new AdbDeviceInfo(isMuMu ? "MuMu安卓设备-MuMuPlayer v5+" : "ADB 在线模拟器",
                adb, endpoint, AdbScreencapMethods.Default, AdbInputMethods.Maatouch, config));
        }
        return devices;
    }
}
