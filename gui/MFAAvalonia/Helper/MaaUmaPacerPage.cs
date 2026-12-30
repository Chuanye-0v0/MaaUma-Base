using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Threading;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>The existing portable center, hosted inside the multi-account MFA shell.</summary>
public sealed class MaaUmaPacerPage : UserControl
{
    public const string UpdateNotice = MaaUmaActivationView.UpdateNotice;
    public string PacerRoot { get; }
    public string CatalogRoot { get; }
    public UmaPacerView RuntimeView { get; }
    private readonly MaaUmaSharedConnectionBridge bridge;
    private readonly TextBlock status = new() { Text = "连接检查不会登录或启动育成。", TextWrapping = Avalonia.Media.TextWrapping.Wrap };

    public MaaUmaPacerPage() : this(Path.Combine(AppContext.BaseDirectory, "pacer")) { }

    // Optional delegates are for the offline page check; production uses the package's portable host.
    public MaaUmaPacerPage(string pacerRoot, IUmaPacerBridge? bridge = null,
        Func<JObject, Task<JObject>>? serviceRequest = null, Func<bool>? dailyRunning = null,
        Func<MaaUmaSharedConnection>? readConnection = null)
    {
        PacerRoot = Path.GetFullPath(pacerRoot);
        // The embedded component shares the ordinary shell's interface/portraits/catalogs.
        CatalogRoot = Path.GetDirectoryName(PacerRoot) ?? throw new InvalidOperationException("基础面板目录未找到。");
        var profile = CutPackageProfile.Read(PacerRoot);
        this.bridge = new MaaUmaSharedConnectionBridge(PacerRoot,
            bridge ?? new UmaPacerBridge(PacerRoot, allowCareer: true), readConnection);
        var connection = new TextBlock { Name = "MaaUmaPacerSharedConnection", TextWrapping = Avalonia.Media.TextWrapping.Wrap };
        var adb = new TextBlock { Name = "MaaUmaPacerSharedAdbPath", TextWrapping = Avalonia.Media.TextWrapping.Wrap };
        var probe = new Button { Name = "MaaUmaPacerConnectionSettings", Content = "前往系统设置 · 模拟器连接",
            VerticalAlignment=VerticalAlignment.Center };
        var details = new StackPanel { Spacing=2, VerticalAlignment=VerticalAlignment.Center,
            Children={connection, adb} };
        var fields = new Grid { ColumnDefinitions=new("*,Auto"), ColumnSpacing=12,
            Margin=new Thickness(2,2,2,6) };
        fields.Children.Add(details);
        Grid.SetColumn(probe,1);
        fields.Children.Add(probe);
        UmaPacerContext Context()
        {
            var current = this.bridge.ReadContext(endpoint => dailyRunning?.Invoke() ?? DailyRunningOn(endpoint));
            var selected = this.bridge.SelectedConnection;
            connection.Text = selected == null ? "选择一次模拟器，日活和育成将共用该连接。" : "当前模拟器：" + selected.Endpoint;
            adb.IsVisible = selected != null;
            adb.Text = selected == null ? "" : "ADB：" + selected.AdbPath;
            if (!this.bridge.IsIdle && (this.bridge.BoundConnection is not { } bound || !bound.SameTarget(selected)))
                connection.Text += "；当前任务仍使用：" + (string.IsNullOrEmpty(current.Endpoint) ? "原后台连接" : current.Endpoint);
            return current;
        }
        var catalogBackend = Path.Combine(CatalogRoot, "backend");
        var trainees = UmaTraineePicker.Load(CatalogRoot, catalogBackend);
        RuntimeView = new UmaPacerView(this.bridge, Context, trainees,
            pageTitle: "运行总览", supportChoices: UmaSupportPicker.Load(CatalogRoot, catalogBackend),
            endpointAllowed: PortableConnection.AllowedEndpoint, standaloneCutProfiles: true, pacerCenter: true);
        probe.Click += (_, _) => MaaUmaSettingsNavigation.Open(this);
        var preferences = new EventPreferenceEditor(PacerRoot, this.bridge, value => status.Text = value, collapseAfterSave: false);
        ICutServiceClient service = serviceRequest is null ? new CutServiceClient(PacerRoot) : new LocalService(serviceRequest);
        var updates = new CutUpdateView();
        var reviews = new ReviewExportView(this.bridge, trainees, service, PacerRoot, profile.ContinuationAssessment,
            profile.DecisionPreferences ? () => RuntimeView.CurrentDecisionPreferences : null);
        var exchange = StrategyPackCatalog.IsSessionLaunch ? null : new ScoringExchangeView(() => RuntimeView.CurrentScoringProfile,
            (value, label) => TopLevel.GetTopLevel(this) is Window owner
                ? RuntimeView.PreviewSharedWeights(owner, value, label) : Task.FromResult(false),
            () => RuntimeView.CanApplySharedWeights, () => RuntimeView.CurrentPresetLabel);
        if (exchange!=null) reviews.BindWeightFiles(exchange.ImportedProfiles);
        var messages = new StackPanel { Spacing = 6, Children = {
            status, new TextBlock { Name = "MaaUmaPacerUpdateNotice", Text = UpdateNotice, TextWrapping = Avalonia.Media.TextWrapping.Wrap } } };
        // Portable hosts are already registered globally. Only an injected
        // non-portable service needs a separate idle check.
        if (bridge != null && bridge is not UmaPacerBridge)
            MaaUmaActivationView.AdditionalIdleCheck = this.bridge.CheckRuntimeIdle;
        Context();
        Content = new PacerCenterLayout(fields, messages, RuntimeView, preferences, reviews, updates, exchange, parentLibrary: null, showConnectionBar: false);
    }

    private static bool DailyRunningOn(string endpoint)
    {
        foreach (var tab in Instances.InstanceTabBarViewModel.Tabs)
        {
            var queue = tab.TaskQueueViewModel;
            if (queue == null || queue.CurrentController != MaaControllerTypes.Adb
                || (!queue.IsRunning && !queue.Processor.IsTaskRunActive)) continue;
            try {
                if (UmaPublicRuntime.NormalizeAddress(queue.Processor.Config.AdbDevice.AdbSerial) == endpoint) return true;
            }
            catch (InvalidOperationException)
            {
                // An unrecognized ADB address cannot identify this endpoint.
            }
        }
        return false;
    }

    private sealed class LocalService(Func<JObject, Task<JObject>> request) : ICutServiceClient
    {
        public Task<JObject> Request(JObject value) => request(value);
        public Task<JObject> Update(string action, Action<JObject>? progress = null, CancellationToken cancellationToken = default)
            => Task.FromException<JObject>(new InvalidOperationException(UpdateNotice));
    }
}
