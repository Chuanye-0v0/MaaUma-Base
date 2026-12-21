using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.VisualTree;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Styling;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowRunConfigurationEditor
{
    private sealed class TraineeDialog : Window
    {
        private const string Grades="SABCDEFG";
        private readonly string prefix;
        private readonly UmaTraineeChoice? current;
        private readonly DeckInventory inventory;
        private readonly UmaTraineeChoice[] entries;
        private readonly TextBox search=new(){MinHeight=36};
        private readonly CheckBox mine=new(){Content="只看已拥有",FontSize=13,VerticalAlignment=VerticalAlignment.Center};
        private readonly TextBlock count=DeckText("",13);
        private readonly ListBox results=new(){Padding=new Thickness(0),BorderThickness=new Thickness(0),Focusable=false};
        private readonly TextBlock empty=Note("没有符合条件的衣装，请放宽适性要求或清空筛选。");
        private readonly List<Criterion> filters=new();
        private static readonly string[] Stats=["速","耐","力","毅","智"];
        private int columns=3;
        private bool resetting;

        // Indices follow the ten base grades used by the main outfit card.
        private sealed class Criterion(string label,int offset,string[] options,string[] shortNames)
        {
            public readonly string Label=label;
            public readonly string[] Options=options;
            public readonly List<Button> Chips=new();
            public readonly ComboBox Minimum=new(){
                ItemsSource=new[]{"A 及以上","B 及以上","C 及以上","D 及以上","E 及以上","F 及以上"},
                SelectedIndex=0,MinWidth=100,Height=30,MinHeight=28,VerticalContentAlignment=VerticalAlignment.Center
            };
            public int Selected=-1;

            public bool Matches(string? grades)
            {
                if(Selected<0)return true;
                if(grades is not {Length:10})return false;
                var rank=Grades.IndexOf(grades[offset+Selected]);
                return rank>=0 && rank<=Minimum.SelectedIndex+1;
            }

            public string Summary(string grades)
            {
                if(Selected>=0)return Options[Selected]+" "+grades[offset+Selected];
                var best=Enumerable.Range(0,Options.Length).Min(i=>Grades.IndexOf(grades[offset+i]));
                if(best<0)return Label+" —";
                var names=string.Join("/",shortNames.Where((_,i)=>grades[offset+i]==Grades[best]));
                return names+" "+Grades[best];
            }
        }

        public TraineeDialog(UmaTraineeChoice[] choices,DeckInventory inventory,UmaTraineeChoice? current,
            bool allowManual,string prefix)
        {
            this.prefix=prefix+"Trainee";
            this.inventory=inventory;
            this.current=current;
            entries=choices.Where(c=>!c.Manual&&c.CardId!="current")
                .OrderByDescending(c=>c.CardId==current?.CardId)
                .ThenByDescending(c=>inventory.Horses.ContainsKey(c.CardId)).ToArray();
            Title="选择育成马娘";
            Name=this.prefix+"Dialog";
            MinWidth=388;MinHeight=486;
            WindowStartupLocation=WindowStartupLocation.CenterOwner;
            PacerPolishTheme.Install(this);
            PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Panel);
            PacerPolishTheme.Bind(this,Avalonia.Controls.Documents.TextElement.ForegroundProperty,PacerPolishTheme.Text);
            var top=new Grid{ColumnDefinitions=new("*,Auto,Auto"),ColumnSpacing=12};
            top.Children.Add(DeckText(Title,19,PacerPolishTheme.Text,true));
            var profile=DeckText(inventory.Horses.Count>0?inventory.Label??"":"",13);
            profile.MaxWidth=155;
            mine.Name=prefix+"OwnedOnly";
            mine.IsVisible=inventory.Horses.Count>0;
            mine.IsChecked=mine.IsVisible;
            PacerPolishTheme.Bind(mine,CheckBox.ForegroundProperty,PacerPolishTheme.Sub);
            Grid.SetColumn(profile,1);Grid.SetColumn(mine,2);
            top.Children.Add(profile);top.Children.Add(mine);

            search.Name=this.prefix+"Search";
            var placeholder=DeckText("搜索马娘、衣装、别名或编号",14,PacerPolishTheme.Mute);
            placeholder.Margin=new Thickness(11,0,5,0);
            placeholder.IsHitTestVisible=false;
            AutomationProperties.SetName(search,placeholder.Text);
            var reset=ActionButton("Reset","清空筛选",Reset);
            var input=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=10};
            input.Children.Add(new Panel{Children={search,placeholder}});
            Grid.SetColumn(reset,1);input.Children.Add(reset);

            var controls=new StackPanel{Spacing=5};
            AddFilter(controls,new("场地",0,["草地","泥地"],["草地","泥地"]));
            AddFilter(controls,new("距离",2,["短距离","英里","中距离","长距离"],["短","英","中","长"]));
            AddFilter(controls,new("跑法",6,["领跑","跟前","居中","后追"],["领","跟","居","后"]));
            count.Name=this.prefix+"Count";
            var hint=DeckText("按初始适性筛选，未指定的类别显示最高适性",12,PacerPolishTheme.Mute);
            var subhead=new Grid{ColumnDefinitions=new("Auto,*"),ColumnSpacing=12};
            Grid.SetColumn(hint,1);hint.HorizontalAlignment=HorizontalAlignment.Right;
            subhead.Children.Add(count);subhead.Children.Add(hint);
            var header=new StackPanel{Spacing=10,Children={top,input,controls,subhead}};

            // Virtualize rows so opening the chooser only loads the visible outfit portraits.
            results.Name=this.prefix+"Choices";
            ScrollViewer.SetHorizontalScrollBarVisibility(results,ScrollBarVisibility.Disabled);
            PacerPolishTheme.Bind(results,ListBox.BackgroundProperty,PacerPolishTheme.Panel);
            results.ItemTemplate=new FuncDataTemplate<UmaTraineeChoice[]>((row,_)=>{
                var grid=new UniformGrid{Columns=columns,Rows=1};
                if(row!=null)foreach(var entry in row)grid.Children.Add(Tile(entry));
                return grid;
            });
            results.Styles.Add(new Style(s=>s.OfType<ListBoxItem>()){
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
            var catalog=new Panel{Children={results,empty}};
            var other=new WrapPanel();
            foreach(var choice in choices.Where(c=>c.CardId=="current"||c.Manual&&allowManual))
            {
                var button=ActionButton(choice.Manual?"Manual":"Current",choice.Manual?"手动填写":"沿用游戏角色",()=>Close(choice));
                button.Margin=new Thickness(0,0,6,0);
                other.Children.Add(button);
            }
            var cancel=ActionButton("Cancel","取消",()=>Close(null));
            var footer=new Grid{ColumnDefinitions=new("*,Auto"),Children={other,cancel}};
            Grid.SetColumn(cancel,1);
            var body=new Grid{Margin=new Thickness(16,12),RowDefinitions=new("Auto,*,Auto"),RowSpacing=8,
                Children={header,catalog,footer}};
            Grid.SetRow(catalog,1);Grid.SetRow(footer,2);
            Content=body;
            search.TextChanged+=(_,_)=>{placeholder.IsVisible=string.IsNullOrEmpty(search.Text);Refresh();};
            mine.IsCheckedChanged+=(_,_)=>Refresh();
            KeyDown+=(_,e)=>{
                if(e.Key==Key.Escape){e.Handled=true;Close(null);}
                else if(e.Key==Key.Enter && search.IsFocused && results.ItemsSource is UmaTraineeChoice[][] {Length:1} rows && rows[0].Length==1)
                {e.Handled=true;Close(rows[0][0]);}
            };
            Opened+=(_,_)=>search.Focus();
            SizeChanged+=(_,e)=>{
                var width=e.NewSize.Width;
                profile.IsVisible=width>=560;
                hint.IsVisible=width>=465;
                var narrow=width<590;
                foreach(var rule in filters)
                    for(int i=0;i<rule.Chips.Count;i++)
                    {
                        var chip=rule.Chips[i];
                        chip.Content=i==0?"不限":narrow?rule.Options[i-1][..1]:rule.Options[i-1];
                        chip.Width=narrow?(i==0?40:34):68;
                        chip.Margin=new Thickness(0,0,narrow?2:5,0);
                    }
                var next=Math.Clamp((int)((width-70)/248),1,4);
                if(columns!=next){columns=next;Refresh();}
            };
            Refresh();
        }

        private Button ActionButton(string key,string text,Action action)
        {
            var b=new Button{Name=prefix+key,Content=text,VerticalAlignment=VerticalAlignment.Center};
            PacerPolishTheme.Secondary(b);
            b.FontSize=13;b.MinHeight=32;b.Padding=new Thickness(12,4);
            b.Click+=(_,_)=>action();
            return b;
        }

        private void AddFilter(StackPanel panel,Criterion filter)
        {
            var key=prefix+"Filter"+filters.Count;
            filters.Add(filter);
            var choices=DeckRow(0);
            choices.Styles.Add(new Style(s=>s.OfType<Button>()){
                Setters={
                    new Setter(Button.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.Panel2)),
                    new Setter(Button.ForegroundProperty,new DynamicResourceExtension(PacerPolishTheme.Sub)),
                    new Setter(Button.BorderBrushProperty,Brushes.Transparent)
                }
            });
            choices.Styles.Add(new Style(s=>s.OfType<Button>().Class("active-aptitude")){
                Setters={
                    new Setter(Button.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.AccentSoft)),
                    new Setter(Button.ForegroundProperty,new DynamicResourceExtension(PacerPolishTheme.Accent)),
                    new Setter(Button.BorderBrushProperty,new DynamicResourceExtension(PacerPolishTheme.Accent))
                }
            });
            for(int i=-1;i<filter.Options.Length;i++)
            {
                var index=i;
                var label=i<0?"不限":filter.Options[i];
                var chip=new Button{Name=key+"Option"+(i+1),Content=label,FontSize=13,
                    CornerRadius=new CornerRadius(7),MinHeight=28,Height=29,MinWidth=0,Width=68,
                    BorderThickness=new Thickness(1),Padding=new Thickness(1,0),Margin=new Thickness(0,0,5,0),
                    VerticalContentAlignment=VerticalAlignment.Center,HorizontalContentAlignment=HorizontalAlignment.Center};
                AutomationProperties.SetName(chip,filter.Label+" "+label);
                chip.Click+=(_,_)=>{filter.Selected=filter.Selected==index?-1:index;Refresh();};
                filter.Chips.Add(chip);
                choices.Children.Add(chip);
            }
            filter.Minimum.Name=key+"Minimum";
            filter.Minimum.FontSize=13;
            filter.Minimum.Padding=new Thickness(7,1);
            AutomationProperties.SetName(filter.Minimum,filter.Label+"最低适性");
            filter.Minimum.SelectionChanged+=(_,_)=>Refresh();
            var line=new Grid{ColumnDefinitions=new("35,*,Auto"),ColumnSpacing=6,
                Children={DeckText(filter.Label,13,PacerPolishTheme.Sub,true),choices,filter.Minimum}};
            Grid.SetColumn(choices,1);Grid.SetColumn(filter.Minimum,2);
            panel.Children.Add(line);
        }

        private void Reset()
        {
            resetting=true;
            search.Text="";
            mine.IsChecked=false;
            foreach(var rule in filters){rule.Selected=-1;rule.Minimum.SelectedIndex=0;}
            resetting=false;
            Refresh();
            search.Focus();
        }

        private static string? Aptitude(UmaTraineeChoice c)=>BaseGrades(c);

        private void Refresh()
        {
            if(resetting)return;
            foreach(var rule in filters)
            {
                rule.Minimum.IsEnabled=rule.Selected>=0;
                for(int i=0;i<rule.Chips.Count;i++)
                    rule.Chips[i].Classes.Set("active-aptitude",rule.Selected==i-1);
            }
            var tokens=(search.Text??"").Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries);
            var hits=entries.Where(c=>(mine.IsChecked!=true||inventory.Horses.ContainsKey(c.CardId))
                && tokens.All(t=>c.SearchText.Contains(t,StringComparison.OrdinalIgnoreCase)||c.CardId.Contains(t,StringComparison.Ordinal))
                && filters.All(f=>f.Matches(Aptitude(c)))).ToArray();
            count.Text=$"{hits.Length} 套衣装";
            empty.IsVisible=hits.Length==0;
            results.ItemsSource=hits.Chunk(columns).ToArray();
            if(results.GetVisualDescendants().OfType<ScrollViewer>().FirstOrDefault() is { } scroll)scroll.Offset=default;
        }

        private Button Tile(UmaTraineeChoice entry)
        {
            var selected=current?.CardId==entry.CardId;
            var tile=new Button{Name=prefix+"Pick"+entry.CardId,HorizontalAlignment=HorizontalAlignment.Stretch,
                HorizontalContentAlignment=HorizontalAlignment.Center,VerticalContentAlignment=VerticalAlignment.Center,
                Margin=new Thickness(4),Padding=new Thickness(7,8),BorderThickness=new Thickness(selected?2:1),
                CornerRadius=new CornerRadius(10),Cursor=new Cursor(StandardCursorType.Hand)};
            PacerPolishTheme.Bind(tile,Button.BackgroundProperty,selected?PacerPolishTheme.AccentSoft:PacerPolishTheme.Panel);
            PacerPolishTheme.Bind(tile,Button.BorderBrushProperty,selected?PacerPolishTheme.Accent:PacerPolishTheme.Line);
            var art=new Image{Width=66,Height=66,Stretch=Stretch.Uniform};
            var portrait=new Panel{Children={art}};
            var placeholder=DeckText(entry.CharacterName.Length>0?entry.CharacterName[..1]:"马",23,PacerPolishTheme.Mute,true);
            placeholder.HorizontalAlignment=HorizontalAlignment.Center;
            portrait.Children.Add(placeholder);
            art.Loaded+=(_,_)=>{
                art.Source=ReadTraineeArt(entry.IconPath);
                placeholder.IsVisible=art.Source==null;
            };
            art.Unloaded+=(_,_)=>{(art.Source as IDisposable)?.Dispose();art.Source=null;};
            var caption=new Grid{ColumnDefinitions=new("*,Auto")};
            caption.Children.Add(DeckText(entry.CharacterName,15,PacerPolishTheme.Text,true));
            if(selected)
            {
                var tag=DeckText("当前",12,PacerPolishTheme.Accent,true);
                Grid.SetColumn(tag,1);caption.Children.Add(tag);
            }
            var own=inventory.Horses.TryGetValue(entry.CardId,out var item);
            var level=own?$"★ {item.Stars}   觉醒 Lv.{item.Awakening}":inventory.Horses.Count>0?"库存未收录":"#"+entry.CardId;
            if(entry.PendingCn)level=UmaUafPreviewCatalog.PendingLabel+" · "+level;
            var details=new StackPanel{Spacing=4,VerticalAlignment=VerticalAlignment.Center,
                Children={caption,DeckText(entry.OutfitName??"",13),
                    DeckText(level,12,own||entry.PendingCn?PacerPolishTheme.Warn:PacerPolishTheme.Mute)}};
            var identity=new Grid{ColumnDefinitions=new("66,*"),ColumnSpacing=9,Children={portrait,details}};
            Grid.SetColumn(details,1);
            var grades=Aptitude(entry);
            var badges=DeckRow(0);
            if(grades is {Length:10})
            {
                foreach(var rule in filters)
                {
                    var text=rule.Summary(grades);
                    var badge=rule.Selected>=0 ? TraineeBadge(text,PacerPolishTheme.Accent,PacerPolishTheme.AccentSoft)
                        : TraineeBadge(text,PacerPolishTheme.Sub,PacerPolishTheme.Panel2);
                    badge.Padding=new Thickness(6,2);
                    badges.Children.Add(badge);
                }
            }
            else badges.Children.Add(DeckText("暂无适性资料",12,PacerPolishTheme.Mute));
            var body=new StackPanel{Width=218,Spacing=5,Children={identity}};
            var growth=string.Join("    ",GrowthBonuses(entry).Select(x=>$"{Stats[x.Index]} +{x.Percent}%"));
            if(growth.Length>0)body.Children.Add(DeckText(growth,12,PacerPolishTheme.Ok,true));
            body.Children.Add(badges);
            tile.Content=body;
            ToolTip.SetTip(tile,entry.Label+" · #"+entry.CardId+"\n"+growth);
            AutomationProperties.SetName(tile,entry.Label+" "+level);
            tile.Click+=(_,_)=>Close(entry);
            return tile;
        }
    }
}
