using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaSupportDeckInputEditor
{
    public ContentControl HeaderSlot { get; } = new()
    {
        HorizontalContentAlignment = HorizontalAlignment.Stretch,
        VerticalContentAlignment = VerticalAlignment.Center
    };

    private string? borrowedId;
    private int? borrowedLevel, borrowedBreak;
    private IReadOnlyDictionary<string,(int Level,int Breaks)>? inventory;

    // These two data sources only decorate the tiles. In particular, an
    // inventory refresh must never write card IDs, levels, or breaks to a slot.
    public void SetOwnedInventory(IReadOnlyDictionary<string,(int Level,int Breaks)> known)
    {
        if(!ReferenceEquals(known,inventory))activeDialog?.Close(null);
        inventory = known;
        foreach (var slot in slots.Take(5)) RefreshTile(slot);
    }

    public void SetBorrowedCard(int cardId, int? minLevel=null, int? minBreak=null)
    {
        borrowedId = cardId > 0 ? cardId.ToString(CultureInfo.InvariantCulture) : null;
        borrowedLevel = minLevel;
        borrowedBreak = minBreak;
        RefreshTile(slots[5]);
    }

    private Control BuildDeckHeader()
    {
        var title=PacerPolishTheme.TextBlock("支援卡组",PacerPolishTheme.SectionSize);
        title.FontWeight=FontWeight.SemiBold;
        HeaderSlot.Name=Name+"HeaderSlot";
        var head=new Grid { ColumnDefinitions=new("Auto,*,Auto"), RowDefinitions=new("Auto,Auto"),
            ColumnSpacing=12, Children={title,HeaderSlot,applyOwned} };
        Grid.SetColumn(HeaderSlot,1);
        Grid.SetColumn(applyOwned,2);
        applyOwned.VerticalAlignment=VerticalAlignment.Center;
        PacerPolishTheme.Bind(applyOwned,CheckBox.ForegroundProperty,PacerPolishTheme.Text);
        head.SizeChanged+=(_,e)=>{
            bool narrow=e.NewSize.Width < 795;
            Grid.SetColumn(HeaderSlot,narrow?0:1);
            Grid.SetRow(HeaderSlot,narrow?1:0);
            Grid.SetColumnSpan(HeaderSlot,narrow?3:1);
            head.RowSpacing=narrow && HeaderSlot.Content!=null ? 6 : 0;
        };
        return head;
    }

    private Control BuildDeckTiles(string prefix)
    {
        var grid=new UniformGrid { Name=prefix+"Tiles",Columns=3,Margin=new Thickness(-4) };
        for (var i=0;i<6;i++)
        {
            var slot=BuildSlot(i,prefix);
            slots.Add(slot);
            var tile=slot.Tile=Button(prefix+"Slot"+i+"Edit","",()=>_ = EditSlotAsync(slot));
            tile.Padding=new Thickness(9,8);
            tile.Margin=new Thickness(4);
            tile.CornerRadius=new CornerRadius(10);
            tile.Cursor=new Cursor(StandardCursorType.Hand);
            tile.HorizontalAlignment=tile.HorizontalContentAlignment=HorizontalAlignment.Stretch;
            PacerPolishTheme.Bind(tile,TemplatedControl.BackgroundProperty,PacerPolishTheme.Panel);
            PacerPolishTheme.Bind(tile,TemplatedControl.BorderBrushProperty,i==5?PacerPolishTheme.Warn:PacerPolishTheme.Line);
            grid.Children.Add(tile);
        }
        grid.SizeChanged+=(_,e)=>grid.Columns=e.NewSize.Width>=744?3:e.NewSize.Width>=490?2:1;
        return grid;
    }

    private static TextBlock Line(string text,double size=13,string color=PacerPolishTheme.Sub)
    {
        var line=PacerPolishTheme.TextBlock(text,size,color);
        line.TextWrapping=TextWrapping.NoWrap;
        line.TextTrimming=TextTrimming.CharacterEllipsis;
        return line;
    }

    private static Border Thumbnail(UmaSupportDeckCardChoice? choice, double width)
    {
        var fallback=Line(choice==null?"＋":choice.Rarity??"卡",choice==null?22:13,
            choice==null?PacerPolishTheme.Accent:PacerPolishTheme.Sub);
        fallback.HorizontalAlignment=HorizontalAlignment.Center;
        var art=new Image { Stretch=Stretch.UniformToFill };
        var layers=new Panel { Children={fallback,art} };
        var box=new Border { Width=width,Height=width*4/3,CornerRadius=new CornerRadius(7),
            ClipToBounds=true, Child=layers };
        PacerPolishTheme.Bind(box,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        if (!string.IsNullOrWhiteSpace(choice?.ArtPath))
        {
            if(width>=60 && !string.IsNullOrWhiteSpace(choice.Rarity))
            {
                layers.Children.Add(new Border { HorizontalAlignment=HorizontalAlignment.Left,
                    VerticalAlignment=VerticalAlignment.Bottom,Background=Brush.Parse("#BA182039"),
                    Padding=new Thickness(4,1),CornerRadius=new CornerRadius(0,5,0,0),
                    Child=new TextBlock { Text=choice.Rarity,FontWeight=FontWeight.Bold,FontSize=11,
                        Foreground=choice.Rarity=="SSR"?Brush.Parse("#FFE38E"):Brushes.White }
                });
            }
            art.Loaded+=(_,_)=>
            {
                try
                {
                    using var stream=File.OpenRead(choice.ArtPath);
                    art.Source=Bitmap.DecodeToWidth(stream,(int)(width*2));
                    fallback.IsVisible=false;
                }
                catch (Exception) { fallback.IsVisible=true; } // Missing or undecodable art: keep name and rarity.
            };
            art.Unloaded+=(_,_)=>
            {
                (art.Source as Bitmap)?.Dispose();
                art.Source=null;
            };
        }
        return box;
    }

    private static Border TypePill(int index)
    {
        var (label,color)=index switch
        {
            1=>("速","#2176D6"),2=>("耐","#BD4253"),3=>("力","#AA6021"),
            4=>("根","#C13575"),5=>("智","#00816D"),6=>("友","#087883"),
            7=>("组","#7254AE"),_=>("","Transparent")
        };
        var text=new TextBlock { Text=label,FontSize=12,Foreground=Brushes.White,FontWeight=FontWeight.SemiBold };
        return new Border { Child=text,Background=Brush.Parse(color),CornerRadius=new CornerRadius(5),
            VerticalAlignment=VerticalAlignment.Center,Padding=new Thickness(5,2),IsVisible=index>0 };
    }

    private void RefreshTile(Slot slot)
    {
        bool friend=slot.Index==5;
        string? id=slot.CardId ?? (friend && !referenceOnly ? borrowedId : null);
        var card=catalog.FirstOrDefault(c=>c.CardId==id);
        int type=slot.Type.SelectedIndex;
        if ((type<=0 || slot.CardId==null) && card?.Type!=null) type=Array.IndexOf(Types,card.Type);
        string position=friend?"好友借卡":"自有卡 "+(slot.Index+1);
        bool conflict=friend && borrowedId!=null && slot.CardId!=null && slot.CardId!=borrowedId && !referenceOnly;
        string name=card?.Name??card?.Label??(id!=null?"#"+id:position);
        string title=card?.Title??(id==null?"点击选择支援卡":card==null?"图鉴未收录":position);
        string level=slot.Level.Text?.Trim()??"", stage=slot.Breaks.Text?.Trim()??"";
        bool fromInventory=false;
        if (!friend && !referenceOnly && id!=null && inventory!=null && inventory.TryGetValue(id,out var item))
        {
            if(level.Length==0 && item.Level is >=1 and <=50){level=item.Level.ToString();fromInventory=true;}
            if(stage.Length==0 && item.Breaks is >=0 and <=4){stage=item.Breaks.ToString();fromInventory=true;}
        }
        bool useBorrow=friend && !referenceOnly && borrowedId!=null && !conflict;
        string rank=level.Length>0?"Lv. "+level:"";
        string breaks=int.TryParse(stage,out var b) && b is >=0 and <=4 ?
            new string('◆',b)+new string('◇',4-b) : "";
        if(useBorrow)
        {
            rank=borrowedLevel is >=1 and <=50 ? $"Lv. ≥ {borrowedLevel}" : "";
            breaks=borrowedBreak switch {4=>"满破", >0=>"≥ "+borrowedBreak+" 破", 0=>"突破不限", _=>""};
        }
        var text=string.Join("   ",new[]{rank,breaks}.Where(s=>s.Length>0));
        if(conflict) text="与借卡设置不一致";
        else if(text.Length==0) text=id==null ? (friend?"沿用借卡设置":"可仅填写类型") : "等级、突破未填";
        var nameLine=Line(name,15,PacerPolishTheme.Text);
        nameLine.FontWeight=FontWeight.SemiBold;
        var caption=new Grid { ColumnDefinitions=new("Auto,*,Auto,Auto"),ColumnSpacing=5 };
        caption.Children.Add(TypePill(type));
        Grid.SetColumn(nameLine,1);caption.Children.Add(nameLine);
        var tag=Line(friend?"借用":fromInventory?"库存":"",12,friend?PacerPolishTheme.Warn:PacerPolishTheme.Sub);
        Grid.SetColumn(tag,2);caption.Children.Add(tag);
        var edit=new PathIcon { Width=12,Height=12,VerticalAlignment=VerticalAlignment.Center,Opacity=.72,
            IsVisible=!referenceOnly, Data=Geometry.Parse("M 3,17 L 3,21 7,21 18,10 14,6 Z M 15,5 L 19,9 21,7 Q 22,6 21,5 L 19,3 Q 18,2 17,3 Z") };
        PacerPolishTheme.Bind(edit,PathIcon.ForegroundProperty,PacerPolishTheme.Sub);
        Grid.SetColumn(edit,3);caption.Children.Add(edit);
        Control detail=Line(text,13,conflict?PacerPolishTheme.Warn:PacerPolishTheme.Text);
        if(!conflict && !useBorrow && breaks.Length>0)
        {
            var diamonds=Line(breaks,16,PacerPolishTheme.Warn);
            ToolTip.SetTip(diamonds,stage+" 破");
            detail=new StackPanel { Orientation=Orientation.Horizontal,Spacing=7,
                Children={Line(rank,13,PacerPolishTheme.Text),diamonds} };
        }
        var body=new StackPanel { Spacing=5,VerticalAlignment=VerticalAlignment.Center,
            Children={caption,Line(title),detail} };
        Grid.SetColumn(body,1);
        slot.Tile.Content=new Grid { ColumnDefinitions=new("Auto,*"),ColumnSpacing=10,
            Children={Thumbnail(card,69),body} };
        var description=position+" · "+(card?.Label??(id!=null?"#"+id:"选择支援卡"))+" · "+text;
        AutomationProperties.SetName(slot.Tile,description);
        ToolTip.SetTip(slot.Tile,description+(fromInventory?"\n空白项沿用库存显示，仅供参考。":"")+
            (conflict?$"\n已指定借卡 #{borrowedId}，请在借卡位选择要使用的卡。":""));
    }
}
