using System;
using System.Linq;
using System.Collections.Generic;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Styling;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaParentLibraryView
{
    private async Task EnsureFactorCatalog()
    {
        if(factorCatalogLoaded)return;
        try{
            var response=await request(new JObject{["action"]="parent_library_catalog"});
            factorCatalog=(response["factors"] as JArray??new()).OfType<JObject>().Where(x=>x["factor_key"]?.Type==JTokenType.String).ToArray();
            catalogByKey = factorCatalog.ToLookup(x => Value(x, "factor_key", ""), StringComparer.Ordinal);
            scenarioNames.Clear();foreach(var name in (response["scenario_names"] as JArray??new()).Values<string>())if(name!=null)scenarioNames.Add(name);
            factorCatalogLoaded=true;UpdateFactorSuggestions();
        }catch{factorHint.Text="因子目录暂未读取，可先用关键词查询；不会猜配目录项。";}
    }
    private JObject FilterRequest(string action)=>new(){["action"]=action,["scope"]="pedigree",
        ["match_mode"]=factorMode.SelectedIndex==1?"any":"all",
        ["requirements"]=new JArray(selectedFactors.Select(x=>x["factor_key"]?.Type==JTokenType.String?
            new JObject{["factor_key"]=x["factor_key"],["min_stars"]=1}:new JObject{["raw_name"]=x["raw_name"],["min_stars"]=1}))};
    private void SetFactorText(string text){editingFactorText=true;factorSearch.Text=text;editingFactorText=false;UpdateFactorSuggestions();}
    private void UpdateFactorSuggestions()
    {
        var tokens=ParentLibraryUiLogic.Tokens(factorSearch.Text);
        factorHint.IsVisible = !string.IsNullOrWhiteSpace(factorSearch.Text) || selectedFactors.Count > 0;
        factorSuggestions.SelectedItem=null;
        var rawScenarios=scenarioNames.Concat(observedRawNames).Distinct(StringComparer.Ordinal).Where(name=>!factorCatalog.Any(x=>Value(x,"name","")==name))
            .Select(name=>new JObject{["raw_name"]=name,["name"]=name,["kind"]="white",["category"]=scenarioNames.Contains(name)?"scenario":"white",["is_raw"]=true});
        var choices=tokens.Length==0?new List<JObject>():ParentLibraryUiLogic.Suggest(factorCatalog.Concat(rawScenarios),tokens[0]).ToList();
        if(tokens.Length>0&&!choices.Any(x=>(bool?)x["is_raw"]==true&&Value(x,"raw_name","")==tokens[0]))
            choices.Add(new JObject{["raw_name"]=tokens[0],["name"]=tokens[0],["is_raw"]=true});
        factorSuggestions.ItemsSource=choices;factorSuggestions.IsVisible=choices.Count>0;
        factorHint.Text=tokens.Length==0?(selectedFactors.Count==0?"输入部分或近似名称，从候选中选成词条；逗号可分隔多个因子。":"按"+(factorMode.SelectedIndex==1?"任意":"全部")+"词条筛选。"):
            "待确认："+tokens[0]+(tokens.Length>1?$" · 后面还有 {tokens.Length-1} 项":"")+"；选目录候选，或明确按原文匹配。";
    }
    private void AddFactorChip(JObject row)
    {
        var key=Value(row,"factor_key","");var raw=Value(row,"raw_name","").Trim();
        if(key.Length==0&&raw.Length==0)return;
        if(selectedFactors.Any(x=>key.Length>0?Value(x,"factor_key","")==key:Value(x,"factor_key","").Length==0&&Value(x,"raw_name","")==raw))return;
        selectedFactors.Add((JObject)row.DeepClone());RenderFactorChips();
    }
    private void RenderFactorChips()
    {
        factorChips.IsVisible = selectedFactors.Count > 0;
        factorChips.Children.Clear();
        foreach(var row in selectedFactors.ToArray()){
            var chip=new Button{Content=(Value(row,"factor_key","").Length==0?"原文 · ":"")+Value(row,"name","因子")+"  ×",Margin=new Thickness(0,0,6,3),Padding=new Thickness(9,4)};
            PacerPolishTheme.Secondary(chip);chip.FontSize=13;chip.Padding=new Thickness(9,4);ToolTip.SetTip(chip,"移除此因子条件");chip.Click+=async(_,_)=>{selectedFactors.Remove(row);RenderFactorChips();UpdateFactorSuggestions();await Refresh();};factorChips.Children.Add(chip);
        }
    }
    public async Task ApplyFilters()
    {
        if(busy)return;var generation=accountGeneration;await EnsureFactorCatalog();if(generation!=accountGeneration)return;
        var pending=new List<string>();
        foreach(var token in ParentLibraryUiLogic.Tokens(factorSearch.Text)){
            var match=ParentLibraryUiLogic.Exact(factorCatalog,token);
            if(match==null)pending.Add(token);else AddFactorChip(match);
        }
        SetFactorText(string.Join("，",pending));
        if(pending.Count>0){status.Text="还有因子名称需要从目录候选确认，尚未应用这些词条。";return;}
        await Refresh();
    }

    public async Task Refresh()
    {
        if(busy)return;
        var generation=accountGeneration;
        Lock(true);
        var prior=Value(selected,"entry_id","");
        try {
            if(explicitDeviceSelection&&!devicesLoaded)await RefreshDevices();
            await EnsureFactorCatalog();
            if(generation!=accountGeneration)return;
            var command=FilterRequest("parent_library_list");command["query"]=search.Text??"";
            var result=await request(command);
            if(generation!=accountGeneration)return;
            var owner=(string?)result["account_id"];
            if(string.IsNullOrEmpty(owner))throw new InvalidOperationException("种马库未确认所属账号。");
            if(libraryAccountId!=null&&libraryAccountId!=owner){
                prior="";
                observedRawNames.Clear();
                selectionGeneration++;
                selected=null;
                ShowEmpty();
            }
            libraryAccountId=owner;
            ShowScan(result);revision=(int?)result.Obj("library").Val("revision");
            var loadedRows=(result["entries"] as JArray??new()).OfType<JObject>().ToArray();
            foreach(var item in loadedRows)foreach(var rawName in (item.Obj("assessment").Obj("summary").Obj("pedigree").Obj("known_raw_stars")??new()).Properties())observedRawNames.Add(rawName.Name);
            UpdateFactorSuggestions();
            var rows=loadedRows.Where(x=>selectedFactors.Count==0||x.Obj("assessment").Str("status")=="known_satisfied").ToArray();
            selecting=true;entries.ItemsSource=rows;entries.SelectedItem=rows.FirstOrDefault(r=>Value(r,"entry_id","")==prior)??rows.FirstOrDefault();selecting=false;
            count.Text=selectedFactors.Count==0?$"共 {rows.Length} 匹":$"{(factorMode.SelectedIndex==1?"任意":"全部")}匹配：{rows.Length} 匹";status.Text="已读取本地种马库。";
        }catch(Exception){if(generation==accountGeneration)status.Text="本地种马库未读成功，请重试。";return;}
        finally{if(generation==accountGeneration){selecting=false;Lock(false);}}
        if(generation==accountGeneration)await LoadSelection();
    }
}

// Presentation-only helpers. Canonical totals come from the backend summary,
// which already deduplicates scroll observations and repeated parent references.
internal static class ParentLibraryUiLogic
{
    internal static string[] Tokens(string? text)=>(text??"").Split(new[]{',','，','\n','\r'},StringSplitOptions.RemoveEmptyEntries).Select(x=>x.Trim()).Where(x=>x.Length>0).ToArray();
    private static string Normalize(string value)=>new(value.Normalize(NormalizationForm.FormKC).Where(c=>!char.IsWhiteSpace(c)&&!char.IsPunctuation(c)).Select(char.ToLowerInvariant).ToArray());
    private static IEnumerable<string> Names(JObject row)=>new[]{(string?)row["name"]??""}.Concat((row["aliases"] as JArray??new()).Values<string>().OfType<string>());
    internal static JObject? Exact(IEnumerable<JObject> catalog,string token)
    {
        var normalized=Normalize(token);var rows=catalog.Where(x=>Names(x).Any(n=>Normalize(n)==normalized)).GroupBy(x=>(string?)x["factor_key"]).Select(x=>x.First()).ToArray();
        return normalized.Length>0&&rows.Length==1?rows[0]:null;
    }
    internal static JObject[] Suggest(IEnumerable<JObject> catalog,string token)
    {
        var input=Normalize(token);if(input.Length==0)return Array.Empty<JObject>();
        int Score(string name){var value=Normalize(name);if(value==input)return 0;if(value.Contains(input)||input.Contains(value)&&value.Length>0)return 1;
            var distance=Distance(value,input);return distance<=(Math.Min(value.Length,input.Length)<=3?1:2)?10+distance:100;}
        return catalog.Select(x=>(row:x,score:Names(x).Min(Score))).Where(x=>x.score<100)
            .OrderBy(x=>x.score).ThenBy(x=>(string?)x.row["name"],StringComparer.Ordinal).Take(12).Select(x=>x.row).ToArray();
    }
    private static int Distance(string a,string b)
    {
        var prior=Enumerable.Range(0,b.Length+1).ToArray();
        for(var i=1;i<=a.Length;i++){var row=new int[b.Length+1];row[0]=i;for(var j=1;j<=b.Length;j++)row[j]=Math.Min(Math.Min(row[j-1]+1,prior[j]+1),prior[j-1]+(a[i-1]==b[j-1]?0:1));prior=row;}
        return prior[b.Length];
    }
    private static string Text(JObject? row,string key,string fallback="")=>row?[key]?.Type==JTokenType.String?(string?)row[key]??fallback:fallback;
    private static int? Number(JObject? map,string key)=>map?[key]?.Type==JTokenType.Integer?map[key]!.Value<int>():null;
    private static JObject[] Rows(JObject? node)=>(node?["factors"] as JArray??new()).OfType<JObject>().ToArray();
    private static bool Complete(JObject? summary,string kind)=>(summary?["complete_kinds"] as JArray??new()).Values<string>().Contains(kind);
    internal static string NodeState(JObject? node)
    {
        if(node==null)return "unread";
        var scope=(node["scope"] as JArray??new()).Values<string>().ToArray();
        if(!new[]{"blue","red","white","green"}.All(scope.Contains))return "unread";
        var missing=(node["missing"] as JArray??new()).Values<string>().Where(x=>!string.IsNullOrWhiteSpace(x)).ToArray();
        var readingIssues=new[]{"unresolved_factor_name","unknown_factor_stars","duplicate_factor_rows"};
        if(missing.Any(x=>!readingIssues.Any(prefix=>x!.StartsWith(prefix,StringComparison.Ordinal))))return "unread";
        if(missing.Length>0||Rows(node).Any(x=>x["factor_key"]?.Type!=JTokenType.String||x["stars"]?.Type!=JTokenType.Integer))return "review";
        return Text(node,"status")=="complete"?"complete":"unread";
    }
    internal static JObject[] Overview(JObject entry,JObject? summary,JObject[] catalog,ISet<string> scenarioNames)
    {
        var parents=entry["parents"] as JArray;
        var nodes=new Dictionary<string,JObject?>{["self"]=entry["self"] as JObject,["parent1"]=parents?.ElementAtOrDefault(0) as JObject,["parent2"]=parents?.ElementAtOrDefault(1) as JObject};
        var all=nodes.Values.SelectMany(Rows).ToArray();var own=Rows(nodes["self"]);
        var pedigree=summary?["pedigree"] as JObject;var self=summary?["self"] as JObject;
        var known=pedigree?["known_stars"] as JObject;var ownKnown=self?["known_stars"] as JObject;
        var rawKnown=pedigree?["known_raw_stars"] as JObject;var ownRawKnown=self?["known_raw_stars"] as JObject;
        var result=new List<JObject>();var mergedRaw=new HashSet<(string kind,string name)>();
        foreach(var key in all.Select(x=>Text(x,"factor_key")).Concat(known?.Properties().Select(x=>x.Name)??Enumerable.Empty<string>()).Where(x=>x.Length>0).Distinct()){
            var item=catalog.FirstOrDefault(x=>Text(x,"factor_key")==key);var observed=all.FirstOrDefault(x=>Text(x,"factor_key")==key);
            var kind=key.Split(':')[0];var name=Text(item,"name",Text(observed,"raw_name",key));
            var sameKey=all.Where(x=>Text(x,"factor_key")==key).ToArray();
            // A canonical name and an unkeyed observation may share one display chip
            // only under an exact same-colour/name proof. Stored keys stay untouched.
            var mergeRaw=item!=null&&Text(item,"kind")==kind&&sameKey.Length>0&&sameKey.All(x=>Text(x,"raw_name")==name)&&
                all.Any(x=>Text(x,"factor_key").Length==0&&Text(x,"kind")==kind&&Text(x,"raw_name")==name);
            var total=mergeRaw?Number(rawKnown,name):Number(known,key);var ownStars=mergeRaw?Number(ownRawKnown,name):Number(ownKnown,key);
            if(mergeRaw){
                mergedRaw.Add((kind,name));
                if(!ownStars.HasValue&&(bool?)self?["raw_names_complete"]==true&&!own.Any(x=>Text(x,"raw_name")==name))ownStars=0;
            }else if(!ownStars.HasValue&&Complete(self,kind)&&!own.Any(x=>Text(x,"factor_key")==key||Text(x,"factor_key").Length==0&&Text(x,"kind")==kind))ownStars=0;
            var category=(bool?)item?["is_scenario"]==true||Text(item,"category")=="scenario"?"scenario":kind;
            result.Add(new JObject{["factor_key"]=key,["name"]=name,["kind"]=kind,["category"]=category,["known_total_stars"]=total,
                ["self_stars"]=ownStars,["complete"]=total.HasValue&&(mergeRaw?(bool?)pedigree?["raw_names_complete"]==true:Complete(pedigree,kind)),
                ["unmatched"]=false,["contains_unmatched_raw"]=mergeRaw});
        }
        foreach(var group in all.Where(x=>Text(x,"factor_key").Length==0).GroupBy(x=>(kind:Text(x,"kind"),name:Text(x,"raw_name","名称未识别")))){
            if(mergedRaw.Contains(group.Key))continue;
            var total=Number(rawKnown,group.Key.name);var ownStars=Number(ownRawKnown,group.Key.name);
            var selfComplete=(bool?)self?["raw_names_complete"]==true;
            var allComplete=(bool?)pedigree?["raw_names_complete"]==true;
            if(!ownStars.HasValue&&selfComplete&&!own.Any(x=>Text(x,"raw_name")==group.Key.name))ownStars=0;
            result.Add(new JObject{["factor_key"]=null,["name"]=group.Key.name,["kind"]=group.Key.kind,
                ["category"]=scenarioNames.Contains(group.Key.name)?"scenario":group.Key.kind,
                ["known_total_stars"]=total,["self_stars"]=ownStars,["complete"]=allComplete&&total.HasValue,["unmatched"]=true});
        }
        int Order(JObject x)=>Text(x,"category") switch{"blue"=>0,"red"=>1,"green"=>2,"scenario"=>3,_=>4};
        return result.OrderBy(Order).ThenBy(x=>Text(x,"name"),StringComparer.Ordinal).ToArray();
    }
}
