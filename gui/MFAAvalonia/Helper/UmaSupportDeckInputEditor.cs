using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed record UmaSupportDeckCardChoice(string CardId,string Label,string SearchText,string? Type)
{
    public string? ArtPath { get; init; }
    public string? Name { get; init; }
    public string? Title { get; init; }
    public string? Rarity { get; init; }
    public override string ToString()=>Label;
}

/// <summary>Optional, user-declared descriptions of five owned cards and one borrowed card.</summary>
public sealed partial class UmaSupportDeckInputEditor : StackPanel
{
    public const string ProfileSchema="uma_run_support_profile.v1";
    private static readonly string?[] Types={null,"speed","stamina","power","guts","wisdom","friend","group"};
    private static readonly string[] TypeLabels={"未填","速度","耐力","力量","毅力","智力","友人","小组"};
    private readonly Action<JToken?> write;
    private readonly Func<bool>? externalRestore;
    private readonly UmaSupportDeckCardChoice[] catalog;
    private readonly List<Slot> slots=new();
    private readonly TextBlock provenance=Note("");
    private readonly TextBlock status=Note("");
    private readonly Button useReference;
    private readonly CheckBox applyOwned = new();
    public bool ApplyOwned => !referenceOnly && applyOwned.IsChecked == true;
    private bool ApplyChanged => ApplyOwned != ((original as JObject)?["apply_owned_cards"]?.Type == JTokenType.Boolean
        && (bool)original!["apply_owned_cards"]!);
    private JToken? original;
    private bool loading,referenceOnly,copyReference;
    public event Action? PendingChanged;
    public event Action<int>? BorrowCardChosen;
    public IReadOnlyList<string> DraftCardTypes()
    {
        var values=new List<string>();
        foreach(var slot in slots)
        {
            var key=slot.CardId??(slot.Index==5&&!referenceOnly?borrowedId:null);
            var type=Types[Math.Max(0,slot.Type.SelectedIndex)];
            if(key!=null&&(slot.CardId==null||type==null))
                type=catalog.FirstOrDefault(c=>c.CardId==key)?.Type??type;
            if(type!=null)values.Add(type);
        }
        return values;
    }

    public void SyncBorrowedSelection(int cardId)
    {
        var slot=slots[5];
        if(referenceOnly||loading||slot.CardId==null)return;
        var id=cardId>0?cardId.ToString(CultureInfo.InvariantCulture):null;
        if(id==slot.CardId)return;
        if(id==null){ClearIdentity(slot,true);return;}
        if(catalog.FirstOrDefault(c=>c.CardId==id) is not { } selected)return;
        slot.Cards.SelectedItem=selected;
    }

    public string Message=>status.Text??"";

    private sealed class Slot
    {
        public int Index;
        public readonly HashSet<string> Dirty=new();
        public ComboBox Type=null!,Cards=null!;
        public TextBox Level=null!,Breaks=null!;
        public Grid Row=null!;
        public Button Tile=null!;
        public string? CardId;
        public bool Filtering,ClearAll,ReplaceCard;
    }

    public UmaSupportDeckInputEditor(JToken? value,Action<JToken?> changed,IEnumerable<UmaSupportDeckCardChoice>? cards=null,string prefix="SupportDeck",Func<bool>? suppressCatalogAutofill=null)
    {
        DetachedFromVisualTree+=(_,_)=>activeDialog?.Close(null);
        Name=prefix;Spacing=12;write=changed;externalRestore=suppressCatalogAutofill;catalog=(cards??Array.Empty<UmaSupportDeckCardChoice>()).Where(c=>!string.IsNullOrWhiteSpace(c.CardId)).GroupBy(c=>c.CardId).Select(g=>g.First()).ToArray();
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        var body=new StackPanel{Spacing=8};
        applyOwned.Name = prefix + "ApplyOwned";
        applyOwned.Content = "按面板配卡";
        ToolTip.SetTip(applyOwned,"勾选后，只在新开局时替换指定卡组中不匹配的自有卡。未勾选时沿用游戏卡组。");
        applyOwned.IsCheckedChanged += (_, _) => {
            if (loading || referenceOnly) return;
            status.Text = ApplyOwned ? "请指定卡组 1～10，选齐五张自有卡。只在新开局时换卡。" : "沿用游戏内的自有卡。";
            RefreshTile(slots[5]);
            PendingChanged?.Invoke();
        };
        body.Children.Add(BuildDeckHeader());
        body.Children.Add(provenance);
        useReference=Button(prefix+"UseReference","用作本次填写",()=>{copyReference=true;referenceOnly=false;SetEditable();PendingChanged?.Invoke();TryCommitPending();},primary:true);
        body.Children.Add(useReference);
        body.Children.Add(BuildDeckTiles(prefix));
        foreach(var slot in slots)body.Children.Add(slot.Row);
        status.IsVisible=false;
        status.PropertyChanged+=(_,change)=>{
            if(change.Property==TextBlock.TextProperty)status.IsVisible=!string.IsNullOrEmpty(status.Text);
        };
        body.Children.Add(status);
        Children.Add(PacerPolishTheme.Card(body,12));
        Load(value);
    }

    public static IReadOnlyList<UmaSupportDeckCardChoice> FromChoices(IEnumerable<UmaSupportChoice> values)
    {
        var types=new Dictionary<string,string>{{"速度","speed"},{"耐力","stamina"},{"力量","power"},{"毅力","guts"},{"智力","wisdom"},{"友人","friend"},{"小组","group"},{"intelligence","wisdom"}};
        foreach(var type in Types.Where(t=>t!=null))types[type!]=type!;
        return values.Where(v=>v.CardId>0).Select(v=>{
            var fields=v.Label.Split(" · ",4,StringSplitOptions.TrimEntries);
            var type=v.Label.Split('·').Select(p=>types.GetValueOrDefault(p.Trim())).FirstOrDefault(t=>t!=null);
            return new UmaSupportDeckCardChoice(v.CardId.ToString(CultureInfo.InvariantCulture),v.Label,v.SearchText,type){
                ArtPath=v.IconPath, Name=fields.ElementAtOrDefault(2)??v.Label,
                Title=fields.ElementAtOrDefault(3), Rarity=fields[0] is "SSR" or "SR" or "R" ? fields[0] : null
            };
        }).ToArray();
    }

    public void Load(JToken? value)
    {
        activeDialog?.Close(null);
        original=value?.DeepClone();copyReference=false;var profile=original as JObject;
        var kind=(string?)(profile?["source"] as JObject)?["kind"];
        referenceOnly=profile!=null&&((kind!=null&&kind!="user_declared")
            ||(profile["schema_version"]?.Type==JTokenType.String&&(string?)profile["schema_version"]!=ProfileSchema)
            ||kind==null&&profile["cards"] is JArray facts&&facts.Count>0);
        loading=true;
        applyOwned.IsChecked=!referenceOnly && profile?["apply_owned_cards"]?.Type==JTokenType.Boolean
            && (bool)profile["apply_owned_cards"]!;
        foreach(var slot in slots)Reload(slot);loading=false;SetEditable();
        provenance.Text="历史卡组仅供参考，采用时会保留原始副本。";
        status.Text="";
    }
    public JToken? Read()=>original?.DeepClone();

    private Slot BuildSlot(int index,string prefix)
    {
        var slot=new Slot{Index=index};var key=prefix+"Slot"+index;
        slot.Type=new ComboBox{Name=key+"Type",ItemsSource=TypeLabels,SelectedIndex=0};PolishInput(slot.Type);
        slot.Cards=new ComboBox{Name=key+"Card",HorizontalAlignment=HorizontalAlignment.Stretch};PolishInput(slot.Cards);
        slot.Level=Field(key+"Level");slot.Level.Watermark="未知";
        slot.Breaks=Field(key+"Breaks");slot.Breaks.Watermark="未知";
        // The parent editor reads these named draft controls to track dirty fields.
        // The dialog owns temporary values until a selection is accepted.
        slot.Row=new Grid{Name=key+"Editor",IsVisible=false,
            Children={slot.Type,slot.Cards,slot.Level,slot.Breaks}};
        slot.Type.SelectionChanged+=(_,_)=>Mark(slot,"type");
        slot.Level.PropertyChanged+=(_,e)=>{if(e.Property==TextBox.TextProperty)Mark(slot,"level");};
        slot.Breaks.PropertyChanged+=(_,e)=>{if(e.Property==TextBox.TextProperty)Mark(slot,"limit_breaks");};
        slot.Cards.SelectionChanged+=(_,_)=>{
            if(loading||slot.Filtering||referenceOnly||slot.Cards.SelectedItem is not UmaSupportDeckCardChoice selected)return;
            var nextId=selected.CardId.Length==0?null:selected.CardId;var changed=nextId!=slot.CardId;slot.CardId=nextId;
            if(changed&&externalRestore?.Invoke()!=true){
                loading=true;slot.Type.SelectedIndex=Math.Max(0,Array.IndexOf(Types,selected.Type));slot.Level.Text=slot.Breaks.Text="";loading=false;
                slot.ReplaceCard=true;foreach(var field in new[]{"type","level","limit_breaks"})slot.Dirty.Add(field);
            } else if(selected.Type!=null&&externalRestore?.Invoke()!=true){var type=Array.IndexOf(Types,selected.Type);if(type>=0)slot.Type.SelectedIndex=type;}
            Mark(slot,"card_id");
        };
        return slot;
    }

    private void Mark(Slot slot,string field)
    {
        if(loading||referenceOnly)return;
        if(slot.ClearAll&&(slot.Type.SelectedIndex>0||slot.CardId!=null||!string.IsNullOrWhiteSpace(slot.Level.Text)||!string.IsNullOrWhiteSpace(slot.Breaks.Text)))slot.ClearAll=false;
        slot.Dirty.Add(field);
        RefreshTile(slot);
        status.Text="";
        PendingChanged?.Invoke();
    }
    private void ClearIdentity(Slot slot,bool wholeSlot)
    {
        loading=true;slot.Type.SelectedIndex=0;slot.CardId=null;slot.Level.Text=slot.Breaks.Text="";RefreshCards(slot);loading=false;
        slot.ClearAll=wholeSlot;slot.ReplaceCard=true;foreach(var field in new[]{"type","card_id","level","limit_breaks"})slot.Dirty.Add(field);
        RefreshTile(slot);
        status.Text="";
        PendingChanged?.Invoke();
    }
    private void SetEditable()
    {
        applyOwned.IsEnabled=!referenceOnly;
        foreach(var slot in slots)slot.Row.IsEnabled=slot.Tile.IsEnabled=!referenceOnly;
        useReference.IsVisible=provenance.IsVisible=referenceOnly;
    }
    private JObject? Card(JToken? profile,int index)=>(profile as JObject)?["cards"] is JArray cards?cards.OfType<JObject>().FirstOrDefault(c=>c["slot"]?.Type==JTokenType.Integer&&(int)c["slot"]! ==index):null;
    private void Reload(Slot slot)
    {
        var card=Card(original,slot.Index);var type=(string?)card?["type"];
        slot.Type.SelectedIndex=Math.Max(0,Array.IndexOf(Types,type));slot.CardId=Empty(card?["card_id"])?null:card!["card_id"]!.ToString();
        slot.Level.Text=Empty(card?["level"])?"":card!["level"]!.ToString();slot.Breaks.Text=Empty(card?["limit_breaks"])?"":card!["limit_breaks"]!.ToString();
        RefreshCards(slot);slot.Dirty.Clear();slot.ClearAll=slot.ReplaceCard=false;
        RefreshTile(slot);
    }
    private void RefreshCards(Slot slot)
    {
        slot.Filtering=true;
        var choices=catalog.Prepend(new UmaSupportDeckCardChoice("","未指定具体卡","",null));
        if(slot.CardId!=null&&!catalog.Any(c=>c.CardId==slot.CardId))
            choices=choices.Append(new UmaSupportDeckCardChoice(slot.CardId,"#"+slot.CardId+"（库中未收录）",slot.CardId,null));
        var items=choices.ToArray();
        slot.Cards.ItemsSource=items;
        slot.Cards.SelectedItem=items.FirstOrDefault(c=>c.CardId==(slot.CardId??""));
        slot.Filtering=false;
    }

    public bool TryCommitPending()
    {
        if(referenceOnly||!copyReference&&!ApplyChanged&&slots.All(s=>s.Dirty.Count==0))return true;
        if(ApplyOwned && (slots.Take(5).Any(slot => string.IsNullOrWhiteSpace(slot.CardId))
            || slots.Take(5).Select(slot => slot.CardId).Distinct().Count() != 5))
        {
            status.Text="按面板配卡需指定五张不同的自有卡。只记录类型时请关闭此选项。";
            return false;
        }
        var patches=new Dictionary<int,JObject>();var cleared=new HashSet<int>();
        foreach(var slot in slots) {
            if(slot.ClearAll){if(Card(original,slot.Index)!=null)cleared.Add(slot.Index);continue;}
            var patch=new JObject();var dirty=copyReference?new HashSet<string>(new[]{"type","card_id","level","limit_breaks"}):slot.Dirty;
            foreach(var field in dirty) {
                JToken? value=null;
                if(field=="type")value=Types[Math.Clamp(slot.Type.SelectedIndex,0,Types.Length-1)] is string type?new JValue(type):null;
                else if(field=="card_id")value=slot.CardId==null?null:new JValue(slot.CardId);
                else {var text=field=="level"?slot.Level.Text:slot.Breaks.Text;if(!string.IsNullOrWhiteSpace(text)){var min=field=="level"?1:0;var max=field=="level"?50:4;if(!int.TryParse(text,NumberStyles.Integer,CultureInfo.InvariantCulture,out var number)||number<min||number>max){status.Text=$"第{slot.Index+1}位{(field=="level"?"等级须为1—50":"突破须为0—4")}，未知可留空；输入已保留。";return false;}value=new JValue(number);}}
                var old=Card(original,slot.Index)?[field];
                if(copyReference||slot.ReplaceCard||!Same(old,value))patch[field]=value?.DeepClone()??JValue.CreateNull();
            }
            if(patch.Count>0)patches[slot.Index]=patch;
        }
        if(patches.Count==0&&cleared.Count==0&&!copyReference&&!ApplyChanged){loading=true;foreach(var slot in slots)Reload(slot);loading=false;return true;}
        var candidate=copyReference?new JObject{["reference_snapshot"]=original?.DeepClone()}:(original as JObject is JObject prior?(JObject)prior.DeepClone():new JObject());
        candidate["schema_version"]=ProfileSchema;
        if(ApplyOwned)candidate["apply_owned_cards"]=true;
        else candidate.Remove("apply_owned_cards");
        if(candidate["source"] is not JObject source){source=new JObject();candidate["source"]=source;}source["kind"]="user_declared";
        if(candidate["cards"] is not JArray cards){cards=new JArray();candidate["cards"]=cards;}
        foreach(var index in cleared)cards.OfType<JObject>().FirstOrDefault(c=>c["slot"]?.Type==JTokenType.Integer&&(int)c["slot"]! ==index)?.Remove();
        foreach(var pair in patches) {
            var card=cards.OfType<JObject>().FirstOrDefault(c=>c["slot"]?.Type==JTokenType.Integer&&(int)c["slot"]! ==pair.Key);
            var state=slots[pair.Key];
            var identityChanged=pair.Value.Property("card_id")!=null&&!Same(card?["card_id"],pair.Value["card_id"]);
            if(card!=null&&(state.ReplaceCard||identityChanged)){var fresh=new JObject{["slot"]=pair.Key};card.Replace(fresh);card=fresh;}
            if(card==null){card=new JObject{["slot"]=pair.Key};cards.Add(card);}
            if(pair.Value.Properties().Any(p=>p.Name is "type" or "level" or "limit_breaks"))foreach(var key in new[]{"actual_effects","effects","source","observed","verified","run_session_id"})card.Remove(key);
            foreach(var field in pair.Value.Properties())card[field.Name]=field.Value.DeepClone();
            if(new[]{"type","card_id","level","limit_breaks"}.All(key=>Empty(card[key])))card.Remove();
        }
        try{write(candidate.DeepClone());}catch(Exception error){status.Text=error.Message;return false;}
        Load(candidate);
        status.Text=ApplyOwned?"配卡方案已写入草稿，新开局将调整指定卡组。":"已记录卡组说明，开局沿用游戏内自有卡。";
        return true;
    }
    private static bool Empty(JToken? value)=>value==null||value.Type==JTokenType.Null||value.Type==JTokenType.String&&string.IsNullOrWhiteSpace((string?)value);
    private static bool Same(JToken? first,JToken? second)=>Empty(first)&&Empty(second)||JToken.DeepEquals(first,second);
    private static TextBlock Note(string text)=>PacerPolishTheme.TextBlock(text,PacerPolishTheme.HintSize,PacerPolishTheme.Sub);
    private static void PolishInput(TemplatedControl input)
    {
        input.FontSize=PacerPolishTheme.BodySize;
        input.MinHeight=34;
        input.HorizontalAlignment=HorizontalAlignment.Stretch;
        input.VerticalAlignment=VerticalAlignment.Top;
        PacerPolishTheme.Bind(input,TemplatedControl.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(input,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(input,TemplatedControl.BorderBrushProperty,PacerPolishTheme.Line);
    }
    private static TextBox Field(string name)
    {
        var field=new TextBox{Name=name};
        PolishInput(field);
        return field;
    }
    private static Button Button(string name,string text,Action click,bool primary=false)
    {
        var button=new Button{Name=name,Content=text};
        if(primary)PacerPolishTheme.Primary(button);else PacerPolishTheme.Secondary(button);
        button.VerticalAlignment=VerticalAlignment.Top;
        button.Click+=(_,_)=>click();
        return button;
    }
}
