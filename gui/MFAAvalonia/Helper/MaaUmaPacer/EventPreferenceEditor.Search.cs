using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public sealed partial class EventPreferenceEditor
{
    private sealed record EventRow(JObject Data)
    {
        public string Key=>(string)Data["key"]!;
        public override string ToString()=>(string?)Data["label"] ?? Key;
    }
    private sealed record OptionRow(int Index,string Label) {public override string ToString()=>Label;}
    private sealed record DeckCardEvents(string CardId,string Label,EventRow[] Events);

    private readonly Dictionary<string,JObject> knownEvents;
    private readonly Dictionary<string,string> localCardNames;
    private readonly HashSet<string> inFlightKeys;
    private readonly HashSet<string> unresolvableKeys;
    private Func<IReadOnlyList<string>>? readDeckCardIds;
    private string deckCardSignature="";
    private bool deckLoading;
    private string? deckError;
    private int deckRevision;
    private DeckCardEvents[] deckCards=Array.Empty<DeckCardEvents>();

    public void BindDeckCardIds(Func<IReadOnlyList<string>> reader)
    {
        readDeckCardIds=reader;
        deckCardSignature="";
    }

    public void RefreshDeckEventsIfChanged()
    {
        if(readDeckCardIds==null)return;
        var ids=readDeckCardIds().Where(s=>!string.IsNullOrWhiteSpace(s)).Take(6).ToArray();
        var sig=string.Join(",",ids);
        if(sig==deckCardSignature && (ids.Length==0 || deckCards.Length>0 || deckLoading))return;
        deckCardSignature=sig;
        var rev=++deckRevision;
        if(ids.Length==0)
        {
            deckLoading=false;deckError=null;deckCards=Array.Empty<DeckCardEvents>();
            RefreshActiveOverrides();
            return;
        }
        deckLoading=true;deckError=null;deckCards=Array.Empty<DeckCardEvents>();
        RefreshActiveOverrides();
        _=LoadDeckEventsAsync(ids,rev);
    }

    private async Task LoadDeckEventsAsync(string[] ids,int rev)
    {
        try {
            var response=await bridge.Request(new JObject {
                ["action"]="deck_main_events",
                ["card_ids"]=new JArray(ids)
            });
            if(rev!=deckRevision)return;
            var list=new List<DeckCardEvents>();
            foreach(var cardObj in (response.Arr("cards")??new()).OfType<JObject>())
            {
                var cid=(string?)cardObj["card_id"]??"";
                var label=(string?)cardObj["label"]??$"支援卡 #{cid}";
                var evRows=new List<EventRow>();
                foreach(var ev in (cardObj.Arr("events")??new()).OfType<JObject>())
                {
                    var key=(string?)ev["key"];
                    if(string.IsNullOrEmpty(key))continue;
                    knownEvents[key]=(JObject)ev.DeepClone();
                    evRows.Add(new EventRow(ev));
                }
                list.Add(new DeckCardEvents(cid,label,evRows.ToArray()));
            }
            deckCards=list.ToArray();
            deckError=null;
        } catch(Exception ex) {
            if(rev!=deckRevision)return;
            deckError=$"读取当前卡组主线事件失败：{ex.Message}";
            deckCardSignature="";
        } finally {
            if(rev==deckRevision)
            {
                deckLoading=false;
                void Redraw() { try { RefreshActiveOverrides(); } catch { } }
                if(Avalonia.Threading.Dispatcher.UIThread.CheckAccess())Redraw();
                else Avalonia.Threading.Dispatcher.UIThread.Post(Redraw);
            }
        }
    }
    private readonly TextBox query;
    private readonly CheckBox configured;
    private readonly StackPanel results;
    private readonly TextBlock counter;
    private EventRow[] searchRows;
    private string searchedQuery;
    private bool searching;
    private int foundCount;
    private string? searchError;
    private int searchRevision;

    private void LoadLocalCardNames()
    {
        try {
            var catalogParent=Path.GetDirectoryName(PacerRoot) ?? PacerRoot;
            var supportCards=UmaSupportPicker.Load(catalogParent);
            if(supportCards.Count<=1)supportCards=UmaSupportPicker.Load(PacerRoot);
            foreach(var card in supportCards)
                if(card.CardId>0 && !string.IsNullOrWhiteSpace(card.Label))
                    localCardNames[card.CardId.ToString(System.Globalization.CultureInfo.InvariantCulture)]=card.Label;
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not load support card names for the event search: {failure.Message}");
        }
    }

    private async Task ResolveMissingEventTitlesAsync(string[] missingKeys)
    {
        var resolvedOk=false;
        try {
            var resp=await bridge.Request(new JObject {["action"]="search_events",["query"]="",["limit"]=Math.Max(40,missingKeys.Length),["keys"]=new JArray(missingKeys)});
            if(resp["events"] is JArray evArr)
            {
                resolvedOk=true;
                var returned=new HashSet<string>(StringComparer.Ordinal);
                foreach(var row in evArr.OfType<JObject>())
                {
                    if((string?)row["key"] is string k && !string.IsNullOrEmpty(k))
                    {
                        knownEvents[k]=(JObject)row.DeepClone();
                        returned.Add(k);
                        unresolvableKeys.Remove(k);
                    }
                }
                foreach(var reqKey in missingKeys)
                    if(!returned.Contains(reqKey))unresolvableKeys.Add(reqKey);
            }
        } catch {
            /* Transient/startup errors leave keys retryable once the host/bridge is ready. */
        } finally {
            foreach(var reqKey in missingKeys)inFlightKeys.Remove(reqKey);
            if(resolvedOk)
            {
                void Redraw()
                {
                    try { RefreshActiveOverrides(); }
                    catch (Exception)
                    {
                        // A failed title repaint leaves the resolved entries cached for the next refresh.
                    }
                }
                if(Avalonia.Threading.Dispatcher.UIThread.CheckAccess())Redraw();
                else Avalonia.Threading.Dispatcher.UIThread.Post(Redraw);
            }
        }
    }

    private string DescribeUnresolvedKey(string rawKey, bool exhausted)
    {
        var parts=rawKey.Split(':');
        if(parts.Length>=2 && parts[0]=="support")
        {
            var cardId=parts[1];
            var cardLabel=localCardNames.TryGetValue(cardId,out var foundCard) ? foundCard : $"支援卡 #{cardId}";
            var storyId=parts.Length>=4 && parts[2]=="story" ? parts[3] : rawKey;
            return exhausted ? $"{cardLabel} · 支援卡事件（编号 {storyId}）" : $"{cardLabel} · 支援卡剧情事件（正在读取事件标题…）";
        }
        return exhausted ? $"已指定事件（编号 {rawKey}）" : "已指定事件（正在读取事件标题…）";
    }

    private Control EventListRow(string key,JObject? meta)
    {
        var selected=(int?)rules[key] ?? 0;
        string Short(string value,int max=25)=>value.Length>max?value[..max]+"…":value;
        var title=(string?)meta?["title"] ?? (string?)meta?["label"]
            ?? DescribeUnresolvedKey(key,unresolvableKeys.Contains(key));
        var owner=(string?)meta?["owner"] ?? (meta==null?"已指定事件":"事件");
        var stage=(int?)meta?["stage"];
        var stageText=stage switch {1=>"第一段",2=>"第二段",3=>"第三段",4=>"第四段",5=>"第五段",_=>null};
        if(stageText!=null&&!title.Contains(stageText,StringComparison.Ordinal))title+=$"（{stageText}）";
        var options=(meta.Arr("options") ?? new()).OfType<JObject>().Where(o=>(int?)o["index"] is >0).ToArray();
        var selectable=meta!=null&&(bool?)meta["selectable"]!=false;
        var choices=new List<OptionRow>{new(0,"自动选择")};
        if(selectable)foreach(var option in options) {
            var i=(int)option["index"]!;
            var desc=(string?)option["effects"];
            if(string.IsNullOrWhiteSpace(desc))desc=(string?)option["text"];
            if(string.IsNullOrWhiteSpace(desc))desc=(string?)option["position"] ?? "";
            choices.Add(new OptionRow(i,$"选项 {i}"+(desc.Length>0?"："+Short(desc,16):"")));
        }
        // Preserve an old, unresolved rule until the user explicitly selects
        // automatic. A missing/non-selectable catalog row cannot introduce
        // a new choice but the user can still remove the saved override.
        if(selected>0&&choices.All(c=>c.Index!=selected))choices.Add(new OptionRow(selected,$"固定选第 {selected} 项"));
        var picker=new ComboBox {Name="EventRowPreferredOption",Tag=key,Width=188,MinHeight=34,
            HorizontalAlignment=HorizontalAlignment.Right,VerticalAlignment=VerticalAlignment.Center,
            ItemsSource=choices,IsEnabled=selectable||selected>0};
        picker.SelectedItem=choices.FirstOrDefault(choice=>choice.Index==selected) ?? choices[0];
        PacerPolishTheme.Bind(picker,ComboBox.ForegroundProperty,selected>0?PacerPolishTheme.Accent:PacerPolishTheme.Text);
        picker.SelectionChanged+=(_,_)=>{
            if(updating||picker.SelectedItem is not OptionRow choice||choice.Index==((int?)rules[key]??0))return;
            if(choice.Index==0)rules.Remove(key);
            else if(selectable)rules[key]=choice.Index;
            else return;
            Changed();
        };
        var who=PacerPolishTheme.TextBlock(owner,13,PacerPolishTheme.Sub);who.TextTrimming=TextTrimming.CharacterEllipsis;who.MaxLines=1;
        var name=PacerPolishTheme.TextBlock(title,15);name.TextWrapping=TextWrapping.Wrap;
        var identity=new StackPanel{Spacing=2,VerticalAlignment=VerticalAlignment.Center,Children={who,name}};
        var row=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=8,Margin=new Thickness(0,5,0,5)};
        row.Children.Add(identity);Grid.SetColumn(picker,1);row.Children.Add(picker);
        var fullDetails=$"{owner} · {title}\n{meta?["scope_label"]}\n"+
            string.Join("\n\n",options.Select(option=>$"第{option["index"]}项：{option["text"]}\n{option["effects"]}"));
        if(!selectable)fullDetails+="\n此事件身份尚未关联或资料未读取，仅可查看参考或清除已有指定。";
        ToolTip.SetTip(row,fullDetails);ToolTip.SetTip(picker,fullDetails);
        return new StackPanel {Spacing=2,Children={row,Divider()}};
    }

    private void RefreshActiveOverrides()
    {
        results.Children.Clear();
        var missing=new List<string>();
        foreach(var prop in rules.Properties())
            if(!knownEvents.ContainsKey(prop.Name)&&!unresolvableKeys.Contains(prop.Name)&&inFlightKeys.Add(prop.Name))missing.Add(prop.Name);
        void ListHeading(string text) {var h=PacerPolishTheme.TextBlock(text,13,PacerPolishTheme.Sub);h.FontWeight=FontWeight.SemiBold;h.Margin=new Thickness(0,7,0,1);results.Children.Add(h);}
        void Empty(string text)=>results.Children.Add(PacerPolishTheme.TextBlock(text,13,PacerPolishTheme.Sub));
        var q=query.Text?.Trim()??"";
        if(q.Length==0) {
            counter.Text=$"已指定 {rules.Count} 项 · 可通过关键词搜索其他事件。";
            if(configured.IsChecked!=true) {
                ListHeading("当前卡组 · 主线事件");
                if(readDeckCardIds==null || deckCardSignature.Length==0)
                    Empty("尚未在「马娘与卡组」选定支援卡；配置支援卡或借卡后，这里会直接列出主线/连续事件供快速选几。");
                else if(deckLoading)
                    Empty("正在读取当前卡组的主线事件…");
                else if(deckError!=null)
                    Empty(deckError);
                else {
                    var noBranch=new List<string>();
                    foreach(var card in deckCards) {
                        if(card.Events.Length==0) {
                            noBranch.Add(card.Label);
                            continue;
                        }
                        var cardHead=PacerPolishTheme.TextBlock(card.Label,12.5,PacerPolishTheme.Accent);
                        cardHead.FontWeight=FontWeight.SemiBold;
                        cardHead.Margin=new Thickness(0,6,0,0);
                        results.Children.Add(cardHead);
                        foreach(var ev in card.Events)
                            results.Children.Add(EventListRow(ev.Key,ev.Data));
                    }
                    if(noBranch.Count>0)
                        Empty("无分支选项的主线事件："+string.Join("、",noBranch));
                }
            }
            ListHeading("常用 · 已指定");
            if(!rules.HasValues)Empty("尚未指定事件；搜索后即可在每行选择选项。");
            foreach(var prop in rules.Properties()) {
                knownEvents.TryGetValue(prop.Name,out var meta);
                results.Children.Add(EventListRow(prop.Name,meta));
            }
        } else if(searching)counter.Text="正在搜索事件…";
        else if(searchedQuery!=q)counter.Text="点击搜索，查看匹配的事件与选项。";
        else if(searchError!=null)counter.Text=searchError;
        else {
            var shown=searchRows.Where(row=>configured.IsChecked!=true||rules.ContainsKey(row.Key)).ToArray();
            counter.Text=$"找到 {foundCount} 项，显示 {shown.Length} 项。";
            if(shown.Length==0)Empty("没有匹配的事件。");
            foreach(var row in shown)results.Children.Add(EventListRow(row.Key,row.Data));
        }
        if(missing.Count>0)_=ResolveMissingEventTitlesAsync(missing.ToArray());
    }

    private async Task Search()
    {
        var revision=++searchRevision;
        var requestedQuery=query.Text?.Trim()??"";
        if(requestedQuery.Length==0) {
            searching=false;searchRows=Array.Empty<EventRow>();searchedQuery="";searchError=null;
            RefreshActiveOverrides();return;
        }
        searchedQuery=requestedQuery;searching=true;searchError=null;searchRows=Array.Empty<EventRow>();
        RefreshActiveOverrides();
        try {
            var response=await bridge.Request(new JObject {["action"]="search_events",["query"]=requestedQuery,["limit"]=40,
                ["keys"]=configured.IsChecked==true ? new JArray(rules.Properties().Select(p=>p.Name)) : null});
            if(revision!=searchRevision)return;
            searchRows=(response.Arr("events") ?? new()).OfType<JObject>().Where(row=>!string.IsNullOrEmpty((string?)row["key"])).Select(row=>{
                knownEvents[(string)row["key"]!]=(JObject)row.DeepClone();
                return new EventRow(row);
            }).ToArray();
            foundCount=(int?)response["total"]??0;
        } catch(Exception error){if(revision==searchRevision)searchError=error.Message;}
        finally {if(revision==searchRevision){searching=false;RefreshActiveOverrides();}}
    }

    private void BindSearch(Button search)
    {
        search.Click+=async(_,_)=>await Search();
        query.KeyDown+=async(_,e)=>{if(e.Key==Key.Enter){e.Handled=true;await Search();}};
        query.TextChanged+=(_,_)=>{
            // Avalonia may dispatch TextChanged after the search button has
            // already read the very same text. Do not invalidate that search.
            if(string.Equals(query.Text?.Trim()??"",searchedQuery,StringComparison.Ordinal))return;
            ++searchRevision;searching=false;searchRows=Array.Empty<EventRow>();searchedQuery="";searchError=null;
            RefreshActiveOverrides();
        };
        configured.IsCheckedChanged+=async(_,_)=>await Search();
    }
}
