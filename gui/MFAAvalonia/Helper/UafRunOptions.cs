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
    internal const string RestartOnStallKey="uaf_restart_on_stall";
    internal static bool RestartOnStallEnabled(JObject? options) =>
        options?[RestartOnStallKey] is JValue { Value: true };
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
    internal const string AceN1 = "uaf.n1l.reserve";
    internal readonly record struct PtSettings(double Weight, int? Target, bool ExtraRaces)
    {
        public bool Inactive => ExtraRaces && Weight == 0 && Target == null;
        public string Caption => (Weight, Target) switch
        {
            (0, not null) => "按目标自动调节",
            (0, null) => Inactive ? "加赛未生效" : "原版默认",
            (<= 0.6, _) => "轻度",
            (<= 1.2, _) => "标准推荐",
            (<= 1.7, _) => "强偏",
            (> 2, _) => ExtraRaces ? "强化加赛" : "加赛关闭，训练按 2.0",
            _ => "极致"
        };
        public string Summary()
        {
            var parts=new List<string>();
            if(Weight>0)parts.Add($"权重 {Weight:0.0###}");
            if(Target is int target)parts.Add($"目标 {target} Pt" + (Weight==0?"（自动调节）":""));
            if(ExtraRaces)parts.Add(Inactive?"加赛未生效":"自主加赛");
            if(Weight>2)parts.Add("训练按 2.0，超出部分仅加赛");
            return parts.Count>0?string.Join(" · ",parts):"原版默认";
        }
    }
    internal static PtSettings ReadPtSettings(JObject options)
    {
        var w=options["pt_weight"]?.Type is JTokenType.Float or JTokenType.Integer ? (double)options["pt_weight"]! : 0;
        var target=options["pt_target"]?.Type==JTokenType.Integer ? (long)options["pt_target"]! : 0;
        return new(w is >0 and <=4 ? Math.Round(w,4) : 0,
            target is >=1000 and <=6000 ? (int)target : null,options["extra_races"]?.Type==JTokenType.Boolean && (bool)options["extra_races"]!);
    }
    // scripts/build.py extracts literal IDs here. Keep frozen versions out of the menu.
    internal static (string Id, string Label)[] StrategyChoices(bool parent) => parent
        ? new[]{("uaf.n1p0.gauge_ue","历战种马 N1")}
        : new[]{("uaf.r3.reserve","R3 · Reserve（默认推荐）"),("uaf.r3.vote","R3 · Vote"),("uaf.w2.regular","W2 · 基础基线"),
            ("uaf.r5.reserve","R5 · 战马"),("uaf.n1l.reserve","战马 N1")};
    private static readonly (string Id, string Label)[] LegacyParentStrategies = [
        ("uaf.r3.gauge_ue","R3 · GaugeUE"),("uaf.r3.gauge_safe","R3 · GaugeSafe"),("uaf.r3.gauge","R3 · Gauge"),
        ("uaf.w2.parent","W2-Parent"),("uaf.r5.gauge_ue","R5 · 历战种马"),("uaf.r5.gauge_ue_1link","R5-L · 单链接种马"),
        ("uaf.r6.gauge_ue","R6 · 历战种马"),("uaf.r61.gauge_ue","R6.1 · 历战种马"),("uaf.r65.gauge_ue","R6.5 · 历战种马")
    ];
    internal static (string Id, string Label)[] PlanStrategies(bool parent,JObject? options)
    {
        var choices=StrategyChoices(parent);
        if(!parent || options==null)return choices;
        var saved=options.Str("uaf_strategy_id");
        if(choices.Any(c=>c.Id==saved))return choices;
        // Before N1 an omitted ID selected R3. Reading or saving such plans must not migrate them.
        var legacy=LegacyParentStrategies.FirstOrDefault(c=>c.Id==saved);
        if(legacy.Id==null)legacy=LegacyParentStrategies[0];
        return [..choices,(legacy.Id,legacy.Label+"（旧版兼容）")];
    }
    internal static string StrategyUpdateHint(bool parent,string id)
    {
        if(parent)return id=="uaf.n1p0.gauge_ue"
            ? "N1 根据体力、赛程和项目等级选择训练与相谈，平时遵守方案的失败率上限。"
            : "当前方案保留旧版策略。如需更换，请选择历战种马 N1 并保存方案。";
        return id=="uaf.n1l.reserve" ? ""
            : "可在上方选择战马 N1，沿用方案的失败率上限。未切换时保持原策略。";
    }
    internal static int DefaultRisk(bool parent,string strategyId) =>
        parent && strategyId=="uaf.w2.parent" ? 9 : 28;
    internal static string StrategyId(bool parent, JObject? options = null)
    {
        var choices=PlanStrategies(parent,options);
        var saved=options.Str("uaf_strategy_id");
        return choices.FirstOrDefault(c=>c.Id==saved).Id ?? (parent ? choices[^1].Id : choices[0].Id);
    }
    internal static string StrategyTitle(bool parent, JObject? options = null)
    {
        var id=StrategyId(parent,options);
        return PlanStrategies(parent,options).First(c=>c.Id==id).Label;
    }
    internal static string? DisplayStrategy(string? id,string? fallback) =>
        id switch { "uaf.n1p0.gauge_ue" => "N1", "uaf.n1l.reserve" => "战马 N1", _ => fallback };
    private readonly string appDirectory;
    private readonly (string Id,string Label)[] strategyChoices;
    private readonly ComboBox strategyPicker=new(){Name="UafStrategyPicker",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly TextBlock strategyLabel=new(){Name="UafStrategyId",FontWeight=FontWeight.SemiBold,TextWrapping=TextWrapping.Wrap};
    private (string Id,string Label) SelectedStrategy=>
        strategyPicker.SelectedIndex>=0&&strategyPicker.SelectedIndex<strategyChoices.Length
            ?strategyChoices[strategyPicker.SelectedIndex]:strategyChoices[0];
    private readonly JObject config, setup;
    private readonly UafLastBet? lastBet;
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
        if (forParent && options.Str("uaf_strategy_id")=="uaf.n1l.reserve")
            throw new InvalidDataException("战马 N1 仅支持 UAF 常规育成，请在种马方案中重新选择基础策略。");
        if (!forParent && StrategyChoices(true).Any(c => c.Id == options.Str("uaf_strategy_id")))
            throw new InvalidDataException("历战种马 N1 仅支持 UAF 种马方案，请在战马方案中重新选择基础策略。");
        config=options;
        setup=config["setup"] as JObject??new();
        parent=forParent;
        label=name;
        appDirectory=directory;
        strategyChoices=PlanStrategies(parent,config);
        strategyPicker.ItemsSource=strategyChoices.Select(x=>x.Label).ToArray();
        var savedStrategy = StrategyId(parent, config);
        var savedIdx = Array.FindIndex(strategyChoices, x => x.Id == savedStrategy);
        strategyPicker.SelectedIndex=savedIdx>=0?savedIdx:0;
        roster=UmaUafPreviewCatalog.Entries(directory,"roster.json").OrderBy(d=>(string?)d["name"]).ToArray();
        goals=UmaUafPreviewCatalog.Entries(directory,"goals.json").ToDictionary(d=>d["card_id"]!.ToString(),d=>(JArray)d["goals"]!);
        var path=Path.Combine(directory,"pacer","backend","core","auto_trainer","assets","cn_larc_custom_races_v1.json");
        var raceCatalog=JObject.Parse(File.ReadAllText(path));
        races=((JArray)raceCatalog["races"]!).OfType<JObject>()
            .Concat((raceCatalog["uaf_preop_races"] as JArray ?? new JArray()).OfType<JObject>())
            .Where(x=>Turn(x) is >=12 and <72).OrderBy(Turn).ToArray();
        trainee.ItemsSource=roster.Select(x=>$"{x["name"]} · {x["outfit"]}").ToArray();
        trainee.SelectedIndex=Array.FindIndex(roster,x=>(string?)x["card_id"]==(string?)setup["character_id"]);
        list=config.SelectToken("shared_skill_lists.terminal") as JObject;
        int allowed=UmaPacerView.ReadNames(list).Count;
        finish.ItemsSource=allowed>0?new[]{"仅自动收尾","学技前暂停",$"清单 · {list?["name"]}（{allowed} 项）"+((bool?)config.SelectToken("arc_policy.spend_down")!=false?" · 补学":" · 仅清单")}:new[]{"仅自动收尾","学技前暂停"};
        var arc=config["arc_policy"] as JObject;
        var learn=(bool?)arc?["enabled"]==true && (string?)arc?.SelectToken("stage_policy.terminal.mode")!="skip"
            && ((string?)arc?["mode"]=="tiered_ladder"||arc?["ladder_preset_id"]!=null);
        finish.SelectedIndex=(bool?)config["terminal_skills"]==false?1:learn?(allowed>0?2:1):0;
        var defLimit=DefaultRisk(parent,savedStrategy);
        var limit=Number(config,"failure_limit",defLimit);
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
        var updateHint=Text("");
        updateHint.Name="UafNewStrategyNote";
        void RefreshStrategyLabel(){
            var s=SelectedStrategy;
            updateHint.Text=StrategyUpdateHint(parent,s.Id);
            updateHint.IsVisible=!string.IsNullOrEmpty(updateHint.Text);
            strategyLabel.Text=parent?s.Label:$"常规育成  ·  {s.Label}     ({s.Id})";
        }
        RefreshStrategyLabel();
        var useDefaultLimit=config["failure_limit"]==null;
        var changingStrategy=false;
        risk.ValueChanged+=(_,_)=>{ if(!changingStrategy)useDefaultLimit=false; };
        strategyPicker.SelectionChanged+=(_,_)=>{
            if(useDefaultLimit)
            {
                changingStrategy=true;
                try {risk.Value=DefaultRisk(parent,SelectedStrategy.Id);}
                finally {changingStrategy=false;}
            }
            RefreshStrategyLabel();
        };
        var stratRow=new StackPanel{Spacing=5,Children={new TextBlock{Text="育成策略",FontWeight=FontWeight.SemiBold},strategyPicker}};
        Panel.Children.Add(stratRow);
        Panel.Children.Add(strategyLabel);
        Panel.Children.Add(updateHint);
        if(parent)
        {
            lastBet=new UafLastBet(config,"Run");
            Panel.Children.Add(lastBet);
        }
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
        foreach(var (title,kind) in new[]{("沿用方案加赛",0),("套用 2+1+3 历战G1（自动去重宝冢）",3),("套用 2+1+3（腾夏合宿T36）",4),("旧历战 G1",1),("清空加赛",2)}){
            var btn=new Button{Content=title,Margin=new Thickness(0,0,7,4)};
            btn.Click+=(_,_)=>LoadSchedule(kind);
            actions.Children.Add(btn);
        }
        route.Children.Add(actions);
        route.Children.Add(Text("每个日期最多一场。角色固定目标已排除，分支目标以游戏实际安排为准。"));
        route.Children.Add(new ScrollViewer{MaxHeight=232,Content=raceRows});
        calendar.Content=route;
        Panel.Children.Add(fanHint);
        Panel.Children.Add(calendar);
        int InitialScheduleKind()=>parent&&((config["custom_races"] as JArray)?.Count is null or 0)?3:0;
        trainee.SelectionChanged+=(_,_)=>LoadSchedule(InitialScheduleKind());
        LoadSchedule(InitialScheduleKind());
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

    internal static Dictionary<int,string> Preset213RaceIds(string directory,string presetKey,JArray goalRows)
    {
        var path=Path.Combine(directory,"pacer","backend","core","uaf_local_strategy","schedules_213_presets.json");
        if(!File.Exists(path))
            path=Path.Combine(directory,"pacer","backend","data","uaf","schedules_213_presets.json");
        if(!File.Exists(path))return new();
        var presets=JObject.Parse(File.ReadAllText(path))["presets"] as JObject;
        if(presets==null)return new();
        Dictionary<int,string> Build(string key,HashSet<string> seen){
            if(!seen.Add(key)||presets[key] is not JObject spec)return new();
            Dictionary<int,string> map;
            if(spec["races"] is JArray list){
                map=new();
                foreach(var r in list.OfType<JObject>())map[(int)r["turn"]!]=(string)r["race_id"]!;
            }else{
                map=Build((string?)spec["base_preset"]??"parent_22g1_locked_sr_takarazuka_213",seen);
                if(spec["overrides"] is JArray ovs){
                    foreach(var ov in ovs.OfType<JObject>()){
                        var op=(string?)ov["op"];var t=(int)ov["turn"]!;
                        if(op is "add" or "replace")map[t]=(string)ov["race_id"]!;
                        else if(op=="remove")map.Remove(t);
                    }
                }
            }
            return map;
        }
        var result=Build(presetKey,new(StringComparer.Ordinal));
        var locksTakarazuka=goalRows.OfType<JObject>().Any(g=>
            (string?)g["type"]!="condition"&&(int?)g["turn"]==59&&
            (((int?)g["race_id"] is 1012 or 1025)||((string?)g["name"])?.Contains("宝冢")==true));
        if(locksTakarazuka){
            if(result.TryGetValue(35,out var t35)&&t35.Contains("1012",StringComparison.Ordinal))result.Remove(35);
            result.Remove(59);
        }
        return result;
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
        var presetMap=kind switch{
            3=>Preset213RaceIds(appDirectory,"parent_23g1_standard_213",rows),
            4=>Preset213RaceIds(appDirectory,"parent_22g1_camp_or_treasure_213",rows),
            _=>new Dictionary<int,string>()
        };
        foreach(var day in races.Where(t=>!occupied.Contains(Turn(t))).GroupBy(Turn)){
            var choices=day.ToArray();
            var index=Array.FindIndex(choices,t=>kind switch{
                0=>custom.Contains(t["race_id"]!.ToString()),
                1=>ParentRoute.Contains(t["race_id"]!.ToString())&&!known.Contains((string?)t["apk_code"]??""),
                3 or 4=>presetMap.TryGetValue(day.Key,out var rid)&&rid==t["race_id"]!.ToString(),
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
        var request = opts.Request(endpoint);
        if (document.Str("scenario_id")=="uaf" && RestartOnStallEnabled(config))
            request[RestartOnStallKey]=true;
        return request;
    }

    internal JObject Request(string endpoint)
    {
        if(trainee.SelectedIndex<0)throw new InvalidDataException("请先选择本局马娘和衣装");
        if(risk.Value is not decimal cap || cap!=Math.Truncate(cap) || cap<0 || cap>100)
            throw new InvalidDataException("最高训练失败率应为 0 到 100 的整数");
        var request=new JObject{
            ["schema"]="maauma.uaf.request.v1",["endpoint"]=endpoint,["mode"]=parent?"parent":"regular",["strategy_id"]=SelectedStrategy.Id,
            ["character_id"]=roster[trainee.SelectedIndex]["card_id"]!.ToString(),["label"]=label,
            ["max_risk"]=(int)cap,["support_deck"]=Number(setup,"support_deck"),
            ["borrow_card_id"]=Number(setup,"borrow_card_id"),["borrow_min_level"]=Number(setup,"borrow_min_level",1),
            ["borrow_min_break"]=Number(setup,"borrow_min_break"),["races"]=new JArray(selected.OrderBy(x=>x.Key).Select(x=>x.Value)),
            ["finish"]=finish.SelectedIndex switch{1=>"manual",2=>"list",_=>"skip"},
            ["evolution_policy"]=config.SelectToken("arc_policy.evolution_policy")?.DeepClone(),
            ["skill_target"]=config.SelectToken("arc_policy.final_target")?.DeepClone()
        };
        if (request["skill_target"] is JObject visibleTarget)
            foreach(var prop in visibleTarget.Properties().ToList())
                if(prop.Name is not ("distance_type" or "style" or "field_size"))prop.Remove();
        if (UmaCustomRaceCalendarEditor.NormalizeRunningStyle(config.Str("running_style")) is string style)
            request["running_style"] = style;
        if (config["race_running_styles"] is JObject styles)
        {
            var active = selected.Values.ToHashSet(StringComparer.Ordinal);
            var cardId = (string)request["character_id"]!;
            if (cardId == setup.Str("character_id") && goals.TryGetValue(cardId, out var rows))
                foreach (var turn in UmaCustomRaceCalendarEditor.UafStyleGoals(rows))
                    active.Add("goal." + turn);
            var perRace = new JObject();
            foreach (var item in styles.Properties())
                if (active.Contains(item.Name) && UmaCustomRaceCalendarEditor.NormalizeRunningStyle(item.Value.ToString()) is string pick)
                    perRace[item.Name] = pick;
            if (perRace.HasValues) request["race_running_styles"] = perRace;
        }
        if(parent && lastBet?.Value is string mode)request[UafLastBet.Key]=mode;
        if((setup["parent_rotation"] as JObject ?? config["parent_rotation"] as JObject) is JObject rotation && rotation.Value<string>("mode") is string rotMode && rotMode.Length>0 && rotMode!="current")
            request["parent_rotation"]=rotation.DeepClone();
        if(proposedFanRace!=null&&selected.ContainsValue(proposedFanRace))request["fan_race"]=proposedFanRace;
        if(finish.SelectedIndex==2){
            request["skill_list"]=list?.DeepClone();
            request["spend_down"]=(bool?)config.SelectToken("arc_policy.spend_down") ?? true;
            if(parent && (bool?)request["spend_down"]==true &&
                    config["uaf_parent_ue_finish"]?.Type==JTokenType.Boolean &&
                    (bool)config["uaf_parent_ue_finish"]!)
                request["uaf_parent_ue_finish"]=true;
        }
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
        if(!parent && SelectedStrategy.Id==AceN1)
        {
            var pt=ReadPtSettings(config);
            if(pt.Weight>0)request["pt_weight"]=pt.Weight;
            if(pt.Target is int targetPt)request["pt_target"]=targetPt;
            if(pt.ExtraRaces)request["extra_races"]=true;
        }
        var advanced=UafAdvancedSettings.ForRequest(config,SelectedStrategy.Id);
        if(advanced.HasValues)request[UafAdvancedSettings.Key]=advanced;
        CareerRunSettings.Apply(config,request,careers);
        return request;
    }
}

// Shared by the parent strategy editor and the request form. A missing setting
// displays as off, but opening an old plan must not add fields to it.
internal sealed class UafLastBet : StackPanel
{
    internal const string Key="uaf_parent_last_bet";
    private static readonly (string Id,string Caption,string Note)[] Modes=[
        ("off","关","最后一练也遵守平时的训练失败率上限。"),
        ("ue","只冲 UE","仅决赛前最后一练原本只能休息，且预计成功后能跨过 UE 线时，才允许尝试失败率最高 50% 的训练。"),
        ("ue_or_color","冲 UE 或补色","仅决赛前最后一练原本只能休息时，才可放宽至 50% 失败率，争取跨过 UE 线或让第二个颜色达到 400。可能跌出 UE 时优先保分。")
    ];
    internal string? Value { get; private set; }

    internal static string? EnabledCaption(JObject? options) =>
        Modes.FirstOrDefault(m=>m.Id!="off" && m.Id==options.Str(Key)).Caption;

    internal UafLastBet(JObject options,string prefix,Action<string>? changed=null)
    {
        Name=prefix+"UafLastBet";
        Spacing=6;
        Value=Modes.FirstOrDefault(m=>m.Id==options.Str(Key)).Id;
        var group=Guid.NewGuid().ToString("N");
        var row=new WrapPanel();
        var note=new TextBlock { TextWrapping=TextWrapping.Wrap };
        Children.Add(new TextBlock {Text="末练冒险",FontWeight=FontWeight.SemiBold});
        foreach(var mode in Modes)
        {
            var button=new RadioButton {
                Name=prefix+"LastBet_"+mode.Id,GroupName=group,Content=mode.Caption,
                Margin=new Thickness(0,0,16,0),MinHeight=32,IsChecked=mode.Id==(Value??"off")
            };
            if(button.IsChecked==true)note.Text=mode.Note;
            button.IsCheckedChanged+=(_,_)=>{
                if(button.IsChecked!=true)return;
                Value=mode.Id;
                note.Text=mode.Note;
                changed?.Invoke(mode.Id);
            };
            row.Children.Add(button);
        }
        Children.Add(row);
        Children.Add(note);
    }
}
