using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowRunConfigurationEditor
{
    // The active toolbox profile is only a source of display hints. No account
    // identity, inferred cards or observed levels belong in the workflow draft.
    private sealed class DeckInventory
    {
        public string? Label;
        public event Action? Updated;
        public void Refresh()
        {
            var current=Load();
            Label=current.Label;
            Horses.Clear();
            foreach(var row in current.Horses)Horses[row.Key]=row.Value;
            Cards.Clear();
            foreach(var row in current.Cards)Cards[row.Key]=row.Value;
            Updated?.Invoke();
        }
        public readonly Dictionary<string,(int Stars,int Awakening)> Horses = new();
        public readonly Dictionary<string,(int Level,int Breaks)> Cards = new();

        public static DeckInventory Load()
        {
            var root=UmaProfileContext.Root;
            JObject? LoadFile(string file)
            {
                try
                {
                    var path=Path.Combine(root,file);
                    return File.Exists(path)?JObject.Parse(File.ReadAllText(path)):null;
                }
                catch(Exception e) when(e is IOException or UnauthorizedAccessException or Newtonsoft.Json.JsonException)
                { return null; }
            }
            var registry=LoadFile("accounts.json");
            var account=registry?["active_account"]?.ToString();
            if(string.IsNullOrWhiteSpace(account)||registry?["accounts"] is not JObject users||
               users[account] is not JObject user)return new();
            IEnumerable<JObject> Items(string file,string key)
            {
                var value=(LoadFile(file)?["accounts"] as JObject)?[account] as JObject;
                return value?[key] switch {
                    JObject map=>map.Properties().Select(p=>p.Value).OfType<JObject>(),
                    JArray rows=>rows.OfType<JObject>(),
                    _=>Array.Empty<JObject>()
                };
            }
            var result=new DeckInventory{Label=user["label"]?.ToString()};
            foreach(var row in Items("uma_box.json","umas"))
                if(row["uma_id"]?.ToString() is { } id &&
                   int.TryParse(row["stars"]?.ToString(),out var stars)&&stars is >=1 and <=5 &&
                   int.TryParse(row["awakening"]?.ToString(),out var rank)&&rank is >=1 and <=5)
                    result.Horses[id]=(stars,rank);
            foreach(var row in Items("support_card_box.json","cards"))
                if(row["card_id"]?.ToString() is { } id &&
                   int.TryParse(row["level"]?.ToString(),out var level)&&level is >=1 and <=50 &&
                   int.TryParse(row["limit_breaks"]?.ToString(),out var breaks)&&breaks is >=0 and <=4)
                    result.Cards[id]=(level,breaks);
            return result;
        }
    }

    private static StackPanel DeckRow(double spacing=6)=>new(){
        Orientation=Orientation.Horizontal,Spacing=spacing,VerticalAlignment=VerticalAlignment.Center};
    private static TextBlock DeckText(string text,double size=13,string brush=PacerPolishTheme.Sub,bool bold=false)
    {
        var label=PacerPolishTheme.TextBlock(text,size,brush);
        label.TextTrimming=TextTrimming.CharacterEllipsis;
        label.TextWrapping=TextWrapping.NoWrap;
        if(bold)label.FontWeight=FontWeight.SemiBold;
        return label;
    }

    private Control InlineChoice(string caption,TemplatedControl input,DirtyComparison comparison)
    {
        var wrap=DeckRow(7);
        wrap.Margin=new Thickness(0,2,14,2);
        input.MinHeight=32;input.Height=32;input.FontSize=13;
        if(caption.Length>0)wrap.Children.Add(DeckText(caption));
        wrap.Children.Add(WithDirtyDot(input,comparison,input));
        return wrap;
    }

    private void BuildVisualDeck(JObject options,JObject settings,string kind,string prefix,bool concrete,
        bool reuse,Control toolboxButtons,TextBlock toolboxMessage)
    {
        var inventory=DeckInventory.Load();
        var stack=new StackPanel{Name=prefix+"DeckCard",Spacing=12};
        if ((string?)document["scenario_id"]=="uaf")
        {
            toolboxButtons.IsVisible=false;
            if (characters.Length==0 || supports.Length<2)
            {
                Children.Add(Note("UAF 预览名册尚未就绪，请更新本地资料。已保存选择保持不变。"));
                return;
            }
        }
        if(reuse)
        {
            var banner=PacerPolishTheme.Card(Note("出切后沿用前期的角色、种马和卡组。请在「前期培养」调整。"),12);
            banner.Name=prefix+"CutReusedSetupBanner";
            stack.Children.Add(banner);
        }
        else
        {
            var opening=new OpeningAptitudes();
            var trainee=Character(settings,kind,prefix,!concrete,inventory,opening);
            var family=BuildParentSelection(settings,prefix,opening);
            var pair=new Grid{ColumnDefinitions=new("0.96*,1.04*"),RowDefinitions=new("Auto"),
                ColumnSpacing=12,RowSpacing=12,Children={trainee,family}};
            Grid.SetColumn(family,1);
            bool? stacked=null;
            pair.SizeChanged+=(_,e)=>{
                if(e.NewSize.Width<=0)return;
                var narrow=PacerLayoutGuard.NextNarrow(e.NewSize.Width,1000,stacked,20);
                if(stacked==narrow)return;
                stacked=narrow;
                pair.ColumnDefinitions=new(narrow?"*":"0.96*,1.04*");
                pair.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
                Grid.SetColumn(family,narrow?0:1);
                Grid.SetRow(family,narrow?1:0);
            };
            stack.Children.Add(pair);
        }

        var deck=SupportProfileEditor(options,prefix,out var dirty);
        deck.SetOwnedInventory(inventory.Cards);
        inventory.Updated+=()=>deck.SetOwnedInventory(inventory.Cards);
        void RefreshInventory()
        {
            // Invalidate a toolbox reply in flight without saving, discarding
            // or rebuilding a partially edited support deck.
            toolboxEditEpoch++;
            inventory.Refresh();
        }
        var loadedFor=UmaProfileContext.ActiveId;
        stack.Loaded+=(_,_)=>{
            UmaProfileContext.Changed+=RefreshInventory;
            if(loadedFor!=UmaProfileContext.ActiveId)RefreshInventory();
            loadedFor=UmaProfileContext.ActiveId;
        };
        stack.Unloaded+=(_,_)=>{
            UmaProfileContext.Changed-=RefreshInventory;
            loadedFor=null;
        };
        var head=new WrapPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
        if(!reuse)
            head.Children.Add(Pick(settings,"support_deck","",
                Enumerable.Range(0,11).Select(i=>i==0?"沿用当前卡组":"卡组 "+i).ToArray(),prefix,compact:true));
        var summary=DeckText("",13);
        summary.Margin=new Thickness(0,0,10,0);
        head.Children.Add(summary);
        var events=new Button{Name=prefix+"DeckEvents",Content="事件偏好  ›",VerticalAlignment=VerticalAlignment.Center};
        events.IsVisible=(string?)document["scenario_id"]!="uaf";
        PacerPolishTheme.Primary(events);
        events.Height=events.MinHeight=32;events.FontSize=13;events.Padding=new Thickness(10,3);
        events.Click+=(_,_)=>DeckEventsRequested?.Invoke();
        var header=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=6};
        header.Children.Add(head);Grid.SetColumn(events,1);header.Children.Add(events);
        deck.HeaderSlot.Content=header;

        var labels=new Dictionary<string,string>{{"speed","速度"},{"stamina","耐力"},{"power","力量"},
            {"guts","毅力"},{"wisdom","智力"},{"intelligence","智力"},{"friend","友人"},{"group","小组"}};
        void RefreshDeck()
        {
            int ReadNumber(string key,int fallback=0) =>
                int.TryParse(settings[key]?.ToString(),out var number)?number:fallback;
            int borrow=ReadNumber("borrow_card_id");
            deck.SetBorrowedCard(borrow,ReadNumber("borrow_min_level",1),ReadNumber("borrow_min_break"));
            RefreshCounts();
        }
        void RefreshCounts()
        {
            var parts=deck.DraftCardTypes().Where(labels.ContainsKey).Select(type=>labels[type]).ToList();
            summary.Text=string.Join("   ",parts.GroupBy(v=>v).Select(gr=>gr.Key+" "+gr.Count()));
            summary.IsVisible=parts.Count>0;
        }
        deck.PendingChanged+=RefreshCounts;
        ToolTip.SetTip(summary,"只统计方案中已填类型的卡位，实际编成以开局识别为准。");
        refreshSummaries.Add(RefreshDeck);
        RefreshDeck();
        var deckBody=new StackPanel{Name=prefix+"ActualDeck",Spacing=7};
        deckBody.Children.Add(WithDirtyDot(deck,new DirtyComparison(()=>dirty()>0,()=>"支援卡组有未保存修改")));
        if(!reuse)
        {
            var borrowBar=new WrapPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
            borrowBar.Children.Add(Borrow(settings,prefix,compact:true,deck:deck));
            borrowBar.Children.Add(Text(settings,"borrow_min_level","最低等级",prefix,width:76,compact:true));
            borrowBar.Children.Add(Pick(settings,"borrow_min_break","最低突破",new[]{"0破","1破","2破","3破","满破"},prefix,compact:true));
            var strip=new Grid{ColumnDefinitions=new("*,Auto"),RowDefinitions=new("Auto"),ColumnSpacing=4,RowSpacing=6};
            strip.Children.Add(borrowBar);Grid.SetColumn(toolboxButtons,1);strip.Children.Add(toolboxButtons);
            bool? narrow=null;
            strip.SizeChanged+=(_,e)=>{
                if(e.NewSize.Width<=0)return;
                var small=PacerLayoutGuard.NextNarrow(e.NewSize.Width,950,narrow,16);
                if(small==narrow)return;
                narrow=small;
                strip.RowDefinitions=new(small?"Auto,Auto":"Auto");
                strip.ColumnDefinitions=new(small?"*":"*,Auto");
                Grid.SetColumn(toolboxButtons,small?0:1);
                Grid.SetRow(toolboxButtons,small?1:0);
            };
            deckBody.Children.Add(PacerPolishTheme.Card(strip,8));
        }
        else deckBody.Children.Add(toolboxButtons);
        deckBody.Children.Add(toolboxMessage);
        stack.Children.Add(deckBody);
        Children.Add(stack);
    }
}
