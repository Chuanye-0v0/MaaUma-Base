using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using Newtonsoft.Json.Linq;
using Palette = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

/// <summary>Read-only lookup for the offline UAF reference data.</summary>
public sealed partial class UmaUafReferenceView : Grid
{
    private const int PageSize=12;
    private readonly Library library=new();
    private readonly List<Button> tabs=[];
    private readonly TextBox query=new() {Name="UafSearch",MinHeight=34};
    private readonly CheckBox added=new() {Name="UafNew",Content="只看 UAF 新增",VerticalAlignment=VerticalAlignment.Center};
    private readonly ComboBox source=new(){Name="UafSource",ItemsSource=new[]{"全部来源","简中资料","繁中参考","日文待译"},SelectedIndex=0,MinWidth=116};
    private readonly Button previous=ButtonOf("UafPrevious","上一页");
    private readonly Button next=ButtonOf("UafNext","下一页");
    private readonly Button back=ButtonOf("UafBack","‹ 返回结果");
    private readonly TextBlock status=Palette.TextBlock("",13,Palette.Sub);
    private readonly TextBlock position=Palette.TextBlock("",13,Palette.Sub);
    private readonly StackPanel results=new(){Name="UafResults",Spacing=4};
    private readonly StackPanel info=new(){Name="UafDetails",Spacing=9};
    private readonly Grid body=new(){ColumnDefinitions=new("2*,3*"),ColumnSpacing=12};
    private readonly Border listCard,detailCard;
    private readonly ScrollViewer listScroll,detailScroll;
    private readonly DispatcherTimer debounce=new(){Interval=TimeSpan.FromMilliseconds(120)};
    private Entry[] available=[],filtered=[];
    private Kind category;
    private int page,request;
    private string? selectedId;
    private bool narrow,reading,setting;

    public UmaUafReferenceView()
    {
        Name="UafReferenceView";
        Palette.Install(this);
        Palette.Bind(this,BackgroundProperty,Palette.Bg);
        Palette.Bind(query,TextBox.BackgroundProperty,Palette.Panel);
        Palette.Bind(query,TextBox.ForegroundProperty,Palette.Text);
        Palette.Bind(source,ComboBox.BackgroundProperty,Palette.Panel);
        Palette.Bind(source,ComboBox.ForegroundProperty,Palette.Text);
        Palette.Bind(added,CheckBox.ForegroundProperty,Palette.Text);
        Margin=new Thickness(18,12,18,16);
        RowDefinitions=new("Auto,Auto,*");
        RowSpacing=10;
        var head=new WrapPanel();
        var heading=Palette.TextBlock("UAF 资料库",21);
        heading.FontWeight=FontWeight.Bold;
        heading.Margin=new Thickness(0,0,15,0);
        head.Children.Add(heading);
        head.Children.Add(Palette.TextBlock("只读查询，不会启动育成。来源标记仅表示资料语言，不代表国服已实装。",13,Palette.Sub));
        Children.Add(head);

        var topics=new WrapPanel();
        foreach(var kind in Enum.GetValues<Kind>())
        {
            var tab=ButtonOf("Uaf"+kind,Tabs[(int)kind]);
            tab.Margin=new Thickness(0,0,6,5);
            tab.Click+=(_,_)=>Open(kind);
            tabs.Add(tab);
            topics.Children.Add(tab);
        }
        added.Margin=new Thickness(6,0,0,5);
        topics.Children.Add(added);
        var clear=ButtonOf("UafClear","清空");
        clear.Click+=(_,_)=>{query.Text="";query.Focus();};
        var search=new Grid{ColumnDefinitions=new("*,Auto,Auto"),ColumnSpacing=7,Children={query,clear,source}};
        SetColumn(clear,1);SetColumn(source,2);
        var toolbar=new StackPanel{Spacing=4,Children={topics,search}};
        SetRow(toolbar,1);Children.Add(toolbar);

        status.Name="UafCount";
        position.Name="UafPage";
        position.HorizontalAlignment=HorizontalAlignment.Center;
        var pager=new Grid{ColumnDefinitions=new("Auto,*,Auto"),Children={previous,position,next}};
        SetColumn(position,1);SetColumn(next,2);
        previous.Click+=(_,_)=>ShowPage(page-1);
        next.Click+=(_,_)=>ShowPage(page+1);
        // TextChanged is posted asynchronously. A queued reset from switching
        // tabs must not send someone who already paged forward back to page 1.
        query.PropertyChanged+=(_,change)=>{
            if(change.Property==TextBox.TextProperty&&!setting){debounce.Stop();debounce.Start();}
        };
        debounce.Tick+=(_,_)=>{debounce.Stop();Filter();};
        added.IsCheckedChanged+=(_,_)=>{if(!setting)Filter();};
        source.SelectionChanged+=(_,_)=>{if(!setting)Filter();};

        listScroll=Scroll(results);
        var list=new Grid{RowDefinitions=new("Auto,*,Auto"),RowSpacing=9,Children={status,listScroll,pager}};
        SetRow(listScroll,1);SetRow(pager,2);
        listCard=Palette.Card(list,12);
        detailScroll=Scroll(info);
        back.HorizontalAlignment=HorizontalAlignment.Left;
        back.Click+=(_,_)=>{reading=false;Reflow();};
        var detail=new Grid{RowDefinitions=new("Auto,*"),RowSpacing=6,Children={back,detailScroll}};
        SetRow(detailScroll,1);
        detailCard=Palette.Card(detail,16);
        body.Children.Add(listCard);body.Children.Add(detailCard);
        SetColumn(detailCard,1);
        SetRow(body,2);Children.Add(body);
        body.SizeChanged+=(_,_)=>{
            bool compact=body.Bounds.Width<660;
            if(narrow==compact)return;
            narrow=compact;
            reading=false;
            Reflow();
        };
        Loaded+=(_,_)=>{if(request==0)Open(Kind.Trainee);};
        Unloaded+=(_,_)=>debounce.Stop();
        Reflow();
    }

    private static ScrollViewer Scroll(Control content)=>new()
    {
        Content=content,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
        VerticalScrollBarVisibility=ScrollBarVisibility.Auto
    };

    private static Button ButtonOf(string name,string label)
    {
        var button=new Button{Name=name,Content=label};
        Palette.Secondary(button);
        button.Padding=new Thickness(11,4);button.MinHeight=30;button.FontSize=14;
        return button;
    }

    private void Reflow()
    {
        back.IsVisible=narrow;
        listCard.IsVisible=!narrow||!reading;
        detailCard.IsVisible=!narrow||reading;
        body.ColumnDefinitions=new(narrow?"*":"2*,3*");
        SetColumn(detailCard,narrow?0:1);
    }

    private async void Open(Kind kind,string? term=null)
    {
        int current=++request;
        setting=true;
        debounce.Stop();
        category=kind;
        if(term!=null){source.SelectedIndex=0;added.IsChecked=false;}
        query.Text=term??"";
        query.Watermark=kind==Kind.Event?"搜事件名、马娘、支援卡或编号":"搜索名称、别名或编号";
        for(int i=0;i<tabs.Count;i++)
        {
            var active=i==(int)kind;
            var label=Palette.TextBlock(Tabs[i],14,active?Palette.Accent:Palette.Sub);
            label.FontWeight=active?FontWeight.Bold:FontWeight.Normal;
            tabs[i].Content=label;
        }
        setting=false;
        available=filtered=[];
        results.Children.Clear();info.Children.Clear();
        previous.IsEnabled=next.IsEnabled=false;
        status.Text="正在读取"+Tabs[(int)kind]+"…";
        position.Text="";
        reading=false;Reflow();
        var data=await Task.Run(()=>library.Prepare(kind));
        if(current!=request)return;
        available=data;
        Filter();
        if(narrow&&term!=null&&filtered.Length==1){reading=true;Reflow();}
    }

    private void Filter()
    {
        var words=(query.Text??"").Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries)
            .Select(w=>w.TrimStart('#')).Select(w=>w.Length>=4&&w.All(char.IsAsciiDigit)?" "+w+" ":w).ToArray();
        var locale=source.SelectedIndex switch {1=>"cn",2=>"tw",3=>"jp",_=>null};
        filtered=available.Where(r=>(added.IsChecked!=true||r.Added)&&(locale==null||r.Source==locale)
            && words.All(word=>r.Terms.Contains(word,StringComparison.OrdinalIgnoreCase))).ToArray();
        status.Text=available.Length==0?"当前版本未收录这份资料":$"{Tabs[(int)category]}　{filtered.Length:N0} 条";
        ShowPage(0);
    }

    private void ShowPage(int index)
    {
        int pages=(filtered.Length+PageSize-1)/PageSize;
        page=Math.Clamp(index,0,Math.Max(0,pages-1));
        previous.IsEnabled=page>0;next.IsEnabled=page+1<pages;
        position.Text=pages==0?"—":$"{page+1} / {pages}";
        reading=false;Reflow();
        selectedId=filtered.ElementAtOrDefault(page*PageSize)?.Id;
        DrawRows();
        listScroll.Offset=default;
        if(filtered.Length>0)ShowDetails(filtered[page*PageSize]);
        else
        {
            info.Children.Clear();
            var message=available.Length==0?"请检查本地 UAF 资料是否完整。":"没有匹配的结果，试试其他名称或筛选条件。";
            results.Children.Add(Palette.TextBlock(message,14,Palette.Sub));
        }
    }

    private void DrawRows()
    {
        results.Children.Clear();
        foreach(var row in filtered.Skip(page*PageSize).Take(PageSize))
        {
            var selected=row.Id==selectedId;
            var title=Palette.TextBlock(row.Title,15);
            title.FontWeight=FontWeight.SemiBold;
            var caption=Palette.TextBlock(Joined(row.Caption,"#"+row.Id),12,Palette.Sub);
            foreach(var text in new[]{title,caption})
            {
                text.TextWrapping=TextWrapping.NoWrap;text.TextTrimming=TextTrimming.CharacterEllipsis;
            }
            var name=new StackPanel{Spacing=2,Children={title,caption}};
            var tag=SourceTag(row.Source);
            var grid=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=6,Children={name,tag}};
            SetColumn(tag,1);
            var button=new Button{Name="UafResult"+row.Id,Content=grid,
                HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Stretch,
                Padding=new Thickness(10,6),CornerRadius=new CornerRadius(7),
                BorderThickness=new Thickness(1),Background=Brushes.Transparent,BorderBrush=Brushes.Transparent};
            if(selected)
            {
                Palette.Bind(button,Button.BackgroundProperty,Palette.AccentSoft);
                Palette.Bind(button,Button.BorderBrushProperty,Palette.Accent);
            }
            ToolTip.SetTip(button,Joined(row.Title,row.Caption,"#"+row.Id));
            button.Click+=(_,_)=>{
                selectedId=row.Id;
                DrawRows();
                ShowDetails(row);
                reading=true;Reflow();
            };
            results.Children.Add(button);
        }
    }
}
