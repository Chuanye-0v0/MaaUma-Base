using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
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
        const int availableIndex=2;
        string[] labels=["回合记录",$"已学技能  {SkillCount(data)}","可学技能",$"因子对比  {data.Factors.Length}",run.Uaf?"导出":"导出与试算"];
        string[] keys=["Turns","Skills","Available","Factors","Tools"];
        var visible=StrategyPackCatalog.IsSessionLaunch?keys.Length-1:keys.Length;
        var ticket=generation;
        Task<JArray>? scans=null;
        Control? available=null;
        async Task LoadAvailable()
        {
            if(available!=null){surface.Content=available;return;}
            surface.Content=Empty("正在读取可学技能…","仅查看本局已有的扫描记录。");
            try {
                // Keep scans local to this record. Do not add them to exports or feedback.
                scans??=Task.Run(()=>CareerReviewSkills.ReadAvailable(run.Folder??"",run.Uaf));
                var batches=await scans;
                if(ticket!=generation||page!=availableIndex||available!=null)return;
                available=AvailableSkills(batches,data.Skills,out var count);
                if(count>0){
                    labels[availableIndex]=$"可学技能  {count}";
                    ((Button)tabs.Children[availableIndex]).Content=labels[availableIndex];
                }
                surface.Content=available;
            } catch(Exception) {
                if(ticket==generation&&page==availableIndex)
                    surface.Content=Empty("未能读取可学技能","请刷新记录重试。");
            }
        }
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
            if(value==availableIndex){_ = LoadAvailable();return;}
            if(value==keys.Length-1){
                if(tools.Parent is Border parent)parent.Child=null;
                surface.Content=Scroll("ReviewExportScroll",T.Card(tools));
            }else surface.Content=value switch { 1=>Skills(data),3=>Factors(data),_=>Turns(data) };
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
            var group=new Grid{ColumnDefinitions=new("68,Auto,*,Auto"),ColumnSpacing=10,Margin=new Thickness(0,5)};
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
            if(r["inspect"] is not JObject inspect)return group;
            var toggleLabel=T.TextBlock("查看详情 ▾",12,T.Accent);
            toggleLabel.VerticalAlignment=VerticalAlignment.Center;
            Grid.SetColumn(toggleLabel,3);group.Children.Add(toggleLabel);
            var detailBox=new Border{
                IsVisible=false,CornerRadius=new CornerRadius(8),Padding=new Thickness(10,8),
                Margin=new Thickness(68,2,0,6),BorderThickness=new Thickness(1)
            };
            T.Bind(detailBox,Border.BackgroundProperty,T.Panel2);
            T.Bind(detailBox,Border.BorderBrushProperty,T.Line);
            detailBox.Child=BuildTurnInspectPanel(inspect);
            var wrap=new StackPanel{Spacing=2,Children={group,detailBox},Cursor=new Avalonia.Input.Cursor(Avalonia.Input.StandardCursorType.Hand)};
            wrap.Tapped+=(_,_)=>{
                detailBox.IsVisible=!detailBox.IsVisible;
                toggleLabel.Text=detailBox.IsVisible?"收起 ▴":"查看详情 ▾";
            };
            return wrap;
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

    private static Control BuildTurnInspectPanel(JObject inspect)
    {
        var panel=new StackPanel{Spacing=6};
        if((string?)inspect["kind"]=="event")
        {
            var src=(string?)inspect["source"]??"";
            if(src.Length>0)panel.Children.Add(T.TextBlock("决策依据："+src,12,T.Sub));
            foreach(var opt in (inspect["options"] as JArray??[]).OfType<JObject>())
            {
                var chosen=(bool?)opt["chosen"]==true;
                var idx=(int?)opt["index"]??0;
                var txt=(string?)opt["text"]??"";
                var eff=(string?)opt["effect"]??"";
                var sc=opt["score"]?.Type is JTokenType.Float or JTokenType.Integer ? $"{opt["score"]!.Value<double>():0.##}" : "";
                var line=new WrapPanel();
                line.Children.Add(chosen
                    ? Badge($"✓ 第 {idx} 项",T.Ok,T.OkSoft)
                    : Badge($"第 {idx} 项",T.Sub,T.Panel));
                if(sc.Length>0)
                {
                    var scoreTxt=T.TextBlock($"  评分 {sc}",12,chosen?T.Ok:T.Sub);
                    scoreTxt.FontWeight=chosen?FontWeight.SemiBold:FontWeight.Normal;
                    scoreTxt.VerticalAlignment=VerticalAlignment.Center;
                    line.Children.Add(scoreTxt);
                }
                if(txt.Length>0)
                {
                    var body=T.TextBlock("  "+txt,12,T.Text);
                    body.VerticalAlignment=VerticalAlignment.Center;
                    line.Children.Add(body);
                }
                var block=new StackPanel{Spacing=2,Children={line}};
                if(eff.Length>0)
                    block.Children.Add(T.TextBlock("  效果："+eff,12,T.Sub));
                panel.Children.Add(block);
            }
            return panel;
        }

        // Training / turn board inspect
        if(inspect["hud"] is JObject hud)
        {
            var parts=new List<string>();
            if(hud["vital"]!=null&&hud["max_vital"]!=null)parts.Add($"体力 {hud["vital"]}/{hud["max_vital"]}");
            var mood=(string?)hud["mood"]??"";
            if(mood.Length>0)parts.Add($"干劲 {mood}");
            if(inspect["consults"]!=null)parts.Add($"商量余 {inspect["consults"]}");
            if(hud["stats"] is JArray stats && stats.Count>=6)
                parts.Add($"五维 {stats[0]}/{stats[1]}/{stats[2]}/{stats[3]}/{stats[4]} · Pt {stats[5]}");
            if(parts.Count>0)panel.Children.Add(T.TextBlock(string.Join("  ·  ",parts),12,T.Sub));
        }

        var rule=(string?)inspect["rule"]??"";
        var riskLimit=inspect["risk_limit"]?.ToString()??"";
        if(rule.Length>0||riskLimit.Length>0)
            panel.Children.Add(T.TextBlock(
                $"策略：{rule}"+(riskLimit.Length>0?$"  ·  失败率上限 {riskLimit}%":""),12,T.Accent));

        if(inspect["top3"] is JArray top3 && top3.Count>0)
        {
            var row=new WrapPanel();
            row.Children.Add(T.TextBlock("候选 Top 3：",12,T.Sub));
            int rank=1;
            foreach(var item in top3.OfType<JObject>())
            {
                var chosen=(bool?)item["chosen"]==true;
                var chip=chosen
                    ? Badge($"{rank}. {item["label"]}  {item["score"]:0.##}",T.Accent,T.AccentSoft)
                    : Badge($"{rank}. {item["label"]}  {item["score"]:0.##}",T.Sub,T.Panel);
                chip.Margin=new Thickness(0,0,6,3);
                row.Children.Add(chip);
                rank++;
            }
            panel.Children.Add(row);
        }

        if(inspect["tabs"] is JArray tabs && tabs.Count>0)
        {
            string[] statNames=["速","耐","力","毅","智"];
            foreach(var tab in tabs.OfType<JObject>())
            {
                var slotName=(string?)tab["slot_name"]??"";
                var name=(string?)tab["name"]??"";
                var color=(string?)tab["color"]??"";
                var risk=tab["risk"]?.ToString()??"?";
                var lv=tab["level_gain"]?.ToString()??"";
                var hp=tab["hp_delta"]?.ToString()??"";
                var gains=new List<string>();
                if(tab["gain"] is JArray g && g.Count>=6)
                {
                    for(int i=0;i<5;i++)
                        if(g[i].Type==JTokenType.Integer && g[i].Value<int>()>0)
                            gains.Add($"{statNames[i]}+{g[i]}");
                    if(g[5].Type==JTokenType.Integer && g[5].Value<int>()>0)
                        gains.Add($"Pt+{g[5]}");
                }
                var colorDot=color switch{"蓝色"=>"🔵","红色"=>"🔴","黄色"=>"🟡",_=>"⚪"};
                var meta=string.Join(" · ",new[]{
                    gains.Count>0?string.Join(" ",gains):"无增益",
                    lv.Length>0?$"Lv+{lv}":"",
                    $"失败 {risk}%",
                    hp.Length>0?$"体{hp}":""
                }.Where(s=>s.Length>0));
                var cardNames=(tab["cards"] as JArray??[]).OfType<JObject>().Select(c=>{
                    var n=(string?)c["name"]??"支援卡";
                    var marks=((bool?)c["shining"]==true?"★":"")+((bool?)c["hint"]==true?"！":"");
                    var bond=c["bond"]?.ToString();
                    return marks+n+(bond!=null?$"({bond})":"");
                }).ToArray();
                var text=$"{colorDot} {slotName}（{name}）：{meta}"+(cardNames.Length>0?"  ["+string.Join("、",cardNames)+"]":"");
                panel.Children.Add(T.TextBlock(text,12,T.Text));
            }
        }
        return panel;
    }

    private static string BatchSummary(JObject batch)
    {
        var balance=batch["remaining"]!=null?$"　余 {batch["remaining"]} Pt":"";
        return (batch["spent"]!=null?$"消耗 {batch["spent"]} Pt":"")+balance;
    }

    // Use only the explicit lower IDs in the shared catalog. Similar names and
    // reused icons are not sufficient evidence of an upgrade.
    private static readonly Lazy<(string Lower,string Upper)[]> Upgrades=new(()=>
        SharedSkillAssets.Catalog.OfType<JObject>()
            .Where(row=>row["i"]?.Type==JTokenType.String)
            .SelectMany(row=>(row["l"] as JArray??[]).Values<string>()
                .Where(id=>!string.IsNullOrWhiteSpace(id)&&id!=(string)row["i"]!)
                .Select(id=>(Lower:id!,Upper:(string)row["i"]!)))
            .Distinct().ToArray());

    private static string RelatedSkillHint(string id) =>
        string.Join("　",Upgrades.Value.Where(p=>id==p.Lower||id==p.Upper)
            .Select(p=>id==p.Lower ? "上位 · "+SharedSkillAssets.Name(p.Upper)
                                  : "下位 · "+SharedSkillAssets.Name(p.Lower)));

    private static Control? UpgradeSummary(JArray receipts,HashSet<string>? matches=null)
    {
        // Only show an upgrade as completed when there are two verified debits.
        // An upper-only purchase can contain the lower cost already.
        var paid=receipts.OfType<JObject>().SelectMany((b,index)=>
            (b["skills"] as JArray??[]).OfType<JObject>()
                .Select(s=>(Id:(string)s["id"]!,Label:(string)b["label"]!,Index:index,Cost:(int?)s["cost"])))
            .GroupBy(s=>s.Id,StringComparer.Ordinal).Where(g=>g.Count()==1)
            .ToDictionary(g=>g.Key,g=>g.First(),StringComparer.Ordinal);
        var lines=new StackPanel{Spacing=8};
        foreach(var (lower,upper) in Upgrades.Value){
            if(matches!=null&&!matches.Contains(lower)&&!matches.Contains(upper))continue;
            if(!paid.TryGetValue(lower,out var first)||!paid.TryGetValue(upper,out var second)
                ||first.Index==second.Index)continue;
            var row=new WrapPanel();
            void Step(string id,string label,int? points){
                var item=new StackPanel{Orientation=Orientation.Horizontal,Spacing=6,Margin=new Thickness(0,2,10,2)};
                var icon=SharedSkillAssets.Icon(id,21);
                if(icon.Source!=null)item.Children.Add(icon);
                item.Children.Add(Heading(SharedSkillAssets.Name(id),14));
                item.Children.Add(T.TextBlock(label+(points is int cost?$" · {cost} Pt":""),12,T.Sub));
                row.Children.Add(item);
            }
            Step(lower,first.Label,first.Cost);
            row.Children.Add(Heading("→  ",15,T.Accent));
            Step(upper,second.Label,second.Cost);
            if(first.Cost is int a&&second.Cost is int b)
                row.Children.Add(Badge($"合计 {(long)a+b} Pt",T.Ok,T.OkSoft));
            lines.Children.Add(row);
        }
        if(lines.Children.Count==0)return null;
        lines.Children.Insert(0,Heading("本局技能升级",15));
        return T.Card(lines,14);
    }

    private static Control Skills(CareerReviewData data)
    {
        if(data.Skills.Count==0)return Empty("暂无学技回执","没有已确认的购买明细，技能清单不会当作已学技能。");
        var body=new StackPanel{Spacing=12};
        var batches=data.Skills.OfType<JObject>().ToArray();
        var sum=batches.Sum(b=>(long?)b["spent"]??0);
        body.Children.Add(T.TextBlock($"{batches.Length} 批，共学 {SkillCount(data)} 项 · 实际花费 {sum} Pt",14,T.Sub));
        if(UpgradeSummary(data.Skills) is Control summary)body.Children.Add(summary);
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
                var chip=Chip(row);
                var related=RelatedSkillHint((string)skill["id"]!);
                if(related.Length>0)ToolTip.SetTip(chip,related);
                chips.Children.Add(chip);
            }
            stack.Children.Add(chips);
            if((string?)batch["note"] is string note&&note.Length>0)stack.Children.Add(T.TextBlock(note,13,T.Sub));
            body.Children.Add(T.Card(stack,15));
        }
        return Scroll("ReviewSkillRows",body);
    }

    private static Control AvailableSkills(JArray batches,JArray receipts,out int count)
    {
        var groups=batches.OfType<JObject>().Select(b=>(
            Label:(string?)b["label"]??"学技",
            Points:(int?)b["before"],
            Rows:((JArray?)b["skills"]??[]).OfType<JObject>().ToArray()
        )).Where(b=>b.Rows.Length>0).ToArray();
        var all=groups.SelectMany(b=>b.Rows).ToArray();
        count=all.Select(s=>(string)s["id"]!).Distinct(StringComparer.Ordinal).Count();
        if(count==0)return Empty("暂无可学技能记录","这局没有保留可读取的技能扫描记录。已学技能可在相邻页签查看。");

        var catalog=SharedSkillAssets.Catalog.OfType<JObject>()
            .ToDictionary(s=>(string)s["i"]!,StringComparer.Ordinal);
        string Name(JObject s){
            var id=(string)s["id"]!;
            if(catalog.TryGetValue(id,out var entry))return (string)entry["n"]!;
            return (string?)s["name"]??(id.StartsWith("cn:",StringComparison.Ordinal)?id[3..]:id);
        }
        bool Gold(JObject s) => (string?)s["rarity"]=="gold" ||
            (catalog.TryGetValue((string)s["id"]!,out var entry)&&(bool?)entry["g"]==true);
        var bought=groups.SelectMany(b=>b.Rows.Where(s=>(bool?)s["purchased"]==true)
            .Select(s=>(Id:(string)s["id"]!,b.Label)))
            .GroupBy(x=>x.Id,StringComparer.Ordinal)
            .ToDictionary(g=>g.Key,g=>g.First().Label,StringComparer.Ordinal);
        var search=new TextBox{Name="ReviewAvailableSearch",Watermark="搜索技能名，同时查看上下位技能",MinWidth=90};
        var filter=new ComboBox{Name="ReviewAvailableFilter",MinWidth=128,
            ItemsSource=new[]{"全部技能","金技能","本批已学","未见购买","待核实","上下位技能"},SelectedIndex=0};
        var controls=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=10};
        controls.Children.Add(search);Grid.SetColumn(filter,1);controls.Children.Add(filter);
        var note=T.TextBlock($"本局共识别 {count} 项技能。各批显示当时的价格，已学标记以购买回执为准。",13,T.Sub);
        note.TextWrapping=TextWrapping.Wrap;
        var list=new StackPanel{Spacing=12};
        var scroll=Scroll("ReviewAvailableRows",list);
        var body=new Grid{RowDefinitions=new("Auto,Auto,*"),RowSpacing=9};
        body.Children.Add(controls);Grid.SetRow(note,1);body.Children.Add(note);
        Grid.SetRow(scroll,2);body.Children.Add(scroll);

        // A single gold debit covers its lower row. Do not fabricate a second purchase.
        var covered=Upgrades.Value.Where(p=>bought.ContainsKey(p.Upper))
            .Select(p=>p.Lower).ToHashSet(StringComparer.Ordinal);
        var relatedIds=Upgrades.Value.SelectMany(p=>new[]{p.Lower,p.Upper}).ToHashSet(StringComparer.Ordinal);
        void Filter(){
            var keys=(search.Text??"").Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries);
            list.Children.Clear();
            bool Matches(string id,string name) => keys.Any(key=>name.Contains(key,StringComparison.OrdinalIgnoreCase)
                ||id.Contains(key,StringComparison.OrdinalIgnoreCase));
            HashSet<string>? matches=null;
            if(keys.Length>0){
                matches=all.Where(s=>Matches((string)s["id"]!,Name(s))).Select(s=>(string)s["id"]!)
                    .ToHashSet(StringComparer.Ordinal);
                foreach(var (lower,upper) in Upgrades.Value)
                    if(Matches(lower,SharedSkillAssets.Name(lower))||Matches(upper,SharedSkillAssets.Name(upper))){
                        matches.Add(lower);matches.Add(upper);
                    }
            }
            if(filter.SelectedIndex is 0 or 5 && UpgradeSummary(receipts,matches) is Control summary)
                list.Children.Add(summary);
            foreach(var batch in groups){
                var chips=new WrapPanel();
                int hits=0;
                foreach(var skill in batch.Rows){
                    var id=(string)skill["id"]!;
                    var name=Name(skill);
                    if(matches!=null&&!matches.Contains(id))continue;
                    var gold=Gold(skill);
                    var learned=(bool?)skill["purchased"]==true;
                    var uncertain=(bool?)skill["uncertain"]==true;
                    if(filter.SelectedIndex switch {
                        1=>!gold,2=>!learned,3=>bought.ContainsKey(id)||covered.Contains(id),4=>!uncertain,5=>!relatedIds.Contains(id),_=>false
                    })continue;
                    var row=new StackPanel{Spacing=6,Orientation=Orientation.Horizontal};
                    var icon=SharedSkillAssets.Icon(id,22);
                    if(icon.Source!=null)row.Children.Add(icon);
                    var text=T.TextBlock(name,14,gold?T.Warn:T.Text);
                    text.MaxWidth=172;text.MaxLines=1;text.TextTrimming=TextTrimming.CharacterEllipsis;
                    row.Children.Add(text);
                    if(gold&&icon.Source==null)row.Children.Add(Badge("金",T.Warn,T.WarnSoft));
                    var price=(int?)skill["cost"] is int cost?$"{cost} Pt":"— Pt";
                    row.Children.Add(T.TextBlock(price,13,T.Sub));
                    if((int?)skill["discount"] is int off&&off>0)row.Children.Add(Heading($"-{off}%",12,T.Accent));
                    if(learned)row.Children.Add(Badge("本批已学",T.Ok,T.OkSoft));
                    else if(bought.TryGetValue(id,out var purchase)){
                        var label=purchase.StartsWith("终局第 ",StringComparison.Ordinal)
                            &&batch.Label.StartsWith("终局第 ",StringComparison.Ordinal)?purchase[2..]:purchase;
                        row.Children.Add(Badge(label+"已学"));
                    }
                    else if(covered.Contains(id))row.Children.Add(Badge("上位已学"));
                    if(uncertain)row.Children.Add(Badge("待核",T.Warn,T.WarnSoft));
                    var chip=Chip(row);
                    var hint=(int?)skill["hint"] is int level?$" · 启发等级 {level}":"";
                    var relation=RelatedSkillHint(id);
                    ToolTip.SetTip(chip,name+" · "+price+hint+(uncertain?" · 扫描信息不完整":"")
                        +(relation.Length>0?"\n"+relation:""));
                    chips.Children.Add(chip);
                    hits++;
                }
                if(hits==0)continue;
                var total=batch.Rows.Length;
                var header=new WrapPanel();
                header.Children.Add(Heading(batch.Label+"　",16));
                var points=batch.Points.HasValue?$"　扫描时 {batch.Points} Pt":"";
                header.Children.Add(T.TextBlock((hits==total?$"{total} 项":$"{hits} / {total} 项")+points,14,T.Sub));
                list.Children.Add(T.Card(new StackPanel{Spacing=10,Children={header,chips}},15));
            }
            if(list.Children.Count==0)list.Children.Add(Empty("没有匹配的技能","试试其他名称或切回全部技能。"));
            scroll.Offset=default;
        }
        search.TextChanged+=(_,_)=>Filter();
        filter.SelectionChanged+=(_,_)=>Filter();
        Filter();
        return body;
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
