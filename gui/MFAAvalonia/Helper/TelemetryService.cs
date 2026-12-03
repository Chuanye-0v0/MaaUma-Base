using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.ViewModels.Windows;
using Sentry;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;
using System.Management;
using System.IO;
using System.Text.RegularExpressions;

namespace MFAAvalonia.Helper;

public static partial class TelemetryService
{
    internal sealed record BootstrapTelemetryConfig(
        string Dsn,
        string ResourceName,
        string ResourceVersion,
        string? Environment = null,
        bool Tracing = true,
        double TracesSampleRate = 1.0,
        double FailureAttachmentsSampleRate = 1.0);

    private static readonly TimeSpan ImageSettleTimeout = TimeSpan.FromSeconds(1);
    private static readonly TimeSpan ImageSettleInterval = TimeSpan.FromMilliseconds(100);
    private static readonly object SyncRoot = new();
    private static readonly Dictionary<string, RunState> Runs = new();
    private static IDisposable? _sdk;
    private static bool _isBootstrapSdk;
    private static readonly string AnonymousMachineId = CreateAnonymousMachineId();
    private static double FailureAttachmentSampleRate = 1.0;
    private static readonly List<PendingFailureWorker> PendingAttachmentWorkers = new();
    private static long EvidenceEpoch;

    public static bool IsActive
    {
        get
        {
            lock (SyncRoot)
                return _sdk != null;
        }
    }

    public static void InitializeBootstrapFromInterface(string dataRoot)
    {
        if (!IsBootstrapTelemetryEnabled(dataRoot))
            return;

        var bootstrapConfig = TryReadBootstrapTelemetryConfig(dataRoot);
        if (bootstrapConfig == null || IsBlockedBuild(bootstrapConfig.ResourceVersion))
            return;

        lock (SyncRoot)
        {
            if (_sdk != null)
                return;

            try
            {
                _sdk = SentrySdk.Init(options =>
                {
                    options.Dsn = bootstrapConfig.Dsn;
                    options.SendDefaultPii = false;
                    options.AttachStacktrace = false;
                    options.AutoSessionTracking = true;
                    options.IsGlobalModeEnabled = true;
                    options.EnableLogs = true;
                    options.ShutdownTimeout = TimeSpan.FromSeconds(1);
                    options.Release = $"MFA@{RootViewModel.Version}+{bootstrapConfig.ResourceName}@{bootstrapConfig.ResourceVersion}";
                    options.Environment = string.IsNullOrWhiteSpace(bootstrapConfig.Environment)
                        ? GetDefaultEnvironment(bootstrapConfig.ResourceVersion)
                        : bootstrapConfig.Environment;
                    options.TracesSampleRate = bootstrapConfig.Tracing
                        ? Math.Clamp(bootstrapConfig.TracesSampleRate, 0.0, 1.0)
                        : 0;
                });
                FailureAttachmentSampleRate = Math.Clamp(bootstrapConfig.FailureAttachmentsSampleRate, 0.0, 1.0);
                _isBootstrapSdk = true;
                ConfigureScope(bootstrapConfig.ResourceName, bootstrapConfig.ResourceVersion);
            }
            catch
            {
                _sdk?.Dispose();
                _sdk = null;
            }
        }
    }

    public static void InitializeFromInterface()
    {
        var config = MaaProcessor.Interface?.Telemetry?.Sentry;
        if (config == null || string.IsNullOrWhiteSpace(config.Dsn))
        {
            ShutdownBootstrapSdk();
            LoggerHelper.Info("[Telemetry] interface 未配置 Sentry DSN，跳过初始化");
            return;
        }

        if (!IsUserEnabled() || IsBlockedBuild(MaaProcessor.Interface?.Version))
        {
            ShutdownBootstrapSdk();
            LoggerHelper.Info("[Telemetry] 用户已关闭或当前为调试资源，跳过初始化");
            return;
        }

        lock (SyncRoot)
        {
            try
            {
                var resourceName = MaaProcessor.Interface?.Name ?? "unknown";
                var resourceVersion = MaaProcessor.Interface?.Version ?? "0.0.0";
                FailureAttachmentSampleRate = Math.Clamp(config.FailureAttachmentsSampleRate ?? 1.0, 0.0, 1.0);

                if (_sdk != null)
                {
                    _isBootstrapSdk = false;
                    ConfigureScope(resourceName, resourceVersion);
                    return;
                }

                var tracing = config.Tracing ?? true;
                var sampleRate = Math.Clamp(config.TracesSampleRate ?? 1.0, 0.0, 1.0);

                _sdk = SentrySdk.Init(options =>
                {
                    options.Dsn = config.Dsn;
                    options.SendDefaultPii = false;
                    options.AttachStacktrace = false;
                    options.AutoSessionTracking = true;
                    options.IsGlobalModeEnabled = true;
                    options.EnableLogs = true;
                    options.ShutdownTimeout = TimeSpan.FromSeconds(1);
                    options.Release = $"MFA@{RootViewModel.Version}+{resourceName}@{resourceVersion}";
                    options.Environment = string.IsNullOrWhiteSpace(config.Environment)
                        ? GetDefaultEnvironment(resourceVersion)
                        : config.Environment;
                    options.TracesSampleRate = tracing ? sampleRate : 0;
                });

                ConfigureScope(resourceName, resourceVersion);
                LoggerHelper.Info("[Telemetry] Sentry 已初始化");
            }
            catch (Exception ex)
            {
                _sdk?.Dispose();
                _sdk = null;
                LoggerHelper.Warning($"[Telemetry] Sentry 初始化失败：{ex.Message}");
            }
        }
    }

    public static void SetEnabled(bool enabled)
    {
        GlobalConfiguration.SetValue(ConfigurationKeys.HelpImproveSoftware, enabled.ToString());
        if (enabled)
            InitializeFromInterface();
        else
            Shutdown(captureFallback: false);
    }

    private static void ShutdownBootstrapSdk()
    {
        lock (SyncRoot)
        {
            if (!_isBootstrapSdk)
                return;

            SentrySdk.EndSession(SessionEndStatus.Exited);
            _sdk?.Dispose();
            _sdk = null;
            _isBootstrapSdk = false;
        }
    }

    private static void ConfigureScope(string resourceName, string resourceVersion)
    {
        SentrySdk.ConfigureScope(scope =>
        {
            scope.SetTag("app.name", resourceName);
            scope.SetTag("app.version", resourceVersion);
            scope.SetTag("mfa.version", RootViewModel.Version);
            scope.SetTag("resource.name", resourceName);
            scope.SetTag("resource.version", resourceVersion);
            scope.User = new SentryUser { Id = AnonymousMachineId };
            scope.Contexts["hardware"] = CollectHardwareContext();
            scope.Contexts["client"] = new Dictionary<string, object>
            {
                ["name"] = "MFAAvalonia",
                ["version"] = RootViewModel.Version,
                ["runtime"] = RuntimeInformation.FrameworkDescription
            };
        });
    }

    internal static string? TryReadBootstrapDsn(string dataRoot) =>
        TryReadBootstrapTelemetryConfig(dataRoot)?.Dsn;

    internal static BootstrapTelemetryConfig? TryReadBootstrapTelemetryConfig(string dataRoot)
    {
        foreach (var fileName in new[] { "interface.jsonc", "interface.json" })
        {
            var path = Path.Combine(dataRoot, fileName);
            if (!File.Exists(path))
                continue;

            try
            {
                var root = JObject.Parse(File.ReadAllText(path), new JsonLoadSettings { CommentHandling = CommentHandling.Ignore });
                var sentry = root.Obj("telemetry").Obj("sentry");
                var dsn = sentry.Str("dsn");
                if (IsSentryDsn(dsn))
                    return new BootstrapTelemetryConfig(
                        dsn,
                        root["name"]?.Value<string>() ?? "unknown",
                        root["version"]?.Value<string>() ?? "0.0.0",
                        sentry.Str("environment"),
                        sentry.Bool("tracing") ?? true,
                        sentry.Val("traces_sample_rate")?.Value<double?>() ?? 1.0,
                        sentry.Val("failure_attachments_sample_rate")?.Value<double?>() ?? 1.0);
            }
            catch
            {
                try
                {
                    var content = File.ReadAllText(path);
                    var match = Regex.Match(content, "\\\"telemetry\\\"\\s*:\\s*\\{.*?\\\"sentry\\\"\\s*:\\s*\\{.*?\\\"dsn\\\"\\s*:\\s*\\\"(?<dsn>[^\\\"]+)\\\"", RegexOptions.Singleline);
                    var dsn = match.Groups["dsn"].Value;
                    if (IsSentryDsn(dsn))
                        return new BootstrapTelemetryConfig(
                            dsn,
                            TryReadBootstrapValue(content, "name") ?? "unknown",
                            TryReadBootstrapValue(content, "version") ?? "0.0.0",
                            TryReadBootstrapValue(content, "environment"));
                }
                catch
                {
                    // Bootstrap telemetry must never change startup behavior.
                    continue;
                }
            }
        }

        return null;
    }

    private static string? TryReadBootstrapValue(string content, string propertyName)
    {
        var match = Regex.Match(content, $"\\\"{Regex.Escape(propertyName)}\\\"\\s*:\\s*\\\"(?<value>[^\\\"]+)\\\"", RegexOptions.Singleline);
        return match.Success ? match.Groups["value"].Value : null;
    }

    private static bool IsSentryDsn(string? value) =>
        Uri.TryCreate(value, UriKind.Absolute, out var uri)
        && uri.Scheme == Uri.UriSchemeHttps
        && uri.Host.Contains(".ingest.", StringComparison.OrdinalIgnoreCase);

    private static bool IsBootstrapTelemetryEnabled(string dataRoot)
    {
        try
        {
            var path = Path.Combine(dataRoot, "appsettings.json");
            if (!File.Exists(path))
                return true;

            var root = JObject.Parse(File.ReadAllText(path));
            var value = root[ConfigurationKeys.HelpImproveSoftware]?.Value<string>();
            return !bool.TryParse(value, out var enabled) || enabled;
        }
        catch
        {
            // Match GlobalConfiguration's default when its file cannot be read.
            return true;
        }
    }

    public static void Shutdown(bool captureFallback = true)
    {
        PendingFailureWorker[] pending;
        lock (SyncRoot)
        {
            foreach (var instanceId in new List<string>(Runs.Keys))
                FinishRunLocked(instanceId, SpanStatus.Cancelled);
            pending = PendingAttachmentWorkers.ToArray();
        }

        if (!captureFallback)
        {
            foreach (var worker in pending) worker.Cancel();
        }

        try
        {
            if (captureFallback)
                Task.WaitAll(pending.Select(worker => worker.Task).Where(task => task != null).Cast<Task>().ToArray(), TimeSpan.FromSeconds(1));
        }
        catch (AggregateException failure)
        {
            // Shutdown cancels pending workers. Report any other worker failure.
            foreach (var error in failure.Flatten().InnerExceptions.Where(e => e is not OperationCanceledException))
                LoggerHelper.Warning($"A telemetry attachment worker failed during shutdown: {error.GetType().Name}");
        }
        finally
        {
            if (captureFallback)
            {
                foreach (var worker in pending.Where(worker => worker.Task is { IsCompleted: false }))
                {
                    worker.TryCapture(new SentryHint(), @event =>
                    {
                        @event.SetExtra("logs.status", "not_available");
                        @event.SetExtra("attachment.status", "shutdown_timeout");
                        @event.SetExtra("attachment.detail", "evidence worker did not finish before telemetry shutdown");
                    });
                }
            }
            foreach (var worker in pending) worker.Cancel();
            lock (SyncRoot)
            {
                if (_sdk != null)
                    SentrySdk.EndSession(SessionEndStatus.Exited);
                _sdk?.Dispose();
                _sdk = null;
                _isBootstrapSdk = false;
                PendingAttachmentWorkers.Clear();
            }
        }
    }

    private static bool IsUserEnabled() =>
        bool.TryParse(GlobalConfiguration.GetValue(ConfigurationKeys.HelpImproveSoftware, bool.TrueString), out var enabled) && enabled;

    private static bool IsBlockedBuild(string? resourceVersion)
    {
        if (Environment.GetEnvironmentVariable("MFA_TELEMETRY_FORCE") == "1")
            return false;
#if DEBUG
        return true;
#else
        return IsDebugResourceVersion(resourceVersion);
#endif
    }

    internal static bool IsDebugResourceVersion(string? resourceVersion)
    {
        var version = resourceVersion?.Trim() ?? string.Empty;
        if (version.Length == 0)
            return false;
        if (version.Equals("DEBUG_VERSION", StringComparison.Ordinal))
            return true;

        var normalized = version.TrimStart('v', 'V');
        var match = Regex.Match(normalized, @"^(?<major>\d+)(?:\.(?<minor>\d+))?(?:\.(?<patch>\d+))?(?:-(?<pre>[^+]+))?");
        if (!match.Success)
            return false;

        var major = int.Parse(match.Groups["major"].Value);
        var minor = match.Groups["minor"].Success ? int.Parse(match.Groups["minor"].Value) : 0;
        var patch = match.Groups["patch"].Success ? int.Parse(match.Groups["patch"].Value) : 0;
        if ((major, minor, patch).CompareTo((1, 0, 0)) < 0)
            return true;

        if (!match.Groups["pre"].Success)
            return false;

        var prerelease = match.Groups["pre"].Value.Split('.', StringSplitOptions.RemoveEmptyEntries);
        return !prerelease.Any(tag => tag is "beta" or "rc");
    }

    private static string GetDefaultEnvironment(string version) =>
        version.Contains("beta", StringComparison.OrdinalIgnoreCase) ? "beta"
        : version.Contains("rc", StringComparison.OrdinalIgnoreCase) ? "rc"
        : "production";

    private static string CreateAnonymousMachineId()
    {
        var raw = SimpleEncryptionHelper.GetPlatformSpecificId();
        if (string.IsNullOrWhiteSpace(raw)) raw = Environment.MachineName;
        using var sha = SHA256.Create();
        return Convert.ToHexString(sha.ComputeHash(Encoding.UTF8.GetBytes($"mfa-telemetry-v1:{raw}"))).ToLowerInvariant();
    }

    private static Dictionary<string, object> CollectHardwareContext()
    {
        var result = new Dictionary<string, object>
        {
            ["os"] = RuntimeInformation.OSDescription,
            ["architecture"] = RuntimeInformation.OSArchitecture.ToString(),
            ["cpu"] = "unknown",
            ["cpu_cores"] = Environment.ProcessorCount,
            ["memory_total_mb"] = GC.GetGCMemoryInfo().TotalAvailableMemoryBytes / 1024 / 1024,
            ["gpu"] = "unknown"
        };
        if (!System.OperatingSystem.IsWindows()) return result;

        try
        {
#pragma warning disable CA1416
            using (var cpuSearcher = new ManagementObjectSearcher("SELECT Name FROM Win32_Processor"))
            {
                var cpu = cpuSearcher.Get().Cast<ManagementObject>()
                    .Select(item => item["Name"]?.ToString()?.Trim())
                    .FirstOrDefault(name => !string.IsNullOrWhiteSpace(name));
                if (cpu != null) result["cpu"] = cpu;
            }
            using (var memorySearcher = new ManagementObjectSearcher("SELECT TotalPhysicalMemory FROM Win32_ComputerSystem"))
            {
                var memory = memorySearcher.Get().Cast<ManagementObject>()
                    .Select(item => item["TotalPhysicalMemory"])
                    .FirstOrDefault(value => value != null);
                if (memory != null && ulong.TryParse(memory.ToString(), out var bytes))
                    result["memory_total_mb"] = bytes / 1024 / 1024;
            }
            using var gpuSearcher = new ManagementObjectSearcher("SELECT Name FROM Win32_VideoController");
            var names = gpuSearcher.Get().Cast<ManagementObject>()
                .Select(item => item["Name"]?.ToString()?.Trim())
                .Where(name => !string.IsNullOrWhiteSpace(name))
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .Take(4);
            var gpu = string.Join(", ", names);
            if (!string.IsNullOrWhiteSpace(gpu)) result["gpu"] = gpu;
#pragma warning restore CA1416
        }
        catch (Exception ex)
        {
            LoggerHelper.Debug($"[Telemetry] 硬件信息采集失败：{ex.GetType().Name}");
        }
        return result;
    }
}
