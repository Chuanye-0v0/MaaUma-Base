using System;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private readonly Border captureStatusDot = new()
    {
        Width = 8,
        Height = 8,
        CornerRadius = new CornerRadius(4),
        VerticalAlignment = VerticalAlignment.Center,
    };

    private readonly TextBlock captureStatusText = new()
    {
        Name = "PacerCaptureStatusText",
        Text = "截图通道：尚未检测",
        FontSize = 13,
        TextWrapping = TextWrapping.NoWrap,
        MaxLines = 1,
        TextTrimming = TextTrimming.CharacterEllipsis,
        VerticalAlignment = VerticalAlignment.Center,
    };

    private readonly Button probeCaptureButton = new()
    {
        Name = "PacerProbeCapture",
        Content = "检测截图延迟",
        Height = 28,
        MinHeight = 28,
        Padding = new Thickness(10, 3),
        FontSize = 12,
        VerticalAlignment = VerticalAlignment.Center,
    };

    private Border? captureStatusBadge;
    private (string Bg,string Border,string Dot)? captureTone;
    private bool probeCaptureBusy;
    private bool preferManualProbeDisplay;
    private JObject? probeCaptureResult;
    private string? probeCaptureEndpoint;
    private string? probeCaptureError;

    private Control BuildCaptureLatencyBar()
    {
        probeCaptureButton.Click += async (_, _) => await ProbeCaptureAsync();
        PacerPolishTheme.Secondary(probeCaptureButton);probeCaptureButton.Padding=new Thickness(10,3);
        PacerPolishTheme.Bind(captureStatusText,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        PacerPolishTheme.Bind(captureStatusDot,Border.BackgroundProperty,PacerPolishTheme.Mute);
        var row = new Grid
        {
            ColumnDefinitions = new("Auto,*,Auto"),
            ColumnSpacing = 8,
        };
        row.Children.Add(captureStatusDot);
        Grid.SetColumn(captureStatusText, 1);
        row.Children.Add(captureStatusText);
        Grid.SetColumn(probeCaptureButton, 2);
        row.Children.Add(probeCaptureButton);

        captureStatusBadge = new Border
        {
            Name = "PacerCaptureStatusBadge",
            CornerRadius = new CornerRadius(8),
            BorderThickness = new Thickness(1),
            Padding = new Thickness(10, 6),
            Child = row,
        };
        PacerPolishTheme.Bind(captureStatusBadge,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(captureStatusBadge,Border.BorderBrushProperty,PacerPolishTheme.Line);
        return captureStatusBadge;
    }

    private async Task ProbeCaptureAsync()
    {
        if (probeCaptureBusy)
            return;
        var current = context();
        var state = snapshot.Obj("control").Str("state") ?? "idle";
        if ((IsUafScenario && uafClockRunning) || Active.Contains(state) || string.IsNullOrWhiteSpace(current.Endpoint))
            return;

        probeCaptureBusy = true;
        probeCaptureEndpoint = current.Endpoint;
        probeCaptureError = null;
        probeCaptureButton.Content = "检测中……";
        Render(current);

        try
        {
            probeCaptureResult = await bridge.Request(new JObject { ["action"] = "probe_device" });
            preferManualProbeDisplay = true;
        }
        catch (Exception ex)
        {
            probeCaptureResult = null;
            probeCaptureError = ex.Message;
            preferManualProbeDisplay = true;
        }
        finally
        {
            probeCaptureBusy = false;
            probeCaptureButton.Content = "检测截图延迟";
            Render(context());
        }
    }

    private void RenderCaptureLatency(UmaPacerContext current, JObject? snap)
    {
        var state = snap.Obj("control").Str("state") ?? "idle";
        var active = Active.Contains(state);
        if (probeCaptureEndpoint != null && probeCaptureEndpoint != current.Endpoint)
        {
            probeCaptureResult = null;
            probeCaptureError = null;
            probeCaptureEndpoint = null;
            preferManualProbeDisplay = false;
        }
        if (active) {
            preferManualProbeDisplay = false;
            probeCaptureResult = null;
            probeCaptureError = null;
            probeCaptureEndpoint = null;
        }

        probeCaptureButton.IsEnabled = !active && !submitting && !presetBusy && !probeCaptureBusy
            && !string.IsNullOrWhiteSpace(current.Endpoint);

        var rc = snap?["runtime_capture"] as JObject;
        JObject? displayObj = null;
        var isLiveRuntime = false;

        if (probeCaptureBusy)
        {
            SetCaptureBadge(
                "截图通道：检测中…",
                "正在检测模拟器截图通道与延迟，不启动育成。",
                PacerPolishTheme.Panel2,
                PacerPolishTheme.Line,
                PacerPolishTheme.Mute);
            return;
        }

        if (active && rc != null)
        {
            displayObj = rc;
            isLiveRuntime = true;
        }
        else if (preferManualProbeDisplay && (probeCaptureResult != null || !string.IsNullOrEmpty(probeCaptureError)))
        {
            displayObj = probeCaptureResult;
        }
        else if (rc != null)
        {
            displayObj = rc;
            isLiveRuntime = true;
        }
        else if (probeCaptureResult != null)
        {
            displayObj = probeCaptureResult;
        }

        if (displayObj != null)
        {
            var ok = (bool?)displayObj["ok"] ?? true;
            var fallback = (bool?)displayObj["fallback"] == true;
            var isSlow = (bool?)displayObj["is_slow"] == true;
            var msg = (string?)displayObj["message"] ?? (isLiveRuntime ? "最近训练截图：状态已记录" : "截图通道检测完成");
            var slowOrWarn = !ok || fallback || isSlow;

            string? tip = null;
            if (!isLiveRuntime)
            {
                var first = displayObj["first_frame_ms"];
                var samples = displayObj["capture_ms"] is JArray arr && arr.Count > 0
                    ? string.Join(", ", arr.Select(v => v?.ToString() + "ms"))
                    : null;
                var nativeFlag = displayObj["native_available"]?.ToString();
                var reasons = displayObj["fallback_reasons"] is JArray fr && fr.Count > 0
                    ? string.Join("; ", fr.Select(v => v?.ToString()))
                    : null;
                tip = (first != null ? $"首帧 {first}ms" : "")
                    + (samples != null ? $" | 采样 [{samples}]" : "")
                    + (!string.IsNullOrEmpty(nativeFlag) ? $" | native={nativeFlag}" : "")
                    + (!string.IsNullOrEmpty(reasons) ? $" | 回退原因：{reasons}" : "");
            }
            if (slowOrWarn)
            {
                const string advise = "检测到慢速或兼容截图通道（约 1 秒以上/页可能漏判充能闪烁帧）；建议检查 MuMu / 雷电原生高速截图通道或以管理员身份运行。";
                tip = string.IsNullOrWhiteSpace(tip) ? advise : tip + "\n" + advise;
            }

            SetCaptureBadge(
                msg,
                string.IsNullOrWhiteSpace(tip) ? null : tip,
                slowOrWarn ? PacerPolishTheme.WarnSoft : PacerPolishTheme.OkSoft,
                slowOrWarn ? PacerPolishTheme.Warn : PacerPolishTheme.Ok,
                slowOrWarn ? PacerPolishTheme.Warn : PacerPolishTheme.Ok);
            return;
        }

        if (!string.IsNullOrWhiteSpace(probeCaptureError))
        {
            SetCaptureBadge(
                "截图检测失败：" + probeCaptureError,
                null,
                PacerPolishTheme.WarnSoft,
                PacerPolishTheme.Warn,
                PacerPolishTheme.Warn);
            return;
        }

        SetCaptureBadge(
            active ? "截图通道：等待本局训练采样" : "截图通道：尚未检测",
            active ? "完成训练页采集后自动显示通道与延迟，无需手动检测。" : "可点击右侧测速，不启动育成。",
            PacerPolishTheme.Panel2,
            PacerPolishTheme.Line,
            PacerPolishTheme.Mute);
    }

    private void SetCaptureBadge(string text, string? tip, string bg, string border, string dot)
    {
        captureStatusText.Text = text;
        if (captureStatusBadge != null)
        {
            if(captureTone!=(bg,border,dot)) {
                captureTone=(bg,border,dot);
                PacerPolishTheme.Bind(captureStatusDot,Border.BackgroundProperty,dot);
                PacerPolishTheme.Bind(captureStatusBadge,Border.BackgroundProperty,bg);
                PacerPolishTheme.Bind(captureStatusBadge,Border.BorderBrushProperty,border);
            }
            // Keep the visible row compact while retaining the full message and diagnostics on hover.
            var fullTip=string.IsNullOrWhiteSpace(tip)?text:text+"\n"+tip;
            ToolTip.SetTip(captureStatusBadge,fullTip);
            ToolTip.SetTip(captureStatusText,fullTip);
        }
    }
}
