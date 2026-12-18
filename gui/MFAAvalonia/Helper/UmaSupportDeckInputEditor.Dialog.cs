using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Styling;
using Avalonia.VisualTree;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaSupportDeckInputEditor
{
    private sealed record ChoiceResult(UmaSupportDeckCardChoice? Card=null, bool Clear=false,
        bool RemoveCard=false,int Type=0,string Level="",string Breaks="");

    private CardDialog? activeDialog;

    private async Task EditSlotAsync(Slot slot)
    {
        if(referenceOnly||activeDialog!=null||TopLevel.GetTopLevel(this) is not Window owner)return;
        var ignored=slots.Where(s=>s!=slot)
            .Select(s=>s.CardId??(s.Index==5?borrowedId:null)).OfType<string>().ToHashSet();
        var dialog=activeDialog=new CardDialog(slot,catalog,inventory,borrowedId,ignored)
        {
            RequestedThemeVariant=owner.ActualThemeVariant,
            Width=Math.Clamp(owner.ClientSize.Width-44,385,900),
            Height=Math.Clamp(owner.ClientSize.Height-48,430,680)
        };
        ChoiceResult? result;
        try { result=await dialog.ShowDialog<ChoiceResult?>(owner); }
        finally { activeDialog=null; }
        if(result==null||referenceOnly||TopLevel.GetTopLevel(this)!=owner)return;

        if(result.Clear)
        {
            ClearIdentity(slot,true);
            if(slot.Index==5)BorrowCardChosen?.Invoke(0);
            return;
        }
        if(result.Card is { } chosen)
        {
            if(chosen.CardId!=slot.CardId && !(slot.Index==5&&slot.CardId==null&&borrowedId==chosen.CardId))
                slot.Cards.SelectedItem=chosen;
            if(slot.Index==5 && int.TryParse(chosen.CardId,NumberStyles.None,CultureInfo.InvariantCulture,out var borrowed))
                BorrowCardChosen?.Invoke(borrowed);
            return;
        }
        if(result.RemoveCard)
        {
            ClearIdentity(slot,false);
            if(slot.Index==5)BorrowCardChosen?.Invoke(0);
        }
        slot.Type.SelectedIndex=result.Type;
        slot.Level.Text=result.Level;
        slot.Breaks.Text=result.Breaks;
    }

    private sealed class CardDialog : Window
    {
        private readonly UmaSupportDeckCardChoice[] cards;
        private readonly IReadOnlyDictionary<string,(int Level,int Breaks)>? owned;
        private readonly HashSet<string> otherIds;
        private readonly string? selectedId;
        private readonly string key;
        private readonly TextBox search=new(){MinHeight=36};
        private readonly TextBlock searchHint=Line("搜索马娘、卡面名、类型或编号",14,PacerPolishTheme.Mute);
        private readonly ComboBox rarity=new(){MinWidth=110};
        private readonly CheckBox mine=new(){Content="只看已拥有",FontSize=13,VerticalAlignment=VerticalAlignment.Center};
        private readonly ListBox results=new(){Padding=new Thickness(0),BorderThickness=new Thickness(0),Focusable=false};
        private readonly TextBlock count=Line("",13);
        private readonly TextBlock empty=Note("没有符合条件的支援卡，请调整筛选或搜索词。");
        private readonly List<Button> types=new();
        private int type;
        private int columns=5;

        public CardDialog(Slot slot, UmaSupportDeckCardChoice[] catalog,
            IReadOnlyDictionary<string,(int Level,int Breaks)>? inventory,
            string? borrow,HashSet<string> occupied)
        {
            key=slot.Tile.Name![..^4];
            var friend=slot.Index==5;
            selectedId=slot.CardId??(friend?borrow:null);
            owned=friend?null:inventory;
            otherIds=occupied;
            cards=catalog.OrderByDescending(c=>c.CardId==selectedId)
                .ThenBy(c=>otherIds.Contains(c.CardId))
                .ThenByDescending(c=>owned?.ContainsKey(c.CardId)==true)
                .ThenByDescending(c=>c.Rarity=="SSR")
                .ThenBy(c=>c.Name?.StartsWith("国服卡名待核对")==true)
                .ThenByDescending(c=>c.CardId,StringComparer.Ordinal).ToArray();
            Title=friend?"选择好友借卡":"选择自有支援卡 "+(slot.Index+1);
            Name=key+"Dialog"; MinWidth=385; MinHeight=430;
            WindowStartupLocation=WindowStartupLocation.CenterOwner;
            PacerPolishTheme.Install(this);
            PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Panel);
            PacerPolishTheme.Bind(this,Avalonia.Controls.Documents.TextElement.ForegroundProperty,PacerPolishTheme.Text);
            var top=Line(Title,18,PacerPolishTheme.Text);top.FontWeight=FontWeight.SemiBold;
            mine.Name=key+"OwnedOnly";
            mine.IsVisible=owned?.Count>0;
            mine.IsChecked=mine.IsVisible;
            PacerPolishTheme.Bind(mine,CheckBox.ForegroundProperty,PacerPolishTheme.Sub);
            var heading=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=10,Children={top,mine}};
            Grid.SetColumn(mine,1);
            search.Name=key+"Search";
            rarity.Name=key+"Rarity";
            rarity.ItemsSource=cards.Any(c=>c.Rarity=="R") ? new[]{"全部稀有度","SSR","SR","R"} : new[]{"SR / SSR","SSR","SR"};
            rarity.SelectedIndex=0;
            PolishInput(search);PolishInput(rarity);
            // The default Fluent watermark has very low contrast on dark backgrounds.
            searchHint.IsHitTestVisible=false;
            searchHint.Margin=new Thickness(12,0,10,0);
            AutomationProperties.SetName(search,searchHint.Text);
            var inputs=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=10,
                Children={new Panel{Children={search,searchHint}},rarity}};
            Grid.SetColumn(rarity,1);

            var filters=new WrapPanel { Orientation=Orientation.Horizontal };
            filters.Styles.Add(new Style(s=>s.OfType<Button>()){
                Setters={
                    new Setter(TemplatedControl.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.Panel2)),
                    new Setter(TemplatedControl.ForegroundProperty,new DynamicResourceExtension(PacerPolishTheme.Sub)),
                    new Setter(TemplatedControl.BorderBrushProperty,Brushes.Transparent)
                }
            });
            filters.Styles.Add(new Style(s=>s.OfType<Button>().Class("active-card-filter")){
                Setters={
                    new Setter(TemplatedControl.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.AccentSoft)),
                    new Setter(TemplatedControl.ForegroundProperty,new DynamicResourceExtension(PacerPolishTheme.Accent)),
                    new Setter(TemplatedControl.BorderBrushProperty,new DynamicResourceExtension(PacerPolishTheme.Accent))
                }
            });
            var labels=new[]{"全部","速度","耐力","力量","毅力","智力","友人","小组"};
            for(int i=0;i<labels.Length;i++)
            {
                int n=i;
                var filter=new Button{Name=key+"Filter"+i,Content=labels[i],
                    VerticalContentAlignment=VerticalAlignment.Center,BorderThickness=new Thickness(1)};
                filter.Click+=(_,_)=>{type=n;ApplyFilters();};
                filter.Margin=new Thickness(0,0,5,3);
                filter.Padding=new Thickness(10,3);
                filter.FontSize=13;filter.MinHeight=30;filter.Height=30;filter.MinWidth=0;
                filter.CornerRadius=new CornerRadius(7);
                filters.Children.Add(filter);
                types.Add(filter);
            }
            count.Name=key+"Count";count.Margin=new Thickness(5,0,0,3);
            filters.Children.Add(count);
            var libraryHead=new StackPanel {Spacing=10,Children={heading,inputs,filters}};
            var advancedHead=Line("手动填写 · "+(friend?"好友借卡":"自有卡 "+(slot.Index+1)),18,PacerPolishTheme.Text);
            advancedHead.FontWeight=FontWeight.SemiBold;
            var advanced=new StackPanel {Spacing=14,Children={advancedHead}};
            var error=Note("");
            PacerPolishTheme.Bind(error,TextBlock.ForegroundProperty,PacerPolishTheme.Warn);
            error.IsVisible=false;
            var typeBox=new ComboBox {Name=key+"ManualType",ItemsSource=TypeLabels,SelectedIndex=Math.Max(0,slot.Type.SelectedIndex)};
            PolishInput(typeBox);
            var level=Field(key+"ManualLevel");
            level.Text=slot.Level.Text;level.Watermark="未知可留空";
            var breaks=Field(key+"ManualBreaks");
            breaks.Text=slot.Breaks.Text;breaks.Watermark="未知可留空";
            var remove=new CheckBox{Name=key+"RemoveIdentity",Content="只保留类型与数值，清除具体卡片",IsVisible=slot.CardId!=null};
            PacerPolishTheme.Bind(remove,CheckBox.ForegroundProperty,PacerPolishTheme.Text);
            var manualFields=new StackPanel{Spacing=10,MaxWidth=470,HorizontalAlignment=HorizontalAlignment.Stretch,Children={
                Note(friend?"这里填写方案声明。实际借卡条件在配卡页下方设置。":"可只填类型，也可以补充已知的等级和突破。"),
                Note("类型"),typeBox,Note("等级 · 1～50"),level,Note("突破 · 0～4"),breaks,remove,error
            }};
            var manual=new ScrollViewer { Content=manualFields,IsVisible=false };
            ScrollViewer.SetHorizontalScrollBarVisibility(manual,ScrollBarVisibility.Disabled);
            advanced.IsVisible=false;
            void AcceptManual()
            {
                static bool Range(string? s,int min,int max) =>
                    string.IsNullOrWhiteSpace(s)||(int.TryParse(s.Trim(),NumberStyles.Integer,CultureInfo.InvariantCulture,out int n)&&n>=min&&n<=max);
                if(!Range(level.Text,1,50)||!Range(breaks.Text,0,4))
                {
                    error.Text="请填写正确的等级和突破，未知可留空。";
                    error.IsVisible=true;
                    return;
                }
                Close(new ChoiceResult(RemoveCard:remove.IsChecked==true,Type:typeBox.SelectedIndex,
                    Level:level.Text?.Trim()??"",Breaks:breaks.Text?.Trim()??""));
            }

            results.Name=key+"Choices";
            ScrollViewer.SetHorizontalScrollBarVisibility(results,ScrollBarVisibility.Disabled);
            ScrollViewer.SetVerticalScrollBarVisibility(results,ScrollBarVisibility.Auto);
            PacerPolishTheme.Bind(results,ListBox.BackgroundProperty,PacerPolishTheme.Panel);
            // One virtualized item per visible row. Off-screen cards never decode their images.
            results.ItemTemplate=new FuncDataTemplate<UmaSupportDeckCardChoice[]>((row,_)=>{
                var grid=new UniformGrid {Columns=columns,Rows=1,Margin=new Thickness(0,0,0,2)};
                if(row!=null)foreach(var card in row)grid.Children.Add(MakeCard(card));
                return grid;
            });
            results.Styles.Add(new Style(x=>x.OfType<ListBoxItem>()){
                Setters={
                    new Setter(ListBoxItem.HorizontalContentAlignmentProperty,HorizontalAlignment.Stretch),
                    new Setter(ListBoxItem.PaddingProperty,new Thickness(0)),
                    new Setter(ListBoxItem.MarginProperty,new Thickness(0)),
                    new Setter(ListBoxItem.FocusableProperty,false),
                    new Setter(ListBoxItem.BackgroundProperty,Brushes.Transparent)
                }
            });
            empty.HorizontalAlignment=HorizontalAlignment.Center;
            empty.VerticalAlignment=VerticalAlignment.Center;
            var catalogArea=new Panel {Children={results,empty}};
            var clear=Button(key+"Clear","清空卡位",()=>Close(new ChoiceResult(Clear:true)));
            clear.IsEnabled=selectedId!=null||slot.Type.SelectedIndex>0||
                !string.IsNullOrWhiteSpace(slot.Level.Text)||!string.IsNullOrWhiteSpace(slot.Breaks.Text);
            var cancel=Button(key+"Cancel","取消",()=>Close(null));
            var apply=Button(key+"ApplyManual","应用",AcceptManual,primary:true);
            var edit=new Button{Name=key+"Advanced",Content="手动填写"};
            PacerPolishTheme.Secondary(edit);
            void ShowManual(bool show)
            {
                advanced.IsVisible=manual.IsVisible=apply.IsVisible=show;
                libraryHead.IsVisible=catalogArea.IsVisible=clear.IsVisible=!show;
                edit.Content=show?"返回选卡":"手动填写";
                if(show)typeBox.Focus();else search.Focus();
            }
            edit.Click+=(_,_)=>ShowManual(!manual.IsVisible);
            apply.IsVisible=false;
            var footer=new Grid {ColumnDefinitions=new("Auto,Auto,*,Auto,Auto"),ColumnSpacing=8,
                Children={clear,edit,cancel,apply}};
            Grid.SetColumn(edit,1);Grid.SetColumn(cancel,3);Grid.SetColumn(apply,4);
            var root=new Grid{Margin=new Thickness(16,14),RowDefinitions=new("Auto,*,Auto"),RowSpacing=9,
                Children={libraryHead,advanced,catalogArea,manual,footer}};
            Grid.SetRow(manual,1);Grid.SetRow(catalogArea,1);Grid.SetRow(footer,2);
            Content=root;

            Opened+=(_,_)=>search.Focus();
            KeyDown+=(_,e)=>{if(e.Key==Key.Escape){e.Handled=true;Close(null);}};
            search.TextChanged+=(_,_)=>{
                searchHint.IsVisible=string.IsNullOrEmpty(search.Text);
                ApplyFilters();
            };
            rarity.SelectionChanged+=(_,_)=>ApplyFilters();
            mine.IsCheckedChanged+=(_,_)=>ApplyFilters();
            SizeChanged+=(_,e)=>{
                var next=Math.Clamp((int)((e.NewSize.Width-48)/151),2,6);
                if(columns==next)return;
                columns=next;
                ApplyFilters();
            };
            ApplyFilters();
        }

        private void ApplyFilters()
        {
            for(int i=0;i<types.Count;i++)types[i].Classes.Set("active-card-filter",i==type);
            var q=(search.Text??"").Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries);
            var rarityFilter=rarity.SelectedIndex>0 ? rarity.SelectedItem?.ToString():null;
            var matches=cards.Where(c=> (mine.IsChecked!=true||owned?.ContainsKey(c.CardId)==true)
                && (rarityFilter==null || c.Rarity==rarityFilter)
                && (type==0 || c.Type==Types[type])
                && q.All(word=>c.SearchText.Contains(word,StringComparison.OrdinalIgnoreCase)||
                    c.Label.Contains(word,StringComparison.OrdinalIgnoreCase)||c.CardId.Contains(word,StringComparison.OrdinalIgnoreCase))).ToArray();
            empty.IsVisible=matches.Length==0;
            count.Text=matches.Length+" 张";
            results.ItemsSource=matches.Chunk(columns).ToArray();
            if(results.GetVisualDescendants().OfType<ScrollViewer>().FirstOrDefault() is { } scroll)scroll.Offset=default;
        }

        private Button MakeCard(UmaSupportDeckCardChoice card)
        {
            bool selected=card.CardId==selectedId;
            bool blocked=otherIds.Contains(card.CardId)&&!selected;
            var button=new Button
            {
                Name=key+"Choose"+card.CardId,
                HorizontalAlignment=HorizontalAlignment.Stretch, VerticalAlignment=VerticalAlignment.Stretch,
                HorizontalContentAlignment=HorizontalAlignment.Center,VerticalContentAlignment=VerticalAlignment.Center,
                Padding=new Thickness(6,8),Margin=new Thickness(4),CornerRadius=new CornerRadius(10),
                BorderThickness=new Thickness(selected?2:1),IsEnabled=!blocked,
                Cursor=new Cursor(StandardCursorType.Hand)
            };
            PacerPolishTheme.Bind(button,BackgroundProperty,selected?PacerPolishTheme.AccentSoft:PacerPolishTheme.Panel);
            PacerPolishTheme.Bind(button,BorderBrushProperty,selected?PacerPolishTheme.Accent:PacerPolishTheme.Line);
            var name=Line(card.Name??card.Label,14,PacerPolishTheme.Text);
            name.FontWeight=FontWeight.SemiBold;
            var heading=new Grid{ColumnDefinitions=new("Auto,*"),ColumnSpacing=5,Children={TypePill(Array.IndexOf(Types,card.Type)),name}};
            Grid.SetColumn(name,1);
            var art=Thumbnail(card,102);
            art.HorizontalAlignment=HorizontalAlignment.Center;
            var stamp=selected?"已选":blocked?"已编入":null;
            var hint=Line("#"+card.CardId,11);
            var identity=new Grid{ColumnDefinitions=new("*,Auto"),Children={hint}};
            if(owned!=null && owned.TryGetValue(card.CardId,out var item))
            {
                var value=Line($"Lv.{item.Level} · "+(item.Breaks==4?"满破":item.Breaks+"破"),11,PacerPolishTheme.Accent);
                Grid.SetColumn(value,1);identity.Children.Add(value);
            }
            var cover=new Panel{Children={art}};
            if(stamp!=null)cover.Children.Add(new Border { Background=Brush.Parse(selected?"#235FE9":"#46556C"),
                CornerRadius=new CornerRadius(5),Padding=new Thickness(6,2),
                HorizontalAlignment=HorizontalAlignment.Right,VerticalAlignment=VerticalAlignment.Top,
                Child=new TextBlock{Text=stamp,FontSize=11,Foreground=Brushes.White,FontWeight=FontWeight.SemiBold}});
            // Suki measures button content at its natural width. Keep even long names
            // within the tile and align the level column across cards.
            button.Content=new StackPanel{Width=122,Spacing=4,Children={cover,heading,Line(card.Title??"",12),identity}};
            ToolTip.SetTip(button,card.Label+" · #"+card.CardId);
            AutomationProperties.SetName(button,card.Label+" · #"+card.CardId+(stamp==null?"":" · "+stamp));
            button.Click+=(_,_)=>Close(new ChoiceResult(card));
            return button;
        }
    }
}
