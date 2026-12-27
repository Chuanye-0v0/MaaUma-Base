using System;
using System.Globalization;
using System.IO;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Only fixed diagnostic codes travel with a queued run. Never retain an exception message or a task parameter.</summary>
internal sealed class DailyFailureAttempt
{
    internal string Generation { get; } = Guid.NewGuid().ToString("N");
    private string code = "pipeline_load_failed";
    private string? errorKind;
    private DateTimeOffset startedAt = DateTimeOffset.UtcNow;
    private bool recorded;

    internal void At(string stage, Exception? error = null)
    {
        code = stage;
        startedAt = DateTimeOffset.UtcNow;
        errorKind = Classify(error);
        recorded = false;
    }

    private static string? Classify(Exception? error) => error switch {
        null => null,
        UnauthorizedAccessException => "permission",
        FileNotFoundException or DirectoryNotFoundException => "missing",
        TimeoutException => "timeout",
        IOException => "io",
        ArgumentException or FormatException or JsonException => "invalid",
        System.ComponentModel.Win32Exception => "process",
        _ => "runtime"
    };

    internal JObject? Snapshot(Exception? error = null)
    {
        if (recorded || error is OperationCanceledException) return null;
        recorded = true;
        var pointer = new JObject {
            ["schema_version"] = "maauma.task_launch_failure_pointer.v1",
            ["queue_id"] = Generation,
            ["stage"] = "launch",
            ["reason"] = code,
            ["failed_at"] = DateTimeOffset.UtcNow.ToString("O", CultureInfo.InvariantCulture),
            ["started_at"] = startedAt.ToString("O", CultureInfo.InvariantCulture)
        };
        if (error is UmaPublicRuntime.DailyRuntimeDirectoryException directory)
        {
            pointer["stage"] = "preflight";
            pointer["reason"] = directory.FailureCode;
            pointer["scope"] = directory.Scope;
        }
        else if ((errorKind ?? Classify(error)) is { } kind)
            pointer["error_kind"] = kind;
        return pointer;
    }

    internal static string Summary(JObject pointer) => (string?)pointer["reason"] switch {
        "daily_runtime_access_denied" or "daily_runtime_io_error" => "任务运行目录不可写。",
        "pipeline_load_failed" => "日活任务列表加载失败。",
        "device_selection_failed" => "未能确认当前模拟器。",
        "adb_not_found" => "找不到所选的 ADB 程序。",
        "seed_preflight_failed" => UmaPublicRuntime.SeedStartPreflightBlockedMessage(null),
        "seed_previous_unverified" => UmaPublicRuntime.PreviousSeedHelp,
        "connection_save_failed" => "保存本次连接信息失败。",
        "task_options_failed" => "准备日活任务选项失败。",
        "startup_script_failed" => "开始脚本执行失败。",
        "pretask_failed" => "日活启动检查未通过。",
        "resource_load_failed" => "日活资源加载失败。",
        "controller_init_failed" or "controller_link_failed" or "device_connect_failed" => "模拟器连接失败。",
        "agent_start_failed" => "Agent 启动失败。",
        "capture_test_failed" => "截图测试失败。",
        "post_script_failed" => "结束脚本执行失败。",
        "task_dispatch_failed" => "日活任务执行失败。请先核对游戏进度。",
        _ => "日活队列执行失败。"
    };

    // The agent can finish a real job (with its own screenshot), or report a
    // more specific launch error, before MaaFW returns its generic failure.
    // Leave either pointer intact, but never reuse an earlier dispatch.
    private bool HasAgentRecord(string folder)
    {
        foreach (var name in new[] { "latest.json", "latest-launch.json" })
        {
            try
            {
                var file = new FileInfo(Path.Combine(folder, name));
                if (!file.Exists || file.Length > 32768) continue;
                using var input = file.OpenText();
                using var reader = new JsonTextReader(input) { DateParseHandling = DateParseHandling.None };
                var saved = JObject.Load(reader);
                var schema = name == "latest.json" ? "maauma.task_failure_pointer.v1" : "maauma.task_launch_failure_pointer.v1";
                if ((string?)saved["schema_version"] == schema && (string?)saved["queue_id"] == Generation
                    && DateTimeOffset.TryParse((string?)saved["failed_at"], CultureInfo.InvariantCulture,
                        DateTimeStyles.None, out var time) && time >= startedAt) return true;
            }
            catch (Exception err) when (err is IOException or UnauthorizedAccessException or JsonException or ArgumentException)
            {
                // Missing or incomplete agent evidence must not hide the panel failure.
            }
        }
        return false;
    }

    internal bool Persist(JObject pointer, string? packageRoot = null)
    {
        var folder = Path.Combine(packageRoot ?? AppContext.BaseDirectory, "logs", "task-failures");
        if (code == "task_dispatch_failed" && HasAgentRecord(folder)) return true;
        return UmaPublicRuntime.WriteDailyLaunchFailure(pointer, folder);
    }
}
