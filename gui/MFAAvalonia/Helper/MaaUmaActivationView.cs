using System;
using System.Diagnostics;
using System.Collections.Concurrent;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Avalonia.Threading;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Shared suite updates and maintenance. No Pacer control or business dependency.</summary>
public sealed partial class MaaUmaActivationView : UserControl
{
    public const string UpdateNotice="请在“系统设置 → 更新与反馈”中检查更新。";
    public const string DefaultServiceUrl="https://maauma-community-updates.2234198378.workers.dev";
    public const string FeedbackUrl="https://api.maauma.top/feedback";
    public static Func<Task<bool>>? AdditionalIdleCheck { get; set; }
    private readonly string root;
    private readonly Func<JObject, Task<JObject>> request;
    private readonly Func<JObject,Action<JObject>,Task<JObject>>? progressRequest;
    private readonly MaaUmaUpdateProgressView downloadProgress=new();
    private readonly ConcurrentQueue<(Guid Invocation,JObject Event)> preparationEvents=new();
    private readonly Func<Task<bool>>? idleOverride;
    private readonly Action<ProcessStartInfo> launch;
    private readonly Action exit;
    private readonly Action<ProcessStartInfo> openFeedback;
    private readonly TextBox address = new() { Name="MaaUmaServiceUrl", Text=DefaultServiceUrl, Watermark="维护者预置的 HTTPS 服务地址" };
    private readonly ComboBox channel = new() { Name="MaaUmaChannel", ItemsSource=new[]{"稳定版","预览版"}, SelectedIndex=1 };
    private readonly ComboBox downloadSource = new() { Name="MaaUmaDownloadSource" };
    private readonly Expander mirrorOption = new() {
        Name="MaaUmaMirrorOption", Header="Mirror 酱下载加速（可选）", IsVisible=false,
        HorizontalAlignment=HorizontalAlignment.Stretch, HorizontalContentAlignment=HorizontalAlignment.Stretch
    };
    private readonly TextBox mirrorCdk = new() {
        Name="MaaUmaMirrorCdk", PasswordChar='●', IsUndoEnabled=false, MaxLength=256,
        Watermark="输入 Mirror 酱 CDK，留空使用免费更新"
    };
    private readonly CheckBox mirrorIncremental = new() {
        Name="MaaUmaMirrorIncremental", Content=new TextBlock {
            Text="优先用 Mirror 酱（支持增量，可能返回完整包并消耗下载次数）", TextWrapping=TextWrapping.Wrap
        },
        IsChecked=false, IsEnabled=false
    };
    private readonly CheckBox mirrorFull = new() {
        Name="MaaUmaMirrorFull", Content="仅本次优先用 Mirror 酱下载完整包（可能消耗下载次数）",
        IsChecked=false, IsEnabled=false
    };
    private readonly TextBlock mirrorNotice = new() {
        Name="MaaUmaMirrorNotice", FontSize=13, TextWrapping=TextWrapping.Wrap, IsVisible=false
    };
    private readonly bool communityUpdates;
    private readonly MirrorSubscription mirrorStore;
    private readonly Button saveMirror = new() {Name="MaaUmaMirrorSave", Content="保存到本机"};
    private readonly Button forgetMirror = new() {Name="MaaUmaMirrorForget", Content="清除已保存的 CDK"};
    private readonly CheckBox useSavedMirror = new() {Name="MaaUmaMirrorUseSaved",Content="使用已保存的 CDK"};
    private readonly TextBlock mirrorStorage = new() {Name="MaaUmaMirrorStorage",FontSize=13,TextWrapping=TextWrapping.Wrap};
    private bool mirrorAvailable;
    private readonly Button chooseMigration = new() { Name="MaaUmaChooseMigration", Content="从旧版导入本地设置…" };
    private readonly Button applyMigration = new() { Name="MaaUmaApplyMigration", Content="确认导入", IsVisible=false };
    private readonly TextBlock migrationStatus = new() { Name="MaaUmaMigrationPreview", TextWrapping=TextWrapping.Wrap, IsVisible=false };
    private string? migrationSource;
    private readonly Button networkCheck = new() { Name="MaaUmaCheckNetwork", Content="检查网络" };
    private readonly Button feedback = new() { Name="MaaUmaFeedback", Content="问题反馈" };
    private readonly Button configure = new() { Name="MaaUmaConfigureService", Content="保存设置" };
    private readonly Button refresh = new() { Name="MaaUmaRefreshUpdateStatus", Content="刷新状态" };
    private readonly Button prepare = new() { Name="MaaUmaPrepareUpdate", Content="检查并准备更新" };
    private readonly Button install = new() { Name="MaaUmaInstallUpdate", Content="安装并重开", IsEnabled=false };
    private readonly Button retryApply = new() { Name="MaaUmaRetryApplyUpdate", Content="重试应用已下载补丁", IsVisible=false, IsEnabled=false };
    private readonly Button repairRollback = new() { Name="MaaUmaRepairUpdateState", Content="修复更新状态", IsVisible=false, IsEnabled=false };
    private readonly Expander settings = new() { Name="MaaUmaUpdateSettings", Header="更新设置", IsExpanded=false, HorizontalAlignment=HorizontalAlignment.Stretch };
    private readonly TextBlock message = new() { Name="MaaUmaUpdateStatus", TextWrapping=TextWrapping.Wrap };
    private readonly TextBlock lastUpdateStatus = new() { Name="MaaUmaLastUpdateStatus", TextWrapping=TextWrapping.Wrap, FontSize=13, IsVisible=false };
    private readonly TextBlock cacheCleanupStatus = new() { Name="MaaUmaCacheCleanupStatus", TextWrapping=TextWrapping.Wrap, FontSize=13, IsVisible=false };
    private readonly TextBlock pacerCleanupStatus = new() { Name="MaaUmaPacerCleanupStatus", TextWrapping=TextWrapping.Wrap, FontSize=13, IsVisible=false };
    private readonly TextBlock startupMaintenanceStatus = new() { Name="MaaUmaStartupMaintenanceStatus", TextWrapping=TextWrapping.Wrap, FontSize=13, IsVisible=false };
    private readonly ComboBox storageRetention = new() { Name="MaaUmaStorageRetention", ItemsSource=new[]{"2 小时（默认）","30 分钟"}, SelectedIndex=0 };
    private readonly Button saveStorageRetention = new() { Name="MaaUmaSaveStorageRetention", Content="保存保留时限", IsEnabled=false };
    private readonly TextBlock storagePolicyStatus = new() { Name="MaaUmaStoragePolicyStatus", Text="正在读取旧育成记录保留设置…", TextWrapping=TextWrapping.Wrap, FontSize=13 };
    private bool storagePolicyAvailable,storagePolicyDirty,applyingStoragePolicy;
    private Task? startupMaintenanceTask;
    private readonly object startupMaintenanceGate=new();
    private bool hasStartupMaintenance;
    private CancellationToken startupMaintenanceStopped;
    private Action<string>? startupMaintenanceNotice;
    private Func<TimeSpan,CancellationToken,Task>? startupMaintenanceWait;
    private readonly ProgressBar progress = new() { Name="MaaUmaDownloadProgress", IsIndeterminate=true, IsVisible=false, Height=8 };
    private readonly DispatcherTimer timer = new() { Interval=TimeSpan.FromSeconds(2) };
    private bool busy, currentIdle;
    private string? ticket;
    private string? retryableTicket;
    private string? pendingRollbackTicket;
    private string? lastFailureNotifiedKey;
    private string savedChannel="preview",savedAddress=DefaultServiceUrl,savedDownloadSource="auto";

    public MaaUmaActivationView() : this(AppContext.BaseDirectory) { }
    public MaaUmaActivationView(string packageRoot, Func<JObject,Task<JObject>>? service=null,
        Func<Task<bool>>? runtimeIdle=null, Action<ProcessStartInfo>? launchHelper=null, Action? closeWindow=null,
        Action<ProcessStartInfo>? feedbackBrowser=null,Func<JObject,Action<JObject>,Task<JObject>>? progressService=null)
    {
        root=Path.GetFullPath(packageRoot);var client=new SuiteClient(root);
        request=service??client.Request;progressRequest=progressService??(service==null?client.RequestWithProgress:null);
        idleOverride=runtimeIdle;
        openFeedback=feedbackBrowser ?? (info=>{using var browser=Process.Start(info);});
        launch=launchHelper ?? (info=>{using var child=Process.Start(info) ?? throw new IOException("无法启动安装助手。");});
        exit=closeWindow ?? (()=>{if(TopLevel.GetTopLevel(this) is Window window)window.Close();});
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(address,TextBox.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(address,TextBox.BorderBrushProperty,PacerPolishTheme.Line);
        PacerPolishTheme.Bind(address,TextBox.ForegroundProperty,PacerPolishTheme.Text);
        foreach(var picker in new[]{channel,downloadSource,storageRetention})
        {
            PacerPolishTheme.Bind(picker,ComboBox.BackgroundProperty,PacerPolishTheme.Panel2);
            PacerPolishTheme.Bind(picker,ComboBox.BorderBrushProperty,PacerPolishTheme.Line);
            PacerPolishTheme.Bind(picker,ComboBox.ForegroundProperty,PacerPolishTheme.Text);
        }
        foreach(var block in new[]{startupMaintenanceStatus,cacheCleanupStatus,pacerCleanupStatus,storagePolicyStatus})
            PacerPolishTheme.Bind(block,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        PacerPolishTheme.Bind(message,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(lastUpdateStatus,TextBlock.ForegroundProperty,PacerPolishTheme.Warn);
        PacerPolishTheme.Bind(progress,ProgressBar.ForegroundProperty,PacerPolishTheme.Accent);
        PacerPolishTheme.Bind(progress,ProgressBar.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(settings,Expander.BackgroundProperty,PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(settings,Expander.BorderBrushProperty,PacerPolishTheme.Line);
        PacerPolishTheme.Bind(settings,Expander.ForegroundProperty,PacerPolishTheme.Text);
        var body=new StackPanel {Margin=new Thickness(24),Spacing=12,MaxWidth=920,HorizontalAlignment=HorizontalAlignment.Stretch};
        var title=PacerPolishTheme.TextBlock("更新与反馈",PacerPolishTheme.TitleSize);title.Name="MaaUmaUpdateTitle";title.FontWeight=FontWeight.SemiBold;body.Children.Add(title);
        body.Children.Add(PacerPolishTheme.TextBlock(StrategyPackCatalog.IsSessionLaunch
            ? "请在主程序中更新版本。" : "可以在任务运行时下载更新。任务结束后会自动解锁安装按钮。", PacerPolishTheme.HintSize,PacerPolishTheme.Sub));
        if (StrategyPackCatalog.IsSessionLaunch) prepare.IsVisible = install.IsVisible = settings.IsVisible = networkCheck.IsVisible = false;
        var actions=new WrapPanel {Orientation=Orientation.Horizontal};
        // MaaUma local update announcement v1
        var announcement = new Button { Name="MaaUmaShowUpdateAnnouncement", Content="更新公告" };
        announcement.Click += (_, _) => MaaUmaUpdateAnnouncement.ShowCurrent(TopLevel.GetTopLevel(this) as Window, root);
        foreach(var button in new[]{refresh,retryApply,repairRollback,feedback,announcement,networkCheck,configure,saveStorageRetention})PacerPolishTheme.Secondary(button);
        foreach(var button in new[]{prepare,install})PacerPolishTheme.Primary(button);
        foreach(var button in new[]{refresh,prepare,install,retryApply,repairRollback,feedback,announcement,networkCheck}){button.Margin=new Thickness(0,0,12,8);actions.Children.Add(button);}
        var updateBody=new StackPanel {Spacing=8,Children={actions, BuildInstallNotice()}};
        communityUpdates=!StrategyPackCatalog.IsSessionLaunch && IsCommunityPackage();
        downloadSource.ItemsSource=communityUpdates
            ? new[]{"自动（GitHub 优先，COS 备用）","腾讯云 COS（兼容）","原下载通道（兼容）"}
            : new[]{"自动（国内优先）","国内下载（腾讯云）","原下载通道"};
        downloadSource.SelectedIndex=0;
        // Injected test transports have an isolated user directory and cannot access the desktop CDK.
        mirrorStore=new MirrorSubscription(!communityUpdates ? null :
            service==null && progressService==null ? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)
            : Path.Combine(root,"mock-user"));
        if (communityUpdates)
        {
            actions.Children.Add(inspectAttempt);
            updateBody.Children.Add(BuildAttemptDetails());
            PacerPolishTheme.Bind(mirrorCdk,TextBox.BackgroundProperty,PacerPolishTheme.Panel2);
            PacerPolishTheme.Bind(mirrorCdk,TextBox.BorderBrushProperty,PacerPolishTheme.Line);
            PacerPolishTheme.Bind(mirrorCdk,TextBox.ForegroundProperty,PacerPolishTheme.Text);
            PacerPolishTheme.Bind(mirrorNotice,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
            PacerPolishTheme.Bind(mirrorStorage,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
            PacerPolishTheme.Secondary(saveMirror);
            PacerPolishTheme.Secondary(forgetMirror);
            mirrorOption.Content=new StackPanel { Spacing=6, Children={
                PacerPolishTheme.TextBlock("默认优先使用免费补丁。输入 CDK 或勾选已保存的 CDK 后，若需完整包会尝试用 Mirror 酱，可能消耗下载次数。",PacerPolishTheme.HintSize,PacerPolishTheme.Sub),
                mirrorCdk,
                new WrapPanel{Children={saveMirror,forgetMirror}},
                mirrorStorage,
                useSavedMirror,
                PacerPolishTheme.TextBlock("以下两项仅本次有效，最多选一项。都不选时仍优先使用免费补丁。",PacerPolishTheme.HintSize,PacerPolishTheme.Sub),
                mirrorIncremental,
                mirrorFull,
                PacerPolishTheme.TextBlock("临时输入仅用于本次更新。保存后下次自动勾选，可取消。Mirror 酱不可用时自动切回免费渠道。",PacerPolishTheme.HintSize,PacerPolishTheme.Sub)
            }};
            mirrorIncremental.IsCheckedChanged+=(_,_)=>{if(mirrorIncremental.IsChecked==true)mirrorFull.IsChecked=false;};
            mirrorFull.IsCheckedChanged+=(_,_)=>{if(mirrorFull.IsChecked==true)mirrorIncremental.IsChecked=false;};
            mirrorCdk.TextChanged+=(_,_)=>RefreshMirrorControls();
            useSavedMirror.IsCheckedChanged+=(_,_)=>RefreshMirrorStorage();
            saveMirror.Click+=(_,_)=>SaveMirrorCode();
            forgetMirror.Click+=(_,_)=>ForgetMirrorCode();
            useSavedMirror.IsChecked=mirrorStore.Exists;
            RefreshMirrorStorage();
            mirrorOption.PropertyChanged+=(_,change)=>{
                if(change.Property==Expander.IsExpandedProperty && !mirrorOption.IsExpanded){
                    ClearMirrorInput();
                }
            };
            updateBody.Children.Add(mirrorOption);
            updateBody.Children.Add(mirrorNotice);
        }
        foreach (var control in new Control[]{progress,downloadProgress,message,lastUpdateStatus,startupMaintenanceStatus,cacheCleanupStatus,pacerCleanupStatus})
            updateBody.Children.Add(control);
        body.Children.Add(PacerPolishTheme.Card(updateBody));
        if (!StrategyPackCatalog.IsSessionLaunch)
        {
            PacerPolishTheme.Secondary(chooseMigration);
            PacerPolishTheme.Primary(applyMigration);
            PacerPolishTheme.Bind(migrationStatus,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
            body.Children.Add(PacerPolishTheme.Card(new StackPanel {Spacing=8,Children={
                PacerPolishTheme.TextBlock("本地设置迁移",PacerPolishTheme.SectionSize),
                PacerPolishTheme.TextBlock("只导入基础配置，跳过已有文件，补给额度归零。原版保留，凭据、附加程序和运行记录不随之迁移。",PacerPolishTheme.HintSize,PacerPolishTheme.Sub),
                new WrapPanel { Children={chooseMigration,applyMigration} },migrationStatus
            }}));
            chooseMigration.Margin=new Thickness(0,0,8,0);
            chooseMigration.Click+=async(_,_)=>await ChooseMigrationFolder();
            applyMigration.Click+=async(_,_)=>await MigrateLocalSettings(preview:false);
        }
        var retentionHeading=PacerPolishTheme.TextBlock("旧育成记录保留",PacerPolishTheme.SectionSize);retentionHeading.FontWeight=FontWeight.SemiBold;
        storageRetention.Margin=new Thickness(0,0,8,4);
        body.Children.Add(PacerPolishTheme.Card(new StackPanel {Spacing=8,Children={
            retentionHeading,new WrapPanel {Children={storageRetention,saveStorageRetention}},storagePolicyStatus,
            PacerPolishTheme.TextBlock("到期回收已结束局的截图、JSON 和临时日志；当前局、明确待续局、账号配置、技能清单和导出复盘保留。",PacerPolishTheme.HintSize,PacerPolishTheme.Sub)}}));
        var serviceFields=new StackPanel {Spacing=10,Children={
            PacerPolishTheme.TextBlock("服务地址"),address,PacerPolishTheme.TextBlock("更新频道"),channel,
            PacerPolishTheme.TextBlock("下载渠道"),downloadSource,
            PacerPolishTheme.TextBlock(communityUpdates
                ?"更改后请先保存，再检查更新。选择“自动”可使用 Mirror 酱。"
                :"更改下载渠道后请先保存，再检查更新。",PacerPolishTheme.HintSize,PacerPolishTheme.Sub),configure}};
        serviceFields.Bind(IsVisibleProperty,settings.GetObservable(Expander.IsExpandedProperty));
        settings.Content=serviceFields;
        body.Children.Add(settings);
        Content=new ScrollViewer {Content=body};
        configure.Click+=async(_,_)=>await Configure();
        refresh.Click+=async(_,_)=>await RefreshInfo();prepare.Click+=async(_,_)=>await PrepareUpdate();
        networkCheck.Click+=async(_,_)=>await CheckConnectivity();
        saveStorageRetention.Click+=async(_,_)=>await SaveStoragePolicy();
        storageRetention.SelectionChanged+=(_,_)=>{if(!applyingStoragePolicy)storagePolicyDirty=true;};
        install.Click+=async(_,_)=>await Install();
        retryApply.Click+=async(_,_)=>await InstallTicket(retryableTicket);
        repairRollback.Click+=async(_,_)=>await RepairRollback();
        channel.SelectionChanged+=(_,_)=>Buttons();
        downloadSource.SelectionChanged+=(_,_)=>Buttons();
        feedback.Click+=(_,_)=>{
            try {openFeedback(new ProcessStartInfo(FeedbackUrl){UseShellExecute=true});}
            catch {message.Text="无法打开浏览器，请稍后重试。";}
        };
        // An info response can post TextChanged after restoring a verified ticket.
        // SettingsSaved already prevents installing with uncommitted edits.
        address.TextChanged+=(_,_)=>Buttons();
        Loaded += async (_, _) =>
        {
            timer.Start();
            try
            {
                downloadProgress.RefreshClock();
            }
            catch (Exception)
            {
                // The timer will repaint the elapsed time after loading.
            }

            await RefreshInfo();
        };
        Unloaded += (_, _) => {timer.Stop();ClearMirrorSelection();};
        timer.Tick += async (_, _) =>
        {
            try
            {
                DrainPreparationProgress();
                downloadProgress.RefreshClock();
            }
            catch (Exception)
            {
                // Idle polling must continue if a progress repaint fails.
            }

            if (!busy)
                await UpdateIdle();
        };
    }

    private async Task ChooseMigrationFolder()
    {
        if (busy || StrategyPackCatalog.IsSessionLaunch || TopLevel.GetTopLevel(this) is not { } owner) return;
        try
        {
            var folders = await owner.StorageProvider.OpenFolderPickerAsync(new FolderPickerOpenOptions
                { Title = "选择旧版 MaaUma 安装根目录", AllowMultiple = false });
            if (folders.FirstOrDefault()?.TryGetLocalPath() is string source)
                await MigrateLocalSettings(preview:true, source);
        }
        catch
        {
            migrationStatus.Text = "未能打开旧版目录，请重新选择。";
            migrationStatus.IsVisible = true;
        }
    }

    internal async Task MigrateLocalSettings(bool preview, string? folder = null)
    {
        var source = preview ? folder : migrationSource;
        if (busy || StrategyPackCatalog.IsSessionLaunch || string.IsNullOrWhiteSpace(source)) return;
        migrationSource = null;
        applyMigration.IsVisible = false;
        migrationStatus.IsVisible = true;
        migrationStatus.Text = preview ? "正在读取可迁移设置…" : "正在导入设置…";
        Busy(true);
        try
        {
            if (!preview && !await CheckIdleAsync())
            {
                migrationStatus.Text = "任务仍在运行或状态未确认。请停止任务后重新预览。";
                return;
            }
            var result = await request(new JObject {
                ["action"]="migrate_local_settings", ["source"]=source, ["dry_run"]=preview
            });
            if ((bool?)result["ok"] != true)
            {
                migrationStatus.Text = (string?)result["code"] switch {
                    "migration_source_overlaps" => "请另选旧版目录，不能与当前目录重叠。",
                    "device_busy" => "请先停止任务再导入。",
                    "invalid_migration_source" => "请选择包含旧版程序的安装根目录。",
                    _ => "无法确认迁移结果，请检查目录后重新预览。"
                };
                return;
            }
            var files = (result["files"] as JArray)?.Values<string>().ToArray() ?? Array.Empty<string>();
            var lines = new System.Collections.Generic.List<string> { $"来源目录  {source}" };
            if (preview)
            {
                lines.Add(files.Length == 0 ? "未找到需要导入的设置。" : $"可导入 {files.Length} 项。确认前请先停止任务。");
                if (files.Length > 0)
                {
                    migrationSource = source;
                    applyMigration.IsVisible = true;
                }
            }
            else
            {
                lines.Add($"已导入 {(int?)result["imported"] ?? files.Length} 项。" +
                          ((bool?)result["restart_required"] == true ? "请重启面板以加载新设置。" : ""));
            }
            foreach (var file in files) lines.Add("• " + file);
            if (result["skipped"] is JArray skipped)
                foreach (var row in skipped.OfType<JObject>()) lines.Add($"跳过 {row["file"]}（{row["reason"]}）");
            migrationStatus.Text = string.Join(Environment.NewLine, lines);
        }
        catch { migrationStatus.Text = "未能确认导入结果，请重新预览。"; }
        finally { Busy(false); await UpdateIdle(); }
    }

    private readonly Border installNotice = new() {
        Name="MaaUmaInstallNotice", IsVisible=false, CornerRadius=new CornerRadius(8), Padding=new Thickness(12,9)
    };
    private readonly TextBlock installState = PacerPolishTheme.TextBlock("",14);
    private readonly TextBlock installReason = PacerPolishTheme.TextBlock("",14,PacerPolishTheme.Sub);
    private readonly Button recheck = new() { Name="MaaUmaRecheckIdle", Content="重新检测" };
    private string? preparedVersion;
    private bool preparedMissing;

    private Control BuildInstallNotice()
    {
        installState.Name="MaaUmaInstallState";
        installState.FontWeight=FontWeight.SemiBold;
        installReason.Name="MaaUmaInstallReason";
        PacerPolishTheme.Bind(installNotice,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Secondary(recheck);
        recheck.Click+=async (_,_)=>await UpdateIdle();
        var row=new Grid { ColumnDefinitions=new("*,Auto"), ColumnSpacing=12 };
        row.Children.Add(new StackPanel { Spacing=3, VerticalAlignment=VerticalAlignment.Center,
            Children={installState,installReason} });
        Grid.SetColumn(recheck,1);
        row.Children.Add(recheck);
        installNotice.Child=row;
        return installNotice;
    }

    private void ShowInstallState(bool repair, bool retry)
    {
        var ready=ticket!=null;
        installNotice.IsVisible=!StrategyPackCatalog.IsSessionLaunch && !downloadProgress.IsActive
            && (ready || repair || retry || preparedMissing || !SettingsSaved);
        if(!installNotice.IsVisible)return;
        var blocked=!currentIdle && (repair || retry || ready);
        var version=string.IsNullOrWhiteSpace(preparedVersion)?"更新":$"v{preparedVersion}";
        installState.Text=repair?"上次安装未完成":retry?"上次更新已回滚":ready?$"{version} 已准备好":
            preparedMissing?"已下载的更新暂不可用":"更新设置尚未保存";
        installReason.Text=!SettingsSaved?"请先保存更新设置，或还原刚才的改动。":
            blocked?idleBlock??CheckingIdle:
            repair?"请先点击「修复更新状态」，恢复后再更新。":
            retry?"点击「重试应用已下载补丁」即可继续。":
            ready?"任务已空闲，点击「安装并重开」即可更新。":
            "请点击「检查并准备更新」重新获取更新文件。";
        recheck.IsVisible=blocked && SettingsSaved;
        recheck.IsEnabled=!busy && !checkingIdle;
        ToolTip.SetTip(install,installReason.Text);
    }

    private string SelectedChannel=>channel.SelectedIndex==1 ? "preview" : "stable";
    private string SelectedDownloadSource=>downloadSource.SelectedIndex switch {1=>"cos",2=>"origin",_=>"auto"};
    private bool SettingsSaved=>SelectedChannel==savedChannel && SelectedDownloadSource==savedDownloadSource && (address.Text??"").Trim()==savedAddress;
    private void RefreshMirrorControls()
    {
        var typed=!string.IsNullOrWhiteSpace(mirrorCdk.Text);
        saveMirror.IsEnabled=typed && mirrorStore.Supported;
        useSavedMirror.IsEnabled=!typed;
        mirrorIncremental.IsEnabled=mirrorFull.IsEnabled=typed || (useSavedMirror.IsChecked==true && useSavedMirror.IsVisible);
        if(!mirrorFull.IsEnabled)mirrorIncremental.IsChecked=mirrorFull.IsChecked=false;
    }

    private void RefreshMirrorStorage(string? notice=null)
    {
        var saved=mirrorStore.Exists;
        mirrorOption.Header=saved && useSavedMirror.IsChecked==true
            ?"Mirror 酱 · 已勾选本机 CDK（免费补丁优先）":"Mirror 酱下载加速（可选）";
        forgetMirror.IsVisible=useSavedMirror.IsVisible=saved;
        saveMirror.Content=saved?"替换本机 CDK":"保存到本机";
        mirrorCdk.Watermark=saved?"输入其他 CDK 可临时使用，也可点替换":"输入 Mirror 酱 CDK，留空使用免费更新";
        mirrorStorage.Text=notice??(!mirrorStore.Supported?"当前环境仅支持本次使用。":
            saved?"已为当前 Windows 用户加密保存。清除后可继续免费更新。":"保存后仅供当前 Windows 用户使用。");
        RefreshMirrorControls();
    }

    private void SaveMirrorCode()
    {
        if(busy || !mirrorOption.IsVisible || !mirrorOption.IsExpanded)return;
        var value=mirrorCdk.Text?.Trim()??"";
        if(!MirrorSubscription.Valid(value)){
            mirrorStorage.Text="请检查 CDK，去掉空格和换行后重试。";
            return;
        }
        if(!mirrorStore.Save(value)){
            mirrorStorage.Text="保存失败，仍可临时输入 CDK。";
            return;
        }
        mirrorCdk.Clear();
        useSavedMirror.IsChecked=true;
        RefreshMirrorStorage();
    }

    private void ForgetMirrorCode()
    {
        if(busy || !mirrorOption.IsVisible || !mirrorOption.IsExpanded)return;
        if(!mirrorStore.Forget()){
            mirrorStorage.Text="未能清除已保存的 CDK，请重试。";
            return;
        }
        useSavedMirror.IsChecked=false;
        ClearMirrorInput();
        RefreshMirrorStorage("已清除本机 CDK，将使用免费更新。");
    }

    private void ClearMirrorInput()
    {
        mirrorIncremental.IsChecked=mirrorFull.IsChecked=false;
        mirrorCdk.Clear();
    }

    private void ClearMirrorSelection()
    {
        if(mirrorOption.IsExpanded)mirrorOption.IsExpanded=false;
        else ClearMirrorInput();
        mirrorNotice.IsVisible=false;
        mirrorNotice.Text=null;
    }

    private void ApplyInfo(JObject result)
    {
        mirrorAvailable=communityUpdates && !StrategyPackCatalog.IsSessionLaunch
            && result["ok"] is JValue {Value:true} && result["mirrorchyan_available"] is JValue {Value:true};
        Apply(result);
    }

    private void Buttons()
    {
        UpdateAttemptButtons();
        chooseMigration.IsEnabled = !busy;
        applyMigration.IsEnabled = !busy && currentIdle && migrationSource != null;
        configure.IsEnabled=refresh.IsEnabled=!busy;networkCheck.IsEnabled=!busy&&SettingsSaved;
        prepare.IsEnabled=!StrategyPackCatalog.IsSessionLaunch && !busy && SettingsSaved;
        mirrorOption.IsVisible=mirrorAvailable && !StrategyPackCatalog.IsSessionLaunch && SettingsSaved && SelectedDownloadSource=="auto";
        mirrorOption.IsEnabled=!busy;
        if(!mirrorOption.IsVisible && (mirrorOption.IsExpanded || mirrorNotice.IsVisible))ClearMirrorSelection();
        address.IsEnabled=channel.IsEnabled=downloadSource.IsEnabled=!busy;
        saveStorageRetention.IsEnabled=storageRetention.IsEnabled=!busy&&storagePolicyAvailable;
        var canInstall=!StrategyPackCatalog.IsSessionLaunch && !busy && currentIdle && SettingsSaved;
        var repair=!string.IsNullOrWhiteSpace(pendingRollbackTicket);
        var retry=!repair && ticket==null && !string.IsNullOrWhiteSpace(retryableTicket);
        install.IsEnabled=canInstall && !repair && ticket!=null;
        retryApply.IsVisible=!StrategyPackCatalog.IsSessionLaunch && retry;
        retryApply.IsEnabled=canInstall && retry;
        repairRollback.IsVisible=!StrategyPackCatalog.IsSessionLaunch && repair;
        repairRollback.IsEnabled=canInstall && repair;
        ShowInstallState(repair,retry);
        progress.IsVisible=busy&&!downloadProgress.IsActive;
        prepare.Content=downloadProgress.HasFailed?"重新尝试下载":"检查并准备更新";
    }
    private void Busy(bool value)
    {
        if(value)
        {
            ++idleRevision;
            mirrorNotice.IsVisible=false;
            mirrorNotice.Text=null;
        }
        busy=value;
        Buttons();
    }

    internal static string? FormatLastUpdateFailure(JObject? lastResult)
    {
        if(lastResult==null || (bool?)lastResult["ok"]!=false)return null;
        var code=(string?)lastResult["code"] ?? "update_failed";
        var status=(string?)lastResult["status"];
        var failedPath=(string?)lastResult["failed_path"] ?? lastResult.Obj("error").Str("failed_path");
        var errType=lastResult.Obj("error").Str("type");
        var errMsg=lastResult.Obj("error").Str("message");
        var logPath=(string?)lastResult["log_path"];
        var lead=code=="rollback_required" || status=="rollback_failed"
            ? $"上次更新未完成，需要修复状态（状态：{code}）"
            : $"上次更新未能完成并已回滚（状态：{code}）";
        var parts=new System.Collections.Generic.List<string> { lead };
        if(!string.IsNullOrWhiteSpace(failedPath))parts.Add($"受阻文件：{failedPath}");
        if(!string.IsNullOrWhiteSpace(errType) || !string.IsNullOrWhiteSpace(errMsg))
            parts.Add($"原因：{errType}{(string.IsNullOrWhiteSpace(errType) || string.IsNullOrWhiteSpace(errMsg) ? "" : ": ")}{errMsg}");
        if(!string.IsNullOrWhiteSpace(logPath))parts.Add($"详情日志：{logPath}");
        return string.Join("；",parts);
    }
    private void SetPrepared(string? path,string? version)
    {
        ticket=string.IsNullOrWhiteSpace(path)?null:path;
        preparedVersion=ticket!=null && MaaUmaWindowTitle.IsReleaseVersion(version)?version:null;
    }

    private void Apply(JObject result,bool displayMessage=true)
    {
        savedChannel=(string?)result["channel"] ?? savedChannel;
        channel.SelectedIndex=savedChannel=="preview" ? 1 : 0;
        if((string?)result["base_url"] is string url){address.Text=url;savedAddress=url;}
        if((string?)result["download_source"] is string source && source is "auto" or "cos" or "origin") {
            savedDownloadSource=source;downloadSource.SelectedIndex=source switch {"cos"=>1,"origin"=>2,_=>0};
        }
        if(result.Property("retryable_ticket")!=null)
            retryableTicket=result.Str("retryable_ticket");
        if(result.Property("pending_rollback_ticket")!=null)
            pendingRollbackTicket=result.Str("pending_rollback_ticket");
        if(!StrategyPackCatalog.IsSessionLaunch && result.Bool("ok")==true)
        {
            switch(result.Str("status"))
            {
                case "prepared":
                    SetPrepared(result.Str("ticket"),result.Str("version"));
                    preparedMissing=ticket==null;
                    break;
                case "service_info" when result.Property("prepared_ticket")!=null:
                    var hadTicket=ticket!=null;
                    SetPrepared(result.Str("prepared_ticket"),result.Str("prepared_version"));
                    preparedMissing=ticket==null && (hadTicket || preparedMissing);
                    if(ticket==null && hadTicket)downloadProgress.Clear();
                    break;
                case "current":
                case "no_update":
                case "configured":
                    SetPrepared(null,null);
                    preparedMissing=false;
                    break;
            }
        }
        if(result.Property("last_update_result")!=null)
        {
            var lastObj=result["last_update_result"] as JObject;
            var failureText=FormatLastUpdateFailure(lastObj);
            if(!string.IsNullOrEmpty(failureText))
            {
                lastUpdateStatus.Text=failureText;lastUpdateStatus.IsVisible=true;
                var notifyKey=$"{(string?)lastObj?["timestamp_utc"]}|{(string?)lastObj?["code"]}|{(string?)lastObj?["failed_path"]}";
                if(displayMessage && lastFailureNotifiedKey!=notifyKey)
                {
                    lastFailureNotifiedKey=notifyKey;
                    try{ToastHelper.Warn("上次更新失败并已回滚",failureText);}
                    catch (Exception)
                    {
                        // The rollback status is already visible in the panel.
                    }
                }
            }
            else if(lastObj!=null && (bool?)lastObj["ok"]==true)
            {
                lastUpdateStatus.Text="";lastUpdateStatus.IsVisible=false;lastFailureNotifiedKey=null;
                retryableTicket=null;pendingRollbackTicket=null;
            }
        }
        if(displayMessage)message.Text=(bool?)result["ok"]==false
            ? MaaUmaUpdateConnectivity.FailureText(result) is { Length:>0 } failure?failure:"操作未完成，请检查更新设置后重试。当前安装未修改。"
            : (string?)result["status"] switch {
                "prepared"=>"",
                "current" or "no_update"=>"当前已是可用的最新版本。",
                "configured"=>"更新设置已保存。",
                "service_info"=>ticket!=null || preparedMissing?"":"版本信息已刷新。",
                _=>"状态已更新。"
            };
        ApplyMaintenanceResult(result,(string?)result["status"]=="service_info");
        Buttons();
    }
}
