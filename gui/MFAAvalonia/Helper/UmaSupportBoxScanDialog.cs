using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using MaaFramework.Binding;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.ViewModels;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Read-only dialog to scan support cards from an emulator and sync them into the toolbox.</summary>
internal sealed class UmaSupportBoxScanDialog : Window
{
    private sealed record DeviceChoice(string Id, string Name, string Endpoint, string AdbPath, string Source, bool Busy)
    {
        public string Label => $"{(Busy ? "[运行中]" : "[空闲]")} {Endpoint} · {Name}";
        public override string ToString() => Label;
    }

    private readonly Action? onSynced;
    private readonly ComboBox devices = new() { Name = "SupportBoxScanDevices", HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly Button refreshDevices = new() { Name = "SupportBoxScanRefreshDevices", Content = "刷新设备" };
    private readonly TextBlock targetDetail = PacerPolishTheme.TextBlock("正在读取设备列表…", PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
    private readonly CheckBox ignoreBusyCheck = new()
    {
        Name = "SupportBoxScanIgnoreBusy",
        Content = "忽略面板占用提示（确认该模拟器当前未在跑任务）",
        IsVisible = false
    };
    private readonly TextBox limitBox = new() { Name = "SupportBoxScanLimit", Watermark = "留空扫全库 (1~500)", Width = 200 };
    private readonly Border statusPill = new()
    {
        CornerRadius = new CornerRadius(12),
        BorderThickness = new Thickness(1),
        Padding = new Thickness(10, 4),
        HorizontalAlignment = HorizontalAlignment.Left
    };
    private readonly TextBlock statusPillText = PacerPolishTheme.TextBlock("待扫描", PacerPolishTheme.HintSize, PacerPolishTheme.Text);
    private readonly TextBlock statsSummary = PacerPolishTheme.TextBlock("已扫描 0 · 匹配 0 · 未匹配 0 · 已同步 0", PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
    private readonly TextBlock statusMessage = PacerPolishTheme.TextBlock("准备就绪，请选择设备后开始只读扫描。", PacerPolishTheme.HintSize, PacerPolishTheme.Text);
    private readonly Button startButton = new() { Name = "SupportBoxScanStart", Content = "开始只读扫描" };
    private readonly Button refreshButton = new() { Name = "SupportBoxScanRefresh", Content = "刷新进度" };
    private readonly Button stopButton = new() { Name = "SupportBoxScanStop", Content = "停止扫描", IsEnabled = false };
    private readonly Button closeButton = new() { Name = "SupportBoxScanClose", Content = "关闭" };
    private readonly DispatcherTimer pollTimer = new() { Interval = TimeSpan.FromSeconds(1.5) };

    private bool busy;
    private bool loadingDevices;
    private bool polling;
    private bool scanRunning;
    private bool closed;
    private bool syncedNotifiedForRun = true;
    private string? scanId;

    internal UmaSupportBoxScanDialog(Action? onSynced = null)
    {
        this.onSynced = onSynced;
        Title = "从模拟器扫卡库";
        Width = 540;
        SizeToContent = SizeToContent.Height;
        CanResize = false;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;

        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this, BackgroundProperty, PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(this, Avalonia.Controls.Documents.TextElement.ForegroundProperty, PacerPolishTheme.Text);

        var bannerText = PacerPolishTheme.TextBlock(
            "只读扫描：请先将模拟器停在游戏主页或『强化编成 → 协助卡 → 等级强化』列表并关闭筛选。扫描结果将自动写入工具箱当前选中的卡盒账号（可在「我的支援卡库」切换大号/小号），绝不突破、不升级、不消耗资源。",
            PacerPolishTheme.HintSize,
            PacerPolishTheme.Text);
        var banner = new Border
        {
            Child = bannerText,
            Padding = new Thickness(12, 10),
            CornerRadius = new CornerRadius(10),
            BorderThickness = new Thickness(1)
        };
        PacerPolishTheme.Bind(banner, Border.BackgroundProperty, PacerPolishTheme.AccentSoft);
        PacerPolishTheme.Bind(banner, Border.BorderBrushProperty, PacerPolishTheme.Accent);

        PacerPolishTheme.Secondary(refreshDevices);
        refreshDevices.FontSize = PacerPolishTheme.HintSize;
        var deviceRow = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8 };
        deviceRow.Children.Add(devices);
        deviceRow.Children.Add(refreshDevices);
        Grid.SetColumn(refreshDevices, 1);

        var limitRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 10, VerticalAlignment = VerticalAlignment.Center };
        limitRow.Children.Add(PacerPolishTheme.TextBlock("扫描上限", PacerPolishTheme.HintSize, PacerPolishTheme.Sub));
        limitRow.Children.Add(limitBox);
        PacerPolishTheme.Bind(limitBox, TextBox.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(limitBox, TextBox.BorderBrushProperty, PacerPolishTheme.Line);
        PacerPolishTheme.Bind(limitBox, TextBox.ForegroundProperty, PacerPolishTheme.Text);
        ignoreBusyCheck.FontSize = PacerPolishTheme.HintSize;
        PacerPolishTheme.Bind(ignoreBusyCheck, Avalonia.Controls.Documents.TextElement.ForegroundProperty, PacerPolishTheme.Text);

        var configCard = PacerPolishTheme.Card(new StackPanel
        {
            Spacing = 8,
            Children =
            {
                PacerPolishTheme.TextBlock("目标模拟器设备", PacerPolishTheme.HintSize, PacerPolishTheme.Sub),
                deviceRow,
                targetDetail,
                ignoreBusyCheck,
                limitRow
            }
        }, 12);

        statusPillText.FontWeight = FontWeight.SemiBold;
        statusPill.Child = statusPillText;
        UpdatePillAppearance("idle", running: false);

        var statusCard = PacerPolishTheme.Card(new StackPanel
        {
            Spacing = 6,
            Children = { statusPill, statsSummary, statusMessage }
        }, 12);

        PacerPolishTheme.Primary(startButton);
        PacerPolishTheme.Secondary(refreshButton);
        PacerPolishTheme.Secondary(stopButton);
        PacerPolishTheme.Secondary(closeButton);

        var buttonRow = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            Spacing = 8,
            HorizontalAlignment = HorizontalAlignment.Right,
            Children = { startButton, refreshButton, stopButton, closeButton }
        };

        Content = new StackPanel
        {
            Margin = new Thickness(18),
            Spacing = 12,
            Children = { banner, configCard, statusCard, buttonRow }
        };

        devices.SelectionChanged += (_, _) => UpdateSelectedDevice();
        refreshDevices.Click += async (_, _) => await LoadDevicesAsync(discover: true);
        startButton.Click += async (_, _) => await StartScanAsync();
        refreshButton.Click += async (_, _) => await RefreshStatusAsync(fromTimer: false);
        stopButton.Click += async (_, _) => await StopScanAsync();
        closeButton.Click += (_, _) => Close();
        pollTimer.Tick += async (_, _) => await RefreshStatusAsync(fromTimer: true);

        Opened += async (_, _) =>
        {
            await LoadDevicesAsync(discover: true);
            await RefreshStatusAsync(fromTimer: false);
        };
        Closed += (_, _) =>
        {
            closed = true;
            pollTimer.Stop();
        };
    }

    private static string[] BusyEndpoints() => Instances.InstanceTabBarViewModel.Tabs
        .Where(tab => tab.TaskQueueViewModel?.Processor?.IsTaskRunActive == true)
        .Select(tab =>
        {
            try { return UmaParentLibraryPage.NormalizeEndpoint(tab.TaskQueueViewModel.Processor.Config.AdbDevice.AdbSerial); }
            catch { return ""; }
        })
        .Where(value => value.Length > 0)
        .Distinct(StringComparer.Ordinal)
        .ToArray();

    private void UpdateSelectedDevice()
    {
        if (devices.SelectedItem is not DeviceChoice selected)
        {
            ignoreBusyCheck.IsVisible = false;
            ignoreBusyCheck.IsChecked = false;
            targetDetail.Text = devices.ItemCount == 0
                ? "未找到可用模拟器，请先在面板配置或点“刷新设备”。"
                : "请选择要扫描的模拟器设备。";
            return;
        }
        ignoreBusyCheck.IsVisible = selected.Busy;
        if (!selected.Busy)
            ignoreBusyCheck.IsChecked = false;
        targetDetail.Text = $"ADB：{selected.AdbPath} · 来源：{selected.Source}";
    }

    private async Task LoadDevicesAsync(bool discover)
    {
        if (loadingDevices || closed) return;
        loadingDevices = true;
        UpdateButtons();
        var priorId = (devices.SelectedItem as DeviceChoice)?.Id;
        try
        {
            var found = new Dictionary<string, DeviceChoice>(StringComparer.Ordinal);
            var busySet = BusyEndpoints().ToHashSet(StringComparer.Ordinal);

            void Add(string? name, string? adb, string? serial, string source)
            {
                if (string.IsNullOrWhiteSpace(adb)) return;
                string endpoint;
                try { endpoint = UmaParentLibraryPage.NormalizeEndpoint(serial); }
                catch { return; }
                var id = endpoint + "|" + adb;
                var displayName = string.IsNullOrWhiteSpace(name) ? "本机模拟器" : name;
                found[id] = new DeviceChoice(id, displayName, endpoint, adb, source, busySet.Contains(endpoint));
            }

            foreach (var tab in Instances.InstanceTabBarViewModel.Tabs.ToArray())
            {
                var vm = tab.TaskQueueViewModel;
                if (vm == null) continue;
                var saved = vm.Processor.Config.AdbDevice;
                Add(saved.Name, saved.AdbPath, saved.AdbSerial, $"配置“{tab.Name}”保存的设备");
                foreach (var device in vm.Devices.OfType<AdbDeviceInfo>())
                    Add(device.Name, device.AdbPath, device.AdbSerial, "面板已发现的设备");
            }

            if (discover)
            {
                var actual = await Task.Run(() => MaaProcessor.Toolkit.AdbDevice.Find());
                foreach (var device in actual)
                    Add(device.Name, device.AdbPath, device.AdbSerial, "当前发现的设备");

                var adbPaths = found.Values.Select(x => (string?)x.AdbPath)
                    .Concat(Instances.InstanceTabBarViewModel.Tabs.ToArray()
                        .Select(tab => tab.TaskQueueViewModel?.Processor.Config.AdbDevice.AdbPath))
                    .Append((string?)MaaUmaPortableCatalogConfig.Config()["adb_path"])
                    .ToArray();
                var online = await Task.Run(() => UmaParentLibraryPage.DiscoverOnlineAdbEndpoints(adbPaths));
                foreach (var (endpoint, adbPath) in online)
                {
                    if (!found.ContainsKey(endpoint + "|" + adbPath))
                        Add("ADB 在线模拟器", adbPath, endpoint, "ADB 在线设备");
                }
            }

            if (closed) return;
            var choices = found.Values.ToArray();
            devices.ItemsSource = choices;
            devices.SelectedItem =
                choices.FirstOrDefault(x => x.Id == priorId)
                ?? choices.FirstOrDefault(x => !x.Busy)
                ?? choices.FirstOrDefault();
            UpdateSelectedDevice();
        }
        catch (Exception ex)
        {
            if (!closed)
                targetDetail.Text = $"读取设备失败：{ex.Message}";
        }
        finally
        {
            loadingDevices = false;
            UpdateButtons();
        }
    }

    private async Task StartScanAsync()
    {
        if (busy || scanRunning || closed) return;
        if (devices.SelectedItem is not DeviceChoice selected)
        {
            statusMessage.Text = "请先选择一个模拟器设备。";
            return;
        }
        if (BusyEndpoints().Contains(selected.Endpoint, StringComparer.Ordinal) && ignoreBusyCheck.IsChecked != true)
        {
            ignoreBusyCheck.IsVisible = true;
            statusMessage.Text = "检测到面板对该设备仍处于连接/预检或运行状态；若确认没有任务在跑，可勾选上方“忽略面板占用提示”后再点开始扫描。";
            return;
        }
        if (string.IsNullOrWhiteSpace(selected.AdbPath))
        {
            statusMessage.Text = "所选设备缺少 ADB 路径，请检查设备配置。";
            return;
        }

        var payload = new JObject
        {
            ["action"] = "support_box_scan_start",
            ["adb_path"] = selected.AdbPath,
            ["endpoint"] = selected.Endpoint,
            ["owner_pid"] = Environment.ProcessId
        };

        var rawLimit = limitBox.Text?.Trim();
        if (!string.IsNullOrEmpty(rawLimit))
        {
            if (!int.TryParse(rawLimit, out var limit) || limit is < 1 or > 500)
            {
                statusMessage.Text = "扫描上限请填写 1～500 之间的整数，或留空扫描全库。";
                return;
            }
            payload["limit"] = limit;
        }

        busy = true;
        syncedNotifiedForRun = false;
        UpdateButtons();
        try
        {
            var status = await CallApiAsync(payload);
            if (!closed) ApplyStatus(status);
        }
        catch (Exception ex)
        {
            if (!closed)
            {
                statusMessage.Text = $"启动扫描失败：{ex.Message}";
                UpdatePillAppearance("error", running: false);
            }
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    private async Task RefreshStatusAsync(bool fromTimer)
    {
        if (polling || closed) return;
        if (!fromTimer && busy) return;
        polling = true;
        UpdateButtons();
        try
        {
            var payload = new JObject { ["action"] = "support_box_scan_status" };
            if (!string.IsNullOrWhiteSpace(scanId))
                payload["scan_id"] = scanId;
            var status = await CallApiAsync(payload);
            if (!closed) ApplyStatus(status);
        }
        catch (Exception ex)
        {
            if (!closed && !fromTimer)
                statusMessage.Text = $"刷新进度失败：{ex.Message}";
        }
        finally
        {
            polling = false;
            UpdateButtons();
        }
    }

    private async Task StopScanAsync()
    {
        if (busy || !scanRunning || closed) return;
        busy = true;
        UpdateButtons();
        try
        {
            var payload = new JObject { ["action"] = "support_box_scan_stop" };
            if (!string.IsNullOrWhiteSpace(scanId))
                payload["scan_id"] = scanId;
            var status = await CallApiAsync(payload);
            if (!closed) ApplyStatus(status);
        }
        catch (Exception ex)
        {
            if (!closed)
                statusMessage.Text = $"停止扫描失败：{ex.Message}";
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    private void ApplyStatus(JObject status)
    {
        var wasRunning = scanRunning;
        scanRunning = (bool?)status["running"] == true;
        var nextScanId = (string?)status["scan_id"];
        if (!string.IsNullOrWhiteSpace(nextScanId))
            scanId = nextScanId;

        if (scanRunning)
            syncedNotifiedForRun = false;

        var state = (string?)status["state"] ?? (scanRunning ? "running" : "idle");
        var scanned = (int?)status["scanned"] ?? 0;
        var matched = (int?)status["matched"] ?? (int?)status["matched_count"] ?? 0;
        var unmatched = (int?)status["unmatched"] ?? (int?)status["unmatched_count"] ?? 0;
        var synced = (int?)status["synced"] ?? (int?)status["synced_count"] ?? 0;
        var message = (string?)status["message"];

        var stateLabel = state switch
        {
            "running" => "扫描中",
            "completed" => "已完成",
            "stopped" => "已停止",
            "error" => "扫描中断",
            "idle" => "待扫描",
            _ => string.IsNullOrWhiteSpace(state) ? "待扫描" : state
        };

        statusPillText.Text = $"{stateLabel} ({state})";
        UpdatePillAppearance(state, scanRunning);
        statsSummary.Text = $"已扫描 {scanned} · 匹配 {matched} · 未匹配 {unmatched} · 已同步 {synced}";
        if (!string.IsNullOrWhiteSpace(message))
            statusMessage.Text = message;

        if (scanRunning && !closed)
        {
            if (!pollTimer.IsEnabled) pollTimer.Start();
        }
        else
        {
            pollTimer.Stop();
        }

        UpdateButtons();

        if (!scanRunning && synced > 0 && !syncedNotifiedForRun && (wasRunning || state is "completed" or "stopped"))
        {
            syncedNotifiedForRun = true;
            onSynced?.Invoke();
        }
    }

    private void UpdatePillAppearance(string state, bool running)
    {
        var (bgKey, fgKey) = (running, state) switch
        {
            (true, _) => (PacerPolishTheme.AccentSoft, PacerPolishTheme.Accent),
            (_, "completed") => (PacerPolishTheme.OkSoft, PacerPolishTheme.Ok),
            (_, "stopped") => (PacerPolishTheme.WarnSoft, PacerPolishTheme.Warn),
            (_, "error") => (PacerPolishTheme.BadSoft, PacerPolishTheme.Bad),
            _ => (PacerPolishTheme.Panel2, PacerPolishTheme.Sub)
        };
        PacerPolishTheme.Bind(statusPill, Border.BackgroundProperty, bgKey);
        PacerPolishTheme.Bind(statusPill, Border.BorderBrushProperty, fgKey);
        PacerPolishTheme.Bind(statusPillText, TextBlock.ForegroundProperty, fgKey);
    }

    private void UpdateButtons()
    {
        var locked = busy || loadingDevices;
        devices.IsEnabled = !locked && !scanRunning;
        refreshDevices.IsEnabled = !locked && !scanRunning;
        limitBox.IsEnabled = !locked && !scanRunning;
        startButton.IsEnabled = !locked && !scanRunning;
        refreshButton.IsEnabled = !busy && !polling;
        stopButton.IsEnabled = !busy && scanRunning;
    }

    private static async Task<JObject> CallApiAsync(JObject payload)
    {
        var config = MaaUmaPortableCatalogConfig.Config();
        var python = (string?)config["python"];
        var repo = MaaUmaPortableCatalogConfig.ResolveBackendRepo(config, Path.Combine("desktop", "support_box_api.py"));
        if (string.IsNullOrWhiteSpace(python) || string.IsNullOrWhiteSpace(repo))
            throw new InvalidOperationException("未找到本地 Python 或后端目录配置。");

        var info = new ProcessStartInfo(python)
        {
            WorkingDirectory = repo,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var arg in new[] { "-B", "-X", "utf8", "-m", "desktop.support_box_api" })
            info.ArgumentList.Add(arg);
        var bundledToolsDir = Path.Combine(AppContext.BaseDirectory, "knowledge-tools");
        if (Directory.Exists(bundledToolsDir))
            info.Environment["MAAUMA_KNOWLEDGE_TOOLS_DIR"] = bundledToolsDir;

        using var process = Process.Start(info) ?? throw new IOException("支援卡扫描服务未能启动。");
        var outputTask = process.StandardOutput.ReadToEndAsync();
        var errorTask = process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteAsync(payload.ToString(Formatting.None));
        process.StandardInput.Close();
        await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(30));
        var stderr = await errorTask;

        var raw = await outputTask;
        if (string.IsNullOrWhiteSpace(raw))
        {
            var detail = stderr.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries).LastOrDefault();
            throw new InvalidOperationException(string.IsNullOrWhiteSpace(detail)
                ? "支援卡扫描服务未返回结果。"
                : $"支援卡扫描服务未返回结果（{detail}）。");
        }
        var response = JObject.Parse(raw);
        if ((bool?)response["ok"] != true)
            throw new InvalidOperationException((string?)response["message"] ?? "支援卡扫描操作未完成。");

        var first = (response["results"] as JArray)?.FirstOrDefault() as JObject ?? response;
        return first["scan_status"] as JObject ?? first;
    }
}
