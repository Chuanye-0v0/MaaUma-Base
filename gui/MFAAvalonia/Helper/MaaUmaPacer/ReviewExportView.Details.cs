using System;
using System.Linq;
using System.IO;
using System.Text;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace UmaCutPanel;

internal sealed partial class ReviewExportView
{
    private static TextBlock Heading(string label,double size=16,string color=T.Text)
    {
        var text=T.TextBlock(label,size,color);
        text.FontWeight=FontWeight.SemiBold;
        return text;
    }

    private static ScrollViewer Scroll(string name,Control content) => new() {
        Name=name,Content=content,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
        VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalContentAlignment=HorizontalAlignment.Stretch
    };

    private static Border Badge(string text,string color=T.Accent,string surface=T.AccentSoft)
    {
        var tag=new Border {CornerRadius=new CornerRadius(5),Padding=new Thickness(7,3),Child=Heading(text,12,color),
            VerticalAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Left};
        T.Bind(tag,Border.BackgroundProperty,surface);
        return tag;
    }

    private static Control Empty(string title,string hint) => new StackPanel{
        Spacing=8,VerticalAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Center,
        Margin=new Thickness(22),Children={Heading(title,17),T.TextBlock(hint,13,T.Sub)}
    };

    private static Control RecordRow(ReviewRun? item)
    {
        if(item==null)return new TextBlock();
        var head=new StackPanel{Orientation=Orientation.Horizontal,Spacing=8};
        head.Children.Add(item.Uaf?Badge(item.Scenario):Badge(item.Scenario,T.Sub,T.Panel2));
        head.Children.Add(T.TextBlock(item.Started?.ToString("MM-dd HH:mm")??"时间未知",12,T.Sub));
        if(item.Round.Length>0)head.Children.Add(T.TextBlock(item.Round,12,T.Sub));
        var info=new StackPanel{Margin=new Thickness(2,6),Spacing=6};
        info.Children.Add(head);
        var text=Heading(item.Title,14);
        text.MaxLines=2;text.TextTrimming=TextTrimming.CharacterEllipsis;
        ToolTip.SetTip(text,item.Title);
        info.Children.Add(text);
        info.Children.Add(T.TextBlock(item.Status,12,item.Status=="已完成"?T.Ok:T.Sub));
        return info;
    }

    private static int SkillCount(CareerReviewData data) =>
        data.Skills.OfType<JObject>().Sum(b=>(b["skills"] as JArray)?.Count??0);

    private void ShowRun(ReviewRun run,CareerReviewData data)
    {
        var wrapper=new Grid{Name="ReviewDetailBody",RowDefinitions=new("Auto,Auto,*"),RowSpacing=12};
        var summary=new StackPanel{Spacing=6};
        var label=new DockPanel{LastChildFill=true};
        var state=run.Status=="已完成"?Badge(run.Status,T.Ok,T.OkSoft):Badge(run.Status,T.Sub,T.Panel2);
        DockPanel.SetDock(state,Dock.Right);
        label.Children.Add(state);
        label.Children.Add(Heading(run.Title,20));
        summary.Children.Add(label);
        var strategy=UafRunOptions.DisplayStrategy(run.Strategy,run.Strategy?.Split('.').ElementAtOrDefault(1)?.ToUpperInvariant());
        if(strategy is {Length:3} && strategy.StartsWith("R6",StringComparison.Ordinal))strategy=strategy.Insert(2,".");
        var turns=data.Turns.OfType<JObject>().Select(r=>(int?)r["turn"]).Where(n=>n>0).Distinct().Count();
        var meta=new[]{run.Scenario,strategy,run.Started?.ToString("yyyy-MM-dd HH:mm"),run.Round,turns>0?$"{turns} 回合":null};
        summary.Children.Add(T.TextBlock(string.Join("   ·   ",meta.Where(x=>!string.IsNullOrEmpty(x))),13,T.Sub));
        if(!string.IsNullOrWhiteSpace(data.Warning))summary.Children.Add(T.TextBlock(data.Warning,13,T.Warn));
        var header=new DockPanel{LastChildFill=true};
        if(sendReview!=null){
            var submit=new Button{Name="PrepareFeedback",Content="提交复盘",Margin=new Thickness(10,0,0,0),
                VerticalAlignment=VerticalAlignment.Center};
            T.Secondary(submit);
            submit.Click+=(_,_)=>PreviewSubmission(run,data);
            DockPanel.SetDock(submit,Dock.Right);
            header.Children.Add(submit);
        }
        header.Children.Add(summary);
        wrapper.Children.Add(T.Card(header,16));
        var tabs=new WrapPanel {Name="ReviewTabs"};
        var surface=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch,
            VerticalContentAlignment=VerticalAlignment.Stretch};
        Grid.SetRow(tabs,1);Grid.SetRow(surface,2);
        wrapper.Children.Add(tabs);wrapper.Children.Add(surface);
        string[] labels=["回合记录",$"已学技能  {SkillCount(data)}",$"因子对比  {data.Factors.Length}",run.Uaf?"导出":"导出与试算"];
        string[] keys=["Turns","Skills","Factors","Tools"];
        var visible=StrategyPackCatalog.IsSessionLaunch?3:4;
        void Select(int value)
        {
            page=value;
            tabs.Children.Clear();
            for(int i=0;i<visible;i++)
            {
                int index=i;
                var button=new Button{Name="ReviewTab"+keys[i],Content=labels[i],Margin=new Thickness(0,0,7,4)};
                if(i==value)T.Primary(button);else T.Secondary(button);
                button.Padding=new Thickness(12,5);button.MinHeight=31;button.FontSize=14;
                button.Click+=(_,_)=>Select(index);
                tabs.Children.Add(button);
            }
            if(value==3){
                if(tools.Parent is Border parent)parent.Child=null;
                surface.Content=Scroll("ReviewExportScroll",T.Card(tools));
            }else surface.Content=value switch { 1=>Skills(data),2=>Factors(data),_=>Turns(data) };
        }
        Select(Math.Min(page,visible-1));
        detail.Content=wrapper;
    }

    private static Control Turns(CareerReviewData data)
    {
        if(data.Turns.Count==0)return Empty("暂无回合明细","这局没有可读取的行动回执。");
        var grid=new Grid{RowDefinitions=new("Auto,*"),RowSpacing=8};
        var filter=new ComboBox{Name="ReviewTurnKind",MinWidth=118,SelectedIndex=0};
        filter.ItemsSource=new[]{"全部操作"}.Concat(data.Turns.OfType<JObject>()
            .Select(t=>(string?)t["kind"]??"其他").Distinct()).ToArray();
        filter.SelectedIndex=0;
        var search=new TextBox{Name="ReviewTurnSearch",Watermark="查回合、事件、选项或训练"};
        var bar=new Grid{ColumnDefinitions=new("Auto,*"),ColumnSpacing=8};
        bar.Children.Add(filter);Grid.SetColumn(search,1);bar.Children.Add(search);grid.Children.Add(bar);
        var list=new ListBox{Name="ReviewTurnRows",Background=Brushes.Transparent,BorderThickness=new Thickness(0),
            Padding=new Thickness(0),Focusable=false};
        ScrollViewer.SetHorizontalScrollBarVisibility(list,ScrollBarVisibility.Disabled);
        list.ItemTemplate=new Avalonia.Controls.Templates.FuncDataTemplate<JObject>((r,_)=>{
            if(r==null)return new TextBlock();
            var kind=(string?)r["kind"]??"其他";
            var group=new Grid{ColumnDefinitions=new("68,Auto,*"),ColumnSpacing=10,Margin=new Thickness(0,5)};
            var turn=(int?)r["turn"];
            var stamp=new StackPanel{Spacing=3,VerticalAlignment=VerticalAlignment.Center};
            stamp.Children.Add(Heading(turn.HasValue?$"第 {turn} 回合":"其他",12,T.Sub));
            if((string?)r["time"] is string time && time.Length>0)stamp.Children.Add(T.TextBlock(time,12,T.Mute));
            var tag=kind switch {"训练"=>Badge(kind), "比赛"=>Badge(kind,T.Warn,T.WarnSoft),
                "事件"=>Badge(kind,T.Ok,T.OkSoft),_=>Badge(kind,T.Sub,T.Panel2)};
            var text=new StackPanel{Spacing=3};
            text.Children.Add(Heading((string?)r["title"]??kind,14));
            if((string?)r["detail"] is string line&&line.Length>0)text.Children.Add(T.TextBlock(line,13,T.Sub));
            group.Children.Add(stamp);Grid.SetColumn(tag,1);group.Children.Add(tag);
            Grid.SetColumn(text,2);group.Children.Add(text);
            return group;
        });
        var empty=T.TextBlock("没有匹配的操作，试试其他关键词。",14,T.Sub);
        Grid.SetRow(list,1);Grid.SetRow(empty,1);grid.Children.Add(list);grid.Children.Add(empty);
        void Filter(){
            var term=search.Text?.Trim()??"";
            var records=data.Turns.OfType<JObject>().Where(r=>
                (filter.SelectedIndex<=0||(string?)r["kind"]==filter.SelectedItem as string)
                && (term.Length==0 || (int.TryParse(term,out var n)?(int?)r["turn"]==n:
                    $"{r["title"]} {r["detail"]} {r["kind"]} {r["time"]}".Contains(term,StringComparison.OrdinalIgnoreCase)))).ToArray();
            list.ItemsSource=records;
            empty.IsVisible=records.Length==0;
            if(records.Length>0)list.ScrollIntoView(records[0]);
        }
        filter.SelectionChanged+=(_,_)=>Filter();
        search.TextChanged+=(_,_)=>Filter();Filter();
        return T.Card(grid,12);
    }

    private static string BatchSummary(JObject batch)
    {
        var balance=batch["remaining"]!=null?$"　余 {batch["remaining"]} Pt":"";
        return (batch["spent"]!=null?$"消耗 {batch["spent"]} Pt":"")+balance;
    }

    private static Control Skills(CareerReviewData data)
    {
        if(data.Skills.Count==0)return Empty("暂无学技回执","没有已确认的购买明细，技能清单不会当作已学技能。");
        var body=new StackPanel{Spacing=12};
        var batches=data.Skills.OfType<JObject>().ToArray();
        var sum=batches.Sum(b=>(long?)b["spent"]??0);
        body.Children.Add(T.TextBlock($"{batches.Length} 批，共学 {SkillCount(data)} 项 · 实际花费 {sum} Pt",14,T.Sub));
        foreach(var batch in data.Skills.OfType<JObject>()){
            var stack=new StackPanel {Spacing=10};
            var title=new WrapPanel{Children={Heading($"{batch["label"]}　",16),T.TextBlock(BatchSummary(batch),14,T.Sub)}};
            stack.Children.Add(title);
            var chips=new WrapPanel();
            foreach(var skill in (batch["skills"] as JArray??[]).OfType<JObject>()){
                var row=new StackPanel{Spacing=7,Orientation=Orientation.Horizontal};
                if((string?)skill["id"] is string id){
                    var icon=SharedSkillAssets.Icon(id,24);
                    if(icon.Source!=null)row.Children.Add(icon);
                }
                var name=T.TextBlock((string?)skill["name"]??"未识别",14);name.MaxWidth=230;
                row.Children.Add(name);
                if((int?)skill["cost"] is int points)row.Children.Add(T.TextBlock($"{points} Pt",12,T.Sub));
                chips.Children.Add(Chip(row));
            }
            stack.Children.Add(chips);
            if((string?)batch["note"] is string note&&note.Length>0)stack.Children.Add(T.TextBlock(note,13,T.Sub));
            body.Children.Add(T.Card(stack,15));
        }
        return Scroll("ReviewSkillRows",body);
    }

    private static Border Chip(Control content)
    {
        var chip=new Border {CornerRadius=new CornerRadius(6),Padding=new Thickness(9,6),
            Margin=new Thickness(0,0,7,7),Child=content};
        T.Bind(chip,Border.BackgroundProperty,T.Panel2);
        return chip;
    }

    private static Control Factors(CareerReviewData data)
    {
        if(data.Factors.Length==0)return Empty("暂无因子结果",data.FactorNote);
        var body=new StackPanel{Spacing=12};
        var scroll=Scroll("ReviewFactorRows",body);
        var headerPanel=new StackPanel{Spacing=7};
        var jumps=new WrapPanel{Name="FactorScoreIndex"};
        headerPanel.Children.Add(T.TextBlock(data.FactorNote,14,T.Sub));
        if(data.Factors.Length>1)headerPanel.Children.Add(jumps);
        var anchors=new System.Collections.Generic.Dictionary<FactorGroup,Border>();
        foreach(var group in data.Factors){
            var stack=new StackPanel{Spacing=10};
            var header=new DockPanel();
            var total=Heading(group.Total,18,group.Selected?T.Accent:T.Text);
            DockPanel.SetDock(total,Dock.Right);
            header.Children.Add(total);
            var left=new StackPanel{Spacing=10,Orientation=Orientation.Horizontal};
            left.Children.Add(group.Selected?Badge("保留",T.Ok,T.OkSoft):data.Factors.Any(g=>g.Selected)?
                Badge("放弃",T.Sub,T.Panel2):Badge("记录",T.Sub,T.Panel2));
            left.Children.Add(Heading(group.Label));
            header.Children.Add(left);
            stack.Children.Add(header);
            var chips=new WrapPanel();
            foreach(var factor in group.Rows){
                var row=new StackPanel{Spacing=6,Orientation=Orientation.Horizontal};
                var color=factor.Color switch {"blue"=>T.Accent,"pink"=>T.Bad,"green"=>T.Ok,_=>T.Sub};
                row.Children.Add(Heading(factor.Stars>0?$"{factor.Stars}★":"?★",13,color));
                var name=T.TextBlock(factor.Name,14);name.MaxWidth=195;row.Children.Add(name);
                if(factor.Points is double points)row.Children.Add(Heading($"{points:+0.####;-0.####;0}",13,T.Accent));
                chips.Children.Add(Chip(row));
            }
            if(group.Rows.Length==0)stack.Children.Add(T.TextBlock("本组记录不完整，无法还原明细。",13,T.Sub));
            else stack.Children.Add(chips);
            var card=T.Card(stack,15);
            if(group.Selected)T.Bind(card,Border.BorderBrushProperty,T.Accent);
            anchors[group]=card;
            body.Children.Add(card);
        }
        foreach(var group in data.Factors.OrderBy(g=>g.Roll)){
            var btn=new Button{Name="FactorJump"+(group.Roll?.ToString()??"Unknown"),
                Content=(group.Roll is >0?$"第 {group.Roll} 抽":group.Label)+"  "+group.Total+(group.Selected?"  ✓":""),
                Margin=new Thickness(0,0,7,4)};
            if(group.Selected)T.Primary(btn);else T.Secondary(btn);
            btn.Padding=new Thickness(9,4);btn.FontSize=13;btn.MinHeight=28;
            btn.Click+=(_,_)=>scroll.Offset=new Vector(0,Math.Max(0,anchors[group].Bounds.Y));
            jumps.Children.Add(btn);
        }
        var panel=new Grid{RowDefinitions=new("Auto,*"),RowSpacing=6};
        panel.Children.Add(headerPanel);
        Grid.SetRow(scroll,1);panel.Children.Add(scroll);
        return panel;
    }

    private string WriteTextReview(ReviewRun run,CareerReviewData data)
    {
        string name=run.Started?.ToString("yyyyMMdd-HHmmss")??"history";
        var folder=Path.Combine(packageRoot,"runs","reviews");
        Directory.CreateDirectory(folder);
        var file=Path.Combine(folder,$"uaf-{name}-{run.Index}-{DateTime.Now:yyyyMMddHHmmssfff}.txt");
        using var stream=new FileStream(file,FileMode.CreateNew,FileAccess.Write,FileShare.None);
        using var text=new StreamWriter(stream,new UTF8Encoding(true));
        text.WriteLine($"{run.Scenario} · {run.Title}　{run.Started:yyyy-MM-dd HH:mm}　{run.Round}　{run.Status}");
        if(data.Warning!=null)text.WriteLine(data.Warning);
        text.WriteLine($"\n回合记录（{data.Turns.Count}）");
        foreach(var row in data.Turns.OfType<JObject>())
            text.WriteLine($"{row["time"]}　{row["turn"]}　{row["kind"]}　{row["title"]}　{row["detail"]}");
        text.WriteLine($"\n已学技能（{SkillCount(data)}）");
        foreach(var batch in data.Skills.OfType<JObject>()){
            text.WriteLine($"{batch["label"]}　{BatchSummary(batch)}");
            foreach(var skill in (batch["skills"] as JArray??[]).OfType<JObject>())
                text.WriteLine("  "+skill["name"]+(skill["cost"]!=null?$"　{skill["cost"]} Pt":""));
            if(batch["note"]!=null)text.WriteLine(batch["note"]!.ToString());
        }
        text.WriteLine("\n因子对比　"+data.FactorNote);
        foreach(var g in data.Factors){
            text.WriteLine($"【{(g.Selected?"保留":data.Factors.Any(f=>f.Selected)?"放弃":"记录")}】{g.Label}　{g.Total}");
            text.WriteLine(g.Rows.Length==0?"记录不完整":string.Join("，",g.Rows.Select(r=>$"{r.Stars}★{r.Name}"+
                (r.Points.HasValue?$"={r.Points:0.####}":""))));
        }
        return file;
    }
}
