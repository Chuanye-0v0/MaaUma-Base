using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

internal sealed record ReviewRun(string Id,string Title,string Status,string Search,DateTime? Started,
    string? Folder,string Scenario,int? Index=null,int? Total=null,string? Strategy=null)
{
    internal bool Uaf => Scenario=="UAF";
    internal string Round => Index.HasValue ? $"第 {Index}"+(Total>1?$"/{Total}":"")+" 局" : "";
}

internal sealed record FactorLine(string Name,string Color,int Stars,double? Points);
internal sealed record FactorGroup(int? Roll,bool Selected,double? Score,FactorLine[] Rows)
{
    internal string Label => Roll switch { null=>"组次未记录",0=>"原因子",_=>$"第 {Roll} 次重抽" };
    internal string Total => Score is double value ? $"{value:0.####} 分" : "未评分";
}

internal sealed record CareerReviewData(JArray Turns,JArray Skills,FactorGroup[] Factors,string FactorNote,string? Warning)
{
    internal static bool Local(string path) => !File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint);

    internal static string? Subfolder(string root,string id)
    {
        if (!Directory.Exists(root)||!Local(root))return null;
        foreach(var name in id.Split('/','\\')){
            if(!Regex.IsMatch(name,@"^[A-Za-z0-9_.-]{1,180}$")||name is "." or "..")return null;
            root=Path.Combine(root,name);
            try { if(!Directory.Exists(root)||!Local(root))return null; }
            catch(Exception e) when(e is IOException or UnauthorizedAccessException){return null;}
        }
        return root;
    }
    static JObject? ReadJson(string root,string relative)
    {
        try {
            var folder=Path.GetDirectoryName(relative);
            var dir=string.IsNullOrEmpty(folder)?root:Subfolder(root,folder);
            if(dir==null)return null;
            var file=Path.Combine(dir,Path.GetFileName(relative));
            if(!File.Exists(file)||!Local(file))return null;
            using var stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete);
            if(stream.Length>8*1024*1024)return null;
            using var reader=new StreamReader(stream,Encoding.UTF8);
            using var json=new JsonTextReader(reader){MaxDepth=64,DateParseHandling=DateParseHandling.None};
            return JObject.Load(json);
        } catch(Exception e) when (e is IOException or UnauthorizedAccessException or JsonException or ArgumentException){
            return null;
        }
    }
    static string[] Subdirs(string folder)
    {
        try {return Directory.Exists(folder)&&Local(folder)?Directory.GetDirectories(folder):[];}
        catch(Exception e) when(e is IOException or UnauthorizedAccessException){return [];}
    }
    static string? Text(JToken? value) => value?.Type==JTokenType.String ? (string?)value : null;
    static int? Number(JToken? token) => token?.Type==JTokenType.Integer && int.TryParse(token.ToString(),out var n)?n:null;
    static bool Yes(JToken? t) => t?.Type==JTokenType.Boolean && t.Value<bool>();

    internal static ReviewRun[] UafRecords(string pacer)
    {
        var root=Subfolder(pacer,"runs/uaf-cn");
        if(root==null)return [];
        var items=new List<ReviewRun>();
        foreach(var batch in Subdirs(root)){
            var id=Path.GetFileName(batch);
            if(!Regex.IsMatch(id,@"^\d{1,5}-\d{8}-\d{6}-\d{3}$") || Subfolder(root,id)==null)continue;
            var series=ReadJson(batch,"series.json")?["career_batch"] as JObject;
            var total=Number(series?["max_careers"]);
            var entries=series?["runs"] as JArray;
            foreach(var dir in new[]{batch}.Concat(Subdirs(batch))){
                try {
                    var part=Path.GetFileName(dir);
                    if(dir!=batch&&!Regex.IsMatch(part,@"^round-\d{4}$"))continue;
                    int number=dir==batch?1:int.Parse(part.AsSpan(6),CultureInfo.InvariantCulture);
                    if(dir!=batch && number<2 || !Local(dir))continue;
                    var plan=ReadJson(dir,"plan.json")??ReadJson(batch,"plan.json");
                    if(plan==null)continue;
                    string name=Text(plan["name"])??"未记录角色";
                    var outfit=Text(plan["outfit"]);
                    if(!string.IsNullOrEmpty(outfit))name+=$"（{outfit}）";
                    var strategy=Text(plan["strategy_id"])??"";
                    var label=Text(plan["label"])??"";
                    var date=File.GetLastWriteTime(Path.Combine(dir,"plan.json"));
                    if(dir==batch&&DateTime.TryParseExact(id[(id.IndexOf('-')+1)..],"yyyyMMdd-HHmmss-fff",
                            CultureInfo.InvariantCulture,DateTimeStyles.None,out var begin))date=begin;
                    else if(date.Year<2000)date=Directory.GetCreationTime(dir);
                    var end=ReadJson(dir,"complete.json");
                    var entry=entries?.OfType<JObject>().FirstOrDefault(x=>Text(x["run_id"])==part);
                    string state=Yes(end?["career_complete"])&&Text(end?["final_page"])=="home"?"已完成":
                        File.Exists(Path.Combine(batch,"discarded.flag"))?"已归档":Text(entry?["status"]) switch {
                            "stopped"=>"已暂停","running"=>"进行中",_=>"未完成"};
                    string key="uaf/"+id+"/"+number;
                    items.Add(new(key,name,state,$"UAF {id} {part} {name} {label} {strategy} {date:yyyy-MM-dd HH:mm} {state}",
                        date,dir,"UAF",number,total,strategy));
                }catch(Exception e) when(e is IOException or UnauthorizedAccessException or JsonException or ArgumentException){ }
            }
        }
        return items.ToArray();
    }

    static JObject? Selection(ReviewRun run)
    {
        var root=run.Folder!;
        if(run.Uaf){
            var state=ReadJson(root,"state.json");
            if(Yes(state?["factor_submitted"]) && state?["factor_result"] is JObject saved)return saved;
        }
        var session=ReadJson(root,"session/larc_terminal_settlement.json");
        var relative=run.Uaf?"f/report.json":"settlement/report.json";
        if(!run.Uaf && Text(session?["report_path"]) is string reportPath && Path.IsPathFullyQualified(reportPath)){
            var local=Path.GetRelativePath(root,reportPath);
            if(!Path.IsPathRooted(local)&&!local.StartsWith("..",StringComparison.Ordinal)
                &&Path.GetFileName(local)=="report.json")relative=local;
        }
        var result=ReadJson(root,relative);
        return Yes(result?["ok"]) && (Text(result?["run_session_id"]) is not string key||key==Path.GetFileName(root))
            ? result?["factor_selection"] as JObject : null;
    }
    static double? Points(JToken? token) =>
        token?.Type is JTokenType.Integer or JTokenType.Float && token.Value<double>() is var d && double.IsFinite(d)?d:null;

    static (FactorGroup[],string) ParseFactors(JObject? selection)
    {
        if(selection==null||!Yes(selection["done"])||selection["pending"] is JObject)return ([], "没有已确认的因子选择记录。");
        var history=new SortedDictionary<int,JObject>();
        foreach(var record in (selection["history"] as JArray??[]).OfType<JObject>())
            if(Number(record["roll"]) is int n && n is >=0 and <=12)history[n]=record;
        static JArray Rows(JObject? group)=>group?["rows"] as JArray??[];
        static string Signature(JObject? group)=>string.Join("|",Rows(group).OfType<JObject>().Select(t=>Text(t["key"])+"="+Number(t["stars"])));
        var kept=selection["retained"] as JObject;
        var best=Number(selection["best_roll"]);
        if(best is null||!history.TryGetValue(best.Value,out var chosen)||Signature(chosen)!=Signature(kept))
            best=history.Where(pair=>Rows(kept).Count>0&&Signature(pair.Value)==Signature(kept))
                        .Select(pair=>(int?)pair.Key).FirstOrDefault();
        var rolls=Number(selection["rolls"])??0;
        var last=Math.Clamp(Math.Max(Math.Max(rolls,Number(selection["picker_last"])??0),history.Keys.DefaultIfEmpty(0).Max()),0,12);
        if(last==0 && Rows(kept).Count>0 && !history.ContainsKey(0)){history[0]=kept!;best=0;}
        var list=new List<FactorGroup>();
        void Add(int? index,JObject? data,bool selected)
        {
            var contributions=(data?["contributions"] as JArray??[]).OfType<JObject>().ToArray();
            var lines=new List<FactorLine>();
            foreach(var row in Rows(data).OfType<JObject>()){
                var identity=Text(row["key"])??"";
                var parts=identity.Split(':',2);
                var points=Points(contributions.FirstOrDefault(c=>Text(c["key"])==identity)?["score"]);
                lines.Add(new(parts.Length>1?parts[1]:Text(row["name"])??"未识别",parts[0],Number(row["stars"])??0,points));
            }
            list.Add(new(index,selected,lines.Count>0?Points(data?["score"]):null,lines.ToArray()));
        }
        if(best==null && Rows(kept).Count>0)Add(null,kept,true);
        for(int i=0;i<=last;i++)Add(i,history.GetValueOrDefault(i),best==i);
        var cost=rolls==0 && last>0?$"接管 {last+1} 组已有因子":
            $"重抽 {rolls} 次"+(Number(selection["free_rolls"]) is int free?$"（免费 {free} 次）":"")+
            $" · 消耗 {Number(selection["tp_spent"])??0} TP、{Number(selection["jewel_spent"])??0} 萝卜";
        var note=Yes(selection["target_met"])?"已命中目标":Text(selection["limit_reason"]) switch {
            "reroll_cost_not_authorized"=>"费用未通过核对，停止重抽",
            "factor_list_not_fully_recognized"=>"原记录未读全，已保留初次结果",
            "configured_reroll_limit"=>"达到设置次数上限",
            _=>""};
        return (list.OrderByDescending(x=>x.Selected).ToArray(),cost+(note.Length>0?" · "+note:""));
    }

    internal static CareerReviewData Load(ReviewRun run)
    {
        if(run.Folder==null)return new([],[],[],"","未找到这局的本地文件。");
        var failed=new List<string>();
        T Read<T>(string label,Func<T> get,T fallback){
            try{return get();}
            catch(Exception e) when(e is IOException or JsonException or ArgumentException or InvalidOperationException
                                      or UnauthorizedAccessException or FormatException or OverflowException or InvalidCastException){
                failed.Add(label);return fallback;
            }
        }
        var turns=Read("回合",()=>CareerReviewTurns.Read(run.Folder,run.Uaf),new JArray());
        var skills=Read("学技",()=>CareerReviewSkills.Read(run.Folder,run.Uaf),new JArray());
        var (factors,note)=Read("因子",()=>ParseFactors(Selection(run)),(Array.Empty<FactorGroup>(),"因子记录未能读取"));
        return new(turns,skills,factors,note,failed.Count>0?string.Join("、",failed)+"记录未能完整读取。":null);
    }
}
