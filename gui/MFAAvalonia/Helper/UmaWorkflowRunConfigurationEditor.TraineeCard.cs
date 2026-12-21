using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowRunConfigurationEditor
{
    // Per-outfit display facts are separate from the configuration model.
    private static readonly Lazy<JObject> TraineeDisplay = new(() => {
        using var stream = typeof(UmaWorkflowRunConfigurationEditor).Assembly.GetManifestResourceStream("pacer-trainee-display.json");
        if (stream==null) return new JObject();
        using var reader = new StreamReader(stream);
        return JObject.Parse(reader.ReadToEnd())["records"] as JObject ?? new JObject();
    });

    internal static string? DisplayOutfit(string? id) =>
        string.IsNullOrEmpty(id) ? null : TraineeDisplay.Value[id]?["outfit"]?.ToString();

    private static string? BaseGrades(UmaTraineeChoice? choice) =>
        choice?.Aptitude ?? (choice==null ? null : TraineeDisplay.Value[choice.CardId]?["apt"]?.ToString());

    private static IEnumerable<(int Index,int Percent)> GrowthBonuses(UmaTraineeChoice? choice)
    {
        if (choice==null) yield break;
        var bonuses=choice.StatBonus ?? (TraineeDisplay.Value[choice.CardId]?["growth"] as JArray)?.Values<int>().ToArray();
        if(bonuses==null)yield break;
        for(int i=0;i<Math.Min(5,bonuses.Count);i++)
        {
            var percent=bonuses[i];
            if(percent>0)yield return (i,percent);
        }
    }

    private static Border TraineeBadge(string text,string fg,string bg)
    {
        var badge=new Border{Child=DeckText(text,12,fg,true),CornerRadius=new CornerRadius(5),
            Padding=new Thickness(7,3),Margin=new Thickness(0,0,6,0)};
        PacerPolishTheme.Bind(badge,Border.BackgroundProperty,bg);
        return badge;
    }

    // Scope the preview to this deck, independent of saved settings and the native-grade chooser.
    private sealed class OpeningAptitudes : Border
    {
        private string? grades;
        private Dictionary<string,int> stars=new();

        public OpeningAptitudes()
        {
            BorderThickness=new Thickness(0,1,0,0);
            Padding=new Thickness(0,7,0,0);
            PacerPolishTheme.Bind(this,BorderBrushProperty,PacerPolishTheme.Line);
        }

        public void SetOutfit(string? value)
        {
            grades=value;
            Refresh();
        }

        public void SetFactors(ParentFactorLine[] lines)
        {
            // The summary already deduplicates each member and includes both pairs of grandparents.
            stars=lines.Where(line=>line.Kind=="red").ToDictionary(line=>line.Name,line=>line.All.Sum()??0);
            Refresh();
        }

        private void Refresh()
        {
            IsVisible=grades is {Length:10};
            Child=IsVisible?Aptitudes(grades!,stars):null;
        }
    }

    private static Control Aptitudes(string grades,IReadOnlyDictionary<string,int> stars)
    {
        var table=new Grid{RowDefinitions=new("*,*,*"),ColumnDefinitions=new("36,*,*,*,*"),
            ColumnSpacing=3,RowSpacing=4};
        int n=0;
        string[][] labels={new[]{"场地","草地","泥地"},new[]{"距离","短","英","中","长"},new[]{"跑法","领","跟","居","后"}};
        string[][] full={new[]{"草地","泥地"},new[]{"短距离","英里","中距离","长距离"},new[]{"领跑","跟前","居中","后追"}};
        var gains=new List<string>();
        for(int i=0;i<labels.Length;i++)
        for(int j=0;j<labels[i].Length;j++)
        {
            Control child;
            if(j==0)child=DeckText(labels[i][0],12,PacerPolishTheme.Mute);
            else
            {
                var name=full[i][j-1];
                var native=grades[n++].ToString();
                var red=stars.GetValueOrDefault(name);
                var grade=ParentLocalRouteView.ConfirmedStartRank(native,red)??native;
                var raised=grade!=native;
                var row=DeckRow(4);
                row.Name="OpeningAptitude"+(n-1);
                row.Children.Add(DeckText(labels[i][j],12,PacerPolishTheme.Sub));
                var (ink,tint)=grade switch {
                    "A" or "S"=>(PacerPolishTheme.Warn,PacerPolishTheme.WarnSoft),
                    "B" or "C"=>(PacerPolishTheme.Accent,PacerPolishTheme.AccentSoft),
                    "D"=>(PacerPolishTheme.Ok,PacerPolishTheme.OkSoft),
                    _=>(PacerPolishTheme.Mute,PacerPolishTheme.Panel2)
                };
                var symbol=TraineeBadge(raised?grade+"↑":grade,raised?PacerPolishTheme.Warn:ink,raised?PacerPolishTheme.WarnSoft:tint);
                symbol.Padding=new Thickness(raised?3:5,1);
                symbol.Margin=new Thickness(0);
                if(raised)
                {
                    // Warm gold, independent of the usual rank colours. Keep an arrow for colour-blind users.
                    void Paint()
                    {
                        var dark=symbol.ActualThemeVariant==Avalonia.Styling.ThemeVariant.Dark;
                        symbol.Background=Brush.Parse(dark?"#65501D":"#FFDF73");
                        ((TextBlock)symbol.Child!).Foreground=Brush.Parse(dark?"#FFEC9B":"#704000");
                    }
                    symbol.ActualThemeVariantChanged+=(_,_)=>Paint();
                    Paint();
                    gains.Add($"{name} {native}→{grade}");
                }
                row.Children.Add(symbol);
                var description=red==0?$"{name}原生适性 {native}":$"{name}  {native} → {grade}　已知红因子 ★{red} · 开局最高 A";
                ToolTip.SetTip(row,description);
                Avalonia.Automation.AutomationProperties.SetName(row,description);
                child=row;
            }
            Grid.SetColumn(child,j);Grid.SetRow(child,i);table.Children.Add(child);
        }
        if(gains.Count>0)
        {
            var summary=DeckText("开局预估  "+string.Join("  ",gains),11,PacerPolishTheme.Warn,true);
            summary.Name="OpeningAptitudeSummary";
            summary.HorizontalAlignment=HorizontalAlignment.Right;
            ToolTip.SetTip(summary,"仅计已指定种马与祖辈的已知红因子，沿用游戏或星数未读的部分未计入。");
            Grid.SetColumn(summary,3);Grid.SetColumnSpan(summary,2);table.Children.Add(summary);
        }
        return table;
    }

    private static Bitmap? ReadTraineeArt(string path)
    {
        if(!File.Exists(path))return null;
        try {return new Bitmap(path);}
        catch(Exception e) when(e is IOException or ArgumentException or UnauthorizedAccessException or NotSupportedException)
        {return null;}
    }

    private static Control TraineeFigure(UmaTraineeChoice? choice,JObject? profile,Action choose)
    {
        var canvas=new Canvas{ClipToBounds=true,Background=Brushes.Transparent,Cursor=new Cursor(StandardCursorType.Hand)};
        canvas.Tapped+=(_,_)=>choose();
        var box=new Grid{ClipToBounds=true,MinHeight=198,Children={canvas}};
        PacerPolishTheme.Bind(box,Grid.BackgroundProperty,PacerPolishTheme.AccentSoft);
        Bitmap? art=null;
        var framing=profile?["frame"] as JArray;
        if(choice!=null && framing?.Count==3)
            art=ReadTraineeArt(Path.Combine(AppContext.BaseDirectory,"resource","pacer","trainees",choice.CardId+".png"));
        var full=art!=null;
        art??=ReadTraineeArt(choice?.IconPath??"");
        if(art==null)
        {
            var caption = choice!=null && !choice.Manual && choice.CardId!="current"
                ? choice.CharacterName+"\n"+choice.OutfitName : "选择衣装";
            box.Children.Add(new TextBlock{Text=caption,TextWrapping=TextWrapping.Wrap,TextAlignment=TextAlignment.Center,
                Margin=new Thickness(10),IsHitTestVisible=false,HorizontalAlignment=HorizontalAlignment.Center,
                VerticalAlignment=VerticalAlignment.Center,Foreground=Brushes.Gray});
            return box;
        }
        var image=new Image{Source=art,Stretch=Stretch.Uniform};
        canvas.Children.Add(image);
        canvas.SizeChanged+=(_,e)=>{
            var size=e.NewSize;
            if(size.Width<1||size.Height<1)return;
            var height=full?size.Height*(double)framing![0]!/100:Math.Min(size.Height*.79,size.Width*.82);
            var width=height*art.PixelSize.Width/art.PixelSize.Height;
            image.Height=height;image.Width=width;
            Canvas.SetLeft(image,size.Width*.5-width*(full?(double)framing![2]!/100:.5));
            Canvas.SetTop(image,full?size.Height*(double)framing![1]!/100:(size.Height-height)*.5);
        };
        if(full)
        {
            var open=new Button{Content="立绘",HorizontalAlignment=HorizontalAlignment.Right,
                VerticalAlignment=VerticalAlignment.Bottom,Margin=new Thickness(8)};
            PacerPolishTheme.Secondary(open);open.MinHeight=24;open.Height=26;
            open.Padding=new Thickness(8,1);open.FontSize=12;
            open.Click+=async(_,_)=>{
                if(TopLevel.GetTopLevel(open) is not Window owner)return;
                var dialog=new Window{Title=choice!.Label,Width=380,Height=580,
                    WindowStartupLocation=WindowStartupLocation.CenterOwner,
                    Content=new Image{Source=art,Margin=new Thickness(12),Stretch=Stretch.Uniform}};
                PacerPolishTheme.Install(dialog);
                PacerPolishTheme.Bind(dialog,Window.BackgroundProperty,PacerPolishTheme.Panel);
                await dialog.ShowDialog(owner);
            };
            box.Children.Add(open);
        }
        return box;
    }

    private TraineeDialog? traineeDialog;

    private Control VisualTrainee(UmaTraineeChoice? selected,UmaTraineeChoice[] choices,DeckInventory inventory,OpeningAptitudes aptitude,
        Control nameField,Control concreteHint,string prefix,DirtyComparison dirty,Action<UmaTraineeChoice> commit,
        bool allowManual)
    {
        var figure=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch,
            VerticalContentAlignment=VerticalAlignment.Stretch,ClipToBounds=true};
        var details=new StackPanel{Spacing=6,Margin=new Thickness(14,10),VerticalAlignment=VerticalAlignment.Center};
        var button=new Button{Name=prefix+"character_id",HorizontalAlignment=HorizontalAlignment.Stretch,
            HorizontalContentAlignment=HorizontalAlignment.Left,Cursor=new Cursor(StandardCursorType.Hand)};
        PacerPolishTheme.Secondary(button);
        button.MinHeight=36;button.Height=36;button.Padding=new Thickness(8,1);
        button.CornerRadius=new CornerRadius(8);
        var change=new Button{Name=prefix+"ChooseTrainee",Content="更换马娘  ›",FontSize=13,
            HorizontalAlignment=HorizontalAlignment.Right};
        PacerPolishTheme.Secondary(change);
        change.MinHeight=26;change.Height=26;change.FontSize=13;change.Padding=new Thickness(9,1);
        PacerPolishTheme.Bind(change,Button.BackgroundProperty,PacerPolishTheme.AccentSoft);
        PacerPolishTheme.Bind(change,Button.ForegroundProperty,PacerPolishTheme.Accent);
        var header=new Grid{ColumnDefinitions=new("*,Auto")};
        header.Children.Add(WithDirtyDot(Heading("育成马娘"),dirty,button));
        Grid.SetColumn(change,1);header.Children.Add(change);
        details.Children.Add(header);details.Children.Add(button);
        var choice=selected;
        void Choose(UmaTraineeChoice c)
        {
            if(choice==c)return;
            choice=c;
            Show();
            commit(c);
        }

        async void OpenPicker()
        {
            if(traineeDialog!=null||TopLevel.GetTopLevel(button) is not Window owner)return;
            var popup=traineeDialog=new TraineeDialog(choices,inventory,choice,allowManual,prefix){
                RequestedThemeVariant=owner.ActualThemeVariant,
                Width=Math.Clamp(owner.ClientSize.Width-44,388,930),
                Height=Math.Clamp(owner.ClientSize.Height-48,486,720)
            };
            try
            {
                var chosen=await popup.ShowDialog<UmaTraineeChoice?>(owner);
                if(chosen!=null&&TopLevel.GetTopLevel(button)==owner)Choose(chosen);
            }
            finally { traineeDialog=null; }
        }
        var profileLine=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=4};
        var ownership=new ContentControl{VerticalContentAlignment=VerticalAlignment.Center};
        var alternate=DeckRow(5);
        Grid.SetColumn(alternate,1);
        profileLine.Children.Add(ownership);profileLine.Children.Add(alternate);
        details.Children.Add(profileLine);
        var growth=new WrapPanel();
        details.Children.Add(growth);
        details.Children.Add(aptitude);
        details.Children.Add(nameField);details.Children.Add(concreteHint);

        void Show()
        {
            var id=choice?.CardId??"";
            var info=TraineeDisplay.Value[id] as JObject;
            var title=DeckRow(8);
            var concrete=choice!=null&&!choice.Manual&&id!="current";
            title.Children.Add(DeckText(concrete?choice!.CharacterName:choice?.Label??"选择马娘与衣装",16,PacerPolishTheme.Text,true));
            if(concrete)title.Children.Add(DeckText(choice!.OutfitName??"",13));
            button.Content=title;
            ToolTip.SetTip(button,choice?.Label??"选择马娘与衣装");
            Avalonia.Automation.AutomationProperties.SetName(button,"选择育成马娘 "+choice?.Label);
            figure.Content=TraineeFigure(choice,info,OpenPicker);
            alternate.Children.Clear();growth.Children.Clear();
            var indicators=new WrapPanel{VerticalAlignment=VerticalAlignment.Center};
            if(choice?.PendingCn==true)indicators.Children.Add(DeckText(UmaUafPreviewCatalog.PendingLabel+"  ",12,PacerPolishTheme.Warn,true));
            if(inventory.Horses.TryGetValue(id,out var own))
            {
                indicators.Children.Add(DeckText(new string('★',own.Stars)+" ",15,PacerPolishTheme.Warn,true));
                indicators.Children.Add(DeckText("觉醒 Lv."+own.Awakening,12));
            }
            else indicators.Children.Add(DeckText(inventory.Horses.Count>0?"库存未收录":"未录入资料 · 可选全部衣装",12,PacerPolishTheme.Mute));
            ownership.Content=indicators;
            ToolTip.SetTip(ownership,inventory.Label==null?null:"资料来源 · "+inventory.Label);
            var same=choices.Where(c=>!string.IsNullOrEmpty(choice?.CharacterId)
                ? c.CharacterId==choice.CharacterId
                : c.CharacterName==choice?.CharacterName&&!string.IsNullOrEmpty(c.CharacterName)).ToArray();
            if(same.Length>1)
            foreach(var sibling in same)
            {
                var image=ReadTraineeArt(sibling.IconPath);
                var b=new Button{Name=prefix+"Outfit"+sibling.CardId,Width=31,Height=31,MinWidth=0,MinHeight=0,
                    BorderThickness=new Thickness(sibling.CardId==id?2:1),CornerRadius=new CornerRadius(6),
                    Padding=new Thickness(1),Content=image!=null ? new Image{Source=image,Stretch=Stretch.Uniform}
                        : DeckText(sibling.CardId[^2..],12,PacerPolishTheme.Sub,true)};
                PacerPolishTheme.Bind(b,Button.BorderBrushProperty,sibling.CardId==id?PacerPolishTheme.Accent:PacerPolishTheme.Line);
                PacerPolishTheme.Bind(b,Button.BackgroundProperty,PacerPolishTheme.Panel2);
                ToolTip.SetTip(b,sibling.OutfitName??sibling.Label);
                b.Click+=(_,_)=>Choose(sibling);
                alternate.Children.Add(b);
            }
            var stats=new[]{"速度","耐力","力量","毅力","智力"};
            foreach(var (index,percent) in GrowthBonuses(choice))
            {
                bool first=growth.Children.Count==0;
                growth.Children.Add(TraineeBadge(stats[index]+" +"+percent+"%",
                    first?PacerPolishTheme.Accent:PacerPolishTheme.Ok,
                    first?PacerPolishTheme.AccentSoft:PacerPolishTheme.OkSoft));
            }
            growth.IsVisible=growth.Children.Count>0;
            ToolTip.SetTip(growth,"衣装成长率参考值，沿用现有资料。");
            aptitude.SetOutfit(BaseGrades(choice));
            profileLine.IsVisible=info!=null || choice?.Aptitude!=null || choice?.PendingCn==true;
        }
        button.Click+=(_,_)=>OpenPicker();
        change.Click+=(_,_)=>OpenPicker();
        inventory.Updated+=()=>{
            traineeDialog?.Close(null);
            Show();
        };
        Show();
        var grid=new Grid{ColumnDefinitions=new("0.34*,0.66*"),Children={figure,details},MinHeight=217,ClipToBounds=true};
        Grid.SetColumn(details,1);
        grid.SizeChanged+=(_,e)=>{
            if(e.NewSize.Width<=0)return;
            var thin=e.NewSize.Width<428;
            figure.IsVisible=!thin;
            grid.ColumnDefinitions=new(thin?"0,*":e.NewSize.Width>700?"228,*":"0.34*,0.66*");
        };
        var card=PacerPolishTheme.Card(grid,0);
        card.Name=prefix+"TraineeCard";card.ClipToBounds=true;
        return card;
    }
}
