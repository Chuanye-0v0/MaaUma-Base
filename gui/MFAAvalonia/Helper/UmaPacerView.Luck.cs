using System;
using System.Collections.Generic;
using System.IO;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private const double LuckThermometerRange = 30.0;
    private const int LuckMascotDipSize = 84;
    // Display copy only; score calculation remains the existing backend snapshot.
    private static readonly IReadOnlyDictionary<string,string> LuckBubbleCopy=new Dictionary<string,string> {
        ["idle"]="还没开局哦～",["starting"]="准备出发！",["positive"]="今天手气不错！",
        ["negative"]="稳住，还有机会",["steady"]="按自己的节奏来～",["paused"]="等你回来继续",["stopped"]="我先停一下"
    };
    private readonly WrapPanel realtimeLuckSummary = new() { Name = "PacerRealtimeLuckSummary", IsVisible=false };
    private readonly TextBlock realtimeLuckScore=new(){Name="PacerRealtimeLuckScore",FontSize=13};
    private readonly TextBlock realtimeLuckDailySummary=new(){Name="PacerRealtimeLuckDailySummary",FontSize=13};
    private readonly TextBlock realtimeLuckJudgment=new(){Name="PacerRealtimeLuckJudgment",FontSize=13,IsVisible=false};
    private readonly TextBlock realtimeLuckTitle=PacerPolishTheme.TextBlock("本局胡度",18);
    private readonly TextBlock realtimeLuckStateTag=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly Border realtimeLuckStateBadge=new(){CornerRadius=new CornerRadius(5),Padding=new Thickness(6,3),IsVisible=false};
    private readonly TextBlock realtimeLuckCardScore=PacerPolishTheme.TextBlock("0.0",32);
    private readonly TextBlock realtimeLuckRecentTag=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly Border realtimeLuckRecentBadge=new(){CornerRadius=new CornerRadius(5),Padding=new Thickness(6,3),IsVisible=false};
    private readonly TextBlock realtimeLuckCardCoverage=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly TextBlock realtimeLuckCardJudgment=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly TextBlock realtimeLuckDailyBestText=PacerPolishTheme.TextBlock("--",18);
    private readonly TextBlock realtimeLuckDailyWorstText=PacerPolishTheme.TextBlock("--",18);
    private readonly TextBlock realtimeLuckBubble=PacerPolishTheme.TextBlock("还没开局哦～",13,PacerPolishTheme.Sub);
    private readonly Image realtimeLuckMascot = new() {
        Name="PacerRealtimeLuckMascot",Width=LuckMascotDipSize,Height=LuckMascotDipSize,
        Stretch=Stretch.Uniform,UseLayoutRounding=true,VerticalAlignment=VerticalAlignment.Top,
        IsVisible=false,Effect=new DropShadowEffect{BlurRadius=8,OffsetX=0,OffsetY=2,Opacity=.22}
    };
    private readonly Canvas realtimeLuckGaugeCanvas=new(){Name="PacerLuckGauge",Height=26,IsHitTestVisible=false};
    private readonly Border realtimeLuckGaugeMarker=new(){Name="PacerLuckGaugeMarker",Width=3,Height=24,CornerRadius=new CornerRadius(1),IsHitTestVisible=false};
    private double realtimeLuckGaugeScore;
    private readonly Dictionary<string,Bitmap?> realtimeLuckIcons=new();
    private readonly Dictionary<string,Bitmap?> realtimeLuckCrispIcons=new();
    private Control? realtimeLuckCard;
    private TopLevel? realtimeLuckWatchedTopLevel;
    private bool realtimeLuckHasScore=true;
    private string? realtimeLuckMood="steady";
    private string? realtimeLuckRenderedMood;
    private int realtimeLuckRenderedPixels;
    private JObject? cachedRecordedLuck,cachedDailyBest,cachedDailyWorst;

    private Control BuildHorizontalLuckGauge()
    {
        var track=new Border{Height=14,CornerRadius=new CornerRadius(7),VerticalAlignment=VerticalAlignment.Center};
        PacerPolishTheme.Bind(track,Border.BackgroundProperty,PacerPolishTheme.Gauge);
        PacerPolishTheme.Bind(realtimeLuckGaugeMarker,Border.BackgroundProperty,PacerPolishTheme.GaugeMarker);
        Canvas.SetTop(realtimeLuckGaugeMarker,1);realtimeLuckGaugeCanvas.Children.Add(realtimeLuckGaugeMarker);
        realtimeLuckGaugeCanvas.SizeChanged+=(_,_)=>UpdateLuckGaugeMarker();
        var gauge=new Grid{Height=26,Children={track,realtimeLuckGaugeCanvas},IsHitTestVisible=false};
        ToolTip.SetTip(gauge,"0 为本局配卡理论期望，左侧低于期望，右侧高于期望。标线只展示数值，不能拖动。超出±30显示在末端。");
        var ticks=new Grid{ColumnDefinitions=new("*,*,*")};
        var low=PacerPolishTheme.TextBlock("-30 拉",13,PacerPolishTheme.Mute);
        var mid=PacerPolishTheme.TextBlock("0",13,PacerPolishTheme.Mute);mid.HorizontalAlignment=HorizontalAlignment.Center;
        var high=PacerPolishTheme.TextBlock("胡 +30",13,PacerPolishTheme.Mute);high.HorizontalAlignment=HorizontalAlignment.Right;
        ticks.Children.Add(low);Grid.SetColumn(mid,1);ticks.Children.Add(mid);Grid.SetColumn(high,2);ticks.Children.Add(high);
        return new StackPanel{Spacing=2,Children={gauge,ticks}};
    }
    private void UpdateLuckGaugeMarker()
    {
        var fraction=(Math.Clamp(realtimeLuckGaugeScore,-LuckThermometerRange,LuckThermometerRange)+LuckThermometerRange)/(2*LuckThermometerRange);
        Canvas.SetLeft(realtimeLuckGaugeMarker,Math.Max(0,realtimeLuckGaugeCanvas.Bounds.Width-realtimeLuckGaugeMarker.Width)*fraction);
    }
    private void UpdateThermometerVisuals(double scoreValue){realtimeLuckGaugeScore=scoreValue;UpdateLuckGaugeMarker();}
    private void UpdateLuckBubble(string? state,double? score)
    {
        var key=state switch {
            "stopped" or "unresponsive" or "stop_requested"=>"stopped",
            "paused" or "pause_requested"=>"paused",
            "starting" or "resume_requested"=>"starting",
            null or "idle"=>"idle",
            _ when score>=10=>"positive",_ when score<=-10=>"negative",_=>"steady"
        };
        realtimeLuckBubble.Text=LuckBubbleCopy[key];
    }
    private static Border BuildDailyExtremumBadge(string name,string caption,TextBlock valueBlock,string tip)
    {
        var body=new StackPanel{Spacing=2,Children={PacerPolishTheme.TextBlock(caption,13,PacerPolishTheme.Mute),valueBlock}};
        var badge=new Border{Name=name,Padding=new Thickness(8,6),CornerRadius=new CornerRadius(8),Child=body};
        PacerPolishTheme.Bind(badge,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        ToolTip.SetTip(badge,tip);return badge;
    }
    private void AttachMascotScalingWatcher()
    {
        var top=TopLevel.GetTopLevel(realtimeLuckMascot);
        if(!ReferenceEquals(top,realtimeLuckWatchedTopLevel)) {
            if(realtimeLuckWatchedTopLevel!=null)realtimeLuckWatchedTopLevel.ScalingChanged-=OnMascotTopLevelScalingChanged;
            realtimeLuckWatchedTopLevel=top;
            if(top!=null)top.ScalingChanged+=OnMascotTopLevelScalingChanged;
        }
        RenderRealtimeLuckMascot(realtimeLuckCard?.IsVisible==true);
    }
    private void OnMascotTopLevelScalingChanged(object? sender,EventArgs e)=>RenderRealtimeLuckMascot(realtimeLuckCard?.IsVisible==true);
    private Control BuildRealtimeLuckCard()
    {
        realtimeLuckTitle.Name="PacerRealtimeLuckTitle";realtimeLuckTitle.FontWeight=FontWeight.SemiBold;
        realtimeLuckStateTag.Name="PacerRealtimeLuckStateTag";realtimeLuckStateBadge.Name="PacerRealtimeLuckStateBadge";
        realtimeLuckCardScore.Name="PacerRealtimeLuckCardScore";realtimeLuckCardScore.FontWeight=FontWeight.Bold;
        realtimeLuckRecentTag.Name="PacerRealtimeLuckRecentTag";
        realtimeLuckCardCoverage.Name="PacerRealtimeLuckCardCoverage";realtimeLuckCardCoverage.TextWrapping=TextWrapping.Wrap;
        realtimeLuckCardJudgment.Name="PacerRealtimeLuckCardJudgment";realtimeLuckCardJudgment.IsVisible=false;
        realtimeLuckDailyBestText.Name="PacerDailyBestText";realtimeLuckDailyWorstText.Name="PacerDailyWorstText";
        realtimeLuckDailyBestText.FontWeight=realtimeLuckDailyWorstText.FontWeight=FontWeight.SemiBold;
        realtimeLuckDailyBestText.TextTrimming=realtimeLuckDailyWorstText.TextTrimming=TextTrimming.CharacterEllipsis;
        realtimeLuckBubble.Name="PacerLuckMascotBubble";realtimeLuckBubble.TextWrapping=TextWrapping.Wrap;
        PacerPolishTheme.Bind(realtimeLuckStateBadge,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(realtimeLuckRecentBadge,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        realtimeLuckStateBadge.Child=realtimeLuckStateTag;realtimeLuckRecentBadge.Child=realtimeLuckRecentTag;
        var bubble=new Border{CornerRadius=new CornerRadius(8),Padding=new Thickness(6,3),BorderThickness=new Thickness(1),
            MaxWidth=108,VerticalAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Right,Child=realtimeLuckBubble};
        PacerPolishTheme.Bind(bubble,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(bubble,Border.BorderBrushProperty,PacerPolishTheme.Line);
        var headline=new StackPanel{Spacing=3,Children={realtimeLuckTitle,realtimeLuckCardScore}};
        var header=new Grid{ColumnDefinitions=new("*,Auto,Auto"),ColumnSpacing=6};header.Children.Add(headline);
        Grid.SetColumn(bubble,1);header.Children.Add(bubble);
        Grid.SetColumn(realtimeLuckMascot,2);header.Children.Add(realtimeLuckMascot);
        // Keep the full historical/live labels visible, but outside the headline so
        // the 84px mascot and bubble remain side by side on a smaller screen.
        var badges=new WrapPanel{Orientation=Orientation.Horizontal,Children={realtimeLuckStateBadge,realtimeLuckRecentBadge}};
        void RefreshBadgeRow()=>badges.IsVisible=realtimeLuckStateBadge.IsVisible||realtimeLuckRecentBadge.IsVisible;
        realtimeLuckStateBadge.PropertyChanged+=(_,e)=>{if(e.Property==IsVisibleProperty)RefreshBadgeRow();};
        realtimeLuckRecentBadge.PropertyChanged+=(_,e)=>{if(e.Property==IsVisibleProperty)RefreshBadgeRow();};
        RefreshBadgeRow();
        RenderOptions.SetBitmapInterpolationMode(realtimeLuckMascot,BitmapInterpolationMode.HighQuality);
        realtimeLuckMascot.AttachedToVisualTree+=(_,_)=>AttachMascotScalingWatcher();
        ToolTip.SetTip(realtimeLuckCardScore,"相对本局理论期望的纯 RNG 胡度，0 为理论期望均线。");
        var daily=new Grid{Name="PacerRealtimeLuckDailyGrid",ColumnDefinitions=new("*,*"),ColumnSpacing=8};
        var best=BuildDailyExtremumBadge("PacerDailyBestBadge","今日最胡",realtimeLuckDailyBestText,"今日（自然日）已记录对局的最高胡度极值。");
        var worst=BuildDailyExtremumBadge("PacerDailyWorstBadge","今日最拉",realtimeLuckDailyWorstText,"今日（自然日）已记录对局的最低胡度极值。");
        daily.Children.Add(best);Grid.SetColumn(worst,1);daily.Children.Add(worst);
        ApplyNeutralLuckDefaults(false);
        return new StackPanel {Spacing=7,Children={header,BuildHorizontalLuckGauge(),daily,badges,realtimeLuckCardCoverage,realtimeLuckCardJudgment}};
    }

    private Control BuildRealtimeLuckSummary()
    {
        realtimeLuckSummary.Children.Add(realtimeLuckScore);
        realtimeLuckSummary.Children.Add(realtimeLuckDailySummary);
        realtimeLuckSummary.Children.Add(realtimeLuckJudgment);
        ApplyNeutralLuckDefaults(false);return realtimeLuckSummary;
    }

    private void RenderDailyExtrema(JObject? bestObj, JObject? worstObj)
    {
        var bestScore = LuckNumber(bestObj?["score"]);
        var bestDates = (int?)bestObj?["scored_dates"] ?? 0;
        if (bestScore.HasValue && bestDates > 0)
        {
            realtimeLuckDailyBestText.Text = $"{bestScore.Value:+0.0;-0.0;0.0} · {bestDates}回合";
        }
        else
        {
            realtimeLuckDailyBestText.Text = "--";
        }

        var worstScore = LuckNumber(worstObj?["score"]);
        var worstDates = (int?)worstObj?["scored_dates"] ?? 0;
        if (worstScore.HasValue && worstDates > 0)
        {
            realtimeLuckDailyWorstText.Text = $"{worstScore.Value:+0.0;-0.0;0.0} · {worstDates}回合";
        }
        else
        {
            realtimeLuckDailyWorstText.Text = "--";
        }

        var shortBest = bestScore.HasValue && bestDates > 0 ? $"{bestScore.Value:+0.0;-0.0;0.0}" : "--";
        var shortWorst = worstScore.HasValue && worstDates > 0 ? $"{worstScore.Value:+0.0;-0.0;0.0}" : "--";
        realtimeLuckDailySummary.Text = $"今日最胡 {shortBest} · 今日最拉 {shortWorst}";
        realtimeLuckDailySummary.IsVisible = true;
    }

    private void ApplyNeutralLuckDefaults(bool isLive)
    {
        realtimeLuckTitle.Text = "本局胡度";
        realtimeLuckStateTag.Text = "";
        realtimeLuckStateBadge.IsVisible = false;
        realtimeLuckCardScore.Text = "0.0";
        UpdateThermometerVisuals(0.0);
        realtimeLuckRecentTag.Text = "";
        realtimeLuckRecentBadge.IsVisible = false;
        realtimeLuckCardCoverage.Text = isLive ? "开局准备中 · 0.0 为理论期望均线" : "待开局 · 0.0 为理论期望均线";
        realtimeLuckScore.Text = isLive ? "本局胡度 0.0 · 开局准备中（0.0 为理论期望均线）" : "本局胡度 0.0 · 待开局（0.0 为理论期望均线）";
        realtimeLuckJudgment.Text = realtimeLuckCardJudgment.Text = "";
        realtimeLuckJudgment.IsVisible = realtimeLuckCardJudgment.IsVisible = false;
        realtimeLuckMood = isLive ? "warming_up" : "steady";
    }

    private void RenderRealtimeLuck(JObject? snapshot)
    {
        var state = (string?)snapshot?["control"]?["state"];
        var isLive = Active.Contains(state ?? "idle");
        var luck = snapshot?["realtime_luck"] as JObject;

        if (luck is not null)
        {
            if (luck.Property("daily_best") is not null)
                cachedDailyBest = luck["daily_best"] as JObject;
            if (luck.Property("daily_worst") is not null)
                cachedDailyWorst = luck["daily_worst"] as JObject;
        }
        RenderDailyExtrema(cachedDailyBest, cachedDailyWorst);

        var status = (string?)luck?["status"];
        var dates = (int?)luck?["scored_dates"] ?? 0;
        var score = LuckNumber(luck?["score"]);
        var hasFreshRecorded = status == "recorded" && dates > 0 && score.HasValue;

        if (hasFreshRecorded && luck is not null)
        {
            cachedRecordedLuck = (JObject)luck.DeepClone();
        }

        JObject? displayLuck = null;
        var displayScope = (string?)luck?["display_scope"];
        if (hasFreshRecorded)
        {
            displayLuck = luck;
        }
        else if (!isLive && cachedRecordedLuck is not null)
        {
            displayLuck = cachedRecordedLuck;
            displayScope = ((bool?)cachedRecordedLuck["career_complete"] == true) ? "finished" : "last_run";
        }

        if (displayLuck is null)
        {
            ApplyNeutralLuckDefaults(isLive);
            UpdateLuckBubble(state,null);
            SetRealtimeLuckVisible(true);
            RenderRealtimeLuckMascot(realtimeLuckCard?.IsVisible == true);
            return;
        }

        var scoreVal = LuckNumber(displayLuck["score"]) ?? 0.0;
        var displayDates = (int?)displayLuck["scored_dates"] ?? 0;
        var formattedScore = scoreVal.ToString("+0.0;-0.0;0.0");
        var recentDelta = LuckNumber(displayLuck["recent_delta"]);
        var isHistorical = !isLive || displayScope is "finished" or "last_run";

        if (isHistorical)
        {
            realtimeLuckTitle.Text = "上局胡度";
            var complete = displayScope == "finished" || (bool?)displayLuck["career_complete"] == true;
            realtimeLuckStateTag.Text = complete ? "完赛定格" : "本局定格";
            realtimeLuckStateBadge.IsVisible = true;
        }
        else
        {
            realtimeLuckTitle.Text = "本局胡度";
            realtimeLuckStateTag.Text = "";
            realtimeLuckStateBadge.IsVisible = false;
        }

        realtimeLuckCardScore.Text = formattedScore;
        UpdateThermometerVisuals(scoreVal);
        UpdateLuckBubble(state,scoreVal);

        if (recentDelta.HasValue)
        {
            realtimeLuckRecentTag.Text = $"近5手 {recentDelta.Value:+0.0;-0.0;0.0}";

            realtimeLuckRecentBadge.IsVisible = true;
        }
        else
        {
            realtimeLuckRecentTag.Text = "";
            realtimeLuckRecentBadge.IsVisible = false;
        }

        var customCoverage = (string?)displayLuck["coverage_label"];
        realtimeLuckCardCoverage.Text = !string.IsNullOrWhiteSpace(customCoverage)
            ? customCoverage!
            : $"较理论期望 · {displayDates} 回合";

        var prefixTitle = isHistorical ? "上局胡度" : "本局胡度";
        realtimeLuckScore.Text = $"{prefixTitle} {formattedScore} · 较理论期望 · {displayDates} 回合";

        var judgment = displayLuck["training_luck"] as JObject;
        var confirmed = (int?)judgment?["scored_trainings"] ?? 0;
        var recorded = (int?)judgment?["recorded_trainings"] ?? 0;
        var trainingScore = LuckNumber(judgment?["score"]);
        realtimeLuckJudgment.IsVisible = confirmed > 0 && confirmed <= recorded && trainingScore.HasValue;
        realtimeLuckJudgment.Text = realtimeLuckJudgment.IsVisible
            ? $"训练判定运 {trainingScore:+0.##;-0.##;0} 分 · 已确认 {confirmed}/{recorded}"
            : "";
        realtimeLuckCardJudgment.Text = realtimeLuckJudgment.Text;
        realtimeLuckCardJudgment.IsVisible = realtimeLuckJudgment.IsVisible;

        var mood = (string?)displayLuck["mood"];
        realtimeLuckMood = mood is "warming_up" or "rough" or "steady" or "lucky" ? mood : "steady";
        SetRealtimeLuckVisible(true);
        RenderRealtimeLuckMascot(realtimeLuckCard?.IsVisible == true);
    }

    private void SetRealtimeLuckVisible(bool visible)
    {
        if (realtimeLuckHasScore == visible) return;
        realtimeLuckHasScore = visible;
        if (realtimeLuckCard is not null) Reflow();
        else realtimeLuckSummary.IsVisible = visible;
    }

    private void RenderRealtimeLuckMascot(bool showSideLuck)
    {
        var key = showSideLuck ? realtimeLuckMood : null;
        var scaling = TopLevel.GetTopLevel(realtimeLuckMascot)?.RenderScaling ?? IconHelper.GetSystemScale();
        var targetPx = Math.Clamp((int)Math.Round(LuckMascotDipSize * scaling), 32, 192);
        if (realtimeLuckRenderedMood == key && realtimeLuckRenderedPixels == targetPx) return;
        realtimeLuckRenderedMood = key;
        realtimeLuckRenderedPixels = targetPx;

        Bitmap? crisp = null;
        if (key is not null)
        {
            var cacheKey = $"{key}:{targetPx}";
            if (!realtimeLuckCrispIcons.TryGetValue(cacheKey, out crisp))
            {
                if (!realtimeLuckIcons.TryGetValue(key, out var raw))
                {
                    var path = Path.Combine(AppContext.BaseDirectory, "resource", "umaa-hishi-miracle.png");
                    if(!File.Exists(path))path=Path.Combine(AppContext.BaseDirectory,"resource","pacer","luck-mascot",key+".png");
                    try
                    {
                        if (File.Exists(path))
                        {
                            using var fs = File.OpenRead(path);
                            raw = UmaIconRendering.LoadBestBitmap(fs);
                        }
                    }
                    catch (Exception) { /* The readout remains useful without this local image. */ }
                    realtimeLuckIcons[key] = raw;
                }
                if (raw is not null)
                {
                    crisp = UmaIconRendering.ScaleCrisp(raw, targetPx, 0.56);
                }
                realtimeLuckCrispIcons[cacheKey] = crisp;
            }
        }
        realtimeLuckMascot.Source = crisp;
        realtimeLuckMascot.Tag = crisp is null ? null : key;
        realtimeLuckMascot.IsVisible = crisp is not null;
    }

    private static double? LuckNumber(JToken? value)
    {
        if (value?.Type is not (JTokenType.Integer or JTokenType.Float)) return null;
        var number = value.Value<double>();
        return double.IsFinite(number) ? number : null;
    }
}
