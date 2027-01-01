using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using Avalonia.Layout;
using Avalonia.Styling;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private static TextBlock DashText(string text,double size=14,string key=PacerPolishTheme.Text,bool bold=false)
    {
        var t=PacerPolishTheme.TextBlock(text,size,key);
        t.FontWeight=bold?FontWeight.SemiBold:FontWeight.Normal;
        t.TextWrapping=TextWrapping.Wrap;
        return t;
    }
    private static Border DashCard(Control inner)
    {
        var c=PacerPolishTheme.Card(inner,18);
        c.CornerRadius=new CornerRadius(13);
        return c;
    }
    private static Border DashBadge(TextBlock label,string key)
    {
        var b=new Border{Padding=new Thickness(9,4),CornerRadius=new CornerRadius(6),Child=label,VerticalAlignment=VerticalAlignment.Center};
        PacerPolishTheme.Bind(b,Border.BackgroundProperty,key);
        return b;
    }
    private static WrapPanel Inline(params Control[] controls)
    {
        var w=new WrapPanel{ItemSpacing=12,LineSpacing=4};
        foreach(var c in controls){c.VerticalAlignment=VerticalAlignment.Center;w.Children.Add(c);}
        return w;
    }
    private readonly TextBlock homeHeading=DashText("育成中心",13,PacerPolishTheme.Sub);
    private readonly TextBlock dashName=DashText("等待育成",23,PacerPolishTheme.Text,true);
    private readonly TextBlock dashCaption=DashText("",14,PacerPolishTheme.Sub);
    private readonly TextBlock dashState=DashText("",13,PacerPolishTheme.Ok,true);
    private readonly TextBlock dashCount=DashText("",14,PacerPolishTheme.Text,true);
    private readonly TextBlock dashTurn=DashText("",16,PacerPolishTheme.Accent,true);
    private readonly TextBlock dashLuck=DashText("",16,PacerPolishTheme.Ok,true);
    private readonly TextBlock dashRecent=DashText("",13,PacerPolishTheme.Sub);
    private readonly TextBlock dashMessage=DashText("",13,PacerPolishTheme.Sub);
    private readonly TextBlock dashMeet=DashText("",13,PacerPolishTheme.Accent,true);
    private readonly TextBlock dashSpent=DashText("",13,PacerPolishTheme.Sub);
    private readonly TextBlock dashDaily=DashText("",12,PacerPolishTheme.Sub);
    private readonly TextBlock dashBatch=DashText("",13,PacerPolishTheme.Accent,true);
    private readonly TextBlock[] dashValue=Enumerable.Range(0,5).Select(_=>DashText("—",22,PacerPolishTheme.Text,true)).ToArray();
    private readonly TextBlock[] dashTarget=Enumerable.Range(0,5).Select(_=>DashText("—",12,PacerPolishTheme.Sub)).ToArray();
    private readonly TextBlock[] dashNumber=Enumerable.Range(0,3).Select(_=>DashText("—",16,PacerPolishTheme.Text,true)).ToArray();
    private readonly TextBlock[] dashLabels=Enumerable.Range(0,3).Select(_=>DashText("",12,PacerPolishTheme.Sub)).ToArray();
    private readonly OverviewProgressStrip[] dashGauges=new OverviewProgressStrip[5];
    private readonly StackPanel recentRows=new(){Spacing=10};
    private readonly StackPanel batchRows=new(){Spacing=12};
    private readonly Image dashPet=new(){Name="OverviewQibao",Source=QibaoPortraits.Get("steady"),Stretch=Stretch.Uniform,VerticalAlignment=VerticalAlignment.Bottom,Width=200,Height=200};
    private Grid? homeColumns;
    private StackPanel? homeRight;
    private Border? dashHero;
    private Expander? dashboardDiagnostics;
    private string lastBatchLayout="",lastRecentLayout="",lastFace="steady";
    private int lastDashTurn,lastDashTotal=72;
    private JObject? lastDashStats,lastDashGoals;
    private static readonly string[] DashStatKeys=["speed","stamina","power","guts","wisdom"];
    private readonly List<(int Turn,double Value)> noCurve=new();

    private void BuildDashboard()
    {
        body.Children.Clear();
        body.ColumnDefinitions=new("*");body.RowDefinitions=new("Auto");
        body.VerticalAlignment=VerticalAlignment.Top;
        dashboardDiagnostics=new Expander{Name="OverviewRuntimeTools",Header="连接检测与运行详情",HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Stretch};
        var detailStack=new StackPanel{Spacing=8,Children={overviewMetricsCard!,runtimeCard}};
        dashboardDiagnostics.Content=detailStack;
        realtimeLuckCard!.IsVisible=false;
        var blue=DashBadge(dashState,PacerPolishTheme.OkSoft);
        dashMessage.MaxLines=2;dashMessage.TextTrimming=TextTrimming.CharacterEllipsis;
        timing.FontSize=13;timing.TextWrapping=TextWrapping.Wrap;
        var chartLegend=new Grid{ColumnDefinitions=new("*,Auto,*"),ColumnSpacing=8,Margin=new Thickness(0,10,0,0)};
        chartLegend.Children.Add(dashTurn);Grid.SetColumn(dashLuck,1);chartLegend.Children.Add(dashLuck);
        Grid.SetColumn(dashRecent,2);dashRecent.HorizontalAlignment=HorizontalAlignment.Right;chartLegend.Children.Add(dashRecent);
        var copy=new StackPanel{Spacing=4,Margin=new Thickness(22,16,10,16),Children={
            Inline(blue,dashCount),dashName,dashCaption,chartLegend,runTrend,dashMessage,timing}};
        var track=new HomeLandscape {IsHitTestVisible=false};
        var heroGrid=new Grid{ColumnDefinitions=new("*,Auto")};
        Grid.SetColumnSpan(track,2);heroGrid.Children.Add(track);
        heroGrid.Children.Add(copy);
        Grid.SetColumn(dashPet,1);dashPet.Margin=new Thickness(4,2,24,0);heroGrid.Children.Add(dashPet);
        dashHero=new Border{Name="PacerHomeHero",Child=heroGrid,ClipToBounds=true,CornerRadius=new CornerRadius(14),BorderThickness=new Thickness(1)};
        void Tone()
        {
            bool dark=dashHero.ActualThemeVariant==ThemeVariant.Dark;
            dashHero.Background=new LinearGradientBrush{StartPoint=new RelativePoint(0,0,RelativeUnit.Relative),
                EndPoint=new RelativePoint(1,.25,RelativeUnit.Relative),GradientStops=new GradientStops{
                    new(Color.Parse(dark?"#1B2639":"#FFFFFF"),0),
                    new(Color.Parse(dark?"#1F2D45":"#F1F6FF"),.62),
                    new(Color.Parse(dark?"#1E3A60":"#D5E6FF"),1)}};
            dashHero.BorderBrush=Brush.Parse(dark?"#345075":"#D2DFF3");
            dashLuck.Foreground=Brush.Parse(dark?"#64DCC0":"#087F71");
        }
        Tone();dashHero.ActualThemeVariantChanged+=(_,_)=>Tone();
        dashHero.SizeChanged+=(_,_)=>{var w=dashHero.Bounds.Width;
            dashPet.IsVisible=w>580;dashPet.Width=dashPet.Height=Math.Clamp(w*.222,118,235);
            dashRecent.IsVisible=w>640;dashName.FontSize=w>790?24:20;};
        var statGrid=new Grid{ColumnDefinitions=new("*,*,*,*,*"),ColumnSpacing=15};
        string[] statTitles=["速度","耐力","力量","毅力","智力"];
        string[] colors=["#4387F1","#E87070","#E9A52D","#D868A4","#46B08D"];
        for(int i=0;i<5;i++)
        {
            dashGauges[i]=new OverviewProgressStrip(colors[i]){Height=5,MinHeight=5};
            var stack=new StackPanel{Spacing=4,Children={DashText(statTitles[i],13,PacerPolishTheme.Sub),dashValue[i],dashGauges[i],dashTarget[i]}};
            Grid.SetColumn(stack,i);statGrid.Children.Add(stack);
        }
        var meters=new Grid{ColumnDefinitions=new("*,*,*"),ColumnSpacing=8};
        for(int i=0;i<3;i++){
            var col=new StackPanel{Spacing=3,Children={dashLabels[i],dashNumber[i]}};
            Grid.SetColumn(col,i);meters.Children.Add(col);
        }
        var pane=new Border{CornerRadius=new CornerRadius(10),Padding=new Thickness(14,11),Child=meters};
        PacerPolishTheme.Bind(pane,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        var statCard=DashCard(new StackPanel{Spacing=14,Children={
            Inline(DashText("本局状态",17,PacerPolishTheme.Text,true),dashMeet),statGrid,pane}});
        var left=new StackPanel{Spacing=14,Children={statCard,
            DashCard(new StackPanel{Spacing=14,Children={Inline(DashText("最近操作",17,PacerPolishTheme.Text,true),dashDaily),recentRows}})}};
        var batchCard=DashCard(new StackPanel{Spacing=14,Children={Inline(DashText("本批进度",17,PacerPolishTheme.Text,true),dashBatch),batchRows,dashSpent}});
        homeRight=new StackPanel{Spacing=14,Children={batchCard,overviewRecordsCard!}};
        homeColumns=new Grid{ColumnDefinitions=new("1.55*,*"),RowDefinitions=new("Auto"),ColumnSpacing=14,RowSpacing=14};
        homeColumns.Children.Add(left);Grid.SetColumn(homeRight,1);homeColumns.Children.Add(homeRight);
        var shell=new StackPanel{Name="PacerHomeDashboard",Spacing=14,Margin=new Thickness(0,0,10,15),Children={dashHero,homeColumns,dashboardDiagnostics}};
        body.Children.Add(shell);
        homeColumns.SizeChanged+=(_,_)=>FitDashboard();
        FillNews(Array.Empty<string>());
    }

    private void FitDashboard()
    {
        if(homeColumns==null||homeRight==null)return;
        double width=homeColumns.Bounds.Width;
        if(width<10)return;
        bool narrow=PacerLayoutGuard.NextNarrow(width,766,lastShowSideLuck.HasValue?!lastShowSideLuck.Value:null,20);
        if(lastShowSideLuck==!narrow)return;
        lastShowSideLuck=!narrow;
        homeColumns.ColumnDefinitions=new(narrow?"*":"1.55*,*");
        homeColumns.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
        Grid.SetColumn(homeRight,narrow?0:1);Grid.SetRow(homeRight,narrow?1:0);
    }

    private void SetFace(string pose)
    {
        if(lastFace==pose)return;
        lastFace=pose;dashPet.Source=QibaoPortraits.Get(pose);
    }
    private void FillStats(JObject? now,JArray? goals)
    {
        for(int i=0;i<5;i++){
            int? value=OverviewNumber(now?[DashStatKeys[i]]);
            int? limit=goals is {Count:5}?OverviewNumber(goals[i]):OverviewNumber(lastDashGoals?[DashStatKeys[i]]);
            dashValue[i].Text=value?.ToString()??"—";
            dashTarget[i].Text=limit>0?$"目标 {limit}":"";
            dashGauges[i].SetFraction(limit>0?(value??0)/(double)limit.Value:0);
        }
    }
    private void FillNews(IEnumerable<string> messages)
    {
        var lines=messages.Where(x=>!string.IsNullOrWhiteSpace(x)&&!x.Contains(" · 截图 ")&&!x.Contains("确认后控制器")).Reverse().Take(4).ToArray();
        var key="v2:"+string.Join("\n",lines);
        if(key==lastRecentLayout)return;
        recentRows.Children.Clear();lastRecentLayout=key;
        foreach(var line in lines)
        {
            bool stamped=line.Length>8&&line[2]==':'&&line[5]==':';
            var message=DashText(stamped?line[8..].Trim():line,13);
            message.MaxLines=2;message.TextTrimming=TextTrimming.CharacterEllipsis;
            ToolTip.SetTip(message,line);
            var row=new Grid{ColumnDefinitions=new("10,Auto,*"),ColumnSpacing=9};
            var dot=new Border{Width=8,Height=8,CornerRadius=new CornerRadius(5),VerticalAlignment=VerticalAlignment.Center};
            PacerPolishTheme.Bind(dot,Border.BackgroundProperty,recentRows.Children.Count==0?PacerPolishTheme.Accent:PacerPolishTheme.Mute);
            row.Children.Add(dot);
            var at=DashText(stamped?line[..8]:"",12,PacerPolishTheme.Sub);Grid.SetColumn(at,1);row.Children.Add(at);
            Grid.SetColumn(message,2);row.Children.Add(message);
            recentRows.Children.Add(row);
        }
        if(lines.Length==0)recentRows.Children.Add(DashText("暂无操作记录",13,PacerPolishTheme.Sub));
    }
    private void BatchRow(string number,string title,string text,string badge,bool active)
    {
        var grid=new Grid{ColumnDefinitions=new("Auto,*,Auto"),ColumnSpacing=10};
        var ordinal=DashBadge(DashText(number,13,active?PacerPolishTheme.Accent:PacerPolishTheme.Sub,true),active?PacerPolishTheme.AccentSoft:PacerPolishTheme.Panel2);
        grid.Children.Add(ordinal);
        var label=new StackPanel{Spacing=2,Children={DashText(title,14,PacerPolishTheme.Text,true),DashText(text,12,PacerPolishTheme.Sub)}};
        Grid.SetColumn(label,1);grid.Children.Add(label);
        var tag=DashBadge(DashText(badge,12,active?PacerPolishTheme.Accent:PacerPolishTheme.Sub,true),active?PacerPolishTheme.AccentSoft:PacerPolishTheme.Panel2);
        Grid.SetColumn(tag,2);grid.Children.Add(tag);batchRows.Children.Add(grid);
    }

    private void RenderUafDashboard(string? dir,string roundDir,int index,int total,bool running,bool pending,bool done,bool discarded,JObject? plan,JObject? state,JObject? board,List<string> history,int[] wins,int outings,int turn,int? hp,int? points)
    {
        if(homeColumns==null)return;
        bool saved=dir!=null&&plan!=null;
        bool between=saved&&done&&pending&&!running&&index<total;
        int n=saved?Math.Clamp(done?78:turn+1,1,78):0;
        string strategy=UafRunOptions.DisplayStrategy(plan.Str("strategy_id"),plan.Str("strategy"))??"";
        if(!string.IsNullOrWhiteSpace(strategy)&&strategy.StartsWith("N",StringComparison.Ordinal))
            strategy=(plan.Str("mode")=="parent"?"历战种马 ":"战马 ")+strategy;
        var series=dir!=null?ReadJsonShared(Path.Combine(dir,"series.json"))?.Obj("career_batch"):null;
        int completed=OverviewNumber(series?["completed"])??Math.Max(0,done?index:index-1);
        int remaining=Math.Max(0,total-completed);
        var label=plan.Str("label");
        homeHeading.Text=saved?$"{(string.IsNullOrWhiteSpace(label)?strategy:label)}　/　{total} 局连跑":CurrentPresetLabel;
        dashState.Text=discarded?"已归档":between?"●  局间暂停":done&&!running?"●  已完成":"●  "+stateText.Text;
        dashCount.Text=saved?$"第 {index} / {total} 局"+(done?" · 已完成":""):"尚未开始";
        dashName.Text=saved?$"{plan.Str("name")}  （{plan.Str("outfit")}）":"等待开始育成";
        var phase=n<=0?"开局准备":n>72?"URA 总决赛":n<=12?"出道前":
            new[]{"初级","经典级","资深级"}[(n-1)/24]+$" {(n-1)%24/2+1} 月"+(n%2==1?"上半月":"下半月");
        dashCaption.Text=saved?$"UAF　·　{strategy}　·　{phase}":"UAF　·　"+CurrentPresetLabel;
        dashTurn.Text=$"━  第 {n} / 78 回合";
        dashLuck.Text="本局胡度  "+(liveScores.Count>0?realtimeLuckCardScore.Text:"—");
        dashRecent.Text=liveScores.Count>1?realtimeLuckRecentTag.Text:"";
        dashMessage.Text=between?$"已返回主页，剩余 {remaining} 局。点「继续本轮」从第 {index+1} 局开始。":
            discarded?"本轮已归档，保留游戏存档和复盘。":done?"已确认返回主页。":!saved?"在育成配置中选择马娘和卡组。":action.Text;
        runTrend.IsVisible=true;
        runTrend.Update(n,liveScores);
        SetFace(between||(!running&&pending)?"paused":done?"positive":running?"steady":"idle");
        JObject? observed=saved?lastDashStats:null;
        if((observed==null || done) && state?["stats"] is JArray finalStats && finalStats.Count==5 && finalStats.All(x=>x.Type==JTokenType.Integer))
            observed=new JObject(DashStatKeys.Select((key,i)=>new JProperty(key,finalStats[i])));
        FillStats(observed,plan?.SelectToken("profile.target") as JArray);
        dashMeet.Text=wins.Length>0?$"大赛 {wins.Sum()} / {15*wins.Length} 胜":"大赛待开赛";
        ToolTip.SetTip(dashMeet,string.Join(" / ",wins));
        int? finalPoints=state?["skills_done"]?.Value<bool>()==true?(int?)state["remaining_pt"]:null;
        int? cap=(int?)board?.SelectToken("board.max_vital");
        dashLabels[0].Text=done?"末次体力":"体力";
        dashLabels[1].Text=finalPoints.HasValue?"学技后剩余":"技能点";
        dashLabels[2].Text="凉花外出";
        dashNumber[0].Text=hp.HasValue?hp.ToString()+(cap>0?$" / {cap}":""):"—";
        dashNumber[1].Text=(finalPoints??points) is int pt?$"{pt:N0} Pt":"—";
        dashNumber[2].Text=saved?$"{outings} / 5 次":"—";
        dashDaily.Text=$"今日最胡 {realtimeLuckDailyBestText.Text}　·　最拉 {realtimeLuckDailyWorstText.Text}";
        FillNews(history);
        dashBatch.Text=saved?$"已完成 {completed} / {total} 局":"待开始";
        string key=$"uaf|{dir}|{index}|{n}|{completed}|{total}|{done}|{running}|{pending}|{discarded}|{stateText.Text}|{afterHome.Content}";
        if(key!=lastBatchLayout){
            lastBatchLayout=key;
            batchRows.Children.Clear();
            if(!saved)batchRows.Children.Add(DashText("暂无批次记录",13,PacerPolishTheme.Sub));
            else{
                if(index>1) BatchRow(index==2?"1":$"1–{index-1}","此前已完成",$"共 {index-1} 局","已结算",false);
                BatchRow(index.ToString(),done?"本局已完成":discarded?"本局已归档":"当前局",$"{n} / 78 回合",done?"已回主页":discarded?"已归档":stateText.Text??"",true);
                if(total>index){
                    bool wait=between||!running||afterHome.Content?.ToString()=="取消局间暂停";
                    BatchRow(index+1==total?total.ToString():$"{index+1}–{total}",discarded?"已取消":$"待育成 {total-index} 局",
                        discarded?"本轮已结束":wait?"等待手动继续":"本局结束后自动接续",discarded?"已结束":"待开始",false);
                }
            }
        }
        dashSpent.Text=series==null?"":$"本批已用补给　{series.Value<int?>("tp_items_used")??0} 瓶体力药 · {series.Value<int?>("carrots_used")??0} 萝卜";
        runtimeCard.IsVisible=false;
        if(dashboardDiagnostics!=null)dashboardDiagnostics.Header="截图通道与检测工具";
        SetOverviewActionStyle(start,!running&&!pending);
        SetOverviewActionStyle(resumeWorkflowSnapshot,pending&&!running);
    }

    private void RenderOtherDashboard()
    {
        if(homeColumns==null)return;
        homeHeading.Text=CurrentPresetLabel;
        dashState.Text="●  "+stateText.Text;
        dashCount.Text=overviewProgress.Text;
        dashName.Text=career.Text??"凯旋门";
        dashCaption.Text=date.Text;
        dashTurn.Text="━  回合 "+overviewTurnValue.Text;
        dashLuck.Text=realtimeLuckTitle.Text+"  "+realtimeLuckCardScore.Text;
        dashRecent.Text=realtimeLuckRecentTag.Text;
        dashMessage.Text=currentStep.IsVisible?currentStep.Text:action.Text;
        runTrend.IsVisible=true;
        runTrend.Update(Math.Clamp(lastDashTurn,0,Math.Max(lastDashTotal,1)),noCurve,lastDashTotal);
        SetFace("steady");
        FillStats(lastDashStats,null);
        dashMeet.Text=realtimeLuckStateTag.Text;
        dashDaily.Text=$"今日最胡 {realtimeLuckDailyBestText.Text}　·　最拉 {realtimeLuckDailyWorstText.Text}";
        dashLabels[0].Text="体力";dashLabels[1].Text="技能点";dashLabels[2].Text="状态";
        dashNumber[0].Text=OverviewNumber(lastDashStats?["vital"])?.ToString()??"—";
        dashNumber[1].Text=OverviewNumber(lastDashStats?["skill_pt"])?.ToString()??"—";
        dashNumber[2].Text=stateText.Text;
        FillNews((log.Text??"").Split('\n').TakeLast(6));
        runtimeCard.IsVisible=true;
        if(dashboardDiagnostics!=null)dashboardDiagnostics.Header="运行详情与检测工具";
        string key="larc|"+overviewProgress.Text+overviewEquipment.Text+stateText.Text;
        dashBatch.Text="凯旋门";dashSpent.Text="";
        if(key!=lastBatchLayout){
            lastBatchLayout=key;batchRows.Children.Clear();
            BatchRow("•",overviewProgress.Text??"当前批次",overviewEquipment.Text??"",stateText.Text??"",true);
        }
    }

    private sealed class HomeLandscape:Control
    {
        public override void Render(DrawingContext dc)
        {
            base.Render(dc);
            double w=Bounds.Width,h=Bounds.Height;
            if(w<580||h<50)return;
            var tint=new LinearGradientBrush{StartPoint=new RelativePoint(0,.5,RelativeUnit.Relative),EndPoint=new RelativePoint(1,.5,RelativeUnit.Relative),
                GradientStops=new GradientStops{new(Color.Parse("#003E77F2"),0),new(Color.Parse("#403E77F2"),1)}};
            var hills=new StreamGeometry();
            using(var p=hills.Open()){
                p.BeginFigure(new Point(w*.51,h),true);
                p.CubicBezierTo(new Point(w*.7,h*.53),new Point(w*.81,h*.87),new Point(w,h*.47));
                p.LineTo(new Point(w,h));p.EndFigure(true);
            }
            dc.DrawGeometry(tint,null,hills);
            var white=new Pen(Brush.Parse("#AAFFFFFF"),3);
            for(int i=0;i<2;i++)dc.DrawLine(white,new Point(w*.65,h+18*i),new Point(w,h*.7+18*i));
            for(int i=1;i<8;i++){
                double x=w*(.65+i*.048),y=h*(1-i*.041);
                dc.DrawLine(white,new Point(x,y),new Point(x,h));
            }
            foreach(var (x,y,r) in new[]{(.695,.25,6),(.73,.16,9),(.94,.18,6),(.97,.33,9)}){
                dc.DrawLine(white,new Point(w*x-r,h*y),new Point(w*x+r,h*y));
                dc.DrawLine(white,new Point(w*x,h*y-r),new Point(w*x,h*y+r));
            }
        }
    }
}
