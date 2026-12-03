using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using Sentry;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public static partial class TelemetryService
{
    private sealed class RunState
    {
        public required string RunId { get; init; }
        public required ITransactionTracer Transaction { get; init; }
        public Dictionary<MFATask, TaskTelemetryState> Tasks { get; } = new();
        public MFATask? ActiveTask { get; set; }
        public bool HasFailed { get; set; }
        public int TaskCount { get; init; }
        public int FailedNodeCount { get; set; }
        public FailureInfo? RootFailure { get; set; }
        public FailureInfo? TerminalFailure { get; set; }
        public TaskEvidenceSnapshot? Evidence { get; set; }
        public long EvidenceEpoch { get; set; }
        public Dictionary<long, (long NodeId, DateTimeOffset StartedAt)> LastPipelineSteps { get; } = new();
    }

    private sealed class TaskTelemetryState
    {
        public required ISpan Span { get; init; }
        public required DateTimeOffset StartedAt { get; init; }
        public long? TaskId { get; set; }
    }

    private const int MaxFailedNodesPerRun = 32;

    public static void StartRun(
        string instanceId,
        IReadOnlyCollection<string> taskNames,
        string? controllerName,
        string? controllerType)
    {
        if (!IsActive)
            return;

        lock (SyncRoot)
        {
            Interlocked.Increment(ref EvidenceEpoch);
            FinishRunLocked(instanceId, SpanStatus.Cancelled);
            var runId = Guid.NewGuid().ToString("N");
            var transaction = SentrySdk.StartTransaction("mfa.task_run", "mfa.run");
            transaction.SetData("run.id", runId);
            transaction.SetTag("run.id", runId);
            transaction.SetData("task_count", taskNames.Count);
            if (taskNames.Count > 0)
                transaction.SetData("tasks", string.Join(",", taskNames));
            if (!string.IsNullOrWhiteSpace(controllerName))
            {
                transaction.SetData("controller.name", controllerName);
                transaction.SetTag("controller.name", controllerName);
            }
            if (!string.IsNullOrWhiteSpace(controllerType))
            {
                transaction.SetData("controller.type", controllerType);
                transaction.SetTag("controller.type", controllerType);
            }
            Runs[instanceId] = new RunState
            {
                RunId = runId,
                Transaction = transaction,
                TaskCount = taskNames.Count
            };
        }
    }

    public static void StartTask(string instanceId, MFATask task)
    {
        lock (SyncRoot)
        {
            if (!Runs.TryGetValue(instanceId, out var run))
                return;

            var name = task.SourceItem?.InterfaceItem?.Name ?? task.Name ?? "unknown";
            var span = run.Transaction.StartChild("mfa.task", name);
            span.SetData("task", name);
            span.SetData("repeat.count", task.Count);
            foreach (var option in BuildOptionSummary(task))
            {
                span.SetData($"option.{option.Key}", option.Value);
            }
            run.Tasks[task] = new TaskTelemetryState
            {
                Span = span,
                StartedAt = DateTimeOffset.UtcNow
            };
            run.ActiveTask = task;
            run.FailedNodeCount = 0;
            run.RootFailure = null;
            run.TerminalFailure = null;
            run.LastPipelineSteps.Clear();
            run.EvidenceEpoch = Interlocked.Increment(ref EvidenceEpoch);
            // Log collection is independent from screenshot attachment sampling.
            try
            {
                run.Evidence = run.Tasks.Count == 1
                    ? TaskDiagnostics.CaptureStart(Runs.Count == 1)
                    : null;
            }
            catch (Exception ex)
            {
                run.Evidence = null;
                LoggerHelper.Warning($"[Telemetry] 无法建立任务取证边界：{ex.GetType().Name}");
            }
        }
    }

    public static void FinishTask(string instanceId, MFATask task, MFATask.MFATaskStatus status, bool hadFailure = false)
    {
        lock (SyncRoot)
        {
            if (!Runs.TryGetValue(instanceId, out var run) || !run.Tasks.Remove(task, out var taskState))
                return;

            var span = taskState.Span;
            var spanStatus = hadFailure ? SpanStatus.InternalError : ToSpanStatus(status);
            span.Status = spanStatus;
            span.SetData("result", hadFailure ? "failure" : ToResult(status));
            span.Finish();
            if (status == MFATask.MFATaskStatus.FAILED || hadFailure)
            {
                run.HasFailed = true;
                try
                {
                    CaptureFailureEvent(instanceId, task, taskState, run);
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"[Telemetry] 无法记录任务失败事件：{ex.GetType().Name}");
                }
            }
            if (ReferenceEquals(run.ActiveTask, task))
                run.ActiveTask = null;
        }
    }

    public static void SetActiveTaskId(string instanceId, long taskId)
    {
        lock (SyncRoot)
        {
            if (!Runs.TryGetValue(instanceId, out var run)
                || run.ActiveTask == null
                || !run.Tasks.TryGetValue(run.ActiveTask, out var taskState))
                return;

            taskState.Span.SetData("task_id", taskId);
            taskState.TaskId = taskId;
        }
    }

    public static void RecordFailedNode(string instanceId, string? nodeName, string? stage = null, long? nodeId = null, long? taskId = null, long? durationMs = null)
    {
        lock (SyncRoot)
        {
            if (!Runs.TryGetValue(instanceId, out var run)
                || run.ActiveTask == null
                || !run.Tasks.TryGetValue(run.ActiveTask, out var taskState)
                || run.FailedNodeCount++ >= MaxFailedNodesPerRun)
                return;

            var taskSpan = taskState.Span;
            var taskName = run.ActiveTask.SourceItem?.InterfaceItem?.Name ?? run.ActiveTask.Name ?? "unknown";
            var span = taskSpan.StartChild("mfa.node", string.IsNullOrWhiteSpace(nodeName) ? "unknown" : nodeName);
            span.SetData("stage", stage ?? "unknown");
            span.SetData("task", taskName);
            if (nodeId.HasValue) span.SetData("node_id", nodeId.Value);
            if (taskId.HasValue) span.SetData("task_id", taskId.Value);
            if (durationMs.HasValue) span.SetData("duration_ms", durationMs.Value);
            span.Status = SpanStatus.InternalError;
            span.Finish();
            var failure = new FailureInfo(nodeName ?? "unknown", stage ?? "unknown", nodeId, taskId, durationMs);
            run.RootFailure ??= failure;
            run.TerminalFailure = failure;
        }
    }

    public static void RecordTaskFailure(string instanceId, string code, string stage, string? detail = null)
    {
        RecordTaskFailure(instanceId, code, stage, detail, null);
    }

    public static void RecordTaskFailure(string instanceId, string code, string stage, Exception exception)
    {
        ArgumentNullException.ThrowIfNull(exception);
        RecordTaskFailure(instanceId, code, stage, BuildExceptionDetail(exception), exception);
    }

    private static void RecordTaskFailure(
        string instanceId,
        string code,
        string stage,
        string? detail,
        Exception? exception)
    {
        if (string.IsNullOrWhiteSpace(code) || string.IsNullOrWhiteSpace(stage))
            return;

        lock (SyncRoot)
        {
            if (!Runs.TryGetValue(instanceId, out var run)
                || run.ActiveTask == null
                || !run.Tasks.TryGetValue(run.ActiveTask, out var taskState))
                return;

            var taskSpan = taskState.Span;
            var failure = new FailureInfo(code, stage, null, null, null, detail, exception);
            run.RootFailure ??= failure;
            run.TerminalFailure = failure;
            var taskName = run.ActiveTask.SourceItem?.InterfaceItem?.Name ?? run.ActiveTask.Name ?? "unknown";
            var span = taskSpan.StartChild("mfa.error", code);
            span.SetData("stage", stage);
            span.SetData("task", taskName);
            if (!string.IsNullOrWhiteSpace(detail))
                span.SetData("detail", detail);
            span.Status = SpanStatus.InternalError;
            span.Finish();
        }
    }

    public static void RecordNodeEvent(string instanceId, string message, string details, bool shouldTrace = true)
    {
        if (!message.StartsWith("Node.", StringComparison.Ordinal))
            return;

        JObject detail;
        try { detail = JObject.Parse(details); }
        catch { return; }
        var taskId = detail["task_id"]?.Value<long>();
        var nodeId = detail["node_id"]?.Value<long>();
        if (!taskId.HasValue) return;

        lock (SyncRoot)
        {
            if (!Runs.TryGetValue(instanceId, out var run)) return;
            if (message.Equals("Node.PipelineNode.Starting", StringComparison.Ordinal))
            {
                if (nodeId.HasValue) run.LastPipelineSteps[taskId.Value] = (nodeId.Value, DateTimeOffset.UtcNow);
                if (!shouldTrace) return;
            }

            var searchNode = detail["name"]?.Value<string>();
            var hitNode = message.StartsWith("Node.PipelineNode.", StringComparison.Ordinal)
                ? detail.Obj("node_details").Str("name")
                : null;
            var nodeName = string.IsNullOrWhiteSpace(hitNode) ? searchNode : hitNode;
            if (string.IsNullOrWhiteSpace(nodeName) || run.ActiveTask == null
                || !run.Tasks.TryGetValue(run.ActiveTask, out var taskState)) return;
            var taskSpan = taskState.Span;
            string? stage = message.Equals("Node.PipelineNode.Failed", StringComparison.Ordinal)
                ? string.IsNullOrWhiteSpace(hitNode) ? "recognition" : "action"
                : null;
            long? duration = null;
            if ((message.Equals("Node.PipelineNode.Succeeded", StringComparison.Ordinal)
                    || message.Equals("Node.PipelineNode.Failed", StringComparison.Ordinal))
                && run.LastPipelineSteps.Remove(taskId.Value, out var step)
                && nodeId.HasValue
                && step.NodeId == nodeId.Value)
            {
                duration = (long)(DateTimeOffset.UtcNow - step.StartedAt).TotalMilliseconds;
            }
            var isFailure = message.EndsWith(".Failed", StringComparison.Ordinal);
            if (isFailure)
            {
                var failure = new FailureInfo(nodeName!, stage, nodeId, taskId, duration, Message: message);
                run.RootFailure ??= failure;
                run.TerminalFailure = failure;
                if (++run.FailedNodeCount > MaxFailedNodesPerRun) return;
            }
            var taskName = run.ActiveTask.SourceItem?.InterfaceItem?.Name ?? run.ActiveTask.Name ?? "unknown";
            var span = taskSpan.StartChild("mfa.node", nodeName);
            span.SetData("message", message);
            if (!string.IsNullOrWhiteSpace(hitNode) && !string.IsNullOrWhiteSpace(searchNode))
                span.SetData("search_node", searchNode);
            if (!string.IsNullOrWhiteSpace(stage))
                span.SetData("stage", stage);
            span.SetData("task", taskName);
            span.SetData("task_id", taskId.Value);
            if (nodeId.HasValue) span.SetData("node_id", nodeId.Value);
            if (duration.HasValue) span.SetData("duration_ms", duration.Value);
            span.Status = isFailure ? SpanStatus.InternalError : SpanStatus.Ok;
            span.Finish();
        }
    }

    public static void FinishRun(string instanceId, MFATask.MFATaskStatus status)
    {
        lock (SyncRoot)
            FinishRunLocked(instanceId, ToSpanStatus(status));
    }

    private static void FinishRunLocked(string instanceId, SpanStatus status)
    {
        if (!Runs.Remove(instanceId, out var run))
            return;

        foreach (var taskState in run.Tasks.Values)
        {
            var span = taskState.Span;
            span.Status = SpanStatus.Cancelled;
            span.SetData("result", "cancelled");
            span.Finish();
        }

        if (status == SpanStatus.Ok && run.HasFailed)
            status = SpanStatus.InternalError;
        run.Transaction.Status = status;
        run.Transaction.SetData("result", status == SpanStatus.Ok ? "success" : status == SpanStatus.Cancelled ? "cancelled" : "failure");
        run.Transaction.Finish();
    }

    private static SpanStatus ToSpanStatus(MFATask.MFATaskStatus status) => status switch
    {
        MFATask.MFATaskStatus.SUCCEEDED => SpanStatus.Ok,
        MFATask.MFATaskStatus.STOPPED or MFATask.MFATaskStatus.STOPPING => SpanStatus.Cancelled,
        _ => SpanStatus.InternalError
    };

    private static string ToResult(MFATask.MFATaskStatus status) => status switch
    {
        MFATask.MFATaskStatus.SUCCEEDED => "success",
        MFATask.MFATaskStatus.STOPPED or MFATask.MFATaskStatus.STOPPING => "cancelled",
        _ => "failure"
    };

    private static IReadOnlyDictionary<string, string> BuildOptionSummary(MFATask task)
    {
        var result = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        var item = task.SourceItem?.InterfaceItem;
        if (item == null) return result;
        foreach (var option in item.Option ?? [])
            AddOptionSummary(result, option);
        foreach (var advanced in item.Advanced ?? [])
        {
            foreach (var data in advanced.Data)
                result[$"advanced.{advanced.Name}.{data.Key}"] = string.IsNullOrEmpty(data.Value) ? "empty" : "filled";
        }
        return result;
    }

    private static void AddOptionSummary(Dictionary<string, string> result, MaaInterface.MaaInterfaceSelectOption option)
    {
        if (string.IsNullOrWhiteSpace(option.Name)) return;
        MaaInterface.MaaInterfaceOption? definition = null;
        MaaProcessor.Interface?.Option?.TryGetValue(option.Name, out definition);
        if (option.Index.HasValue)
        {
            var selectedCase = definition?.Cases?.ElementAtOrDefault(option.Index.Value)?.Name;
            result[option.Name] = selectedCase ?? option.Index.Value.ToString();
        }
        if (option.SelectedCases is { Count: > 0 }) result[$"{option.Name}.cases"] = string.Join(",", option.SelectedCases);
        if (option.Data != null && definition != null)
        {
            foreach (var input in definition.Inputs ?? [])
            {
                var value = option.Data.GetValueOrDefault(input.Name ?? string.Empty);
                var type = input.PipelineType?.ToLowerInvariant();
                result[$"{option.Name}.{input.Name}"] = type is "int" or "float" or "bool" ? value ?? string.Empty : string.IsNullOrEmpty(value) ? "empty" : "filled";
            }
        }
        foreach (var child in option.SubOptions ?? []) AddOptionSummary(result, child);
    }
}
