using Sentry;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Text.Json;

namespace MFAAvalonia.Helper;

public static partial class TelemetryService
{
    private const int MaxSerializedDiagnosticLogBytes = 6 * 1024;
    private const int MaxDiagnosticLogAttributeCharacters = 200;

    private static void SetLogEvidenceData(SentryEvent @event, DiagnosticLogBuildResult logs)
    {
        @event.SetExtra("logs.status", logs.Status == TaskEvidenceBuildStatus.Success
            ? "captured"
            : ToAttachmentStatus(logs.Status));
        @event.SetExtra("logs.count", logs.Logs.Count);
        @event.SetExtra("logs.selected_raw_bytes", logs.RawBytes);
        @event.SetExtra("logs.truncated", logs.Truncated);
        if (logs.Warnings.Count > 0)
            @event.SetExtra("logs.warnings", string.Join(",", logs.Warnings));
    }

    private static void CaptureDiagnosticLogs(
        DiagnosticLogBuildResult result,
        SentryEvent @event,
        string reason,
        string? instanceId = null,
        string? runId = null,
        long? taskId = null,
        string? taskName = null,
        string? failureNode = null,
        string? failureStage = null,
        SentryId? traceId = null,
        SpanId? spanId = null,
        string? diagnosticSource = null)
    {
        if (result.Status != TaskEvidenceBuildStatus.Success)
            return;

        foreach (var source in result.Logs)
        {
            var attributes = new Dictionary<string, object>(StringComparer.Ordinal)
            {
                ["diagnostic.reason"] = BoundedLogAttribute(reason),
                ["diagnostic.source"] = BoundedLogAttribute(source.Source),
                ["diagnostic.kind"] = BoundedLogAttribute(source.Kind),
                ["sentry.event_id"] = @event.EventId.ToString(),
                ["log.raw_bytes"] = source.RawBytes
            };
            AddLogAttribute(attributes, "exception.source", diagnosticSource);
            AddLogAttribute(attributes, "instance.id", instanceId);
            AddLogAttribute(attributes, "run.id", runId);
            if (taskId.HasValue) attributes["task.id"] = taskId.Value;
            AddLogAttribute(attributes, "task.name", taskName);
            AddLogAttribute(attributes, "failure.node", failureNode);
            AddLogAttribute(attributes, "failure.stage", failureStage);
            if (traceId.HasValue) attributes["trace.id"] = traceId.Value.ToString();
            if (spanId.HasValue) attributes["span.id"] = spanId.Value.ToString();

            var chunks = BuildDiagnosticLogChunks(source.Content, attributes);
            for (var index = 0; index < chunks.Count; index++)
            {
                var chunk = chunks[index];
                void ConfigureLog(SentryLog log)
                {
                    foreach (var attribute in attributes)
                        log.SetAttribute(attribute.Key, attribute.Value);
                    log.SetAttribute("log.chunk_index", index);
                    log.SetAttribute("log.chunk_count", chunks.Count);
                }
                CaptureStructuredLog(GetLogLevel(chunk), ConfigureLog, chunk);
            }
        }
    }

    private static void AddLogAttribute(Dictionary<string, object> attributes, string key, string? value)
    {
        if (!string.IsNullOrWhiteSpace(value)) attributes[key] = BoundedLogAttribute(value);
    }

    private static string BoundedLogAttribute(string value)
    {
        var result = new StringBuilder();
        foreach (var rune in value.EnumerateRunes().Take(MaxDiagnosticLogAttributeCharacters))
            result.Append((Rune.IsControl(rune) ? new Rune('\uFFFD') : rune).ToString());
        return result.ToString();
    }

    private static IReadOnlyList<string> BuildDiagnosticLogChunks(
        string content,
        IReadOnlyDictionary<string, object> attributes)
    {
        if (content.Length == 0) return Array.Empty<string>();
        var boundaries = new List<int> { 0 };
        var offset = 0;
        foreach (var rune in content.EnumerateRunes())
        {
            offset += rune.Utf16SequenceLength;
            boundaries.Add(offset);
        }

        var chunks = new List<string>();
        var startBoundary = 0;
        while (startBoundary < boundaries.Count - 1)
        {
            var highBoundary = Math.Min(boundaries.Count - 1,
                startBoundary + MaxSerializedDiagnosticLogBytes);
            var low = startBoundary + 1;
            var high = highBoundary;
            var best = -1;
            while (low <= high)
            {
                var middle = low + (high - low) / 2;
                var candidate = content[boundaries[startBoundary]..boundaries[middle]];
                if (SerializedDiagnosticLogFits(candidate, attributes))
                {
                    best = middle;
                    low = middle + 1;
                }
                else
                {
                    high = middle - 1;
                }
            }
            if (best < 0)
                throw new InvalidOperationException("Bounded diagnostic attributes leave no room for one Unicode rune.");
            chunks.Add(content[boundaries[startBoundary]..boundaries[best]]);
            startBoundary = best;
        }
        return chunks;
    }

    private static bool SerializedDiagnosticLogFits(
        string body,
        IReadOnlyDictionary<string, object> attributes)
    {
        var modeledAttributes = attributes.ToDictionary(
            item => item.Key,
            item => (object)new
            {
                value = item.Value,
                type = item.Value is string ? "string" : "integer"
            },
            StringComparer.Ordinal);
        modeledAttributes["log.chunk_index"] = new { value = long.MaxValue, type = "integer" };
        modeledAttributes["log.chunk_count"] = new { value = long.MaxValue, type = "integer" };
        modeledAttributes["sentry.sdk.name"] = new { value = new string('s', 64), type = "string" };
        modeledAttributes["sentry.sdk.version"] = new { value = new string('v', 32), type = "string" };
        modeledAttributes["sentry.release"] = new { value = new string('r', 200), type = "string" };
        modeledAttributes["sentry.environment"] = new { value = new string('e', 64), type = "string" };
        modeledAttributes["user.id"] = new { value = new string('u', 64), type = "string" };
        var model = new
        {
            timestamp = 9_999_999_999.999,
            level = "fatal",
            body,
            trace_id = new string('f', 32),
            span_id = new string('f', 16),
            attributes = modeledAttributes
        };
        return JsonSerializer.SerializeToUtf8Bytes(model).Length <= MaxSerializedDiagnosticLogBytes;
    }

    private static void CaptureStructuredLog(SentryLogLevel level, Action<SentryLog> configure, string content)
    {
        switch (level)
        {
            case SentryLogLevel.Fatal:
                SentrySdk.Logger.LogFatal(configure, content);
                break;
            case SentryLogLevel.Error:
                SentrySdk.Logger.LogError(configure, content);
                break;
            case SentryLogLevel.Warning:
                SentrySdk.Logger.LogWarning(configure, content);
                break;
            case SentryLogLevel.Debug:
                SentrySdk.Logger.LogDebug(configure, content);
                break;
            default:
                SentrySdk.Logger.LogInfo(configure, content);
                break;
        }
    }

    private static SentryLogLevel GetLogLevel(string content)
    {
        if (content.Contains("[FTL]", StringComparison.OrdinalIgnoreCase)
            || content.Contains("[FATAL]", StringComparison.OrdinalIgnoreCase))
            return SentryLogLevel.Fatal;
        if (content.Contains("[ERR]", StringComparison.OrdinalIgnoreCase)
            || content.Contains("[ERROR]", StringComparison.OrdinalIgnoreCase))
            return SentryLogLevel.Error;
        if (content.Contains("[WRN]", StringComparison.OrdinalIgnoreCase)
            || content.Contains("[WARN]", StringComparison.OrdinalIgnoreCase))
            return SentryLogLevel.Warning;
        if (content.Contains("[DBG]", StringComparison.OrdinalIgnoreCase)
            || content.Contains("[DEBUG]", StringComparison.OrdinalIgnoreCase))
            return SentryLogLevel.Debug;
        return SentryLogLevel.Info;
    }
}
