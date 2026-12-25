using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Only settings supported by the single-career UAF driver cross the process boundary.</summary>
internal sealed class UafRunOptions
{
    internal static readonly string[] StatKeys={"speed","stamina","power","guts","wisdom"};
    internal static JObject DefaultGoals(bool parent) => new(){
        ["speed"]=parent?1100:1650,["stamina"]=parent?1100:1450,["power"]=parent?1100:1250,
        ["guts"]=parent?1100:1050,["wisdom"]=parent?1100:1200};
    internal static int[] TargetValues(JObject options,bool parent){
        var stats=options["targets"] as JObject??options["target_stats"] as JObject;
        var defaults=DefaultGoals(parent);
        return StatKeys.Select(k=>stats?[k]?.Type is null or JTokenType.Null?(int)defaults[k]!:Number(stats,k)).ToArray();
    }
    internal static string GoalLine(JObject options,bool parent)=>string.Join("  /  ",TargetValues(options,parent));
    internal static string StrategyId(bool parent) => parent?"uaf.w2.parent":"uaf.w2.regular";
    internal static string StrategyTitle(bool parent) => parent?"W2-Parent":"W2";
    private readonly JObject config, setup;
    private readonly bool parent;
    private int careers=1;
    private readonly TextBlock summary=Text("");
    internal void BindBatch(JObject document)
    {
        careers=CareerRunSettings.Count(document);
        RefreshSummary();
    }
    private void RefreshSummary(){
        summary.Text=CareerRunSettings.Summary(config,careers,parent,finish.SelectedIndex==1,30);
    }
    private readonly string label;
    private readonly JObject[] roster;
    private readonly Dictionary<string,JArray> goals;
    private readonly JObject[] races;
    private readonly Dictionary<int,string> selected=new();
    private readonly StackPanel raceRows=new(){Spacing=5};
    private readonly ComboBox trainee=new(){Name="UafTrainee",PlaceholderText="选择本局马娘和衣装",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly ComboBox finish=new(){Name="UafFinish",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly NumericUpDown risk=new(){Name="UafMaxRisk",Minimum=0,Maximum=100,Increment=1,FormatString="0",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly TextBlock fanHint=new(){Name="UafFanHint",TextWrapping=TextWrapping.Wrap,IsVisible=false};
    private string? proposedFanRace;
    private readonly Expander calendar=new(){Name="UafSchedule",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly JObject? list;
    internal readonly StackPanel Panel=new(){Spacing=9};
    private static TextBlock Text(string message)=>new(){Text=message,TextWrapping=TextWrapping.Wrap};
    private static int Turn(JObject race) => ((int)race["year_index"]!-1)*24+2*((int)race["month"]!-1)+((string?)race["half"]=="second"?1:0);
    private static int Number(JObject o,string key,int fallback=0)
    {
        var value=(string?)o[key];
        if(string.IsNullOrWhiteSpace(value)||value is "current" or "auto")return fallback;
        if(!int.TryParse(value,out var i))throw new InvalidDataException("请核对方案中的卡组和借卡设置");
        return i;
    }
    internal UafRunOptions(JObject options,bool forParent,string name,string directory)
    {
        config=options;
        setup=config["setup"] as JObject??new();
        parent=forParent;
        label=name;
        roster=UmaUafPreviewCatalog.Entries(directory,"roster.json").OrderBy(d=>(string?)d["name"]).ToArray();
        goals=UmaUafPreviewCatalog.Entries(directory,"goals.json").ToDictionary(d=>d["card_id"]!.ToString(),d=>(JArray)d["goals"]!);
        var path=Path.Combine(directory,"pacer","backend","core","auto_trainer","assets","cn_larc_custom_races_v1.json");
        races=((JArray)JObject.Parse(File.ReadAllText(path))["races"]!).OfType<JObject>()
            .Where(x=>Turn(x) is >=12 and <72).OrderBy(Turn).ToArray();
        trainee.ItemsSource=roster.Select(x=>$"{x["name"]} · {x["outfit"]}").ToArray();
        trainee.SelectedIndex=Array.FindIndex(roster,x=>(string?)x["card_id"]==(string?)setup["character_id"]);
        list=config.SelectToken("shared_skill_lists.terminal") as JObject;
        int allowed=UmaPacerView.ReadNames(list).Count;
        finish.ItemsSource=allowed>0?new[]{"仅自动收尾","学技前暂停",$"清单 · {list?["name"]}（{allowed} 项）"}:new[]{"仅自动收尾","学技前暂停"};
        var arc=config["arc_policy"] as JObject;
        var learn=(bool?)arc?["enabled"]==true && (string?)arc?.SelectToken("stage_policy.terminal.mode")!="skip"
            && ((string?)arc?["mode"]=="tiered_ladder"||arc?["ladder_preset_id"]!=null);
        finish.SelectedIndex=(bool?)config["terminal_skills"]==false?1:learn?(allowed>0?2:1):0;
        var limit=Number(config,"failure_limit",parent?9:28);
        if(limit<0||limit>100)throw new InvalidDataException("请检查方案中的最高训练失败率");
        risk.Value=limit;
        var grid=new Grid{ColumnDefinitions=new ColumnDefinitions("*,*,145"),ColumnSpacing=12};
        void Add(string title,Control control,int col){
            var group=new StackPanel{Spacing=5,Children={new TextBlock{Text=title,FontWeight=FontWeight.SemiBold},control}};
            Grid.SetColumn(group,col);grid.Children.Add(group);
        }
        Add("育成马娘",trainee,0);
        Add("育成结束时",finish,1);
        Add("训练失败率上限 (%)",risk,2);
        Panel.Children.Add(grid);
        var deck=Number(setup,"support_deck");
        var borrow=Number(setup,"borrow_card_id");
        var own=(bool?)config.SelectToken("support_profile.apply_owned_cards")==true;
        var friend=borrow==0?"沿用游戏借卡":UmaUafPreviewCatalog.Entries(directory,"supports.json")
            .FirstOrDefault(x=>x["card_id"]?.ToString()==borrow.ToString())?["name"]?.ToString()??$"借卡 {borrow}";
        var strategy=new TextBlock{Name="UafStrategyId",Text=$"{(parent?"历战种马":"常规育成")}  ·  {StrategyTitle(parent)}     {StrategyId(parent)}",
            FontWeight=FontWeight.SemiBold,TextWrapping=TextWrapping.Wrap};
        Panel.Children.Add(strategy);
        Panel.Children.Add(Text("目标属性    "+GoalLine(config,parent)));
        if(config.SelectToken("manual_handoff.dates") is JArray stops){
            var times=stops.OfType<JObject>().Where(d=>(bool?)d["enabled"]!=false)
                .Select(d=>$"第 {d["year_index"]} 年 {d["month"]} 月{((string?)d["half"]=="first"?"上":"下")}").ToArray();
            if(times.Length>0)Panel.Children.Add(Text("人工交接    "+string.Join("、",times)));
        }
        Panel.Children.Add(Text($"支援编成    /    {(deck>0?$"卡组 {deck}":"当前卡组")}    /    {(own?"按方案配卡":"核对游戏内编成")}    /    {friend}"));
        if(learn&&allowed==0)Panel.Children.Add(Text("未找到可用的终局清单，默认在学技前暂停。"));
        var route=new StackPanel{Spacing=6};
        var actions=new WrapPanel();
        foreach(var (title,kind) in new[]{("沿用方案加赛",0),("套用历战 G1",1),("清空加赛",2)}){
            var btn=new Button{Content=title,Margin=new Thickness(0,0,7,0)};
            btn.Click+=(_,_)=>LoadSchedule(kind);
            actions.Children.Add(btn);
        }
        route.Children.Add(actions);
        route.Children.Add(Text("每个日期最多一场。角色固定目标已排除，分支目标以游戏实际安排为准。"));
        route.Children.Add(new ScrollViewer{MaxHeight=232,Content=raceRows});
        calendar.Content=route;
        Panel.Children.Add(fanHint);
        Panel.Children.Add(calendar);
        trainee.SelectionChanged+=(_,_)=>LoadSchedule(0);
        LoadSchedule(0);
        summary.Name="UafBatchSummary";
        summary.FontWeight=FontWeight.SemiBold;
        Panel.Children.Add(summary);
        finish.SelectionChanged+=(_,_)=>RefreshSummary();
        RefreshSummary();
        Panel.Children.Add(Text("从游戏主页开始。各局沿用本轮方案，使用自有种马。条件未达标时暂停，确认结算并返回主页后才开始下一局。"));
    }

    private static readonly HashSet<string> ParentRoute=new()
    {
        "race.1022.junior.12.first",
        "race.1024.junior.12.second",
        "race.1007.classic.05.first",
        "race.1102.classic.07.first",
        "race.1017.classic.11.first",
        "race.1018.classic.11.second",
        "race.1106.classic.12.second",
        "race.1107.senior.02.first",
        "race.1001.senior.02.second",
        "race.1006.senior.04.second",
        "race.1008.senior.05.first",
        "race.1011.senior.06.first",
        "race.1110.senior.10.first",
        "race.1103.senior.11.first",
        "race.1019.senior.11.second",
        "race.1020.senior.12.first",
        "race.1005.classic.04.first",
        "race.1010.classic.05.second",
        "race.1015.classic.10.second",
        "race.1003.senior.03.second",
        "race.1016.senior.10.second",
        "race.1012.senior.06.second",
        "race.1023.senior.12.second"
    };
    // A visible default only when fans are the first post-debut objective.
    // The exact race is editable and does not modify the saved career.
    private JObject? FanRace(JArray rows,HashSet<int> occupied)
    {
        var next=rows.OfType<JObject>().Where(g=>(int)g["turn"]!>11).OrderBy(g=>(int)g["turn"]!).FirstOrDefault();
        if(next==null || (string?)next["type"]!="condition" || (int?)next["condition_type"]!=3 ||
           (string?)next["name"] is not string name || !name.StartsWith("粉丝",StringComparison.Ordinal) ||
           roster[trainee.SelectedIndex]["aptitude"] is not JArray aptitude || aptitude.Count<6)return null;
        int Fit(int i)=>((string?)aptitude[i]) switch{"S"=>4,"A"=>3,"B"=>2,"C"=>1,_=>0};
        int Suitability(JObject x){
            var distance=((string?)x["distance_category"]) switch{"sprint"=>2,"mile"=>3,"medium"=>4,"long"=>5,_=>-1};
            return distance<0?0:Math.Min(Fit((string?)x["surface"]=="dirt"?1:0),Fit(distance));
        }
        return races.Where(x=>Turn(x)<=Math.Min(23,(int)next["turn"]!)&&!occupied.Contains(Turn(x))
                && Suitability(x)>0)
            .OrderByDescending(Suitability).ThenBy(x=>(string?)x["grade"]).ThenByDescending(Turn).FirstOrDefault();
    }

    private void LoadSchedule(int kind)
    {
        selected.Clear();raceRows.Children.Clear();
        fanHint.IsVisible=false;
        proposedFanRace=null;
        if(trainee.SelectedIndex<0 || !goals.TryGetValue(roster[trainee.SelectedIndex]["card_id"]!.ToString(),out var rows)){
            calendar.Header="先选择马娘，再安排加赛"; calendar.IsEnabled=false;return;
        }
        calendar.IsEnabled=true;
        var mandatory=rows.OfType<JObject>().Where(g=>(string?)g["type"] is "debut" or "race" or "final").ToArray();
        var occupied=mandatory.Select(g=>(int)g["turn"]!).ToHashSet();
        var known=mandatory.Select(g=>(string?)g["race_id"]??"").ToHashSet();
        var custom=(config["custom_races"] as JArray??new()).Select(t=>t is JObject j?(string?)j["race_id"]??"":t.ToString()).ToHashSet();
        var proposed=kind==0&&config["custom_races"] is not JArray?FanRace(rows,occupied):null;
        if(proposed!=null){
            proposedFanRace=proposed["race_id"]!.ToString();
            custom.Add(proposedFanRace);
            fanHint.Text=$"粉丝目标补赛建议已选　{proposed["date_label_zh"]} · {proposed["name_zh_cn"]}。可在赛程中更换或取消，目标已达成则跳过。";
        }
        void Refresh(){
            fanHint.IsVisible=proposedFanRace!=null&&selected.ContainsValue(proposedFanRace);
            int g1=races.Count(r=>selected.ContainsValue(r["race_id"]!.ToString())&&(string?)r["grade"]=="G1");
            calendar.Header=$"赛程   ·   固定目标 {occupied.Count} 场    /    加赛 {selected.Count} 场（G1 {g1} 场）";
        }
        foreach(var day in races.Where(t=>!occupied.Contains(Turn(t))).GroupBy(Turn)){
            var choices=day.ToArray();
            var index=Array.FindIndex(choices,t=>kind switch{
                0=>custom.Contains(t["race_id"]!.ToString()),
                1=>ParentRoute.Contains(t["race_id"]!.ToString())&&!known.Contains((string?)t["apk_code"]??""),
                _=>false});
            if(index>=0)selected[day.Key]=choices[index]["race_id"]!.ToString();
            var row=new Grid{ColumnDefinitions=new ColumnDefinitions("155,*")};
            row.Children.Add(new TextBlock{Text=(string?)choices[0]["date_label_zh"],VerticalAlignment=VerticalAlignment.Center});
            var selector=new ComboBox{HorizontalAlignment=HorizontalAlignment.Stretch,
                ItemsSource=choices.Select(t=>$"{t["grade"]}  {t["name_zh_cn"]}  ·  {t["surface_zh"]} {t["distance_m"]} m").Prepend("不加赛").ToArray(),SelectedIndex=index+1};
            selector.SelectionChanged+=(_,_)=>{
                if(selector.SelectedIndex>0)selected[day.Key]=choices[selector.SelectedIndex-1]["race_id"]!.ToString();
                else selected.Remove(day.Key);
                Refresh();
            };
            Grid.SetColumn(selector,1);row.Children.Add(selector);raceRows.Children.Add(row);
        }
        Refresh();
    }

    internal static JObject BuildRequest(JObject document, string endpoint, bool parent, string label, string directory)
    {
        var config = document.SelectToken("policies.default.career_options") as JObject ?? new JObject();
        var opts = new UafRunOptions(config, parent, label, directory);
        opts.BindBatch(document);
        return opts.Request(endpoint);
    }

    internal JObject Request(string endpoint)
    {
        if(trainee.SelectedIndex<0)throw new InvalidDataException("请先选择本局马娘和衣装");
        if(risk.Value is not decimal cap || cap!=Math.Truncate(cap) || cap<0 || cap>100)
            throw new InvalidDataException("最高训练失败率应为 0 到 100 的整数");
        var request=new JObject{
            ["schema"]="maauma.uaf.request.v1",["endpoint"]=endpoint,["mode"]=parent?"parent":"regular",["strategy_id"]=StrategyId(parent),
            ["character_id"]=roster[trainee.SelectedIndex]["card_id"]!.ToString(),["label"]=label,
            ["max_risk"]=(int)cap,["support_deck"]=Number(setup,"support_deck"),
            ["borrow_card_id"]=Number(setup,"borrow_card_id"),["borrow_min_level"]=Number(setup,"borrow_min_level",1),
            ["borrow_min_break"]=Number(setup,"borrow_min_break"),["races"]=new JArray(selected.OrderBy(x=>x.Key).Select(x=>x.Value)),
            ["finish"]=finish.SelectedIndex switch{1=>"manual",2=>"list",_=>"skip"},
            ["evolution_policy"]=config.SelectToken("arc_policy.evolution_policy")?.DeepClone(),
            ["skill_target"]=config.SelectToken("arc_policy.final_target")?.DeepClone()
        };
        if(proposedFanRace!=null&&selected.ContainsValue(proposedFanRace))request["fan_race"]=proposedFanRace;
        if(finish.SelectedIndex==2)request["skill_list"]=list?.DeepClone();
        if(config["support_profile"] is JObject profile&&(bool?)profile["apply_owned_cards"]==true){
            if((string?)profile.SelectToken("source.kind")!="user_declared" || profile["cards"] is not JArray cards)
                throw new InvalidDataException("按方案配卡需要手动指定五张自有卡");
            var ordered=cards.OfType<JObject>().Where(c=>(int?)c["slot"] is >=0 and <5).OrderBy(c=>(int?)c["slot"]).ToArray();
            if(!ordered.Select(c=>(int)c["slot"]!).SequenceEqual(Enumerable.Range(0,5))||ordered.Any(c=>Number(c,"card_id")<=0))
                throw new InvalidDataException("请补全五张自有卡，或取消按面板配卡");
            if(Number(setup,"support_deck")<1)throw new InvalidDataException("按方案配卡前，请指定游戏内卡组编号。");
            request["owned_ids"]=new JArray(ordered.Select(c=>Number(c,"card_id")));
        }
        request["target"]=new JArray(TargetValues(config,parent));
        CareerRunSettings.Apply(config,request,careers);
        return request;
    }
}
