using System;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;

namespace UmaCutPanel;

internal sealed partial class PacerCenterLayout
{
    private static Grid WithPlanReview(Grid hub, UmaWorkflowLibraryView view, Action<int> select)
    {
        var outer=new Grid{Name="PacerPlansWorkspace",ColumnDefinitions=new("*,0"),RowDefinitions=new("Auto,*")};
        Grid.SetRow(hub,1);outer.Children.Add(hub);
        var rail=new StackPanel{Spacing=10};
        var aside=new ScrollViewer{Name="PlanReviewRail",Content=rail,
            Margin=new Thickness(0,18,14,10),HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
        Grid.SetColumn(aside,1);Grid.SetRowSpan(aside,2);outer.Children.Add(aside);
        var stripText=PacerPolishTheme.TextBlock("",13);
        stripText.Name="PlanReviewStatus";
        stripText.TextWrapping=TextWrapping.NoWrap;
        stripText.TextTrimming=TextTrimming.CharacterEllipsis;
        var open=new Button{Name="OpenPlanReview",Content="本轮检查 ›",Padding=new Thickness(10,3),MinHeight=27};
        PacerPolishTheme.Secondary(open);
        var dock=new DockPanel{LastChildFill=true};DockPanel.SetDock(open,Dock.Right);
        dock.Children.Add(open);dock.Children.Add(stripText);
        var strip=PacerPolishTheme.Card(dock,8);
        strip.Name="PlanReviewStrip";strip.Margin=new Thickness(18,10,18,0);
        outer.Children.Add(strip);
        var popup=new Flyout{Placement=PlacementMode.BottomEdgeAlignedRight};
        var details=new StackPanel{Spacing=8};
        PacerPolishTheme.Install(details);
        popup.Content=new ScrollViewer {Content=details,Width=283,MaxHeight=395,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled};
        open.Flyout=popup;

        static TextBlock Heading(string label,string color=PacerPolishTheme.Text)
        {
            var title=PacerPolishTheme.TextBlock(label,14,color);
            title.FontWeight=FontWeight.SemiBold;
            return title;
        }
        void Draw(StackPanel host,UmaWorkflowLibraryView.ReviewData data)
        {
            host.Children.Clear();
            var status=new StackPanel {Spacing=6,Children={
                Heading(data.Title,data.Warn?PacerPolishTheme.Warn:PacerPolishTheme.Accent),
                PacerPolishTheme.TextBlock(data.Name,14),PacerPolishTheme.TextBlock(data.Detail,12,PacerPolishTheme.Sub)}};
            var heading=PacerPolishTheme.Card(status,14);
            PacerPolishTheme.Bind(heading,Border.BackgroundProperty,data.Warn?PacerPolishTheme.WarnSoft:PacerPolishTheme.AccentSoft);
            host.Children.Add(heading);
            void Group(string title,UmaWorkflowLibraryView.PlanLine[] rows,bool costs)
            {
                if(rows.Length==0)return;
                var body=new StackPanel{Spacing=6,Children={Heading(title)}};
                foreach(var row in rows)
                {
                    if(row.Details is { } goals)
                    {
                        var lines=new StackPanel{Spacing=5};
                        foreach(var goal in goals)
                        {
                            var line=PacerPolishTheme.TextBlock(goal,12,PacerPolishTheme.Sub);
                            line.TextWrapping=TextWrapping.Wrap;
                            lines.Children.Add(line);
                        }
                        body.Children.Add(new Expander{Name="PlanPersonalGoals",Header=row.Title+" · "+row.Value,
                            HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Stretch,
                            Content=lines,Padding=new Thickness(4,6)});
                        continue;
                    }
                    var key=PacerPolishTheme.TextBlock(row.Title,13,PacerPolishTheme.Sub);
                    var value=PacerPolishTheme.TextBlock(row.Value,13);
                    value.TextAlignment=TextAlignment.Right;value.HorizontalAlignment=HorizontalAlignment.Stretch;
                    value.TextWrapping=TextWrapping.Wrap;
                    var grid=new Grid {ColumnDefinitions=new("Auto,*"),ColumnSpacing=8,Children={key,value}};
                    Grid.SetColumn(value,1);
                    if(row.Section<0)
                    {
                        body.Children.Add(grid);
                        continue;
                    }
                    var link=new Button {Content=grid,HorizontalAlignment=HorizontalAlignment.Stretch,
                        HorizontalContentAlignment=HorizontalAlignment.Stretch,MinHeight=27,Padding=new Thickness(0,3),
                        BorderThickness=new Thickness(0),Background=Brushes.Transparent,CornerRadius=new CornerRadius(4)};
                    // The button template sizes content to the text even with Stretch.
                    link.SizeChanged+=(_,e)=>grid.Width=e.NewSize.Width;
                    ToolTip.SetTip(link,row.Title+" · "+row.Value+"　点击查看");
                    link.Click+=(_,_)=>{popup.Hide();select(row.Section);};
                    body.Children.Add(link);
                }
                if(costs&&view.SelectedModeId=="parent_career")
                    body.Children.Add(PacerPolishTheme.TextBlock("重抽按每局计算，开局体力另计。",12,PacerPolishTheme.Mute));
                host.Children.Add(PacerPolishTheme.Card(body,14));
            }
            Group("方案概要",data.Plan,false);
            Group("资源使用",data.Resources,true);
        }
        IDisposable? outline=null;
        bool? warned=null;
        void Update()
        {
            var info=view.ReviewPlan();
            var detail=info.Title+"   ·   "+info.Cost;
            stripText.Text=detail;ToolTip.SetTip(stripText,info.Name+"\n"+detail);
            if(info.Warn!=warned){
                outline?.Dispose();
                outline=strip.Bind(Border.BorderBrushProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension(
                    info.Warn?PacerPolishTheme.Warn:PacerPolishTheme.Line));
                warned=info.Warn;
            }
            if(aside.IsVisible)Draw(rail,info);
        }
        popup.Opening+=(_,_)=>Draw(details,view.ReviewPlan());
        bool? wasWide=null;
        void Reflow()
        {
            var wide=outer.Bounds.Width>=1180;
            if(wasWide==wide)return;
            wasWide=wide;
            aside.IsVisible=wide;
            strip.IsVisible=!wide;
            outer.ColumnDefinitions=new(wide?"*,296":"*,0");
            if(wide)popup.Hide();
            Update();
        }
        view.SelectionChanged+=Update;
        view.PolishDirtyChanged+=Update;
        outer.SizeChanged+=(_,_)=>Reflow();
        outer.Loaded+=(_,_)=>{view.ShowReviewPanel(true);Reflow();};
        outer.Unloaded+=(_,_)=>view.ShowReviewPanel(false);
        Reflow();
        return outer;
    }
}
