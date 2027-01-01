using System;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Globalization;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private readonly Button afterHome=new(){Name="PacerPauseAfterHome",Content="本局后暂停",IsVisible=false};
    private readonly Button endUaf=new(){Name="PacerEndSeries",Content="结束本轮",IsVisible=false};
    private bool endingFromRun;
    private readonly List<(int Turn,double Value)> liveScores=new();
    private readonly TurnPlot runTrend=new(){Name="PacerTurnLuck",IsVisible=false};
    private static string BoundaryMarker(string dir,int n)=>Path.Combine(dir,$"pause-after-{n}.flag");

    private void ToggleHomePause()
    {
        if(!IsUafScenario||uafActiveRun is not string dir||uafProcess==null||endingFromRun)return;
        try
        {
            var current=context();
            if(dir!=FindUafRun(current.Endpoint,out var pending)||!pending)return;
            var (_,n,max)=CareerRunProgress.Location(dir);
            if(n>=max)return;
            var marker=BoundaryMarker(dir,n);
            if(File.Exists(marker))File.Delete(marker);
            else File.WriteAllText(marker,"pause");
            Render(current);
        }
        catch(Exception e){hint.Text="未能更改局间暂停设置。"+e.Message;}
    }

    private async Task EndRunningSeries()
    {
        if (endingFromRun || !IsUafScenario || uafProcess==null || uafActiveRun is not string dir ||
            TopLevel.GetTopLevel(this) is not Window owner)return;
        var proc=uafProcess;
        var target=ArchiveTarget(dir,context().Endpoint);
        if(target==null){hint.Text="本局正在切换，稍后再试。";return;}
        endingFromRun=true;
        try
        {
            if(!await SharedSkillWorkspace.Confirm(owner,"结束本轮 UAF？",
                $"当前为第 {target.Round} / {target.Total} 局。停止脚本并归档本轮后，无法从面板继续这批。游戏存档和复盘都会保留，本局不计完成。要留着本轮稍后继续，请取消后点暂停。",
                "确认结束本轮"))return;
            if(!IsUafScenario||uafProcess!=proc||uafActiveRun!=dir||ArchiveTarget(dir,context().Endpoint)!=target)return;
            PauseUafFromOverview();
            // Wait only for the same owner to release the device. No hard kill or unverified archive.
            var until=DateTime.UtcNow.AddSeconds(12);
            while(uafProcess==proc && DateTime.UtcNow<until)await Task.Delay(160);
            await Refresh();
            if(uafProcess!=null||!ArchiveIdle(context())||!Equals(stop.Tag,target))
            {
                hint.Text="已请求暂停，尚未归档。请等设备空闲后再点结束本轮。";
                return;
            }
            await ArchiveVerifiedBatch(RunArchiveAsync,target);
        }
        catch(Exception e){hint.Text="未能确认归档，请检查本轮状态。"+e.Message;}
        finally{endingFromRun=false;Render(context());}
    }

        private sealed class TurnPlot:Control
        {
            private static readonly Pen Future=new(Brush.Parse("#5090A1BD"),4);
            private static readonly Pen Progress=new(Brush.Parse("#3972F2"),4);
            private static readonly Pen Luck=new(Brush.Parse("#00A68E"),2);
            private (int Turn,double Value)[] data=[];
            private int current,limit=78;
            public TurnPlot()
            {
                Height=85;
                PointerMoved+=(_,e)=>{
                    if(Bounds.Width<20)return;
                    int round=Math.Clamp((int)Math.Round((e.GetPosition(this).X-10)*(limit-1)/(Bounds.Width-20))+1,1,limit);
                    int i=Array.FindIndex(data,x=>x.Turn==round);
                    ToolTip.SetTip(this,$"第 {round} 回合 · "+(i>=0?$"胡度 {data[i].Value:+0.0;-0.0;0.0}":round>current?"未到达":"无训练观测"));
                };
            }
            public void Update(int turn,List<(int Turn,double Value)> src,int total=78)
            {
                if(current==turn && limit==total && data.SequenceEqual(src))return;limit=Math.Max(2,total);
                current=turn; data=src.ToArray(); InvalidateVisual();
            }
            public override void Render(DrawingContext dc)
            {
                base.Render(dc);
                if(Bounds.Width<70)return;
                dc.DrawRectangle(Brushes.Transparent,null,new Rect(Bounds.Size));
                double X(int t)=>10+(Bounds.Width-20)*(t-1)/(limit-1);
                double scale=28/Math.Max(6,data.Select(x=>Math.Abs(x.Value)).DefaultIfEmpty(0).Max());
                var gridPen=new Pen(Brush.Parse("#386C90AD"),1,dashStyle:DashStyle.Dash);
                foreach(int m in new[]{12,24,36,48,60,72})if(m<limit)dc.DrawLine(gridPen,new Point(X(m),5),new Point(X(m),61));
                if(current>0)dc.DrawLine(new Pen(Brush.Parse("#76518FFF"),1,dashStyle:DashStyle.Dash),new Point(X(current),2),new Point(X(current),61));
                dc.DrawLine(Future,new Point(10,34),new Point(X(limit),34));
                if(current>0)dc.DrawLine(Progress,new Point(10,34),new Point(X(Math.Max(1,current)),34));
                if(current>0)dc.DrawEllipse(Progress.Brush,null,new Point(X(Math.Max(1,current)),34),4,4);
                Point? last=null;
                foreach(var sample in data)
                {
                    if(sample.Turn<1||sample.Turn>current)continue;
                    var point=new Point(X(sample.Turn),34-sample.Value*scale);
                    if(last is Point p)dc.DrawLine(Luck,p,point);
                    last=point;
                }
                if(last is Point tip)dc.DrawEllipse(Luck.Brush,null,tip,3,3);
                int[] marks=Bounds.Width<335?[1,24,48,limit]:[1,12,24,36,48,60,72,limit];
                foreach(var n in marks.Where(t=>t<=limit).Distinct())
                {
                    var text=new FormattedText(n.ToString(),CultureInfo.CurrentCulture,FlowDirection.LeftToRight,Typeface.Default,11,Brush.Parse("#7286A4"));
                    dc.DrawText(text,new Point(X(n)-text.Width/2,62));
                }
            }
        }

}
