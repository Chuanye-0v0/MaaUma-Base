using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public sealed partial class EventPreferenceEditor
{
    private readonly Dictionary<string,string> supportImages=new();
    private readonly Dictionary<string,Bitmap> smallImages=new();
    private readonly StackPanel compactCards=new(){Spacing=10,Name="EventDeckRoutes"};
    private readonly ComboBox extraPractice=new(){Name="EventExtraPractice",ItemsSource=new[]{"自动 · 满体选上，其余选下","固定选 1 · 追加训练","固定选 2 · 休息"},SelectedIndex=0,HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly CheckBox mealEnabled=new(){Content="按体力缺口选择",Name="EventMealEnabled"};
    private readonly NumericUpDown mealGap=new(){Minimum=0,Maximum=120,Increment=1,FormatString="0",Value=30,Width=105,Name="EventMealGap"};
    private StackPanel? routeHolder;
    private Border? mealBox;
    private Button? manualTab;
    private bool pairs;
    private int deckColumns;
    private int? ReadMealGap()=>mealEnabled.IsChecked==true && mealGap.Value is decimal v?(int)Math.Clamp(v,0,120):null;
    private void ReadMeal(JObject? prefs)
    {
        var practice=prefs?["uaf_extra_practice"]?.Type==JTokenType.Integer?(int?)prefs["uaf_extra_practice"]:null;
        extraPractice.SelectedIndex=practice is 1 or 2?practice.Value:0;
        var n=prefs?["meal_gap"]?.Type==JTokenType.Integer?(int?)prefs["meal_gap"]:null;
        mealEnabled.IsChecked=n is >=0 and <=120;
        mealGap.Value=mealEnabled.IsChecked==true?n:30;
        mealGap.IsEnabled=mealEnabled.IsChecked==true;
    }
    private Control MealControls()
    {
        var fields=new WrapPanel{Children={mealEnabled,
            new TextBlock{Text="距满体至少差",Margin=new Thickness(12,0,6,0),VerticalAlignment=VerticalAlignment.Center},
            mealGap,new TextBlock{Text=" 点时多吃",VerticalAlignment=VerticalAlignment.Center}}};
        extraPractice.SelectionChanged+=(_,_)=>Changed();
        mealEnabled.IsCheckedChanged+=(_,_)=>{mealGap.IsEnabled=mealEnabled.IsChecked==true;Changed();};
        mealGap.ValueChanged+=(_,_)=>{if(!mealGap.Value.HasValue)mealGap.Value=30;else Changed();};
        mealBox=PacerPolishTheme.Card(new StackPanel{Spacing=6,Children={
            PacerPolishTheme.TextBlock("追加的自主训练",16),extraPractice,
            PacerPolishTheme.TextBlock("单独指定的事件选项优先。",13,PacerPolishTheme.Sub),
            Divider(),PacerPolishTheme.TextBlock("吃饭事件",16),fields,
            PacerPolishTheme.TextBlock("只用于常规吃饭事件。缺口达标选下，否则选上。未启用或体力读不清时沿用策略。手动指定优先。",13,PacerPolishTheme.Sub)
        }},12);
        mealBox.IsVisible=!useLarcEvents;
        return mealBox;
    }
    private Control BuildEventNavigation(StackPanel manualRules,StackPanel sharedEvents,StackPanel routeRules)
    {
        routeHolder=routeRules;
        var cols=new ComboBox{Name="EventDeckDensity",ItemsSource=new[]{"3 列 × 2 行","2 列 × 3 行"},SelectedIndex=0,MinWidth=145};
        cols.SelectionChanged+=(_,_)=>{pairs=cols.SelectedIndex==1;RebuildDeckChoices();};
        var top=new WrapPanel{Children={cols,new TextBlock{Text="1 选上 · 2 选下　手动指定优先",VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(14,0,0,0)}}};
        var routeCards=new StackPanel{Spacing=10,Children={top,compactCards}};
        var bar=new WrapPanel{Name="PacerEventSections"};
        Control[] pages=[routeCards,manualRules,sharedEvents,routeRules];
        string[] labels=["卡组路线","手动指定","通用事件","技能路线"];
        void Activate(int n)
        {
            var buttons=bar.Children.OfType<Button>().ToArray();
            for(int i=0;i<pages.Length;i++)
            {
                pages[i].IsVisible=n==i;
                buttons[i].FontWeight=n==i?FontWeight.SemiBold:FontWeight.Normal;
                buttons[i].BorderThickness=new Thickness(1);
                buttons[i].BorderBrush=n==i?Brush.Parse("#4177EF"):Brushes.Transparent;
                buttons[i].Background=n==i?Brush.Parse("#244177EF"):Brushes.Transparent;
            }
            if(n==0){RefreshDeckEventsIfChanged();RebuildDeckChoices();}
            if(n==1)RefreshActiveOverrides();
        }
        for(int i=0;i<labels.Length;i++)
        {
            int ix=i;
            var b=new Button{Content=labels[i],Name="EventRouteTab"+i,Margin=new Thickness(0,0,6,4),Padding=new Thickness(10,4)};
            b.Click+=(_,_)=>Activate(ix);bar.Children.Add(b);
            if(i==1)manualTab=b;
        }
        var stack=new StackPanel{Spacing=8,Children={bar}};
        foreach(var page in pages)stack.Children.Add(page);
        compactCards.SizeChanged+=(_,_)=>{if(deckColumns!=Columns())RebuildDeckChoices();};
        Activate(0);
        return stack;
    }
    private int Columns()
    {
        double w=compactCards.Bounds.Width;
        return w>0&&w<520?1:pairs||w>0&&w<786?2:3;
    }
    private void RebuildDeckChoices()
    {
        if(manualTab!=null)manualTab.Content="手动指定 "+rules.Count;
        deckColumns=Columns();
        compactCards.Children.Clear();
        if(deckCards.Length==0)
        {
            compactCards.Children.Add(PacerPolishTheme.TextBlock(deckLoading?"正在读取卡组路线…":deckError??
                "请在「种马与配卡」指定支援卡或借卡。其他事件可在「手动指定」中搜索。",13,PacerPolishTheme.Sub));
            return;
        }
        var grid=new Grid{ColumnDefinitions=new ColumnDefinitions(string.Join(",",Enumerable.Repeat("*",deckColumns))),RowSpacing=10,ColumnSpacing=10};
        for(int i=0;i<deckCards.Length;i++)
        {
            int r=i/deckColumns;
            if(i%deckColumns==0)grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
            var card=DeckChoiceCard(deckCards[i]);Grid.SetRow(card,r);Grid.SetColumn(card,i%deckColumns);grid.Children.Add(card);
        }
        compactCards.Children.Add(grid);
    }
    private readonly HashSet<string> openedCards=new();
    private Control DeckChoiceCard(DeckCardEvents info)
    {
        var shortName=info.Label.Contains(']')?info.Label.Split(']').Last():info.Label;
        var title=PacerPolishTheme.TextBlock(shortName,14);title.FontWeight=FontWeight.SemiBold;
        title.TextTrimming=TextTrimming.CharacterEllipsis;title.MaxLines=1;ToolTip.SetTip(title,info.Label);
        var details=new StackPanel{Spacing=4,IsVisible=openedCards.Contains(info.CardId)};
        var toggle=new Button{Content=details.IsVisible?"收起":"详情",MinHeight=22,Padding=new Thickness(6,1),FontSize=12};
        toggle.Click+=(_,_)=>{if(!openedCards.Add(info.CardId))openedCards.Remove(info.CardId);details.IsVisible=!details.IsVisible;toggle.Content=details.IsVisible?"收起":"详情";};
        var header=new DockPanel{LastChildFill=true};DockPanel.SetDock(toggle,Dock.Right);header.Children.Add(toggle);header.Children.Add(title);
        var body=new Grid{ColumnDefinitions=new("70,*"),ColumnSpacing=8};
        if(supportImages.TryGetValue(info.CardId,out var path)&&File.Exists(path))
        {
            try{
                if(!smallImages.TryGetValue(info.CardId,out var art)){
                    using var s=File.OpenRead(path);
                    smallImages[info.CardId]=art=Bitmap.DecodeToWidth(s,146);
                }
                body.Children.Add(new Image{Source=art,Width=70,Height=96,Stretch=Stretch.Uniform});
            }catch(Exception){ /* Event data can still be used without artwork. */ }
        }
        var steps=new StackPanel{Spacing=5};
        Grid.SetColumn(steps,1);body.Children.Add(steps);
        var unnumbered=info.Events.Where(e=>((int?)e.Data["stage"]??0) is <1 or >3).ToArray();
        var named=unnumbered.Length>0&&unnumbered.Length==info.Events.Length;
        for(int n=1;n<=(named?unnumbered.Length:3);n++)
        {
            var item=named?unnumbered[n-1]:info.Events.FirstOrDefault(e=>(int?)e.Data["stage"]==n);
            var line=new Grid{ColumnDefinitions=new("Auto,*"),ColumnSpacing=5,MinHeight=28};
            var caption=new TextBlock{Text=named?item!.Data.Str("title")??item.ToString():n+" 段",FontSize=12,VerticalAlignment=VerticalAlignment.Center,
                MaxWidth=named?82:38,TextTrimming=TextTrimming.CharacterEllipsis,MaxLines=2,TextWrapping=TextWrapping.Wrap};
            if(named)ToolTip.SetTip(caption,caption.Text);
            line.Children.Add(caption);
            var options=item?.Data.Arr("options")?.OfType<JObject>().Where(o=>o.Value<int>("index")>0).ToArray()??Array.Empty<JObject>();
            Control actions;
            if(item==null||options.Length<2||item.Data.Value<bool?>("selectable")==false)
                actions=PacerPolishTheme.TextBlock(item==null?"无可选分支":"仅供参考",12,PacerPolishTheme.Sub);
            else
            {
                string titleText=item.Data.Str("title")??item.ToString();
                var group=new UniformGrid{Columns=options.Length>2?2:3};
                var active=(int?)rules[item.Key]??0;
                var hint=string.Join("\n",options.Select(o=>$"{o["index"]}　{o["effects"]??o["text"]}"));
                foreach(int index in options.Select(o=>(int)o["index"]!).Prepend(0))
                {
                    var btn=new Button{Content=index==0?"自动":index.ToString(),FontSize=12,MinWidth=0,Padding=new Thickness(1),Margin=new Thickness(1,0),MinHeight=28,HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Center};
                    if(active==index)PacerPolishTheme.Primary(btn);else PacerPolishTheme.Secondary(btn);
                    btn.FontSize=12;btn.MinHeight=27;btn.Padding=new Thickness(1,2);
                    btn.Name="RouteChoice_"+info.CardId+"_"+n+"_"+index;
                    ToolTip.SetTip(btn,titleText+"\n"+hint);
                    btn.Click+=(_,_)=>{
                        if(updating || ((int?)rules[item.Key]??0)==index)return;
                        if(index==0)rules.Remove(item.Key);else rules[item.Key]=index;
                        Changed();
                    };
                    group.Children.Add(btn);
                }
                details.Children.Add(PacerPolishTheme.TextBlock((named?"":n+" · ")+titleText+"\n"+hint,12,PacerPolishTheme.Sub));
                actions=group;
            }
            Grid.SetColumn(actions,1);line.Children.Add(actions);steps.Children.Add(line);
        }
        if(!named)foreach(var e in unnumbered)details.Children.Add(EventListRow(e.Key,e.Data));
        if(details.Children.Count==0)details.Children.Add(PacerPolishTheme.TextBlock("本卡主线未收录可指定选项",12,PacerPolishTheme.Sub));
        return PacerPolishTheme.Card(new StackPanel{Spacing=7,Children={header,body,details}},10);
    }
}
