using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    // Presentation only: the state, enabled flags and commands are still owned by
    // Render(), Submit(), and the existing workflow/record selectors.
    public event Action? ConnectionSettingsRequested;
    internal event Action<bool>? ConnectionHelpChanged;
    internal bool ConnectionHelpNeeded => overviewGoConnection.IsVisible || !endpointAllowed(context().Endpoint);

    private void SetConnectionHelp(bool needed)
    {
        overviewGoConnection.IsVisible=needed;
        ConnectionHelpChanged?.Invoke(needed);
    }

    private Control? overviewMetricsCard, overviewRecordsCard;
    private StackPanel? overviewPreflightDisclosure;
    private ScrollViewer? overviewPreflightContent;
    private Grid? overviewWarningRow;
    private readonly Dictionary<Button,(bool Primary,bool Enabled,IDisposable[] Bindings)> overviewActionStyles = new();
    private readonly TextBlock overviewWarning = PacerPolishTheme.TextBlock("等待连接状态", 13, PacerPolishTheme.Warn);
    private readonly Button overviewGoConnection = new() {
        Name="PacerOverviewGoConnection",Content="去连接",FontSize=13,Padding=new Thickness(0),
        Background=Brushes.Transparent,BorderBrush=Brushes.Transparent,BorderThickness=new Thickness(0),
        HorizontalAlignment=HorizontalAlignment.Left,VerticalAlignment=VerticalAlignment.Center,IsVisible=false };
    private readonly Border overviewDeviceDot = new(), overviewAccountDot = new(), overviewOwnerDot = new();
    private readonly Dictionary<Border,string> overviewDotTones = new();
    private readonly TextBlock overviewTurnValue = PacerPolishTheme.TextBlock("0 / 72", 13, PacerPolishTheme.Sub);
    private OverviewProgressStrip? overviewTurnStrip;
    private readonly Dictionary<string, (OverviewProgressStrip Strip, TextBlock Value)> overviewStatBars = new();

    private static void OverviewTextStyle(TextBlock text, double size, string color = PacerPolishTheme.Text)
    {
        text.FontSize=size;
        PacerPolishTheme.Bind(text,TextBlock.ForegroundProperty,color);
    }

    private static Border StatusChip(TextBlock text, Border dot)
    {
        OverviewTextStyle(text,13,PacerPolishTheme.Sub);
        text.Margin=new Thickness(0);text.VerticalAlignment=VerticalAlignment.Center;
        dot.Width=8;dot.Height=8;dot.CornerRadius=new CornerRadius(4);
        dot.VerticalAlignment=VerticalAlignment.Center;
        PacerPolishTheme.Bind(dot,Border.BackgroundProperty,PacerPolishTheme.Mute);
        var content=new StackPanel{Orientation=Orientation.Horizontal,Spacing=7,Children={dot,text}};
        var chip=new Border{CornerRadius=new CornerRadius(16),Padding=new Thickness(8,3),
            BorderThickness=new Thickness(1),Margin=new Thickness(0,0,6,3),Child=content};
        PacerPolishTheme.Bind(chip,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(chip,Border.BorderBrushProperty,PacerPolishTheme.Line);
        return chip;
    }

    private Control BuildOverviewStatusCard(WrapPanel buttons)
    {
        OverviewTextStyle(stateText,26);stateText.FontWeight=FontWeight.SemiBold;
        stateText.Name="PacerOverviewState";
        OverviewTextStyle(overviewProgress,15,PacerPolishTheme.Sub);
        OverviewTextStyle(overviewEquipment,13,PacerPolishTheme.Sub);
        overviewWarning.Name="PacerOverviewStartWarning";
        overviewWarning.TextWrapping=TextWrapping.NoWrap;overviewWarning.MaxLines=1;
        overviewWarning.TextTrimming=TextTrimming.CharacterEllipsis;
        overviewWarning.HorizontalAlignment=HorizontalAlignment.Left;

        var chips=new WrapPanel { Name="PacerOverviewStateChips",Orientation=Orientation.Horizontal };
        chips.Children.Add(StatusChip(device,overviewDeviceDot));
        chips.Children.Add(StatusChip(account,overviewAccountDot));
        chips.Children.Add(StatusChip(owner,overviewOwnerDot));

        var connectionLinkText=PacerPolishTheme.TextBlock("去连接",13,PacerPolishTheme.Accent);
        connectionLinkText.TextDecorations=TextDecorations.Underline;
        overviewGoConnection.Content=connectionLinkText;
        overviewGoConnection.Cursor=new Cursor(StandardCursorType.Hand);
        PacerPolishTheme.Bind(overviewGoConnection,Button.ForegroundProperty,PacerPolishTheme.Accent);
        overviewGoConnection.Click+=(_,_)=>ConnectionSettingsRequested?.Invoke();
        // Auto-width text and link share one line; only the warning is trimmed on narrow views.
        var warningRow=overviewWarningRow=new Grid { ColumnDefinitions=new("Auto,Auto,*"),ColumnSpacing=6 };
        warningRow.Children.Add(overviewWarning);Grid.SetColumn(overviewGoConnection,1);warningRow.Children.Add(overviewGoConnection);
        warningRow.SizeChanged+=(_,_)=>FitOverviewWarning();

        var stateLine = new WrapPanel {Orientation=Orientation.Horizontal};
        stateText.VerticalAlignment=overviewProgress.VerticalAlignment=VerticalAlignment.Center;
        overviewProgress.Margin=new Thickness(8,0,0,0);
        stateLine.Children.Add(stateText);stateLine.Children.Add(overviewProgress);
        var left=new StackPanel {Spacing=4,Children={stateLine,overviewEquipment,chips,warningRow,newCareerAfterHandoff}};
        foreach(var button in buttons.Children.OfType<Button>())
        {
            if(ReferenceEquals(button,start)||ReferenceEquals(button,pause))
            {
                button.FontSize=PacerPolishTheme.BodySize;
                button.BorderThickness=new Thickness(1);
                // Disabled colors are explicit; do not compound them with Suki's disabled opacity.
                button.Opacity=1;button.Classes.Remove("Accent");
                button.PropertyChanged+=(_,change)=> {
                    if(change.Property==Button.IsEnabledProperty)UpdateOverviewActionStyles();
                };
            }
            else PacerPolishTheme.Secondary(button);
            button.Height=button.MinHeight=40;
            button.HorizontalContentAlignment=HorizontalAlignment.Center;
            button.VerticalAlignment=button.VerticalContentAlignment=VerticalAlignment.Center;
            button.Margin=new Thickness(0);
        }
        // Let the action group take its natural width. Move the entire group
        // below the status on small windows before wrapping individual actions.
        buttons.ItemSpacing=buttons.LineSpacing=8;
        buttons.HorizontalAlignment=HorizontalAlignment.Right;
        buttons.VerticalAlignment=VerticalAlignment.Center;
        void SizeActions(bool compact)
        {
            foreach(var button in buttons.Children.OfType<Button>())
            {
                button.MinWidth=compact ? 84 : ReferenceEquals(button,start) ? 112 : 100;
                button.Padding=new Thickness(compact ? 6 : 10,6);
            }
        }
        SizeActions(false);
        UpdateOverviewActionStyles();
        ToolTip.SetTip(start,StartTip);
        ToolTip.SetTip(stop,"停止脚本会保留当前育成。");

        var panel=new Grid{ColumnDefinitions=new("*,Auto"),RowDefinitions=new("Auto"),ColumnSpacing=16,RowSpacing=8};
        panel.Children.Add(left);Grid.SetColumn(buttons,1);panel.Children.Add(buttons);
        bool? lastNarrow=null, lastCompact=false;
        panel.SizeChanged+=(_,_)=> {
            var width=panel.Bounds.Width;if(width<=0)return;
            var compact=PacerLayoutGuard.NextNarrow(width,464,lastCompact,16);
            if(compact!=lastCompact){lastCompact=compact;SizeActions(compact);}
            bool narrow=PacerLayoutGuard.NextNarrow(width,940,lastNarrow,24);
            if(lastNarrow==narrow)return;lastNarrow=narrow;
            panel.ColumnDefinitions=new(narrow?"*":"*,Auto");
            panel.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
            Grid.SetColumn(buttons,narrow?0:1);Grid.SetRow(buttons,narrow?1:0);
            buttons.HorizontalAlignment=narrow?HorizontalAlignment.Left:HorizontalAlignment.Right;
        };
        var manual=SharedSkillWorkspace.Button("手动工具 · 单次学技…");
        manual.Name="PacerOverviewSkillOnce";
        manual.VerticalAlignment=VerticalAlignment.Top;
        manual.MinHeight=30;
        manual.Padding=new Thickness(10,4);
        manual.FontSize=13;
        ToolTip.SetTip(manual,"在技能获取页或育成结束确认页按清单购买一批。不会结束育成。");
        manual.Click+=async (_,_)=>{
            if(TopLevel.GetTopLevel(this) is Window window)await SharedSkillOnceView.ShowAsync(window);
        };
        var tools=new DockPanel { Margin=new Thickness(0,4,0,0) };
        DockPanel.SetDock(manual,Dock.Right);
        tools.Children.Add(manual);
        tools.Children.Add(BuildOverviewPreflightDisclosure());
        var card=PacerPolishTheme.Card(new StackPanel{Spacing=3,Children={panel,tools}},12);
        card.Name="PacerOverviewStatusCard";card.Margin=new Thickness(0,0,0,10);
        return card;
    }

    private void FitOverviewWarning()
    {
        var width=overviewWarningRow?.Bounds.Width??0;
        if(width>0)overviewWarning.MaxWidth=Math.Max(0,width-(overviewGoConnection.IsVisible?64:12));
    }

    private void UpdateOverviewActionStyles()
    {
        var running=snapshot.Obj("control").Str("state")=="running";
        SetOverviewActionStyle(start,!running);
        SetOverviewActionStyle(pause,running);
    }

    private void SetOverviewActionStyle(Button button,bool primary)
    {
        var enabled=button.IsEnabled;
        primary&=enabled;
        if(overviewActionStyles.TryGetValue(button,out var old))
        {
            if(old.Primary==primary&&old.Enabled==enabled)return;
            foreach(var binding in old.Bindings)binding.Dispose();
        }
        // The render state selects presentation only. Start and pause still use the original IsEnabled gates.
        button.FontWeight=primary?FontWeight.SemiBold:FontWeight.Normal;
        button.ClearValue(Button.BackgroundProperty);button.ClearValue(Button.BorderBrushProperty);button.ClearValue(Button.ForegroundProperty);
        var bindings=new List<IDisposable> {
            button.Bind(Button.BackgroundProperty,new DynamicResourceExtension(primary?PacerPolishTheme.Accent:PacerPolishTheme.Panel2)),
            button.Bind(Button.BorderBrushProperty,new DynamicResourceExtension(primary?PacerPolishTheme.Accent:PacerPolishTheme.Line))
        };
        if(primary)button.Foreground=Brushes.White;
        else bindings.Add(button.Bind(Button.ForegroundProperty,new DynamicResourceExtension(enabled?PacerPolishTheme.Text:PacerPolishTheme.Mute)));
        overviewActionStyles[button]=(primary,enabled,bindings.ToArray());
    }

    private Control BuildOverviewPreflightDisclosure()
    {
        var toggle=new Button {Name="PacerOverviewPreflightToggle",Content="▸ 开局配置摘要",FontSize=13,
            Background=Brushes.Transparent,BorderThickness=new Thickness(0),
            Padding=new Thickness(0,2),Margin=new Thickness(0),HorizontalAlignment=HorizontalAlignment.Left,
            Cursor=new Avalonia.Input.Cursor(Avalonia.Input.StandardCursorType.Hand)};
        PacerPolishTheme.Bind(toggle,Button.ForegroundProperty,PacerPolishTheme.Sub);
        ToolTip.SetTip(toggle,"查看当前模式、培养目标、策略及事件配置摘要。");
        var details=overviewPreflightContent=new ScrollViewer {IsVisible=false,MaxHeight=250,
            HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
        toggle.Click+=(_,_)=> {
            details.IsVisible=!details.IsVisible;
            toggle.Content=details.IsVisible?"▾ 开局配置摘要":"▸ 开局配置摘要";
        };
        // Kept compact when collapsed. A bounded scroller prevents expanded details stealing the whole overview.
        return overviewPreflightDisclosure=new StackPanel{IsVisible=false,Spacing=4,Children={toggle,details}};
    }

    private JObject? SelectedOverviewOptions()
    {
        if(workflowLibrary?.LibraryReady==true)return workflowLibrary.PrimaryOverviewOptions;
        return currentRecord?["settings"] as JObject;
    }

    private JObject? OverviewTargets(JObject? options)
    {
        if(workflowLibrary is {LibraryReady:true,IsUaf:true} lib){
            var values=UafRunOptions.TargetValues(options??new JObject(),lib.SelectedModeId=="parent_career");
            var goals=new JObject();
            for(var i=0;i<values.Length;i++)goals[UafRunOptions.StatKeys[i]]=values[i];
            return goals;
        }
        return options?["target_stats"] as JObject??options?["targets"] as JObject;
    }

    private string OverviewTargetsSummary()
    {
        var options=SelectedOverviewOptions();
        var targets=OverviewTargets(options);
        return targets==null?"未设置目标":string.Join(" / ",new[]{"speed","stamina","power","guts","wisdom"}
            .Select(key=>OverviewNumber(targets[key])?.ToString()??"—"));
    }

    private (string Label, string Tone, bool Failed) OverviewConnection(
        UmaPacerContext current, string endpoint, string state, bool active)
    {
        var control = snapshot.Obj("control");
        var link = control.Obj("runtime").Obj("device_link");
        var failure = ("连接异常", PacerPolishTheme.Bad, true);
        var waiting = ("连接待确认", PacerPolishTheme.Mute, false);
        if (endpoint != current.Endpoint) return waiting;
        if (active)
        {
            // Only the current worker's endpoint-scoped, monotonic evidence
            // counts. An old report, a held lease and a heartbeat are not I/O.
            if (link.Str("endpoint") == endpoint && link.Str("state") == "offline") return failure;
            if (state == "paused") return ("已暂停", PacerPolishTheme.Mute, false);
            if (state == "unresponsive") return waiting;
            if (link.Str("endpoint") != endpoint)
                return state == "starting" ? ("正在连接", PacerPolishTheme.Mute, false) : waiting;
            if (link?["age"]?.Type is JTokenType.Integer or JTokenType.Float
                && (double)link["age"]! is >= 0 and <= 45 && link.Str("state") is "frame" or "connected")
                return ("已连接", PacerPolishTheme.Ok, false);
            return waiting;
        }
        if (probeCaptureBusy) return ("检测中", PacerPolishTheme.Mute, false);
        if (preferManualProbeDisplay && probeCaptureEndpoint == endpoint
            && probeCaptureResult.Str("endpoint") == endpoint && (bool?)probeCaptureResult?["connected"] == false)
            return failure;
        if (current.Connected) return ("检测通过", PacerPolishTheme.Ok, false);
        if (state is "stopped" or "error" &&
            (control.Str("last_error") ?? control.Obj("last_result").Str("reason"))
                is "adb_connect_failed" or "live_takeover_adb_connect_failed") return failure;
        return ("待检测", PacerPolishTheme.Mute, false);
    }

    private string? lastStartBlock;
    private const string StartTip = "按当前配置开始。已有育成则沿用原局规则。";

    private void DisplayStartReason(string reason)
    {
        var blocked = !start.IsEnabled && !string.IsNullOrWhiteSpace(reason);
        if(blocked && lastStartBlock!=reason && !submitting && !presetBusy)
            LoggerHelper.Info($"育成中心暂时无法开始 · {reason}");
        lastStartBlock=blocked?reason:null;
        ToolTip.SetTip(start,blocked?reason:StartTip);
        overviewWarning.Text=reason;
        overviewWarning.IsVisible=!string.IsNullOrWhiteSpace(reason);
        ToolTip.SetTip(overviewWarning,reason.Length>0?reason:hint.Text);
        if(overviewWarningRow!=null)overviewWarningRow.IsVisible=overviewWarning.IsVisible||overviewGoConnection.IsVisible;
        FitOverviewWarning();
    }

    private void DisplayRefreshError(string message)
    {
        start.IsEnabled=false;
        hint.Text=message;
        if(!pacerCenter)return;
        var endpoint=context().Endpoint;
        SetConnectionHelp(!endpointAllowed(endpoint));
        DisplayStartReason(message);
        PrimaryRunStateChanged?.Invoke(start.Content?.ToString()??"开始新一轮",false,
            Active.Contains(snapshot.Obj("control").Str("state")??"idle"));
    }

    private void UpdateOverviewStatus(UmaPacerContext current,string state,bool active,bool busy,bool pending,bool ready)
    {
        UpdateOverviewActionStyles();
        var endpoint=active ? snapshot.Str("endpoint")??current.Endpoint : current.Endpoint;
        var endpointKnown=!string.IsNullOrWhiteSpace(endpoint);
        var endpointValid=endpointKnown&&endpointAllowed(endpoint);
        var connection=OverviewConnection(current,endpoint,state,active);
        device.Text=$"模拟器 {(endpointKnown?endpoint:"未选择")} · {(endpointValid?connection.Label:"待设置")}";
        SetOverviewDot(overviewDeviceDot,endpointValid?connection.Tone:PacerPolishTheme.Mute);

        var accountInfo=snapshot.Obj("account");
        var accountStatus=accountInfo.Str("status");
        var accountLabel=accountInfo.Str("label");
        if(accountLabel!=null) {
            foreach(var prefix in new[]{"账号：","账号:","账号 · ","账号·"})
                if(accountLabel.StartsWith(prefix,StringComparison.Ordinal)){accountLabel=accountLabel[prefix.Length..].TrimStart();break;}
        }
        account.Text="账号 · "+(string.IsNullOrWhiteSpace(accountLabel)?"未确认":accountLabel);
        SetOverviewDot(overviewAccountDot,accountStatus is "confirmed" or "verified"
            ?PacerPolishTheme.Ok:accountStatus is "error" or "blocked" or "conflict" or "failed"?PacerPolishTheme.Bad:PacerPolishTheme.Mute);

        if(snapshot==null)owner.Text="设备占用 · 未知";
        else owner.Text="设备占用 · "+(snapshot.Obj("device_owner").Str("owner") switch {
            "pacer"=>"育成助手","umaa_daily"=>"日活任务",null when pending=>"日活记录待核实",
            null when current.DailyRunning&&!active=>"日活任务处理中",null=>"空闲",_=>"其他任务"});
        SetOverviewDot(overviewOwnerDot,snapshot==null?PacerPolishTheme.Mute:
            busy||pending||(current.DailyRunning&&!active)?PacerPolishTheme.Bad:PacerPolishTheme.Ok);

        var connectionReason=(bridge as MaaUmaSharedConnectionBridge)?.ConnectionMessage
            ?? "尚未选择可用的模拟器，请先选择 ADB 设备。";
        string reason=start.IsEnabled?"":!active&&workflowLibrary?.StartBlockReason is string blocked?blocked:!endpointValid?connectionReason:
            busy?"设备正在被其他任务使用，请等待任务结束。":
            pending?"日活记录待核实，请先检查该设备上一项任务的结果。":
            current.DailyRunning&&!active?"正在执行日活，请等待任务结束。":
            submitting||presetBusy?"正在处理请求，请稍候":active&&state!="paused"?(state=="running"?"":"当前育成尚未停止或暂停"):
            (ManualHandoffWaiting||ManualHandoffTerminal)&&!NewCareerSelected(current)?"当前为人工交接停点，请先处理原局":
            workflowLibrary?.InitializationError is string initError?"配置读取失败，"+RuntimeText(initError):
            workflowLibrary?.MissingStrategy is string missing?$"当前策略 {missing} 不可用，请在上方复制并改用 2.3 或切换配置。":
            !ready?"当前配置尚未就绪，请检查育成配置。":"当前状态待确认，暂时无法开始";
        if(!string.IsNullOrWhiteSpace(commandError)&&!start.IsEnabled&&endpointValid&&ready&&!busy&&!pending)reason=RuntimeText(commandError);
        SetConnectionHelp(!endpointValid||connection.Failed);
        if(string.IsNullOrWhiteSpace(reason)&&connection.Failed)reason="模拟器连接异常，请检查设备和端口。";
        DisplayStartReason(reason);
    }

    private void SetOverviewDot(Border dot,string tone)
    {
        if(overviewDotTones.TryGetValue(dot,out var previous)&&previous==tone)return;
        overviewDotTones[dot]=tone;
        PacerPolishTheme.Bind(dot,Border.BackgroundProperty,tone);
    }

    private Control BuildOverviewMetricsCard()
    {
        OverviewTextStyle(timing,15,PacerPolishTheme.Sub);
        var box=new StackPanel{Spacing=7};
        var title=PacerPolishTheme.TextBlock("本次运行",PacerPolishTheme.SectionSize);title.FontWeight=FontWeight.SemiBold;
        box.Children.Add(title);
        box.Children.Add(timing);
        box.Children.Add(continuationStatus);
        box.Children.Add(BuildCaptureLatencyBar());
        box.Children.Add(BuildCurrentPausePlan());
        var card=PacerPolishTheme.Card(box,12);card.Name="PacerOverviewTimingCard";return card;
    }

    private Control BuildOverviewRecordsCard(TextBlock title,Expander detail,Button openRecords)
    {
        title.FontWeight=FontWeight.SemiBold;
        OverviewTextStyle(title,18);OverviewTextStyle(action,15);OverviewTextStyle(lastSegmentText,13,PacerPolishTheme.Sub);
        PacerPolishTheme.Secondary(submitStopReport);openRecords.Classes.Remove("Accent");PacerPolishTheme.Secondary(openRecords);
        if(exportStopDiagnostics is Button diagnostic)PacerPolishTheme.Secondary(diagnostic);
        submitStopReport.Content="查看并提交停止报告";
        var header=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=10,RowSpacing=7};
        header.Children.Add(title);
        openRecords.Name="PacerOpenRecordsLocation";openRecords.Margin=new Thickness(0,0,0,5);
        var actions=new WrapPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Children={exportStopDiagnostics,submitStopReport,openRecords}};
        Grid.SetColumn(actions,1);header.Children.Add(actions);
        bool? lastNarrow=null;
        header.SizeChanged+=(_,_)=> {
            if(header.Bounds.Width<=0)return;var narrow=PacerLayoutGuard.NextNarrow(header.Bounds.Width,600,lastNarrow,20);
            if(narrow==lastNarrow)return;lastNarrow=narrow;
            header.ColumnDefinitions=new(narrow?"*":"*,Auto");header.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
            Grid.SetColumn(actions,narrow?0:1);Grid.SetRow(actions,narrow?1:0);
            actions.HorizontalAlignment=narrow?HorizontalAlignment.Left:HorizontalAlignment.Right;
        };
        var inner=new StackPanel{Spacing=6,Children={header,action,lastSegmentText,midSkillRuntimeStatus,continuationResults,detail}};
        var card=PacerPolishTheme.Card(inner,12);card.Name="PacerOverviewRecordsCard";return card;
    }

    private Control BuildOverviewProgressBars()
    {
        var rows=new StackPanel{Spacing=4};
        var header=new Grid{ColumnDefinitions=new("*,Auto")};
        header.Children.Add(PacerPolishTheme.TextBlock("回合进度",13,PacerPolishTheme.Sub));
        Grid.SetColumn(overviewTurnValue,1);header.Children.Add(overviewTurnValue);rows.Children.Add(header);
        overviewTurnStrip=new OverviewProgressStrip{Name="PacerOverviewTurnBar"};rows.Children.Add(overviewTurnStrip);
        foreach(var item in new[]{("speed","速度"),("stamina","耐力"),("power","力量"),("guts","毅力"),("wisdom","智力")}) {
            var strip=new OverviewProgressStrip{Name="PacerOverviewStat_"+item.Item1};
            var value=PacerPolishTheme.TextBlock("—",15);value.Name="PacerOverviewStatValue_"+item.Item1;
            value.VerticalAlignment=VerticalAlignment.Center;
            var label=PacerPolishTheme.TextBlock(item.Item2,15);label.VerticalAlignment=VerticalAlignment.Center;
            var row=new Grid {ColumnDefinitions=new("52,*,Auto"),ColumnSpacing=9};
            row.Children.Add(label);Grid.SetColumn(strip,1);row.Children.Add(strip);Grid.SetColumn(value,2);row.Children.Add(value);
            rows.Children.Add(row);overviewStatBars[item.Item1]=(strip,value);
        }
        rows.Margin=new Thickness(0,2,0,2);
        return rows;
    }

    private static int? OverviewNumber(JToken? token)
    {
        if(token is null || token.Type is not (JTokenType.Integer or JTokenType.String))return null;
        return int.TryParse(token.ToString(),out var result)&&result>=0?result:null;
    }

    private void UpdateOverviewProgressBars(JObject? record,JObject? runtime,JObject? currentStats)
    {
        var options=SelectedOverviewOptions();
        var targetValues=OverviewTargets(options);
        var defaultTurns=workflowLibrary?.IsUaf==true?78:72;
        var total=OverviewNumber(record.Obj("goal").Val("total_turns")??record?["total_turns"]??options?["total_turns"])??defaultTurns;
        if(total<=0)total=defaultTurns;
        int? turn=OverviewNumber(runtime?["turn"]??record?["next_turn"]);
        if(turn==null && string.IsNullOrEmpty(runRoot))turn=0;
        overviewTurnValue.Text=$"{(turn?.ToString()??"—")} / {total}";
        overviewTurnStrip?.SetFraction((turn??0)/(double)total);
        foreach(var item in overviewStatBars) {
            var current=OverviewNumber(currentStats?[item.Key]);var target=OverviewNumber(targetValues?[item.Key]);
            var hasTarget=target>0;
            item.Value.Strip.IsVisible=hasTarget;
            item.Value.Strip.SetFraction(hasTarget?(current??0)/(double)target!.Value:0);
            item.Value.Value.Text=hasTarget?$"{(current?.ToString()??"—")} / {target}":current?.ToString()??"—";
        }
    }

    private void ReflowPolishedOverview()
    {
        if(realtimeLuckCard==null)return;
        var narrow=PacerLayoutGuard.NextNarrow(Bounds.Width,885,lastShowSideLuck.HasValue?!lastShowSideLuck.Value:null,24);
        var side=!narrow;
        void Place(Control? control,int column,int row,int span=1) {
            if(control==null)return;Grid.SetColumn(control,column);Grid.SetRow(control,row);Grid.SetColumnSpan(control,span);
        }
        if(lastShowSideLuck!=side) {
            lastShowSideLuck=side;
            body.ColumnDefinitions=new(side?"*,2*":"*");
            body.RowDefinitions=new(side?"Auto,Auto":"Auto,Auto,Auto,Auto");
            Place(realtimeLuckCard,0,0);Place(runtimeCard,side?1:0,side?0:1);
            Place(overviewMetricsCard,0,side?1:2);Place(overviewRecordsCard,side?1:0,side?1:3);
            foreach(var card in new[]{realtimeLuckCard,runtimeCard,overviewMetricsCard,overviewRecordsCard})
                if(card!=null)card.VerticalAlignment=VerticalAlignment.Top;
        }
        realtimeLuckCard.IsVisible=true;
        realtimeLuckSummary.IsVisible=false;
    }

    private sealed class OverviewProgressStrip : Grid
    {
        private readonly Border fill=new(){HorizontalAlignment=HorizontalAlignment.Left,CornerRadius=new CornerRadius(4),Width=0};
        private double fraction;
        public OverviewProgressStrip()
        {
            Height=8;MinHeight=8;VerticalAlignment=VerticalAlignment.Center;ClipToBounds=true;IsHitTestVisible=false;
            var track=new Border{CornerRadius=new CornerRadius(4)};
            PacerPolishTheme.Bind(track,Border.BackgroundProperty,PacerPolishTheme.Panel2);
            PacerPolishTheme.Bind(fill,Border.BackgroundProperty,PacerPolishTheme.Accent);
            Children.Add(track);Children.Add(fill);SizeChanged+=(_,_)=>UpdateWidth();
        }
        public void SetFraction(double value){fraction=Math.Clamp(double.IsFinite(value)?value:0,0,1);UpdateWidth();}
        private void UpdateWidth()=>fill.Width=Math.Max(0,Bounds.Width*fraction);
    }
}
