using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Course identity and optional conditions are independent of skill purchase permissions.</summary>
internal sealed class UmaCourseTargetEditor : StackPanel
{
    // Same names and numeric enums as knowledge-tools/engine/adapter.ts,
    // web/app.js (Santa Anita), CourseData.ts and RaceParameters.ts.
    private static readonly Dictionary<int,string> Venues = new()
    {
        [10001]="札幌", [10002]="函馆", [10003]="新潟", [10004]="福岛", [10005]="中山",
        [10006]="东京", [10007]="中京", [10008]="京都", [10009]="阪神", [10010]="小仓",
        [10101]="大井", [10103]="川崎", [10104]="船桥", [10105]="盛冈", [10201]="隆尚", [10202]="圣安妮塔"
    };
    // Read-only migration of the original presets. Their defaults never
    // override explicit condition values, nor apply to a newly chosen route.
    private static readonly Dictionary<string,(int Id, int Season)> Legacy = new()
    {
        ["longchamp_2400_turf"]=(11203,3), ["tokyo_2400_turf"]=(10606,1),
        ["tokyo_1600_turf"]=(10602,1), ["nakayama_2000_turf"]=(10504,1),
        ["nakayama_2500_turf"]=(10506,4), ["hanshin_2200_turf"]=(10906,2),
        ["kyoto_3000_turf"]=(10810,3), ["kyoto_3200_turf"]=(10811,1),
        ["chukyo_1200_turf"]=(10701,2), ["ooi_2000_dirt"]=(11103,4),
        ["kawasaki_2100_dirt_loh"]=(11303,4)
    };
    private static readonly string[] DistanceKeys = ["", "short", "mile", "middle", "long"];
    private static readonly string[] DistanceNames = ["不限距离", "短距离", "英里", "中距离", "长距离"];
    private static readonly string[] StylesKeys = ["", "leader", "front", "betweener", "chaser"];
    private static readonly string[] Geometry = ["course_id", "distance_m", "distance_type", "rotation"];
    private sealed record Route(int Id, int Venue, int Meters, int Type, string Surface, int Turn, int Layout)
    {
        public string Title
        {
            get
            {
                var surface = Surface == "turf" ? "草" : "泥";
                var direction = Turn switch { 1 => "顺时针", 2 => "逆时针", _ => "直线" };
                var loop = Layout switch { 2 => " · 内圈", 3 => " · 外圈", 4 => " · 外转内", _ => "" };
                return $"{surface}地 {Meters} m · {direction}{loop}";
            }
        }
        public JObject Facts() => new()
        {
            ["track_id"]=Venue, ["course_id"]=Id, ["distance_m"]=Meters, ["distance_type"]=DistanceKeys[Type],
            ["surface"]=Surface, ["rotation"]=Turn
        };
    }
    private static readonly Lazy<Route[]> Routes = new(() =>
    {
        using var reader = new StreamReader(AssetLoader.Open(new Uri("avares://MFAAvalonia.Core/Assets/SkillLibrary/course_data.json")));
        return JObject.Parse(reader.ReadToEnd()).Properties().Select(p =>
        {
            var row=p.Value;
            return new Route(int.Parse(p.Name), (int)row["raceTrackId"]!, (int)row["distance"]!, (int)row["distanceType"]!,
                (int)row["surface"]! == 1 ? "turf" : "dirt", (int)row["turn"]!, (int)row["course"]!);
        }).OrderBy(x=>x.Surface=="turf" ? 0 : 1).ThenBy(x=>x.Meters).ThenBy(x=>x.Id).ToArray();
    });

    private readonly ComboBox venue, surface, route, distance, style, season, weather, going, field;
    private readonly Button reset;
    private readonly TextBlock summary;
    private readonly int[] venueIds;
    private readonly JObject initial;
    private JObject target;
    private Route[] matching = [];
    private string[] surfaces = [];
    private bool updating;
    internal event Action? Changed;

    internal UmaCourseTargetEditor(JObject? policy, string prefix)
    {
        Name = prefix + "TargetCourse";
        Spacing = 9;
        PacerPolishTheme.Install(this);
        var venues = Routes.Value.Select(x=>x.Venue).Distinct().Order().ToArray();
        venueIds = [0, ..venues];
        venue = Choice("Venue", ["不限赛场", ..venues.Select(x=>Venues.GetValueOrDefault(x,x.ToString()))]);
        surface = Choice("Surface", []);
        route = Choice("Route", []);
        distance = Choice("Distance", DistanceNames);
        style = Choice("Style", ["不限跑法","领跑","跟前","居中","后追"]);
        season = Choice("Season", ["不限季节","春","夏","秋","冬","樱花"]);
        weather = Choice("Weather", ["不限天气","晴","阴","雨","雪"]);
        going = Choice("Ground", ["不限状态","良","稍重","重","不良"]);
        field = Choice("Field", ["不限人数","9 人","12 人"]);
        reset = new Button { Name = prefix+"CourseClear", Content = "清空条件" };
        PacerPolishTheme.Secondary(reset);
        var title = PacerPolishTheme.TextBlock("目标比赛条件",17);
        title.FontWeight = FontWeight.SemiBold;
        var header = new DockPanel();
        DockPanel.SetDock(reset,Dock.Right);
        header.Children.Add(reset);
        header.Children.Add(title);
        Children.Add(header);
        Children.Add(PacerPolishTheme.TextBlock("供学技时判断技能条件。不会添加比赛、改动购技清单或改变育成中的跑法。",13,PacerPolishTheme.Sub));
        var form = new WrapPanel();
        void Add(string name,ComboBox box,double width)
        {
            form.Children.Add(new StackPanel
            {
                Width=width,Margin=new Thickness(0,0,9,9),Spacing=3,
                Children={PacerPolishTheme.TextBlock(name,13,PacerPolishTheme.Sub),box}
            });
        }
        Add("赛场",venue,138); Add("场地",surface,128); Add("赛道",route,295); Add("距离适性",distance,137);
        Add("跑法",style,130); Add("参赛人数",field,138); Add("季节",season,128);
        Add("天气",weather,128); Add("场地状态",going,135);
        Children.Add(form);
        summary=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
        summary.Name=prefix+"CourseSummary";
        Children.Add(summary);
        initial=Expand(policy);
        target=(JObject)initial.DeepClone();
        Refresh();
        venue.SelectionChanged += (_,_) => Edit(venue, index =>
        {
            DropGeometry();
            Set("track_id",index>0 ? venueIds[index] : null);
            if (index>0 && target["surface"]!=null && !Routes.Value.Any(x=>x.Venue==venueIds[index] && x.Surface==SurfaceKey))
                target.Remove("surface");
        });
        surface.SelectionChanged += (_,_) => Edit(surface, index =>
        {
            DropGeometry();
            Set("surface",index>0 ? surfaces[index] : null);
        });
        route.SelectionChanged += (_,_) => Edit(route, index =>
        {
            DropGeometry();
            if(index>0)
                foreach(var prop in matching[index-1].Facts().Properties())target[prop.Name]=prop.Value.DeepClone();
        });
        distance.SelectionChanged += (_,_) => Edit(distance,index =>
        {
            DropGeometry();
            Set("distance_type",index>0 ? DistanceKeys[index] : null);
        });
        style.SelectionChanged += (_,_) => Edit(style,index=>Set("style",index>0 ? StylesKeys[index] : null));
        season.SelectionChanged += (_,_) => Edit(season,index=>Set("season",index>0 ? index : null));
        weather.SelectionChanged += (_,_) => Edit(weather,index=>Set("weather",index>0 ? index : null));
        going.SelectionChanged += (_,_) => Edit(going,index=>Set("ground_condition",index>0 ? index : null));
        field.SelectionChanged += (_,_) => Edit(field,index=>Set("field_size",index==1 ? 9 : index==2 ? 12 : null));
        reset.Click += (_,_) => {target.RemoveAll(); Refresh();Changed?.Invoke();};

        ComboBox Choice(string key,string[] names) => new()
        {
            Name=prefix+"Course"+key, ItemsSource=names, HorizontalAlignment=HorizontalAlignment.Stretch,
            MinHeight=34,FontSize=14
        };
    }

    private static JObject Expand(JObject? policy)
    {
        var target=policy?["final_target"]?.DeepClone() as JObject ?? new JObject();
        string? preset=(string?)policy?["preset_id"];
        if(policy?["ladder_preset_id"]?.ToString() is {Length:>0} ladderKey &&
           policy["preset_id"]?.Type!=JTokenType.Null && target["course_id"]==null &&
           StrategyPackCatalog.SkillLadderPresets.FirstOrDefault(x=>x.Id==ladderKey) is { } entry)
        {
            var source=JObject.Parse(entry.PolicyJson);
            preset??=(string?)source["preset_id"];
            if(source["final_target"] is JObject defaults)target=WithDefaults(target,defaults);
        }
        if (target["course_id"] is JToken id && Routes.Value.FirstOrDefault(r=>r.Id==(int?)id) is { } selected)
            return WithDefaults(target,selected.Facts());
        if(preset!=null && Legacy.TryGetValue(preset,out var legacy))
        {
            var presetRoute=Routes.Value.First(r=>r.Id==legacy.Id);
            var defaultTarget=presetRoute.Facts();
            defaultTarget.Remove("course_id");
            defaultTarget["season"]=legacy.Season;
            defaultTarget["ground_condition"]=1;
            defaultTarget["field_size"]=preset=="kawasaki_2100_dirt_loh" ? 12 : 9;
            target=WithDefaults(target,defaultTarget);
            if(defaultTarget.Properties().Where(p=>p.Name is "track_id" or "distance_m" or "surface" or "rotation" or "distance_type")
                .All(p=>JToken.DeepEquals(target[p.Name],p.Value)))target["course_id"]=presetRoute.Id;
        }
        return target;
    }

    private static JObject WithDefaults(JObject values,JObject defaults)
    {
        var result=(JObject)defaults.DeepClone();
        foreach(var prop in values.Properties()) result[prop.Name]=prop.Value.DeepClone();
        return result;
    }

    private string? SurfaceKey => (string?)target["surface"] switch { "草地"=>"turf","泥地"=>"dirt",var key=>key };

    private void DropGeometry()
    {
        foreach(var key in Geometry)target.Remove(key);
    }

    private void Set(string key, object? value)
    {
        if(value==null)target.Remove(key);
        else target[key]=JToken.FromObject(value);
    }

    private void Edit(ComboBox picker, Action<int> change)
    {
        if(updating || picker.SelectedIndex<0)return;
        change(picker.SelectedIndex);
        Refresh();
        Changed?.Invoke();
    }

    private void Refresh()
    {
        updating=true;
        try
        {
            var track=(int?)target["track_id"]??0;
            venue.SelectedIndex=Math.Max(0,Array.IndexOf(venueIds,track));
            var options=Routes.Value.Where(x=>track==0 || x.Venue==track).ToArray();
            surfaces=["",..options.Select(x=>x.Surface).Distinct()];
            surface.ItemsSource=surfaces.Select(x=>x=="turf"?"草地":x=="dirt"?"泥地":"不限场地").ToArray();
            surface.SelectedIndex=Math.Max(0,Array.IndexOf(surfaces,SurfaceKey));
            matching=options.Where(x=>track>0 && (SurfaceKey==null || SurfaceKey==x.Surface)).ToArray();
            route.ItemsSource=new[]{track==0?"请先选择赛场":"不限米数和路线"}.Concat(matching.Select(x=>
                matching.Count(o=>o.Title==x.Title)>1?$"{x.Title} (#{x.Id})":x.Title)).ToArray();
            var candidates=matching.Where(x=>x.Meters==(int?)target["distance_m"] &&
                (target["rotation"]==null || x.Turn==(int?)target["rotation"]) &&
                (target["course_id"]==null || x.Id==(int?)target["course_id"])).ToArray();
            var match=candidates.Length==1 ? candidates[0] : null;
            route.IsEnabled=matching.Length>0;
            route.SelectedIndex=match!=null ? Array.IndexOf(matching,match)+1 : 0;
            distance.IsEnabled=match==null;
            distance.SelectedIndex=match?.Type ?? Math.Max(0,Array.IndexOf(DistanceKeys,(string?)target["distance_type"]));
            style.SelectedIndex=Math.Max(0,Array.IndexOf(StylesKeys,(string?)target["style"]));
            season.SelectedIndex=Index("season",5);
            weather.SelectedIndex=Index("weather",4);
            going.SelectedIndex=Index("ground_condition",4);
            field.SelectedIndex=(int?)target["field_size"] switch { 9=>1,12=>2,_=>0 };
            reset.IsEnabled=target.HasValues;
            summary.Text=match!=null ? $"{Venues[match.Venue]} · {match.Title} · {DistanceNames[match.Type]} · 赛道编号 {match.Id}"
                : target["distance_m"]!=null ? $"保留原自定义赛道 · 赛场 {track} · {target["distance_m"]} m。选择具体路线可区分同距赛道。"
                : $"共 {Venues.Count} 个赛场、{Routes.Value.Length} 条路线。未指定的条件不作限制。";
        }
        finally {updating=false;}
    }

    private int Index(string key,int maximum) => (int?)target[key] is int n && n>0 && n<=maximum ? n : 0;
    internal bool Modified => !JToken.DeepEquals(target,initial);
    internal void Write(JObject policy)
    {
        policy["preset_id"]=JValue.CreateNull();
        policy["final_target"]=target.DeepClone();
    }
}
