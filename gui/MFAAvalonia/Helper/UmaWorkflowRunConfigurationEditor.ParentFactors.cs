using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Styling;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowRunConfigurationEditor
{
    // One occurrence per member, even if the scan saw overlapping pages.
    // The same factor in two different generations is two occurrences.
    private sealed record ParentFactorHit(string Kind,string Name,int? Stars);
    private sealed record ParentFactorLine(string Kind,string Name,int?[] Left,int?[] Right)
    {
        public int?[] All => [..Left,..Right];
    }

    private static string FactorKindTitle(string kind)=>kind switch
    {
        "blue"=>"蓝", "red"=>"红", "green"=>"绿", "scenario"=>"剧本", _=>"白"
    };

    private static int FactorKindOrder(string kind)=>kind switch
    {
        "blue"=>0, "red"=>1, "green"=>2, "scenario"=>3, _=>4
    };

    private static string FactorTint(string kind,bool dark)=>kind switch
    {
        "blue"=>dark?"#8DBBFF":"#205BB8", "red"=>dark?"#FF95BE":"#BB3169",
        "green"=>dark?"#76DAB3":"#147653", "scenario"=>dark?"#C4ADFF":"#7452BF",
        _=>dark?"#CED7E3":"#526176"
    };

    private static Border FactorChip(string kind,Control child,Thickness padding)
    {
        var chip=new Border { Child=child, Padding=padding, CornerRadius=new CornerRadius(4) };
        void Tint()
        {
            var ink=Color.Parse(FactorTint(kind,chip.ActualThemeVariant==ThemeVariant.Dark));
            chip.Background=new SolidColorBrush(Color.FromArgb(28,ink.R,ink.G,ink.B));
            chip.SetValue(Avalonia.Controls.Documents.TextElement.ForegroundProperty,new SolidColorBrush(ink));
        }
        chip.ActualThemeVariantChanged+=(_,_)=>Tint();
        Tint();return chip;
    }

    private static IEnumerable<ParentFactorHit> MemberFactors(JObject? node)
    {
        if(node?["factors"] is not JArray rows)yield break;
        var named=rows.OfType<JObject>().Where(r=>(string?)r["kind"] is "blue" or "red" or "green" or "white")
            .Select(r=>new {
                Kind=(string)r["kind"]!, Scenario=(bool?)r["is_scenario"]==true,
                Name=(r.Property("display_name")!=null ? (string?)r["display_name"] : FactorName(r))?.Trim(),
                Stars=r["stars"]?.Type==JTokenType.Integer && (int)r["stars"]! is >=1 and <=3 ? (int?)r["stars"] : null
            }).Where(f=>!string.IsNullOrWhiteSpace(f.Name));
        foreach(var group in named.GroupBy(x=>(x.Kind,x.Name)))
        {
            var values=group.Select(x=>x.Stars).Distinct().ToArray();
            var category=group.Key.Kind=="white" && group.Any(f=>f.Scenario) ? "scenario" : group.Key.Kind;
            yield return new ParentFactorHit(category,group.Key.Name!,values.Length==1 ? values[0] : null);
        }
    }

    private static IEnumerable<JObject?> FamilyMembers(JObject? entry)
    {
        yield return entry?["self"] as JObject ?? entry;
        var pair=entry?["parents"] as JArray;
        for(var i=0;i<2;i++)yield return pair?.ElementAtOrDefault(i) as JObject;
    }

    private static ParentFactorLine[] FactorLines(JObject? left,JObject? right)
    {
        return new[]{left,right}
            .SelectMany((entry,side)=>FamilyMembers(entry).SelectMany(MemberFactors).Select(hit=>(side,hit)))
            .GroupBy(x=>(x.hit.Kind,x.hit.Name))
            .Select(group=>new ParentFactorLine(group.Key.Kind,group.Key.Name,
                group.Where(x=>x.side==0).Select(x=>x.hit.Stars).ToArray(),
                group.Where(x=>x.side==1).Select(x=>x.hit.Stars).ToArray()))
            .OrderBy(x=>FactorKindOrder(x.Kind)).ThenByDescending(x=>x.All.Sum())
            .ThenByDescending(x=>x.All.Length).ThenBy(x=>x.Name,StringComparer.Ordinal).ToArray();
    }

    private static string KnownStars(int?[] observations)
    {
        if(observations.Length==0)return "—";
        var missing=observations.Count(x=>!x.HasValue);
        if(missing==observations.Length)return "★?";
        return "★"+observations.Sum()+(missing>0?" + ?":"");
    }

    private static TextBlock FactorCaption(string text,int size=12)
    {
        var value=new TextBlock { Text=text,FontSize=size,FontWeight=FontWeight.SemiBold,
            HorizontalAlignment=HorizontalAlignment.Center,TextTrimming=TextTrimming.CharacterEllipsis };
        return value;
    }

    private static Control MainFactorSummary(JObject? left,JObject? right,OpeningAptitudes? opening)
    {
        var wrap=new WrapPanel { Name="ParentCombinedFactors",Orientation=Orientation.Horizontal };
        var heading=PacerPolishTheme.TextBlock("因子合计",13);
        heading.FontWeight=FontWeight.SemiBold;heading.Margin=new Thickness(0,2,9,2);
        wrap.Children.Add(heading);
        var all=FactorLines(left,right);
        opening?.SetFactors(all);
        if(all.Length==0)
        {
            wrap.Children.Add(Note(left==null && right==null ? "指定成品后显示" : "未读到因子"));
            return wrap;
        }
        var stats=new[]{"速度","耐力","力量","毅力","智力"};
        var featured=all.Where(x=>x.Kind is "blue" or "red" or "scenario")
            .OrderBy(x=>FactorKindOrder(x.Kind))
            .ThenBy(x=>x.Kind=="blue"?Array.IndexOf(stats,x.Name):0);
        foreach(var item in featured)
        {
            var name=PacerPolishTheme.TextBlock(item.Name,12,PacerPolishTheme.Sub);
            name.MaxWidth=77; name.TextWrapping=TextWrapping.NoWrap; name.TextTrimming=TextTrimming.CharacterEllipsis;
            var count=FactorCaption(KnownStars(item.All));
            var line=new StackPanel { Orientation=Orientation.Horizontal, Spacing=2, Margin=new Thickness(0,0,9,0),
                VerticalAlignment=VerticalAlignment.Center, Children={name,FactorChip(item.Kind,count,new Thickness(3,2))} };
            ToolTip.SetTip(line,item.Name+" · 已读 "+item.All.Length+" 次");
            wrap.Children.Add(line);
        }
        foreach(var kind in new[]{"green","white"})
        {
            var rows=all.Where(x=>x.Kind==kind).ToArray();
            if(rows.Length==0)continue;
            var label=kind=="green"?"绿因子 "+rows.Sum(x=>x.All.Length)+" 次":"白因子 "+rows.Length+" 种";
            var chip=FactorChip(kind,FactorCaption(label),new Thickness(5,2));
            chip.Margin=new Thickness(0,0,6,0);
            ToolTip.SetTip(chip,string.Join("\n",rows.Select(r=>r.Name+"  "+KnownStars(r.All)+" · "+r.All.Length+" 次")));
            wrap.Children.Add(chip);
        }
        ToolTip.SetTip(wrap,"总览仅汇总已指定成品的已知因子。打开继承详情可查白因子、剧本及每支贡献。");
        return wrap;
    }

    private sealed class ParentFactorDetails : Window
    {
        private readonly JObject?[] chosen;
        private readonly string?[] accounts;
        private readonly Func<JObject,Task<JObject>> read;
        private readonly TextBlock notice=Note("");
        private readonly TextBox search=new() { Name="ParentFactorQuery",Watermark="按因子名称或类别筛选" };
        private readonly ListBox list=new() { Name="ParentFactorTable",Focusable=false };
        private readonly TextBlock count=Note("");
        private ParentFactorLine[] factors=[];
        private string currentKind="全部";

        internal ParentFactorDetails(JObject?[] selected,string?[] accounts,Func<JObject,Task<JObject>> read)
        {
            this.read=read;this.accounts=accounts;chosen=selected;
            Title="继承详情";Width=800;Height=572;MinWidth=555;MinHeight=400;
            WindowStartupLocation=WindowStartupLocation.CenterOwner;
            PacerPolishTheme.Install(this);PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
            var root=new Grid { RowDefinitions=new("Auto,Auto,Auto,Auto,*,Auto"), Margin=new Thickness(16),RowSpacing=9 };
            var head=new DockPanel();
            var done=new Button { Content="关闭",IsCancel=true };
            PacerPolishTheme.Secondary(done);done.Click+=(_,_)=>Close();
            DockPanel.SetDock(done,Dock.Right);head.Children.Add(done);
            head.Children.Add(Heading("继承详情 · 因子合计"));root.Children.Add(head);
            var identities=new Grid{ColumnDefinitions=new("*,*"),ColumnSpacing=10};
            for(var i=0;i<2;i++)
            {
                var person=chosen[i];
                var detail=new StackPanel{ Spacing=3,Children={
                    PacerPolishTheme.TextBlock($"第 {i+1} 人 · "+(person==null?"沿用游戏":ParentLabel(person)),14),
                    Note(person==null?"未指定成品，不纳入合计":AncestorSummary(person))} };
                var box=PacerPolishTheme.Card(detail,10);
                Grid.SetColumn(box,i);identities.Children.Add(box);
            }
            Grid.SetRow(identities,1);root.Children.Add(identities);
            var filters=new Grid{ColumnDefinitions=new("*,Auto,Auto"),ColumnSpacing=10};
            var kind=new ComboBox{ Name="ParentFactorKind",ItemsSource=new[]{"全部","蓝","红","绿","剧本","白"},
                SelectedIndex=0,MinWidth=90 };
            kind.SelectionChanged+=(_,_)=>{ currentKind=(string?)kind.SelectedItem??"全部";Filter(); };
            search.TextChanged+=(_,_)=>Filter();
            filters.Children.Add(search);Grid.SetColumn(kind,1);filters.Children.Add(kind);
            Grid.SetColumn(count,2);filters.Children.Add(count);
            Grid.SetRow(filters,2);root.Children.Add(filters);
            var header=TableRow(null);Grid.SetRow(header,3);root.Children.Add(header);
            list.ItemTemplate=new FuncDataTemplate<ParentFactorLine>((row,_)=>row==null?null:TableRow(row));
            list.Styles.Add(new Style(x=>x.OfType<ListBoxItem>()) {
                Setters={
                    new Setter(ListBoxItem.PaddingProperty,new Thickness(9,1)),
                    new Setter(ListBoxItem.MarginProperty,new Thickness(0)),
                    new Setter(ListBoxItem.MinHeightProperty,30.0),
                    new Setter(ListBoxItem.HorizontalContentAlignmentProperty,HorizontalAlignment.Stretch)
                }
            });
            ScrollViewer.SetHorizontalScrollBarVisibility(list,Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled);
            Grid.SetRow(list,4);root.Children.Add(list);
            Grid.SetRow(notice,5);root.Children.Add(notice);Content=root;
            Opened+=async(_,_)=>await RefreshAsync();
        }

        private static Grid TableRow(ParentFactorLine? row)
        {
            var grid=new Grid{ColumnDefinitions=new("*,96,96,86,55"),ColumnSpacing=5,MinHeight=28,
                HorizontalAlignment=HorizontalAlignment.Stretch };
            if(row==null)grid.Margin=new Thickness(10,0,14,0);
            static string Part(int?[] stars)=>stars.Length==0?"—":KnownStars(stars)+" · "+stars.Length+"次";
            string[] labels=row==null?["因子名称","第 1 人","第 2 人","总星数","出现"]:
                [row.Name,Part(row.Left),Part(row.Right),KnownStars(row.All),row.All.Length+" 次"];
            for(var i=0;i<5;i++)
            {
                var caption=PacerPolishTheme.TextBlock(labels[i],13,row==null?PacerPolishTheme.Sub:PacerPolishTheme.Text);
                if(i==0 && row!=null)
                {
                    var key=FactorChip(row.Kind,FactorCaption(FactorKindTitle(row.Kind)),new Thickness(5,2));
                    key.VerticalAlignment=VerticalAlignment.Center;
                    var label=new Grid {ColumnDefinitions=new("Auto,*"),ColumnSpacing=7};
                    label.Children.Add(key);Grid.SetColumn(caption,1);label.Children.Add(caption);grid.Children.Add(label);
                    continue;
                }
                if(i==3 || row==null)caption.FontWeight=FontWeight.SemiBold;
                if(i>0)caption.HorizontalAlignment=HorizontalAlignment.Center;
                Grid.SetColumn(caption,i);grid.Children.Add(caption);
            }
            return grid;
        }

        private void Filter()
        {
            var query=search.Text?.Trim()??"";
            var rows=factors.Where(x=>(currentKind=="全部"||FactorKindTitle(x.Kind)==currentKind)
                && (x.Name.Contains(query,StringComparison.OrdinalIgnoreCase) || FactorKindTitle(x.Kind).Contains(query))).ToArray();
            count.Text=rows.Length+" 项";
            list.ItemsSource=rows;
        }

        public JObject?[]? Displayed { get; private set; }
        private async Task RefreshAsync()
        {
            var ids=chosen.Select(x=>(string?)x?["entry_id"]).Where(x=>!string.IsNullOrWhiteSpace(x)).Distinct().ToArray();
            var result=(JObject?[])chosen.Clone();
            notice.Text="正在读取所选成品的详细因子…";
            var refreshed=0;
            if(ids.Length>0)
            {
                try
                {
                    var request=new JObject {["action"]="parent_library_picker_snapshot",["entry_ids"]=new JArray(ids)};
                    var account=accounts.FirstOrDefault(x=>!string.IsNullOrWhiteSpace(x));
                    if(account!=null)request["expected_account_id"]=account;
                    var reply=await read(request);
                    if(!IsVisible)return;
                    var entries=reply["snapshot"]?["entries"] as JArray ?? new JArray();
                    for(var i=0;i<2;i++)
                    {
                        if(accounts[i]!=null && (string?)reply["account_id"]!=accounts[i])continue;
                        if(chosen[i]?["entry_id"]?.ToString() is not {Length:>0} id)continue;
                        var row=entries.OfType<JObject>().FirstOrDefault(r=>(string?)r["entry_id"]==id);
                        if(row==null || chosen[i] is not JObject saved || !ParentRecordMatches(saved,row))continue;
                        result[i]=row;
                        refreshed++;
                    }
                }
                catch (Exception)
                {
                    // The saved blue/red/green snapshot remains useful if the local library is offline.
                }
            }
            Displayed=result;
            factors=FactorLines(result[0],result[1]);
            Filter();
            var selected=chosen.Count(x=>x!=null);
            var note=refreshed<selected?"部分种马库记录不可用，缺失侧仅显示方案已存因子。":
                result.Where(x=>x!=null).SelectMany(FamilyMembers).Any(x=>(string?)x?["status"]!="complete")?
                    "部分谱系未读全，只统计已观察到的因子。":"";
            notice.Text=note+"「?」表示星数未读，「—」表示未见该因子。每位携带者计一次。";
        }
    }
}
