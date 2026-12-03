using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using Sentry;
using Sentry.Protocol;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.IO;

namespace MFAAvalonia.Helper;

public static partial class TelemetryService
{
    private sealed class PendingFailureWorker
    {
        private readonly object _sync = new();
        private bool _captured;
        public CancellationTokenSource Cancellation { get; } = new();
        public required SentryEvent Event { get; init; }
        public Task? Task { get; set; }
        public bool TryCapture(
            SentryHint hint,
            Action<SentryEvent> configure,
            Action? beforeCapture = null)
        {
            lock (_sync)
            {
                if (_captured || Cancellation.IsCancellationRequested || !IsActive) return false;
                configure(Event);
                beforeCapture?.Invoke();
                var eventId = SentrySdk.CaptureEvent(Event, hint, _ => { });
                _captured = true;
                LoggerHelper.Info($"[Telemetry] 失败事件已加入发送队列：event_id={eventId}");
                return true;
            }
        }

        public void Cancel()
        {
            lock (_sync) Cancellation.Cancel();
        }
    }

    private const int MaxFailureDetailLength = 2048;

    public static void CaptureException(Exception exception, string source)
    {
        CaptureException(exception, source, useRootCause: false);
    }

    public static void CaptureStartupException(Exception exception)
    {
        CaptureException(exception, "startup", useRootCause: true);
    }

    private static void CaptureException(Exception exception, string source, bool useRootCause)
    {
        if (!IsActive)
            return;

        try
        {
            var capturedException = useRootCause ? GetRootCause(exception) : exception;
            using (SentrySdk.PushScope())
            {
                SentrySdk.ConfigureScope(scope =>
                {
                    scope.SetTag("exception.source", source);
                    var (code, family) = ClassifyException(capturedException);
                    scope.SetTag("error.code", code);
                    scope.SetTag("error.family", family);
                    scope.SetTag("exception.root_type", capturedException.GetType().FullName ?? capturedException.GetType().Name);
                    if (!ReferenceEquals(capturedException, exception))
                    {
                        scope.SetExtra("exception.wrapper_type", exception.GetType().FullName ?? exception.GetType().Name);
                        scope.SetExtra("exception.wrapper_message", exception.Message);
                    }
                });

                var @event = new SentryEvent(capturedException);
                if (useRootCause)
                {
                    capturedException.SetSentryMechanism(
                        "startup",
                        "Fatal exception during application startup",
                        handled: false,
                        terminal: true);
                    @event.Message = capturedException.Message;
                    @event.TransactionName = "mfa.startup.failure";
                }

                var logs = TaskDiagnostics.BuildRecentLogs();
                CaptureDiagnosticLogs(logs, @event, "exception", diagnosticSource: source);
                SetLogEvidenceData(@event, logs);
                @event.SetExtra("attachment.status", "not_applicable");

                var eventId = SentrySdk.CaptureEvent(@event, new SentryHint(), _ => { });
                LoggerHelper.Info($"[Telemetry] 异常事件已加入发送队列：source={source}, event_id={eventId}, attachment={@event.Extra?.GetValueOrDefault("attachment.status")}");
            }
        }
        catch
        {
            // Diagnostics must never replace the original exception.
            return;
        }
    }

    private static Exception GetRootCause(Exception exception)
    {
        var current = exception;
        while (true)
        {
            if (current is AggregateException aggregate)
            {
                var flattened = aggregate.Flatten().InnerExceptions;
                if (flattened.Count == 1)
                {
                    current = flattened[0];
                    continue;
                }
            }

            if (current.InnerException == null)
                return current;

            current = current.InnerException;
        }
    }

    private static (string Code, string Family) ClassifyException(Exception exception)
    {
        var all = EnumerateExceptions(exception).ToList();
        var text = string.Join("\n", all.Select(item => item.ToString()));
        if (text.Contains("GetProcAddress failed", StringComparison.OrdinalIgnoreCase) || all.Any(item => item is EntryPointNotFoundException))
            return ("native_symbol_missing", "native_library");
        if (text.Contains("MaaFramework library not loaded", StringComparison.OrdinalIgnoreCase))
            return ("maafw_library_not_loaded", "native_library");
        if (text.Contains("native library directory", StringComparison.OrdinalIgnoreCase)
            && text.Contains("resolver", StringComparison.OrdinalIgnoreCase))
            return ("native_library_resolver_failed", "native_library");
        if (text.Contains("appindicator", StringComparison.OrdinalIgnoreCase) || text.Contains("ayatana", StringComparison.OrdinalIgnoreCase))
            return ("linux_tray_library_missing", "desktop_integration");
        if (all.Any(item => item is OutOfMemoryException) || text.Contains("failed to spawn thread", StringComparison.OrdinalIgnoreCase))
            return ("system_resource_exhausted", "runtime");
        if (all.Any(item => item is DllNotFoundException or BadImageFormatException)
            || text.Contains("Unable to load shared library", StringComparison.OrdinalIgnoreCase)
            || text.Contains("cannot open shared object file", StringComparison.OrdinalIgnoreCase)
            || text.Contains("specified module could not be found", StringComparison.OrdinalIgnoreCase))
            return ("native_library_load_failed", "native_library");
        if (all.Any(item => item is FileNotFoundException))
            return ("file_not_found", "file_system");
        return ("unhandled_exception", "runtime");
    }

    private static IEnumerable<Exception> EnumerateExceptions(Exception exception)
    {
        yield return exception;
        if (exception is AggregateException aggregate)
        {
            foreach (var inner in aggregate.InnerExceptions.SelectMany(EnumerateExceptions))
                yield return inner;
        }
        else if (exception.InnerException != null)
        {
            foreach (var inner in EnumerateExceptions(exception.InnerException))
                yield return inner;
        }
    }

    private sealed record FailureInfo(
        string Node,
        string? Stage,
        long? NodeId,
        long? TaskId,
        long? DurationMs,
        string? Detail = null,
        Exception? Exception = null,
        string? Message = null);

    private static void CaptureFailureEvent(
        string instanceId,
        MFATask task,
        TaskTelemetryState taskState,
        RunState run)
    {
        var taskSpan = taskState.Span;
        var taskName = task.SourceItem?.InterfaceItem?.Name ?? task.Name ?? "unknown-task";
        var rootFailure = run.RootFailure;
        var terminalFailure = run.TerminalFailure;
        var runId = run.RunId;
        var taskId = taskState.TaskId;
        var evidenceEpoch = run.EvidenceEpoch;
        var failureName = rootFailure == null
            ? taskName
            : string.IsNullOrWhiteSpace(rootFailure.Stage)
                ? $"{taskName} ({rootFailure.Node})"
                : $"{taskName} ({rootFailure.Node}/{rootFailure.Stage})";
        var rootException = rootFailure?.Exception ?? terminalFailure?.Exception;
        var @event = rootException == null ? new SentryEvent() : new SentryEvent(rootException);
        @event.Message = $"Maa task failed: {failureName}";
        @event.TransactionName = "mfa.task.failure";
        var fingerprint = new List<string>
        {
            "mfa-task-failure",
            MaaProcessor.Interface?.Name ?? "unknown",
            taskName,
            rootFailure?.Node ?? "terminal_failure"
        };
        if (!string.IsNullOrWhiteSpace(rootFailure?.Stage))
            fingerprint.Add(rootFailure.Stage);
        else if (!string.IsNullOrWhiteSpace(rootFailure?.Message))
            fingerprint.Add(rootFailure.Message);
        @event.Fingerprint = fingerprint.ToArray();
        @event.SetTag("task.name", taskName);
        @event.SetTag("run.id", runId);
        if (taskId.HasValue) @event.SetTag("task.id", taskId.Value.ToString());
        @event.SetTag("result", "failure");
        if (rootException != null)
        {
            var (errorCode, errorFamily) = ClassifyException(rootException);
            @event.SetTag("error.code", errorCode);
            @event.SetTag("error.family", errorFamily);
        }
        var traceHeader = taskSpan.GetTraceHeader();
        @event.Contexts.Trace.TraceId = traceHeader.TraceId;
        @event.Contexts.Trace.SpanId = traceHeader.SpanId;
        @event.Contexts.Trace.Operation = taskSpan.Operation;
        @event.Contexts.Trace.Description = taskSpan.Description;
        @event.Contexts.Trace.Status = taskSpan.Status;
        if (rootFailure != null)
        {
            SetFailureData(@event, "failure", rootFailure, asTags: true);
            if (terminalFailure != null && terminalFailure != rootFailure)
                SetFailureData(@event, "terminal_failure", terminalFailure, asTags: false);
        }
        foreach (var option in BuildOptionSummary(task))
            @event.SetExtra($"option.{option.Key}", option.Value);
        @event.SetExtra("instance.task_count", run.TaskCount);
        @event.SetExtra("run.id", runId);
        if (taskId.HasValue) @event.SetExtra("task.id", taskId.Value);
        @event.SetExtra("task.duration_ms", Math.Max(0,
            (DateTimeOffset.UtcNow - taskState.StartedAt).TotalMilliseconds));
        if (run.Evidence != null)
        {
            @event.SetExtra("attachment.status", "pending");
            var evidence = run.Evidence;
            TaskEvidenceSelection selection;
            try
            {
                // FinishTask holds SyncRoot here, so the next task cannot advance the
                // evidence epoch until the terminal file generations are frozen.
                selection = TaskDiagnostics.CaptureEnd(evidence,
                    Runs.Count == 1 && Interlocked.Read(ref EvidenceEpoch) == evidenceEpoch);
            }
            catch (Exception ex)
            {
                @event.SetExtra("logs.status", "build_failed");
                @event.SetExtra("attachment.status", "build_failed");
                @event.SetExtra("attachment.detail", ex.GetType().Name);
                var failedEventId = SentrySdk.CaptureEvent(@event, new SentryHint(), _ => { });
                LoggerHelper.Info($"[Telemetry] 失败事件已加入发送队列：event_id={failedEventId}");
                return;
            }

            var includeImages = ShouldSampleAttachment(runId, taskId?.ToString() ?? taskName,
                FailureAttachmentSampleRate);
            var pendingWorker = new PendingFailureWorker { Event = @event };
            var workerTask = Task.Run(async () =>
            {
                using (selection)
                {
                    try
                    {
                        if (includeImages)
                        {
                            await SettleTaskImagesAsync(selection, evidenceEpoch,
                                pendingWorker.Cancellation.Token).ConfigureAwait(false);
                        }
                        var result = TaskDiagnostics.Build(selection, includeImages,
                            pendingWorker.Cancellation.Token);
                        pendingWorker.Cancellation.Token.ThrowIfCancellationRequested();
                        var hint = new SentryHint();
                        if (includeImages && result.Images.Status == TaskEvidenceBuildStatus.Success && result.Images.Data != null)
                        {
                            hint.AddAttachment(result.Images.Data,
                                $"mfa-task-failure-{runId}-{taskId?.ToString() ?? SanitizeFileName(taskName)}-screenshots.zip",
                                AttachmentType.Default, "application/zip");
                        }
                        pendingWorker.TryCapture(hint, item =>
                        {
                            SetLogEvidenceData(item, result.Logs);
                            item.SetExtra("attachment.status", !includeImages
                                ? "not_selected"
                                : result.Images.Status == TaskEvidenceBuildStatus.Success && result.Images.Data != null
                                    ? "attached"
                                    : ToAttachmentStatus(result.Images.Status));
                            item.SetExtra("attachment.image_count", result.Images.ImageCount);
                            item.SetExtra("attachment.selected_raw_bytes", result.Images.RawBytes);
                            item.SetExtra("attachment.bundle_bytes", result.Images.BundleBytes);
                            if (result.Images.Warnings.Count > 0)
                                item.SetExtra("attachment.warnings", string.Join(",", result.Images.Warnings));
                        }, () => CaptureDiagnosticLogs(result.Logs, @event, "task_failure",
                            instanceId, runId, taskId, taskName, rootFailure?.Node, rootFailure?.Stage,
                            traceHeader.TraceId, traceHeader.SpanId));
                    }
                    catch (OperationCanceledException)
                    {
                        // Shutdown cancels outstanding attachment collection.
                        return;
                    }
                    catch (Exception ex)
                    {
                        pendingWorker.TryCapture(new SentryHint(), item =>
                        {
                            item.SetExtra("logs.status", "build_failed");
                            item.SetExtra("attachment.status", "build_failed");
                            item.SetExtra("attachment.detail", ex.GetType().Name);
                        });
                    }
                }
            });
            pendingWorker.Task = workerTask;
            lock (SyncRoot) PendingAttachmentWorkers.Add(pendingWorker);
            _ = workerTask.ContinueWith(_ =>
            {
                lock (SyncRoot) PendingAttachmentWorkers.Remove(pendingWorker);
            }, CancellationToken.None, TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
            return;
        }

        @event.SetExtra("logs.status", "not_available");
        @event.SetExtra("attachment.status", "concurrent_instance");
        var eventId = SentrySdk.CaptureEvent(@event, new SentryHint(), _ => { });
        LoggerHelper.Info($"[Telemetry] 任务失败事件已加入发送队列：event_id={eventId}, task={taskName}, attachment={@event.Extra?.GetValueOrDefault("attachment.status")}");
    }

    private static async Task SettleTaskImagesAsync(
        TaskEvidenceSelection selection,
        long expectedEpoch,
        CancellationToken cancellationToken)
    {
        if (!selection.Isolated) return;
        var deadline = DateTimeOffset.UtcNow + ImageSettleTimeout;
        while (true)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (Interlocked.Read(ref EvidenceEpoch) != expectedEpoch) return;
            var remaining = deadline - DateTimeOffset.UtcNow;
            if (remaining <= TimeSpan.Zero) return;
            await Task.Delay(remaining < ImageSettleInterval ? remaining : ImageSettleInterval,
                cancellationToken).ConfigureAwait(false);
            cancellationToken.ThrowIfCancellationRequested();
            if (Interlocked.Read(ref EvidenceEpoch) != expectedEpoch) return;

            try
            {
                using var refresh = TaskDiagnostics.CaptureImageRefresh(selection, cancellationToken);
                // A new task may have started during discovery. Never publish that scan.
                if (Interlocked.Read(ref EvidenceEpoch) != expectedEpoch) return;
                TaskDiagnostics.ApplyImageRefresh(selection, refresh);
            }
            catch (OperationCanceledException)
            {
                throw;
            }
            catch (Exception ex) when (ex is not OutOfMemoryException)
            {
                TaskDiagnostics.AddWarning(selection.Warnings,
                    $"refresh_images_failed:{ex.GetType().Name}");
                return;
            }
        }
    }

    private static void SetFailureData(SentryEvent @event, string prefix, FailureInfo failure, bool asTags)
    {
        if (asTags)
        {
            @event.SetTag($"{prefix}.node", failure.Node);
            if (!string.IsNullOrWhiteSpace(failure.Stage))
                @event.SetTag($"{prefix}.stage", failure.Stage);
        }
        else
        {
            @event.SetExtra($"{prefix}.node", failure.Node);
            if (!string.IsNullOrWhiteSpace(failure.Stage))
                @event.SetExtra($"{prefix}.stage", failure.Stage);
        }
        if (!string.IsNullOrWhiteSpace(failure.Message)) @event.SetExtra($"{prefix}.message", failure.Message);
        if (failure.NodeId.HasValue) @event.SetExtra($"{prefix}.node_id", failure.NodeId.Value);
        if (failure.TaskId.HasValue) @event.SetExtra($"{prefix}.task_id", failure.TaskId.Value);
        if (failure.DurationMs.HasValue) @event.SetExtra($"{prefix}.duration_ms", failure.DurationMs.Value);
        if (!string.IsNullOrWhiteSpace(failure.Detail)) @event.SetExtra($"{prefix}.detail", failure.Detail);
    }

    private static string BuildExceptionDetail(Exception exception)
    {
        var detail = string.Join(" -> ", EnumerateExceptions(exception)
            .Select(item => string.IsNullOrWhiteSpace(item.Message)
                ? item.GetType().Name
                : $"{item.GetType().Name}: {item.Message}"));
        return detail.Length <= MaxFailureDetailLength
            ? detail
            : detail[..MaxFailureDetailLength];
    }

    private static string ToAttachmentStatus(TaskEvidenceBuildStatus status) => status switch
    {
        TaskEvidenceBuildStatus.ConcurrentInstance => "concurrent_instance",
        TaskEvidenceBuildStatus.NoEvidence => "no_evidence",
        TaskEvidenceBuildStatus.RawTooLarge => "raw_too_large",
        TaskEvidenceBuildStatus.BundleTooLarge => "bundle_too_large",
        _ => "build_failed"
    };

    private static string SanitizeFileName(string value)
    {
        var invalid = System.IO.Path.GetInvalidFileNameChars();
        var sanitized = new string(value.Select(character => invalid.Contains(character) ? '_' : character).ToArray());
        return string.IsNullOrWhiteSpace(sanitized) ? "unknown-task" : sanitized;
    }

    private static bool ShouldSampleAttachment(string runId, string taskKey, double rate)
    {
        if (rate <= 0) return false;
        if (rate >= 1) return true;
        using var sha = SHA256.Create();
        var input = Encoding.UTF8.GetBytes($"mfa-failure-attachment-v1:{runId}:{taskKey}");
        var digest = sha.ComputeHash(input);
        var bucket = BitConverter.ToUInt64(digest, 0) / (double)ulong.MaxValue;
        return bucket < rate;
    }
}
